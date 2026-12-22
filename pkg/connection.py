"""Keeps a satellite connected to its main controller, and repairs the connection if needed.

This runs in its own thread, because trying to connect can take a while, and that must never delay a timer or a countdown.
A satellite handles timers and its own devices by itself, so nothing here ever restarts Voco.

While the main controller can't be reached:
- Check every few seconds if it's back. It doesn't matter if the connection was lost, or if it was never there because Voco started without a network.
- If the network works, then the main controller may have a new IP address, so look for it. First after half a minute, and then less and less often.
- If this controller doesn't have a working network connection itself, then restart the network after five minutes, and then less and less often.
"""


import re
import socket
import threading
import time

from .util import run_command


CHECK_INTERVAL = 5
SEARCH_DELAYS = [30, 60, 120, 300] # seconds between searches for the main controller. The last one is repeated.
REPAIR_DELAYS = [300, 600, 1200, 2400, 3600] # seconds between network restarts. The last one is repeated.
DEAD_CONNECTION = 40 # Voco sends a ping every 15 seconds, and also receives those itself. If nothing arrives, then the connection is gone.
MAIN_CONTROLLER_SILENT = 300 # connected, but no sign of life from the main controller for this long


# Decides when it's time to try something again, waiting longer each time
class Retry:
    def __init__(self, delays):
        self.delays = delays
        self.reset()

    def reset(self):
        self.count = 0
        self.last_time = None

    def is_due(self):
        now = time.monotonic()
        if self.last_time == None: # the problem starts now
            self.last_time = now
        if now - self.last_time < self.delays[min(self.count, len(self.delays) - 1)]:
            return False
        self.count += 1
        self.last_time = now
        return True


# Can the router be reached? A router may ignore a ping, but it always has to tell its hardware address.
def network_works():
    match = re.search(r'default via (\S+)', run_command('ip -4 route show default', 5))
    if match == None:
        return False
    router = match.group(1)
    if ' 0% packet loss' in run_command('ping -c 1 -W 2 ' + router, 5):
        return True
    return re.search(r'lladdr \S+ (REACHABLE|DELAY|PROBE|PERMANENT)', run_command('ip neigh show ' + router, 5)) != None


class ConnectionMixin:
    """Keeps a satellite connected to its main controller, and repairs the connection if needed."""


    def prepare_connection(self):
        self.network_available = True # only kept up to date while the main controller can't be reached
        self.main_controller_missing_shown = False # does the status of the Voco device say that the main controller is missing?
        self.search_retry = Retry(SEARCH_DELAYS)
        self.repair_retry = Retry(REPAIR_DELAYS)
        self.last_mqtt_message_time = 0
        self.network_missing_shown = False
        self.connection_thread = None


    def start_connection_thread(self):
        if self.connection_thread == None:
            self.connection_thread = threading.Thread(target=self.keep_connected, daemon=True)
            self.connection_thread.start()


    def keep_connected(self):
        while not self.threads_must_stop.wait(CHECK_INTERVAL):
            try:
                self.check_connection()
            except Exception as ex:
                print("Error in keep_connected: " + str(ex))


    # If the network is gone, then the MQTT client takes a while to notice that
    def is_mqtt_alive(self):
        return self.mqtt_client != None and self.mqtt_client.is_connected() and time.monotonic() - self.last_mqtt_message_time < DEAD_CONNECTION


    def check_connection(self):
        connected = self.is_mqtt_alive()

        if self.persistent_data['is_satellite'] == False:
            self.network_available = True
            if connected == False:
                self.should_restart_mqtt = True
            if self.should_restart_mqtt or self.mqtt_connected_to_ip != str(self.internal_ip):
                self.run_mqtt()
            return

        if connected and self.mqtt_connected_to_ip == str(self.persistent_data['mqtt_server']):
            self.network_available = True
            self.repair_retry.reset()
            # Voco may just not be running on the main controller. But if IP addresses have changed, then this could also be the wrong controller.
            if time.time() - max(self.main_controller_last_ping_received_time, self.addon_start_time) < MAIN_CONTROLLER_SILENT:
                self.search_retry.reset()
            elif self.search_retry.is_due():
                self.look_for_mqtt_server()
            return

        self.mqtt_connected = False
        self.update_network_info()

        if self.can_connect_to(self.persistent_data['mqtt_server']):
            self.network_available = True
            self.should_restart_mqtt = True
            self.run_mqtt()
            return

        # One failed check could be a coincidence
        self.network_available = network_works() or network_works()
        if self.DEBUG:
            print("check_connection: the main controller can't be reached. Does the network work?: " + str(self.network_available))

        if self.network_available:
            self.repair_retry.reset()
            if self.search_retry.is_due():
                self.look_for_mqtt_server()

        elif self.repair_retry.is_due():
            run_command('echo "candle: Voco: restarting NetworkManager to hopefully fix network issues" | sudo tee -a /dev/kmsg')
            run_command('sudo systemctl restart NetworkManager', 60)


    # Is there an MQTT broker at this IP address?
    def can_connect_to(self, ip_address):
        try:
            socket.create_connection((str(ip_address), int(self.mqtt_port)), timeout=3).close()
            return True
        except OSError as ex:
            if self.DEBUG:
                print("can_connect_to: could not connect to " + str(ip_address) + ": " + str(ex))
            return False


    # A controller can have multiple IP addresses, for example if it also creates a hotspot. Returns the first one with an MQTT broker that can be reached from here.
    def find_reachable_ip(self, controllers, hostname):
        for ip_address, name in controllers.items():
            if name == hostname and ip_address not in ['127.0.0.1','0.0.0.0',self.ip_address] and self.can_connect_to(ip_address):
                return str(ip_address)
        return None

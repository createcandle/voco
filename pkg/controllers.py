"""Finding and keeping track of other Voco controllers on the local network."""


import os
import json
import time

from .util import run_command, get_ip, valid_ip, avahi_detect_gateways


QUESTION_WORDS = ('what', "what's", 'who', "who's", 'where', "where's", 'when', 'why', 'which', 'how')


class ControllersMixin:
    """Finding and keeping track of other Voco controllers on the local network."""


    # Check if a controller has recently pinged this controller
    def controller_recently_spotted(self,site_id):
        if self.DEBUG2:
            print("in controller_recently_spotted.  site_id: " + str(site_id))
        if self.mqtt_connected == False:
            return False # the other controllers can only be reached via the main controller
        for controller in list(self.mqtt_others):
            try:
                if 'siteId' in self.mqtt_others[controller] and str(self.mqtt_others[controller]['siteId']) == str(site_id):
                    if 'last_seen' in self.mqtt_others[controller] and int(self.mqtt_others[controller]['last_seen']) > time.time() - 60:
                        if self.DEBUG2:
                            print("controller_recently_spotted: YES")
                        return True
            except Exception as ex:
                if self.DEBUG2:
                    print("Caught ERROR checking if controller was recently spotted: " + str(ex))
        if self.DEBUG2:
            print("controller_recently_spotted: NO")
        return False


    def send_mqtt_ping(self, broadcast=False, ping_type="ping", target_site_id=None):
        if self.DEBUG:
            print("- - - send_mqtt_ping: About to ping or pong. Broadcast flag = " + str(broadcast) + ", ping_type: " + str(ping_type))

        if self.mqtt_connected and self.ip_address != None:
            try:
                mqtt_ping_path = "hermes/voco/ping"

                if broadcast:
                    mqtt_ping_path = "hermes/voco/ping" # + str(ping_type)
                elif target_site_id != None:
                    mqtt_ping_path = "hermes/voco/" + str(target_site_id) + "/" + str(ping_type)

                elif self.persistent_data['is_satellite']:
                    mqtt_ping_path = "hermes/voco/" + str(self.persistent_data['main_site_id']) + "/" + str(ping_type)
                    if self.DEBUG2:
                        print("- - -  sending connection check: " + str(ping_type) + " to: " + str(self.persistent_data['main_site_id']) + " at: " + str(self.persistent_data['mqtt_server']) )
                        print("\n    ---( . . . ping . . . )\n")

                if self.DEBUG:
                    print("send_mqtt_ping:  mqtt_ping_path: ", mqtt_ping_path)

                if str(ping_type) == 'pong':
                    self.last_pong_time = int(time.time())
                else:
                    self.last_ping_time = int(time.time())

                if isinstance(mqtt_ping_path,str) and isinstance(self.hostname,str) and isinstance(self.ip_address,str):
                    self.mqtt_client.publish(mqtt_ping_path,json.dumps({
                            'ping_type':str(ping_type),
                            'ip':str(self.ip_address),
                            'siteId':self.persistent_data['site_id'],
                            'hostname':str(self.hostname),
                            'satellite':self.persistent_data['is_satellite'],
                            'main_controller':self.persistent_data['main_site_id'],
                            'satellite_intent_handling':self.satellite_should_act_on_intent,
                            'thing_titles':self.persistent_data['local_thing_titles'],
                            'has_stt':self.llm_stt_started,
                            'has_assistant':self.llm_assistant_started,
                            'hardware_score':self.hardware_score,
                            'running':self.running
                            }))
                else:
                    if self.DEBUG:
                        print("ERROR: send_mqtt_ping:  mqtt_ping_path or self.hostname not a string: ", self.hostname)

                if self.DEBUG2:
                    print("send_mqtt_ping: sent ping of type: " + str(ping_type))

            except Exception as ex:
                if self.DEBUG:
                    print("caught error in send_mqtt_ping: " + str(ex))
        else:
            if self.DEBUG:
                print("Warning, not sending broadcast ping. self.mqtt_connected was likely false: ", self.mqtt_connected)


    # this gets called when either the AI assistant or the STT server have just started
    # If both have started it sends a broadcast ping with a pong request to find out which
    # other servers exist and have LLM capabilities
    def check_if_this_is_the_fastest_controller(self):
        if self.DEBUG:
            print("in check_if_this_is_the_fastest_controller")
        if self.llm_stt_started and self.llm_assistant_started:
            if self.DEBUG:
                print("\n\n    🌷  Both STT and Assistant have started\n\n")
                print("sending speedcheck ping")
            self.send_mqtt_ping(broadcast=True,ping_type='init')
        else:
            if self.DEBUG:
                print("- either the STT server or the Assistant is not running (yet)")
                print(" - self.llm_stt_started: " + str(self.llm_stt_started))
                print(" - self.llm_assistant_started: " + str(self.llm_assistant_started))
                print("")


    # find the fastest device that has LLM abilities on the network
    def update_fastest_controller(self):
        if self.DEBUG2:
            print("in update_fastest_controller")

        fastest_score = 0
        fastest_id = None
        fastest_last_ping_time = 0
        threshold_time = int(time.time()) - 60

        if self.llm_enabled and self.llm_stt_enabled and self.llm_stt_started and self.llm_assistant_enabled and self.llm_assistant_started:
            fastest_score = self.hardware_score + 4 # adding four because another controller has to be significantly faster to warrant switching to it. This guarantees it's at least the same Raspberry Pi generation + has at least 4Gb more memory
            fastest_id = self.persistent_data['site_id']
            if self.DEBUG2:
                print("\n\n_ 🏎 _ 🏎 ___\nupdate_fastest_controller: setting this controller as controller to beat. Hardware score: " + str(self.hardware_score))

        for ip, payload in self.mqtt_others.items():
            if (    'hardware_score' in payload and payload['hardware_score'] > fastest_score
                    and 'has_stt' in payload and payload['has_stt'] == True
                    and 'has_assistant' in payload and payload['has_assistant'] == True
                    and 'last_seen' in payload and payload['last_seen'] > threshold_time
                    and 'siteId' in payload
                    ):
                fastest_score = payload['hardware_score']
                fastest_id = str(payload['siteId'])
                fastest_last_ping_time = payload['last_seen']
                if self.DEBUG:
                    if fastest_score > self.fastest_controller_score:
                        print("_ 🏎 _ 🏎 ___\nupdate_fastest_controller: there is a faster controller: " + str(payload['siteId']) + ", with hardware_score: " + str(self.fastest_controller_score) + " --> " + str(payload['hardware_score']))

        if fastest_id == self.persistent_data['site_id']:
            fastest_last_ping_time = int(time.time())

        self.fastest_controller_score = fastest_score
        self.fastest_controller_id = fastest_id
        self.fastest_controller_last_ping_time = fastest_last_ping_time


    # Is there a controller, possibly this one, that can turn speech into text with an AI model?
    def advanced_stt_is_available(self):
        if self.llm_enabled and self.llm_stt_enabled and self.llm_stt_started:
            return True
        return self.fastest_controller_id != None and self.fastest_controller_last_ping_time > time.time() - 60


    # Snips only recognizes a limited number of words, so it can not be used to ask the assistant something. It would for example not hear "Germany".
    # Returns True if the user was told about this.
    def explain_missing_stt(self, sentence, intent):
        words = str(sentence).lower().split()
        if len(words) < 3 or words[0] not in QUESTION_WORDS or self.find_assistant_controller() == None:
            return False
        self.speak("Sorry, I can only answer that if Speech to Text AI is enabled. ", intent=intent)
        return True


    # Returns the site ID of the controller that should answer questions, or None if there is no AI assistant available.
    # A controller that also has advanced speech recognition is preferred, but an assistant can also answer without it.
    def find_assistant_controller(self):
        if self.mqtt_connected and self.fastest_controller_id != None and self.fastest_controller_last_ping_time > time.time() - 60:
            return self.fastest_controller_id

        best_score = 0
        best_id = None
        if self.llm_enabled and self.llm_assistant_enabled and self.llm_assistant_started and self.persistent_data['assistant']:
            best_score = self.hardware_score + 4 # same advantage as in update_fastest_controller
            best_id = self.persistent_data['site_id']

        if self.mqtt_client != None and self.mqtt_connected:
            for other in list(self.mqtt_others.values()):
                if other.get('has_assistant') == True and other.get('last_seen', 0) > time.time() - 60 and other.get('siteId') != None and other.get('hardware_score', 0) > best_score:
                    best_score = other['hardware_score']
                    best_id = str(other['siteId'])

        return best_id


    def parse_ping(self,payload,ping_type="ping"):
        if self.DEBUG:
            print("in parse_ping\n\n")
            if ping_type == 'pong':
                print("( . . . pong . . . )---\n")
            elif ping_type == 'ping':
                print("---( . . . ping . . . )\n")
            elif ping_type == 'goodbye':
                print("---( . . . GOODBYE ping . . . )\n")

        if self.DEBUG:
            print("- - - ping payload: \n" + str(json.dumps(payload,indent=4)))

        # TODO: there is a lot of partitioning into ping vs pong route here, but in many cases that doesn't matter. As long as it comes from another controller, it can be useful, no matter if its ping or pong
        # Could also technically disable satellite mode if the main controller reports that it's itself a satellite

        if 'ip' in payload and 'siteId' in payload and 'hostname' in payload and 'satellite' in payload and 'main_controller' in payload and 'thing_titles' in payload:
            if payload['siteId'] != self.persistent_data['site_id']:
                self.mqtt_others[payload['ip']] = payload

                # A controller is saying goodbye
                if ('running' in payload and payload['running'] == False) or ('ping_type' in payload and payload['ping_type'] == 'goodbye'):
                    if self.DEBUG:
                        print("parse_ping: a controller is shutting down: " + str(payload['siteId']))

                    # pretend it was last seen in 1970
                    self.mqtt_others[payload['ip']]['last_seen'] = 0
                    self.mqtt_others[payload['ip']]['last_bye_timestamp'] = int(time.time())

                    self.update_fastest_controller()

                    if self.persistent_data['is_satellite'] and self.persistent_data['main_site_id'] != self.persistent_data['site_id'] and str(payload['siteId']) == self.persistent_data['main_site_id']:
                        if self.DEBUG:
                            print("\nTHE MAIN CONTROLLER SAID GOODBYE\n")
                        self.main_controller_goodbye_timestamp = int(time.time())

                    return
                else:
                    # remember that this controller was spotted recently
                    self.mqtt_others[payload['ip']]['last_seen'] = int(time.time())

                #
                # Learning the main_site_id of the main controller
                #
                if self.persistent_data['is_satellite']:

                    #... but the main_site_id hasn't changed to the actual main_site_id yet (this is the first broadcast pong message to supply it), then set the main_site_id now.

                    if payload['ip'] != self.ip_address and payload['ip'] == self.persistent_data['mqtt_server'] and self.persistent_data['main_site_id'] != self.persistent_data['site_id'] and str(payload['siteId']) == self.persistent_data['main_site_id']:
                        if self.persistent_data['main_controller_ip'] != payload['ip']:
                            self.persistent_data['main_controller_ip'] = payload['ip']
                            self.save_to_persistent_data = True
                            if self.DEBUG:
                                print("parse_ping: satellite received a new IP address for the main controller. Saving it: ", payload['ip'])

                    elif payload['ip'] != self.ip_address and payload['hostname'] == self.persistent_data['main_controller_hostname']: # and self.persistent_data['main_site_id'] == self.persistent_data['site_id']: # and self.persistent_data['main_site_id'] == self.persistent_data['site_id']:
                        if self.DEBUG:
                            print("broadcast ping was from intented main MQTT server. This has supplied the intended main_site_id: " + str(payload['siteId']) )
                        self.persistent_data['main_controller_ip'] = payload['ip']

                        if self.persistent_data['main_site_id'] != payload['siteId']:
                            self.persistent_data['main_site_id'] = payload['siteId']
                            self.save_to_persistent_data = True
                            if self.DEBUG:
                                print("parse_ping: satellite received the site_id of the main controller. Saving it: ", payload['siteId'])

                #
                # Message from the main controller
                #

                if payload['siteId'] == self.persistent_data['main_site_id']: # and self.persistent_data['main_site_id'] != self.persistent_data['site_id']:
                    if self.DEBUG:
                        print("parse_ping: good response from main controller.  payload: ", payload)

                    self.main_controller_last_ping_received_time = int(time.time())

                    if self.periodic_voco_attempts > 4 or self.main_controller_missing_shown:
                        self.main_controller_missing_shown = False
                        # set the status back to something normal
                        if self.persistent_data['listening']:
                            self.set_status_on_thing("Listening")
                        else:
                            self.set_status_on_thing("Not listening")

                    self.mqtt_connected = True
                    self.should_restart_mqtt = False
                    self.periodic_voco_attempts = 0 # we got a good response, so set the (unsuccesful) attempts counter back to zero.
                    self.voco_connected = True

                    if self.persistent_data['is_satellite'] == True and self.persistent_data['main_site_id'] != self.persistent_data['site_id']:
                        # If the main controller has a different hostname, remember that new name
                        if self.persistent_data['main_controller_hostname'] != payload['hostname']:
                            if self.DEBUG:
                                print("parse_ping: hostname of main controller seems to have changed from: " + str(self.persistent_data['main_controller_hostname']) + ", to: " + str(payload['hostname']))
                            self.persistent_data['main_controller_hostname'] = payload['hostname']
                            self.save_to_persistent_data = True

                        if self.persistent_data['mqtt_server'] != payload['ip'] and payload['ip'] != '127.0.0.1' and payload['ip'] != '0.0.0.0' and payload['ip'] != 'localhost':
                            # can this even happen? If we don't have the IP of the main MQTT server, then we will never receive this update message? Maybe if both wifi and ethernet are connected?
                            if self.DEBUG:
                                print("parse_ping: The IP adress of the main Voco server has changed to " + str(payload['ip']))
                            self.persistent_data['mqtt_server'] = payload['ip']
                            self.save_to_persistent_data = True

                        # Main server was missing for a LONG while
                        if self.currently_scanning_for_missing_mqtt_server and payload['ip'] != '127.0.0.1' and payload['ip'] != '0.0.0.0' and payload['ip'] != 'localhost':
                            if self.DEBUG:
                                print("Received ping from missing controller while currently_scanning_for_missing_mqtt_server was true. Aborting scan.")
                            self.currently_scanning_for_missing_mqtt_server = False
                            self.persistent_data['mqtt_server'] = str(payload['ip'])
                            self.save_to_persistent_data = True

                            # set the status back to something normal
                            if self.persistent_data['listening']:
                                self.set_status_on_thing("Listening")
                            else:
                                self.set_status_on_thing("Not listening")

                #
                # Message from a connected satellite
                #

                if payload['siteId'] != self.persistent_data['site_id'] and payload['main_controller'] == self.persistent_data['site_id']:
                    if self.DEBUG2:
                        print("parse_ping: SPOTTED A SATELLITE THAT IS USING THIS CONTROLLER AS ITS MAIN CONTROLLER")

                    if self.persistent_data['is_satellite'] == False:
                        self.connected_satellites[ str(payload['hostname']) ] = int(time.time())
                    else:
                        # TODO: explain this better in the UI? Edge case..
                        if self.DEBUG:
                            print("parse_ping: Error. Well this is awkward. A satellite is connected to this controller, but this controller is already itself a satellite")

                #
                # Message from any other controller
                #

                # save to others list, to show main controllers that can be connected to in the UI
                #if payload['satellite'] == False: # TODO: why this check? Not needed anymore? Satellites should also have all the information up to date now.
                # Ah, I guess to avoid showing controllers to connect to in the UI that are already in satellite mode. That's useful.. Messy, since in some places this check doesn't exist at the moment

                # Save other controller's thing titles

                # create empty set if it did not exist in the list yet

                if self.DEBUG2:
                    print('parse_ping: clearing list of things titles from satellite: ' + str(payload['siteId']))
                self.persistent_data['satellite_thing_titles'][payload['siteId']] = [] # clear the set

                for thing_title in payload['thing_titles']:
                    self.persistent_data['satellite_thing_titles'][payload['siteId']].append(thing_title)

                if self.DEBUG2:
                    print("parse_ping: self.persistent_data['satellite_thing_titles']['" + payload['siteId']  + "'] is now this length: " + str(len(self.persistent_data['satellite_thing_titles'][payload['siteId']])) )

                # figure out which of the controllers is now the fastest on the network, so that it can handle AI calculations
                self.update_fastest_controller()

                if 'ping_type' in payload and payload['ping_type'] == 'init':
                    if self.DEBUG:
                        print("responding to a an init ping")
                    self.send_mqtt_ping(broadcast=True)
                    self.share_action_times() # that controller may have missed something

            if self.DEBUG2:
                print("parse_ping: self.hardware_score       : " + str(self.hardware_score))
                print("parse_ping: self.fastest_controller_score : " + str(self.fastest_controller_score))
                print("parse_ping: self.fastest_controller_id    : " + str(self.fastest_controller_id))

            # TODO: trigger the injection mechanism here, so that new names are learnt as quickly as possible? Maybe turn of the timed injection from the clock in that case (if is_satellite or if at lest one satellites is connected in case of being a main controller)
        else:
            if self.DEBUG:
                print("parse_ping: ping message was missing parts: " + str(json.dumps(payload,indent=4)))


    # gets own ip and hostname
    def update_network_info(self):
        try:
            possible_ip = get_ip()
            if isinstance(possible_ip,str) and valid_ip(possible_ip):
                self.ip_address = possible_ip
                self.network_missing_shown = False
            elif self.network_missing_shown == False: # once is enough
                self.network_missing_shown = True
                print("\nupdate_network_info: ERROR, not a valid possible_ip: " + str(possible_ip))
        except Exception as ex:
            print("\ncaught error getting IP address: " + str(ex))

        # Get hostname
        hostname = run_command('hostname').strip()
        if hostname == '' and os.path.exists('/home/pi/.webthings/etc/hostname.txt'):
            with open('/home/pi/.webthings/etc/hostname.txt') as f:
                hostname = f.read().strip()
        if hostname != '':
            self.hostname = hostname
        if self.DEBUG:
            print("update_network_info: hostname:  -->" + str(self.hostname) + "<--")


    # The IP address of the main controller may have changed
    def look_for_mqtt_server(self):
        self.currently_scanning_for_missing_mqtt_server = True
        try:
            possible_controllers = avahi_detect_gateways()
            controller_ip = self.find_reachable_ip(possible_controllers, self.persistent_data['main_controller_hostname'])
            if self.DEBUG:
                print("look_for_mqtt_server: avahi_detect result: " + str(possible_controllers) + ", main controller: " + str(controller_ip))
            if controller_ip != None and controller_ip != str(self.persistent_data['mqtt_server']):
                self.persistent_data['mqtt_server'] = controller_ip
                self.should_restart_mqtt = True
                self.run_mqtt()
        except Exception as ex:
            print("caught error while looking for MQTT server: " + str(ex))
        self.currently_scanning_for_missing_mqtt_server = False


    def is_this_main_controller(self):
        if self.DEBUG:
            print("in is_this_main_controller()")
        acting_as_main_controller = False
        current_time = time.time()
        for sat in self.connected_satellites:
            if self.DEBUG:
                print("is_this_main_controller: checking if recently connected: " + str(sat))
            if self.connected_satellites[sat] > current_time - 300: # did the satellite connect in the last 5 minutes?
                acting_as_main_controller = True
                break

        if self.DEBUG:
            print(" - acting_as_main_controller: " + str(acting_as_main_controller))
        self.this_is_main_controller = acting_as_main_controller
        return acting_as_main_controller

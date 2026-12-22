"""The internal clock, timers, and delayed commands."""


import os
import threading
import json
import time
from datetime import datetime, timezone as datetime_timezone

from pytz import timezone
from dateutil.parser import parse

from .util import run_command
from .intentions import intent_set_state, intent_set_value


class ClockMixin:
    """The internal clock, timers, and delayed commands."""


    def update_timezone_offset(self):
        # Calculate timezone difference between the user set timezone and UTC.
        try:
            time.tzset() # the user may have changed the time zone
            self.time_zone = self.get_time_zone_name()
            self.user_timezone = timezone(self.time_zone)

            self.seconds_offset_from_utc = (time.timezone if (time.localtime().tm_isdst == 0) else time.altzone) * -1
            if self.DEBUG:
                print("Simpler timezone offset in seconds = " + str(self.seconds_offset_from_utc))

        except Exception as ex:
            if self.DEBUG:
                print("Error handling time zone calculation: " + str(ex))


    # Returns a name like "Europe/Amsterdam". Abbreviations such as "PST" or "BST" are not always understood.
    def get_time_zone_name(self):
        names = []
        try:
            with open('/etc/timezone') as f:
                names.append(f.read().strip())
        except OSError:
            pass
        names.append(os.path.realpath('/etc/localtime').split('zoneinfo/')[-1])
        names.append(str(time.tzname[0]))

        for name in names:
            try:
                timezone(name)
                return name
            except Exception:
                pass
        return 'UTC'


    def clock(self):
        """ Runs every second and handles the various timers """

        # Get all the things via the API.
        try:
            try_updating_things_counter = 0
            while self.try_updating_things(True) == False:
                if self.DEBUG:
                    print("init: warning: try_updating_things failed, will attempt again in 3 seconds. ")
                time.sleep(4) # api_get timeout is 3 seconds
                try_updating_things_counter += 1

                if 'token_refused' in self.i_will_say_this_only_once:
                    break # waiting longer won't help

                if try_updating_things_counter == 20:
                    if self.DEBUG:
                        print("Error: after 20 attempts to get the things list, it still wasn't possible.")
                    break

        except Exception as ex:
            print("Error, couldn't load things at init: " + str(ex))

        mosquitto_wait_counter = 0
        while self.is_mosquitto_up() == False and mosquitto_wait_counter < 20:
            if self.DEBUG:
                print("mqtt not up yet, waiting a second")
            time.sleep(1)
            mosquitto_wait_counter += 1

        if self.DEBUG:
            print("clock: starting mqtt clients")

        self.run_mqtt() # this will also start run_snips once a connection is established

        self.run_second_mqtt()

        self.start_connection_thread()

        self.current_utc_time = int(time.time())

        self.signal_counter = 0
        signal_thread = None

        previous_action_times_count = 0

        if self.DEBUG:
            print("clock: starting while loop")

        while not self.threads_must_stop.is_set():
            voice_message = ""

            time.sleep(.1)

            if time.time() > self.current_utc_time + 1:
                if self.DEBUG:
                    print("😀 CLOCK TICK " + str(int(time.time()) % 60))
                self.current_utc_time = int(time.time())

                if self.signal_started:
                    self.signal_counter += 1
                    if self.signal_counter > 5:
                        self.signal_counter = 0
                        # This takes a few seconds, so it runs separately in order to not delay the timers
                        if signal_thread == None or not signal_thread.is_alive():
                            if self.DEBUG:
                                print("Clock: getting Signal messages")
                            signal_thread = threading.Thread(target=self.get_signal_messages, daemon=True)
                            signal_thread.start()

                try:
                    new_stderr_messages = self.snips_stderr_messages
                    self.snips_stderr_messages = []
                    for snips_stderr in new_stderr_messages:
                        if len(str(snips_stderr)) > 10:
                            if self.DEBUG:
                                print("clock: snips_stderr message: ", snips_stderr)

                            if ('ERROR:snips_injection_hermes' in str(snips_stderr) and 't load asr injection resources for injection' in str(snips_stderr)) or (
                                'ERROR:snips' in str(snips_stderr) and 'Missing following file(s)' in str(snips_stderr)) or (
                                'ERROR:snips_nlu' in str(snips_stderr) and 'No such file or directory' in str(snips_stderr)):
                                if self.DEBUG:
                                    print("\n\nSNIPS FAILED TO START! INJECTION ISSUE\n\n")
                                if self.clear_snips_injections():
                                    if self.DEBUG:
                                        print("clock: clearing snips injections directory was successful")
                                    self.should_restart_snips = True

                    # once per hour update the timezone offset. Hopefully this will fix summertime/wintertime issue.
                    if self.current_utc_time % 3600 == 1:
                        if self.DEBUG:
                            print("clock: updating timezone offset")
                        self.update_timezone_offset()

                    # Once a second save the persistent data, if need be
                    if self.save_to_persistent_data:
                        if self.DEBUG:
                            print("clock: save_to_persistent_data was True")
                        self.save_to_persistent_data = False
                        self.save_persistent_data()

                    last_controller_ping_seconds_ago = 0
                    if self.main_controller_last_ping_received_time != 0:
                        last_controller_ping_seconds_ago = int(time.time()) - int(self.main_controller_last_ping_received_time)

                    # SLOW LOOP - EVERY 15 SECONDS

                    # Inject new thing names into snips if necessary
                    if time.time() - self.slow_loop_interval > self.last_slow_loop_time: # + self.minimum_injection_interval > datetime.utcnow().timestamp():
                        if self.DEBUG:
                            print("\nS L O W L O O P\n")
                        self.last_slow_loop_time = time.time()

                        running_snips_processes_count = self.is_snips_running_count()
                        if self.DEBUG:
                            print("___\n\n   Clock: 15 seconds have passed. Time: " + str(int(time.time()) % 60))
                            print("   self.periodic_voco_attempts: " + str(self.periodic_voco_attempts))
                            if self.main_controller_last_ping_received_time > 0:
                                print("   main controller ping received seconds ago: ", int(time.time()) - self.main_controller_last_ping_received_time)
                            if self.last_pong_time > 0:
                                print("   pong seconds ago: ", int(time.time()) - self.last_pong_time)
                            print("   self.intended_snips_proces_count: ", self.intended_snips_proces_count)
                            print("   running_snips_processes_count: ", running_snips_processes_count)
                            print("   self.recent_first_mqtt_error_count: ", self.recent_first_mqtt_error_count)
                            print("   self.recent_second_mqtt_error_count: ", self.recent_second_mqtt_error_count)
                            print("   self.injection_level: ", self.injection_level)

                            print(" - is_satellite                                    :  ", self.persistent_data['is_satellite'])
                            print(" - self.mqtt_connected                             :  ", self.mqtt_connected)
                            print(" - self.should_restart_mqtt                        : ", self.should_restart_mqtt)
                            print(" - self.mqtt_connected_succesfully_at_least_once   :  ", self.mqtt_connected_succesfully_at_least_once)
                            print(" - self.currently_scanning_for_missing_mqtt_server : ", self.currently_scanning_for_missing_mqtt_server)
                            print(" - last_controller_ping_seconds_ago                : ", last_controller_ping_seconds_ago)

                            print(" - self.mqtt_connected to IP                       : ", self.mqtt_connected_to_ip)
                            print(" - main_controller_ip                              : ", self.persistent_data['main_controller_ip'])
                            print(" - self.ip_address                                 : ", self.ip_address)

                            print(" - self.persistent_data['site_id']                 : ", str(self.persistent_data['site_id']))
                            print(" - self.persistent_data['main_site_id']            : ", str(self.persistent_data['main_site_id']))

                        if self.mqtt_client != None:
                            self.mqtt_connected = self.is_mqtt_alive()
                            if self.DEBUG:
                                print("   self.mqtt_client.is_connected: ", self.mqtt_connected)

                            self.send_mqtt_ping(broadcast=True) # broadcast ping

                        if self.recent_first_mqtt_error_count > 2:
                            if self.DEBUG:
                                print("Many MQTT error count on the FIRST client in the last 15 seconds: ", self.recent_first_mqtt_error_count)
                        if self.recent_second_mqtt_error_count > 2:
                            if self.DEBUG:
                                print("Many MQTT error count on the SECOND client in the last 15 seconds: ", self.recent_second_mqtt_error_count)

                        self.recent_first_mqtt_error_count = 0
                        self.recent_second_mqtt_error_count = 0

                        if self.persistent_data['is_satellite'] and self.persistent_data['main_site_id'] == self.persistent_data['site_id']:
                            if self.DEBUG:
                                print("clock: this satellite doesn't have a different main_site_id (yet):")
                                print(" - self.persistent_data['site_id']     : ", self.persistent_data['site_id'])
                                print(" - self.persistent_data['main_site_id']: ", self.persistent_data['main_site_id'])

                        try:
                            if self.still_busy_booting == True and time.time() - self.addon_start_time > 120:
                                if self.DEBUG:
                                    print("\nWARNING, Voco addon started 120 seconds ago, and is still busy booting...\n")
                                    print(" - self.still_busy_booting?: ", self.still_busy_booting)
                                    print(" - self.initial_injection_completed?: ", self.initial_injection_completed)
                                self.still_busy_booting = False
                                if self.initial_injection_completed == False: # and self.persistent_data['is_satellite'] == False:
                                    self.possible_injection_failure = True

                            if self.mqtt_client != None:
                                # The MQTT client exists, so Mosquitto was available at least once.

                                # TODO: this doesn't work on satellites. Maybe it now should?
                                # TODO: also check for self.mqtt_connected_succesfully_at_least_once ?
                                # 36000 = 10 hours
                                if time.time() - self.addon_start_time > 36000 and self.initial_injection_completed == False and self.persistent_data['is_satellite'] == False:
                                    if self.DEBUG:
                                        print("\n\nclock: ERROR. Voco failed to load properly (initial_injection_completed was false). Attempting reboot of addon by closing proxy.\n\n")
                                    self.close_proxy()

                                if self.still_busy_booting == False:

                                    # There may have been a reason to restart snips, such as plugging in a new microphone

                                    if self.should_restart_snips == True:
                                        if self.DEBUG:
                                            print("clock: should_restart_snips is True")

                                    else:
                                        if self.last_injection_request_time != 0 and time.time() - self.last_injection_request_time > 60 and self.injection_requested == True and self.injection_in_progress == False:
                                            if self.DEBUG:
                                                print("clock: 60 seconds after requesting an injection there is NO indication that the injection is in progress")

                                        if self.last_injection_request_time != 0 and (time.time() - self.last_injection_request_time) > 900 and self.injection_requested == True:
                                            if self.DEBUG:
                                                print("\nERROR: clock: injection timed out. increasing injection timeout count and allowing for another attempt.")

                                            self.injection_timeout_count += 1
                                            self.injection_requested = False
                                            self.injection_in_progress = False
                                            self.possible_injection_failure = True

                                        # Check if hostname has changed. This is extremely rare, but it could happen.
                                        self.update_network_info()
                                        self.periodic_mqtt_attempts += 1
                                        if self.persistent_data['is_satellite'] and self.this_is_main_controller == False and self.mqtt_connected:
                                            self.periodic_voco_attempts += 1

                                        if self.periodic_mqtt_attempts > 5:
                                            if self.DEBUG:
                                                print("clock: MQTT broker has not responded. It may be down permanently.")
                                            self.mqtt_connected = False
                                            self.voco_connected = False
                                            self.main_controller_missing_shown = True
                                            self.set_status_on_thing("Main controller is unavailable")

                                        if self.DEBUG:
                                            if self.periodic_voco_attempts > 2:
                                                print("clock: self.periodic_voco_attempts = " + str(self.periodic_voco_attempts))
                                        if self.periodic_voco_attempts > 5:
                                            if self.DEBUG:
                                                print("clock: main Voco controller has not responded in a while. It may be down permanently.")
                                            self.voco_connected = False
                                            self.main_controller_missing_shown = True
                                            self.set_status_on_thing("Main controller is not responding")

                                        if self.periodic_voco_attempts%5 == 4:
                                            if self.DEBUG:
                                                print("clock: Should attempt to reconnect to main voco controller")

                                        if self.mqtt_second_connected: # also if the main controller can't be reached
                                            if self.persistent_data['is_satellite'] == False:
                                                if self.DEBUG:
                                                    print("Clock: Not a satellite, so calling normal, regular inject_updated_things_into_snips")
                                                self.inject_updated_things_into_snips() # this will figure out if there are any changes necessitating an actual injection

                                            elif self.satellite_should_act_on_intent:
                                                if self.DEBUG2:
                                                    print("Clock: satellite, but should_act_on_intent, so calling inject_updated_things_into_snips")
                                                self.inject_updated_things_into_snips()

                                else:
                                    if self.DEBUG:
                                        print("\nWARNING, clock: still busy booting!! self.mqtt_connected_succesfully_at_least_once?: " + str(self.mqtt_connected_succesfully_at_least_once))

                                    if self.injection_in_progress == False and self.mqtt_second_connected == True:
                                        if self.persistent_data['is_satellite'] == False:
                                            if self.DEBUG:
                                                print("Clock: attempting a forced injection since no injection complete message was received yet")
                                            self.inject_updated_things_into_snips(True) # Force a new injection until it sticks
                                        elif self.satellite_should_act_on_intent:
                                            if self.DEBUG:
                                                print("Clock: attempting a forced injection on a satellite with intention recognition since no injection complete message was received yet")
                                            self.inject_updated_things_into_snips(True) # Force a new injection until it sticks
                                        else:
                                            if self.DEBUG:
                                                print("clock: basic satellite. Setting still_busy_booting to False")
                                            self.still_busy_booting = False
                                            self.initial_injection_completed = True

                            else:
                                if self.DEBUG:
                                    print("clock: WARNING: clock: still no mqtt client?")
                        except Exception as ex:
                            if self.DEBUG:
                                print("clock: error in periodic ping to main Voco controller" + str(ex))

                    if time.time() > self.current_utc_time + 1:
                        if self.DEBUG:
                            print("clock: WARNING, THE CLOCK TICK TOOK LONGER THAN A SECOND ALREADY (check 1): " + str(time.time() - self.current_utc_time))

                    try:

                        # Loop over all action times
                        # Handling an item may cause it to be removed from the original list, so this loops over a copy
                        for item in list(self.persistent_data['action_times']):
                            voice_message = ""

                            # The countdown can be spoken at multiple sites, so it doesn't matter who created it
                            if item['type'] == 'countdown':
                                try:
                                    self.update_countdown(item)
                                except Exception as ex:
                                    if self.DEBUG:
                                        print("clock: Error updating countdown: " + str(ex))

                            elif self.current_utc_time >= int(item['moment']) and self.current_utc_time < int(item['moment']) + 60:
                                if self.DEBUG:
                                    print("\nclock: time has come for an action item")
                                    print("clock: timer item:\n" + str(json.dumps(item,indent=4)))

                                try:
                                    if 'intent_message' in item:
                                        if 'siteId' in item['intent_message']:
                                            if item['type'] in ['boolean_related','value']:
                                                # The controller that has the device does the switching, no matter where the request was spoken
                                                if item.get('cosmetic') == True:
                                                    continue
                                            elif str(item['intent_message']['siteId']) == self.persistent_data['site_id']:
                                                pass
                                            else:
                                                if self.DEBUG:
                                                    print("clock: timer item is owned by another controller (a.k.a. cosmetic; only in the list for show)")

                                                if self.controller_recently_spotted(str(item['intent_message']['siteId'])):
                                                    if self.DEBUG:
                                                        print("clock: OK, the controller that owns the timer was recently spotted, it should handle it")
                                                    continue
                                                elif self.persistent_data['is_satellite'] and self.controller_recently_spotted(self.persistent_data['main_site_id']):
                                                    if self.DEBUG:
                                                        print("clock: the controller that owns the timer is gone, but the main controller will take over")
                                                    continue
                                                elif self.network_available == False:
                                                    if self.DEBUG:
                                                        print("clock: only this controller has lost its network connection, so the other controller can handle its own timer")
                                                    continue
                                                else:
                                                    if self.DEBUG:
                                                        print("clock: taking ownership of timer item because the controller that owns it doesn't seem to be up")

                                                    # TODO: only take ownership of timers?
                                                    item['intent_message']['siteId'] = self.persistent_data['site_id']

                                        else:
                                            if self.DEBUG:
                                                print("clock: WARNING\nvery strange: an item with intent data, but not a siteId. Taking ownership of it.")
                                            item['intent_message']['siteId'] = self.persistent_data['site_id']

                                        # Some action items (timers) should be spoken out loud too, no matter the origin (e.g. if the origin is Signal or Matrix)
                                        if 'type' in item and 'origin' in item['intent_message']:
                                            if item['type'] == 'timer' or item['type'] == 'wake' or item['type'] == 'alarm' or item['type'] == 'reminder':
                                                if item['intent_message']['origin'] == 'text' or item['intent_message']['origin'] == 'signal' or item['intent_message']['origin'] == 'matrix':
                                                    item['intent_message']['origin'] = 'both'
                                                    if self.DEBUG:
                                                        print("clock: changed item origin to both")

                                    else:
                                        if self.DEBUG:
                                            print("clock: WARNING\nvery strange: a cosmetic item (originating from another controller on the network) without intent data spotted")

                                except Exception as ex:
                                    if self.DEBUG:
                                        print("clock: intent message error: " + str(ex))

                                try:
                                    # Wake up alarm
                                    if item['type'] == 'wake' and self.current_utc_time >= int(item['moment']) and self.current_utc_time < int(item['moment']) + 60:
                                        if self.DEBUG:
                                            print("clock: (...) WAKE UP")
                                        self.play_sound(self.alarm_sound,intent=item['intent_message'])
                                        self.speak("Good morning, it's time to wake up.",intent=item['intent_message'])

                                    # Normal alarm
                                    elif item['type'] == 'alarm' and self.current_utc_time >= int(item['moment']) and self.current_utc_time < int(item['moment']) + 60:
                                        if self.DEBUG:
                                            print("clock: (...) ALARM")
                                        self.play_sound(self.alarm_sound,intent=item['intent_message'])
                                        self.speak("This is your alarm notification",intent=item['intent_message'])

                                    # Reminder
                                    elif item['type'] == 'reminder' and self.current_utc_time >= int(item['moment']) and self.current_utc_time < int(item['moment']) + 60:
                                        if self.DEBUG:
                                            print("clock: (...) REMINDER")
                                        self.play_sound(self.end_of_input_sound,intent=item['intent_message'])
                                        voice_message = "This is a reminder to " + str(item['reminder_text'])
                                        self.speak(voice_message,intent=item['intent_message'])

                                    # Delayed setting of a boolean state
                                    elif item['type'] == 'boolean_related' and self.current_utc_time >= int(item['moment']) and self.current_utc_time < int(item['moment']) + 60:
                                        if self.DEBUG:
                                            print("origval:" + str(item['original_value']))
                                            print("clock: (...) TIMED boolean_related SWITCHING")

                                        self.delayed_intent_player(item)

                                    # Delayed setting of a value
                                    elif item['type'] == 'value' and self.current_utc_time >= int(item['moment']) and self.current_utc_time < int(item['moment']) + 60:
                                        if self.DEBUG:
                                            print("origval:" + str(item['original_value']))
                                            print("clock: (...) TIMED SETTING OF A VALUE")
                                        self.delayed_intent_player(item)

                                    # Anything without a type will be treated as a normal timer.
                                    elif self.current_utc_time != 0 and self.current_utc_time >= int(item['moment']) and self.current_utc_time < int(item['moment']) + 60:
                                        self.play_sound(self.end_of_input_sound,intent=item['intent_message'])
                                        if self.DEBUG:
                                            print("clock: (...) Your timer is finished")
                                        self.speak("Your timer is finished",intent=item['intent_message'])

                                except Exception as ex:
                                    if self.DEBUG:
                                        print("Clock: error recreating event from timer: " + str(ex))

                        # Remove timers whose time has come
                        try:
                            old_items = [item for item in self.persistent_data['action_times'] if int(item['moment']) <= self.current_utc_time]
                            for item in old_items:
                                if self.DEBUG:
                                    print("clock: removing timer from list")
                                self.persistent_data['action_times'].remove(item)
                        except Exception as ex:
                            if self.DEBUG:
                                print("clock: Error while removing old timers: " + str(ex))

                    except Exception as ex:
                        if self.DEBUG:
                            print("Clock error: " + str(ex))

                    if time.time() > self.current_utc_time + 1:
                        if self.DEBUG:
                            print("clock: WARNING, THE CLOCK TICK TOOK LONGER THAN A SECOND ALREADY (check 2): " + str(time.time() - self.current_utc_time))

                    # Update the persistence data if the number of timers has changed
                    try:
                        if len(self.persistent_data['action_times']) != previous_action_times_count:
                            if self.DEBUG:
                                print("clock: New total amount of reminders+alarms+timers+countdown: " + str(len(self.persistent_data['action_times'])))
                            previous_action_times_count = len(self.persistent_data['action_times'])
                            self.update_timer_counts()
                            self.save_to_persistent_data = True #self.save_persistent_data()
                    except Exception as ex:
                        if self.DEBUG:
                            print("clock: Error updating timer counts from clock: " + str(ex))

                    if time.time() > self.current_utc_time + 1:
                        if self.DEBUG:
                            print("clock: WARNING, THE CLOCK TICK TOOK LONGER THAN A SECOND ALREADY (check 3): " + str(time.time() - self.current_utc_time))

                    # Check if the microphone has been plugged in or unplugged.

                    try:
                        self.capture_devices = self.scan_alsa('capture')

                        if len(self.capture_devices) == 0:
                            if self.missing_microphone == False:
                                if self.DEBUG:
                                    print("clock: microphone was disconnected. List of available microphones is now empty.")
                                self.missing_microphone = True
                                if self.still_busy_booting == False:
                                    self.speak("The microphone has been disconnected.")
                                if self.stop_snips_on_microphone_unplug: # Deprecated, as Voco should still be able to handle text messages
                                    if self.DEBUG:
                                        print("clock: microphone was disconnected. Stopping Snips.")
                                    self.stop_snips()
                        else:
                            if self.microphone == 'Auto':
                                # this only occurs is voco is started without a microphone plugged in, and it has just been plugged in for the first time.
                                self.missing_microphone = False
                                self.microphone = self.capture_devices[ len(self.capture_devices) - 1 ] # select the last microphone from the list, which will match the initial record card ID and record device ID that scan_alsa has extracted earlier.
                                if self.stop_snips_on_microphone_unplug:
                                    self.set_status_on_thing("Restarting")
                                    self.run_snips()
                                if self.DEBUG:
                                    print("clock: Microphone was auto-detected. Set to: " + str(self.microphone))

                            elif self.microphone in self.capture_devices: # A mic is currenty plugged in
                                if self.missing_microphone:
                                    if self.DEBUG:
                                        print("clock: The microphone has been reconnected: " + str(self.microphone))
                                    self.missing_microphone = False
                                    if self.use_open_wakeword and self.persistent_data['llm_wakeword_model'] != 'voco' and self.llm_wakeword_started == False:
                                        if self.DEBUG:
                                            print("mic reconnected, and wakeword thread hasn't started yet, so (re)starting wakeword thread")
                                        self.start_wakeword_thread()

                                    if self.mqtt_second_connected == True:
                                        if self.still_busy_booting == False:
                                            self.speak("The microphone has been connected.")
                                        if self.stop_snips_on_microphone_unplug:
                                            self.set_status_on_thing("Restarting")
                                            self.run_snips()

                            else: # Previously selected mic is not in list of microphones
                                if self.missing_microphone == False:
                                    if self.DEBUG:
                                        print("clock: The microphone has been disconnected: " + str(self.microphone))
                                    self.missing_microphone = True
                                    if self.still_busy_booting == False:
                                        self.speak("The microphone has been disconnected")
                                    if self.stop_snips_on_microphone_unplug:
                                        self.stop_snips()

                    except Exception as ex:
                        if self.DEBUG:
                            print("clock: Error checking if microphone has been re- or disconnected: " + str(ex))

                    # Switch 'sound detected' back to off after a while (if the feature is enabled)
                    if self.sound_detection:
                        if int(self.last_sound_activity) == self.current_utc_time - 10:
                            self.set_sound_detected(False)

                    if time.time() > self.current_utc_time + 1:
                        if self.DEBUG:
                            print("clock: WARNING, THE CLOCK TICK TOOK LONGER THAN A SECOND ALREADY (check 4): " + str(time.time() - self.current_utc_time))

                    if self.should_restart_snips == True:
                        if self.DEBUG:
                            print("clock: self.should_restart_snips is True! Calling run_snips.")
                        self.run_snips()

                    if time.time() > self.current_utc_time + 1:
                        if self.DEBUG:
                            print("clock: WARNING, THE CLOCK TICK TOOK LONGER THAN A SECOND (final check): " + str(time.time() - self.current_utc_time))

                    if last_controller_ping_seconds_ago > 999999900:
                        if self.DEBUG:
                            print("resetting self.main_controller_last_ping_received_time as it was getting pretty big")
                        self.main_controller_last_ping_received_time = int(time.time())

                except Exception as ex:
                    if self.DEBUG:
                        print("caught general error in clock: ", ex)

        if self.DEBUG:
            print("\nCLOCK: beyond while loop\n")


    # Count how many timers, alarms and reminders have now been set, and update the voco device
    def update_timer_counts(self):
        try:
            self.timer_counts = {'timer':0,'alarm':0,'reminder':0}
            countdown_active = False
            for item in self.persistent_data['action_times']:
                current_type = item['type']
                try:
                    # TODO: implement 'involved' system so a varying mix of controllers can share action items
                    if 'intent_message' in item and 'involved' in item['intent_message'] and not self.persistent_data['site_id'] in item['intent_message']['involved']:
                        if self.DEBUG:
                            print("This action item has an involved list: " + str(item['intent_message']['involved']))
                        continue

                except Exception as ex:
                    print("update_timer_counts: error checking timer item intent: " + str(ex))

                if current_type == "countdown":
                    countdown_active = True
                if current_type == "wake":
                    current_type = "alarm"
                if current_type == "boolean_related" or current_type == "value":
                    current_type = "timer"
                if current_type in self.timer_counts:
                    self.timer_counts[current_type] += 1

            if self.DEBUG:
                print("updated timer counts = " + str(self.timer_counts))

            if countdown_active == False:
                self.devices['voco'].properties[ 'countdown' ].set_cached_value_and_notify( 0 )

            for timer_type, count in self.timer_counts.items():
                self.devices['voco'].properties[ str(timer_type) ].set_cached_value_and_notify( int(count) ) # Update the counts on the thing
        except Exception as ex:
            if self.DEBUG:
                print("Error, could not update timer counts on the voco device: " + str(ex))


    # Adds a delayed intent (timers, alarsm, delayed thing changes, etc) to the list of action times.
    # Also fed from other controllers using hermes/voco/add_action
    def add_action_time(self,delayed_action):
        if self.DEBUG:
            print('in add_action_time. Item: ' + str(delayed_action))

        if 'siteId' in delayed_action and delayed_action['siteId'] == self.persistent_data['site_id']:
            if self.DEBUG:
                print("add_action_time: received my own recently published action time, skipping")
            return

        # Check if an action item with the sentence and timestamp combination already exists
        already_exists = False
        try:
            if 'moment' in delayed_action and 'slots' in delayed_action:
                removed_key = (int(delayed_action['moment']), str(delayed_action['slots']['sentence']))
                if 'cosmetic' not in delayed_action:
                    self.removed_action_times.discard(removed_key)
                elif removed_key in self.removed_action_times:
                    if self.DEBUG:
                        print("add_action_time: this item was already removed here, but the other controller doesn't know that yet")
                    return

                if self.DEBUG:
                    print('provided action time has a moment and slots (likely with sentence) in it, so will check if it already exists in the list')
                moment = int(delayed_action['moment'])
                sentence = str(delayed_action['slots']['sentence'])

                action_count = len( self.persistent_data['action_times'] )
                for i in range(action_count):
                    if self.persistent_data['action_times'][i]['moment'] == moment and self.persistent_data['action_times'][i]['slots']['sentence'] == sentence:
                        # If multiple controllers switch their own lights or curtains later, then the item from another controller doesn't replace our own
                        if 'cosmetic' not in delayed_action and self.persistent_data['action_times'][i].get('cosmetic') == True and delayed_action['type'] in ['boolean_related','value']:
                            continue
                        if self.DEBUG:
                            print("add_action_time: action already existed")
                        already_exists = True

            else:
                if self.DEBUG:
                    print("Error: add_action_time: moment and/or sentence was missing from delayed_action, so could not check if it already existed")
        except Exception as ex:
            print("Error: add_action_time: checking if new delayed action already exists failed: " + str(ex))

        if already_exists:
            if self.DEBUG:
                print("add_action_time: not adding delayed action to action items list (already exists)")
        else:
            if self.DEBUG:
                print("add_action_time: action did not exist yet, adding it to list of action items")

            if not 'siteId' in delayed_action:
                if self.DEBUG:
                    print("add_action_time: action did not have a siteId yet. Adding mine: " + str(self.persistent_data['site_id']))
                delayed_action['siteId'] = self.persistent_data['site_id']

            if 'cosmetic' not in delayed_action:
                if self.DEBUG:
                    print('\nadding new delayed intent to the action times list (did not already exist). Setting cosmetic to False')

                delayed_action['cosmetic'] = False # Whether to actually execute the delayed action
                self.persistent_data['action_times'].append(delayed_action)

                delayed_action2 = delayed_action.copy()
                #if self.persistent_data['is_satellite']: # If this is a satellite, share this intent with the other controller (read: main controller), so that it will be shown in the list of delayed actions there too. Receipients won't act on it.
                delayed_action2['cosmetic'] = True

                self.mqtt_client.publish("hermes/voco/add_action",json.dumps(delayed_action2))

            else:
                if delayed_action['cosmetic'] == True:
                    # TODO: check if an exact duplicate action already exists in the action list
                    if self.DEBUG:
                        print("add_action_time: the new intent already had cosmetic attribute defined as true. adding it purely for cosmetic reasons.")
                    self.persistent_data['action_times'].append(delayed_action)


    # This broadcasts to delete this action item over MQTT to all Voco devices. All of the controllers, including the originating one, then run remove_action_time when they receive that message
    def broadcast_remove_action_time(self,delayed_action):
        if self.DEBUG:
            print("\nin broadcast_remove_action_time. delayed_action: " + str(delayed_action))
            print("")
        self.mqtt_client.publish("hermes/voco/remove_action",json.dumps(delayed_action))
        self.remove_action_time(delayed_action) # doesn't this cause it to run twice? No harm though.
        return True


    def remove_action_time(self,delayed_action): # returns True of False, which is useful for the API handler, which calls this
        if self.DEBUG:
            print("in remove_action_time, item: " + str(delayed_action))

        moment = None
        sentence = None
        if 'moment' in delayed_action and 'sentence' in delayed_action: # this is for when it's called from the Api Handler, where the UI provided these two values in a flat dictionary
            moment = int(delayed_action['moment'])
            sentence = str(delayed_action['sentence'])
        elif 'moment' in delayed_action and 'slots' in delayed_action: # we can also feed this method a full action item object
            moment = int(delayed_action['moment'])
            sentence = str(delayed_action['slots']['sentence'])

        if moment != None and sentence != None:
            if self.DEBUG:
                print("deleting timer")

            if moment > time.time():
                self.removed_action_times.add((moment, sentence))

            items_to_delete = [item for item in self.persistent_data['action_times'] if item['moment'] == moment and item['slots']['sentence'] == sentence]
            for item in items_to_delete:
                self.persistent_data['action_times'].remove(item)

            if len(items_to_delete) > 0:
                if self.DEBUG:
                    print("deleted " + str(len(items_to_delete)) + " item(s)")
                return True

            else:
                if self.DEBUG:
                    print("Error, remove_action_time: could not find element to delete in action times list")
        else:
            if self.DEBUG:
                print("Error: remove_action_time: moment and/or sentence was missing from action item, so cannot detete it")

        return False


    # Controllers can miss messages while they are not connected to each other. So when they meet again, each controller tells the others what they may have missed.
    def share_action_times(self):
        if self.share_action_times_timer != None and self.share_action_times_timer.is_alive():
            return
        self.share_action_times_timer = threading.Timer(2, self.really_share_action_times) # combines requests from multiple controllers
        self.share_action_times_timer.daemon = True
        self.share_action_times_timer.start()


    def really_share_action_times(self):
        self.removed_action_times = {(moment, sentence) for moment, sentence in list(self.removed_action_times) if moment > time.time()}
        for moment, sentence in list(self.removed_action_times):
            self.mqtt_client.publish("hermes/voco/remove_action",json.dumps({'moment':moment, 'sentence':sentence}))

        for item in list(self.persistent_data['action_times']):
            if item.get('cosmetic') != True and item.get('siteId') == self.persistent_data['site_id'] and int(item['moment']) > time.time():
                self.mqtt_client.publish("hermes/voco/add_action",json.dumps({**item, 'cosmetic':True}))
            if item['type'] == 'countdown' and 'sites' in item:
                self.mqtt_client.publish("hermes/voco/countdown_sites",json.dumps({'moment':item['moment'], 'sites':item['sites']}))


    def delayed_intent_player(self, item):
        try:
            if self.DEBUG:
                print("\n\n(>)\nin delayed_intent_player. Item: \n" + str(item))
            voice_message = ""

            if not ('cosmetic' in item and item['cosmetic'] == True):
                if self.DEBUG:
                    print('delayed_intent_player: not cosmetic, so playing the delayed intent')

                if item['type'] == 'boolean_related':
                    if self.DEBUG:
                        print("(>) origval:" + str(item['original_value']))
                        print("(>) TIMED boolean_related SWITCHING")

                    found_properties = self.check_things('set_state',item['slots'])
                    voice_message = intent_set_state(self,item['slots'],item['intent_message'],found_properties, item['original_value'])

                # Delayed setting of a value
                elif item['type'] == 'value':
                    if self.DEBUG:
                        print("(>) origval:" + str(item['original_value']))
                        print("(>) TIMED SETTING OF A VALUE")
                    found_properties = self.check_things('set_value',item['slots'])
                    voice_message = intent_set_value(self,item['slots'],item['intent_message'],found_properties, item['original_value'])

                if voice_message == "":
                    voice_message = "Sorry, you set a timer, but I could not handle it"
                else:
                    voice_message = "You set a timer. " + voice_message

                # If curtains on multiple controllers move, then only one controller mentions it
                custom_data = item['intent_message'].get('customData')
                if isinstance(custom_data,dict) and custom_data.get('already_answered') == True:
                    return
                self.speak(voice_message, item['intent_message'])

        except Exception as ex:
            if self.DEBUG:
                print("Error in delayed_intent_player: " + str(ex))


    def string_to_utc_timestamp(self,date_string,ignore_timezone=True):
        """ date as a date object """

        try:
            if date_string == None:
                if self.DEBUG:
                    print("string_to_utc_timestamp: date string was None.")
                return 0

            if self.DEBUG:
                print("string_to_utc_timestamp. Date string: " + str(date_string))

            if(ignore_timezone):
                if self.DEBUG:
                    print("ignoring timezone")
                if '+' in date_string:
                    simpler_times = date_string.split('+', 1)[0]
                else:
                    simpler_times = date_string
                naive_datetime = parse(simpler_times)
                localized_datetime = self.user_timezone.localize(naive_datetime)
                if self.DEBUG:
                    print("@localized_datetime: " + str(localized_datetime))
                localized_timestamp = int(localized_datetime.timestamp()) #- self.seconds_offset_from_utc
            else:
                aware_datetime = parse(date_string)
                naive_datetime = aware_datetime.astimezone(timezone(self.time_zone)).replace(tzinfo=None)
                localized_datetime = self.user_timezone.localize(naive_datetime)
                localized_timestamp = localized_datetime.timestamp()
                if self.DEBUG:
                    print("@localized_timestamp = " + str(localized_timestamp))

            return int(localized_timestamp)
        except Exception as ex:
            print("Error in string to UTC timestamp: " + str(ex))
            return 0


    def human_readable_time(self,utc_timestamp,add_part_of_day=False):
        """ moment is as UTC timestamp, timezone_offset is in seconds """
        try:
            localized_timestamp = int(utc_timestamp) + int(self.seconds_offset_from_utc)
            hacky_datetime = datetime.fromtimestamp(localized_timestamp, datetime_timezone.utc)

            if self.DEBUG:
                print("human readable hour = " + str(hacky_datetime.hour))
                print("human readable minute = " + str(hacky_datetime.minute))

            hours = hacky_datetime.hour
            minutes = hacky_datetime.minute
            combo_word = " past "
            end_word = ""
            part_of_day = ""

            # Minutes
            if minutes == 45:
                hours += 1
                combo_word = " to "
                minutes = "a quarter"
            elif minutes > 45:
                hours += 1
                combo_word = " to "
                minutes = 60 - minutes # switches minutes to between 1 and 14, and increases the hour count
            elif minutes == 0 and hours != 24:
                combo_word = ""
                minutes = ""
                end_word = " o' clock"
            elif minutes == 30:
                minutes = "half"

            if type(minutes) == int:
                if minutes == 1:
                    minutes = "1 minute"
                else:
                    minutes = str(minutes) + " minutes"

            # Hours
            if hours != 12:
                hours = hours % 12
            if hours == 0:
                hours = "midnight"
                end_word = ""
            elif hours == 12:
                hours = "noon"
                end_word = ""
            else:
                if add_part_of_day:
                    if hacky_datetime.hour < 12:
                        part_of_day = " in the morning"
                    elif hacky_datetime.hour < 18:
                        part_of_day = " in the afternoon"
                    elif hacky_datetime.hour < 24:
                        part_of_day = " in the evening"

            nice_time = str(minutes) + str(combo_word) + str(hours) + str(end_word) + str(part_of_day)

            if self.DEBUG:
                print(str(nice_time))

            return str(nice_time)

        except Exception as ex:
            print("Error making human readable time: " + str(ex))
            if self.DEBUG:
                return "debug: Error making human readable time"
            return ""

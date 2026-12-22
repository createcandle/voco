"""Starting, stopping and feeding the Snips processes."""


import os
import re
import json
import time
import shutil
import threading
import subprocess

from .util import run_command, get_env, clean_up_thing_string


class SnipsMixin:
    """Starting, stopping and feeding the Snips processes."""


    def run_snips(self):
        if self.DEBUG:
            print("\n\n[00]\nIN RUN_SNIPS")

        if self.record_running:
            if self.DEBUG:
                print("Error. run_snips: detetced that audio recording was busy. Stopping it.")
            self.stop_recording()

        if self.mqtt_second_connected == False and self.still_busy_booting:
            if self.DEBUG:
                print("Error, run_snips aborted because MQTT didn't seem to be connected (yet), and it's still booting?")
            return

        if self.busy_starting_snips:
            if self.DEBUG:
                print("Error: run_snips: called while snips was already in the process of being started")
            return

        #if self.persistent_data['is_satellite'] and self.persistent_data['listening'] == False: # On a satellite, don't even start the audio server if it's not supposed to be listening.
        # Satellites now use the wake word detector, so fully stopping snips to prevent audio streaming on the network is no longer needed.

        if self.DEBUG:
            print("running Snips (after killing potential running snips instances)")

       # Command to start the audio server (which has a tendency to crash..)
       # LD_LIBRARY_PATH=/home/pi/.webthings/addons/voco/snips64 /home/pi/.webthings/addons/voco/snips64/snips-audio-server64 -u /home/pi/.webthings/data/voco/work -a /home/pi/.webthings/addons/voco/models/assistant -c /home/pi/.webthings/addons/voco/models/candle.toml --mqtt-username candle --mqtt-password smarthome --bind wckkuzuu@mqtt --alsa_capture pipewire --disable-playback --mqtt 127.0.0.1:1885

        snips_parts = [
                            'snips-dialogue',
                            'snips-audio-server',
                            'snips-tts',
                            'snips-asr',
                            'snips-nlu',
                            'snips-injection',
                            'snips-hotword'
                            ]

        self.intended_snips_proces_count = len(snips_parts)

        snips_processes_count = self.is_snips_running_count()
        if self.DEBUG:
            print("run_snips: initial snips_processes_count: " + str(snips_processes_count))

        if snips_processes_count == self.intended_snips_proces_count:
            if self.DEBUG:
                print("run_snips: it seems that Snips is already running OK?  self.intended_snips_proces_count: ", self.intended_snips_proces_count)
            self.should_restart_snips = False
            return

        self.busy_starting_snips = True

        commands = snips_parts.copy()

        try:
            if self.DEBUG:
                print("run_snips: snips parts to start: " + json.dumps(commands,indent=2))
                print("run_snips: self.intended_snips_proces_count: ", self.intended_snips_proces_count)

            if snips_processes_count != 0:
                if snips_processes_count < self.intended_snips_proces_count - 1: # If there is only one crashed part of snips, but the other part(s) are still running, then a repair will be attempted. If multiple parts are down, then fully restart snips.
                    if self.DEBUG:
                        print("way to few snips processes. Stopping snips fully before (re)starting snips")
                    self.stop_snips(force=True)

                elif snips_processes_count > self.intended_snips_proces_count: # occurs when switching from normal to satellite mode. This also requires a complete restart of snips.
                    if self.DEBUG:
                        print("way to many snips processes. Stopping snips fully before (re)starting snips")
                    self.stop_snips(force=True)
                else:
                    if self.DEBUG:
                        print("attempting to fix partially crashed snips")
            else:
                if self.DEBUG:
                    print("snips was already stopped")
                self.should_restart_snips = False # since we are already doing that

        except Exception as ex:
            if self.DEBUG:
                print("error stopping snips in run_snips: " + str(ex))

        try:
            my_env = get_env()
            my_env["LD_LIBRARY_PATH"] = '{}'.format(self.snips_path)

            if self.DEBUG:
                print("run_snips: my_env: ", json.dumps(my_env,indent=4))

            # Which parts of Snips are already running?
            snips_check_output = "\n".join(self.list_snips_processes())
            if self.DEBUG:
                print("run_snips: snips_check_output: \n" + str(snips_check_output))

            local_mqtt_ip = str(self.internal_ip) + ":" + str(self.mqtt_port)
            if self.DEBUG:
                print("\n\nlocal_mqtt_ip: " + str(local_mqtt_ip))

            if not 'snips-injection' in snips_check_output and self.snips_clear_injections_first:
                self.snips_clear_injections_first = False
                if self.DEBUG:
                    print("run_snips: calling clear_snips_injections first")
                self.clear_snips_injections()

            # Start the snips parts
            for unique_command in commands:
                if self.DEBUG:
                    print("\n" + str(unique_command))
                if unique_command in snips_check_output:
                    if self.DEBUG:
                        print("run_snips: this part of snips seems to already be running? It was in snips_check_output: " + str(unique_command))
                    continue

                bin_path = os.path.join(self.snips_path, unique_command + '64')

                command = [bin_path,"-u",self.work_path,"-a",self.assistant_path,"-c",self.toml_path]

                if os.path.isdir('/home/pi/.webthings/ssl'):
                    command = command + ["--mqtt-tls-capath","/home/pi/.webthings/ssl"]

                if self.disable_security == False:
                    security_commands = ['--mqtt-username',self.mqtt_username,'--mqtt-password',self.mqtt_password]
                    command = command + security_commands

                if unique_command == 'snips-audio-server' or unique_command == 'snips-satellite':

                    # I forgot what bind does exactly
                    mqtt_bind = self.persistent_data['site_id'] + "@mqtt"
                    command = command + ["--bind",mqtt_bind]

                    if self.pipewire_enabled:
                        command = command + ["--alsa_capture","pipewire","--disable-playback"]
                    else:
                        command = command + ["--alsa_capture","plughw:" + str(self.capture_card_id) + "," + str(self.capture_device_id),"--disable-playback"]

                    # "--alsa_playback","default:CARD=ALSA",

                if unique_command == 'snips-injection':
                    if os.path.exists(self.g2p_models_path):
                        command = command + ["-g",self.g2p_models_path]
                    else:
                        if self.DEBUG:
                            print("\nrun_snips: ERROR, g2p_models_path does not exist?")

                if unique_command == 'snips-hotword' or unique_command == 'snips-satellite':
                    command = command + ["-t",str(self.wakeword_sensitivity)]

                    # what is the effect of setting a custom hotword ID?
                    command = command + ["--hotword-id",str(self.persistent_data['site_id'])]

                    #,"--no_vad_inhibitor"  see https://docs.snips.ai/articles/platform/voice-activity-detection
                    if self.sound_detection:
                        command = command + ["--vad_messages"]

                elif unique_command == 'snips-asr':
                    command = command + ["--thread_number","1"] # TODO Check if this actually helps.

                elif unique_command == 'snips-dialogue':
                    command = command + ["--session-timeout","10"]

                    if 'satellite_thing_titles' in self.persistent_data:
                        known_satellites = list(self.persistent_data['satellite_thing_titles'].keys())
                        if len(known_satellites):
                            if not str(self.persistent_data['site_id']) in known_satellites:
                                known_satellites.append(str(self.persistent_data['site_id']))
                            if len(known_satellites) > 1:
                                site_group = ",".join(known_satellites)
                                if self.DEBUG:
                                    print("adding site-group to dialogue for hotword coalescing: ", site_group)
                                command = command + ["--site-group",site_group] # which site-ID's should coalesce their hotwords

                    # --default-site-id

                if unique_command == 'snips-hotword' and self.use_open_wakeword and self.llm_wakeword_failed == False and str(self.persistent_data['llm_wakeword_model']) != 'voco':
                    if self.DEBUG:
                        print("run_snips: starting wakeword thread instead of snips-hotword")
                    self.start_wakeword_thread()
                    continue

                elif unique_command == 'snips-hotword' and str(self.persistent_data['llm_wakeword_model']) != 'voco' and self.llm_wakeword_failed:
                    if self.DEBUG:
                        print("run_snips: falling back to snips-hotword as self.llm_wakeword_failed is True")
                    self.intended_snips_proces_count = 7

                # Add IP and port
                command = command + ["--mqtt",local_mqtt_ip]

                if self.DEBUG:
                    print("--generated command = " + str(command))
                    print("-- A.K.A:\n\nLD_LIBRARY_PATH=" +str(my_env["LD_LIBRARY_PATH"]) + " " + str( ' '.join(command) ) + "\n\n")

                try:
                    new_process = subprocess.Popen(command, env=my_env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors='replace')
                    self.external_processes.append( new_process )

                    # Each process gets its own thread, because reading the output halts a thread until there is something to read
                    stderr_thread = threading.Thread(target=self.read_external_process, args=(new_process,))
                    stderr_thread.daemon = True
                    stderr_thread.start()

                    if self.DEBUG:
                        print("self.external_processes.length: " + str(len(self.external_processes)))
                except Exception as ex:
                    if self.DEBUG:
                        print("Error starting a snips process: " + str(ex))

            time.sleep(.1)

        except Exception as ex:
            if self.DEBUG:
                print("Error starting Snips processes: " + str(ex))

        try:
            self.inject_updated_things_into_snips(True)

        except Exception as ex:
            if self.DEBUG:
                print("error injecting: " + str(ex))

        self.should_restart_snips = False
        self.busy_starting_snips = False

        # Reflect the state of Snips on the thing
        if self.token == None:
            self.set_status_on_thing("Open the Voco page first")
        elif self.persistent_data['listening']:
            self.set_status_on_thing("Listening")
        else:
            self.set_status_on_thing("Not listening")


    # Collects the error messages of a Snips process. They are checked by the clock thread.
    def read_external_process(self, process):
        try:
            for err_msg in process.stderr:
                if len(err_msg) > 10:
                    self.snips_stderr_messages.append(err_msg)
        except Exception as ex:
            if self.DEBUG:
                print("read_external_process: caught error: " + str(ex))
        if self.DEBUG:
            print("read_external_process: a Snips process has stopped")


    def clear_snips_injections(self):
        if self.DEBUG:
            print("\nin clear_snips_injections\n\n[---]\nCLEARING INJECTIONS\n\n")
        state = False
        try:
            if os.path.isdir(self.snips_data_injections_dir_path):
                bin_path = os.path.join(self.snips_path, 'snips-injection64')
                my_env = get_env()
                my_env["LD_LIBRARY_PATH"] = str(self.snips_path)
                clear_injections_command = [bin_path,"-u",self.work_path,"-a",self.assistant_path,"-c",self.toml_path,"clean","--all"]
                if self.DEBUG:
                    print("clear_injections_command: " + str(' '.join(clear_injections_command)))
                subprocess.run(clear_injections_command, env=my_env, stdin=subprocess.DEVNULL, timeout=60)
                if self.DEBUG:
                    print("old snips-injection data should in theory be cleaned")

            # Getting the list of directories
            if os.path.isdir(self.snips_data_injections_dir_path):
                injections_dir_contents_list = os.listdir(str(self.snips_data_injections_dir_path))
                if self.DEBUG:
                    print("number of files in injection dir after snips cleaned it: ", len(injections_dir_contents_list))
                if len(injections_dir_contents_list) > 20:
                    for name in injections_dir_contents_list:
                        injection_path = os.path.join(self.snips_data_injections_dir_path, name)
                        if os.path.isdir(injection_path):
                            shutil.rmtree(injection_path, ignore_errors=True)
                        else:
                            os.remove(injection_path)

            # Checking if the list is empty or not
            if os.path.exists(self.snips_data_injections_dir_path):
                if self.DEBUG:
                    print("\nERROR\nself.snips_data_injections_dir_path still exists")
            else:
                if self.DEBUG:
                    print("OK\nself.snips_data_injections_dir_path is empty directory")
                state = True

        except Exception as ex:
            if self.DEBUG:
                print("error cleaning injection work dir: " + str(ex))

        return state


    # force is used by run_snips itself, when it needs to stop Snips before starting it again
    def stop_snips(self, force=False):
        if self.DEBUG:
            print("")
            print("in stop_snips")

        if self.busy_starting_snips and force == False:
            if self.DEBUG:
                print("stop_snips: snips is in the process of starting, so stopping it now is a bad idea")
            return

        try:
            for process in self.external_processes:
                if process.poll() == None:
                    process.terminate()

            time.sleep(.5)

            for process in self.external_processes:
                if process.poll() == None:
                    process.kill()

            time.sleep(.2)

            for process in self.external_processes:
                if process.poll() == None:
                    if self.DEBUG:
                        print("ERROR, snips subprocess does not want to stop.  process.pid: ", process.pid)

        except Exception as ex:
            if self.DEBUG:
                print("stop_snips: caught error terminating the snips process: " + str(ex))

        # Make sure Snips is disabled
        if self.count_snips_processes() > 0:
            if self.DEBUG:
                print("stop_snips: it was necessary to kill snips using pkill")

            os.system("pkill -f snips")
        else:
            if self.DEBUG:
                print("stop_snips: snips seems to have indeed been stopped")

        self.external_processes = []

        self.voco_connected = False
        self.force_injection = False
        self.injection_requested = False
        self.injection_in_progress = False
        self.possible_injection_failure = False
        self.initial_injection_completed = False
        self.injection_timeout_count = 0
        self.last_injection_request_time = 0

        time.sleep(.5)


    # Update Snips with the latest names of things and properties. This helps to improve recognition.
    # TODO: this is called more frequently than necessary
    def inject_updated_things_into_snips(self, force_injection=False):
        """ Teaches Snips what the user's devices and properties are called """
        if self.DEBUG:
            print("\n\n\n\ninject_updated_things_into_snips: Checking if new things/properties/strings should be injected into Snips")
            print("inject_updated_things_into_snips:  - self.injection_level: ", self.injection_level)
            print("inject_updated_things_into_snips:  - self.preparing_an_injection: ", self.preparing_an_injection)
        injection_stopwatch_start = time.time()
        try:
            if self.mqtt_second_connected == False:
                if self.DEBUG:
                    print("inject_updated_things_into_snips: mqtt seems to be disconnected, aborting")
                return

            if self.injection_in_progress:
                if self.DEBUG:
                    print("inject_updated_things_into_snips: injection already in progress")
                return

            if force_injection == True:
                self.force_injection = True # sic (adding to self)

            if self.injection_level < 2:
                if self.DEBUG:
                    print("forcing injection because injection_level is below 2: ", self.injection_level)
                self.force_injection = True

            if not self.got_good_things_list:
                if self.DEBUG:
                    print("At inject_updated_things_into_snips, but no things list has ever been succesfully loaded form the API. Aborting.")
                return

            if self.last_injection_request_time + self.minimum_injection_interval > time.time(): # + self.minimum_injection_interval > datetime.utcnow().timestamp():
                if self.DEBUG:
                    print("An injection has already recently been performed. Should wait a while...")
                return

            if time.time() - self.last_succesful_injection_time > 86400:
                if self.DEBUG:
                    print("Forcing another injection since a day has passed")
                self.force_injection = True

            if self.DEBUG:
                print("inject_updated_things_into_snips: starting an attempt. self.preparing_an_injection: ", self.preparing_an_injection)

            if self.preparing_an_injection:
                if self.DEBUG:
                    print("error, already busy preparing an injection")
                return

            self.preparing_an_injection = True
            # Check if any new things have been created by the user.

            fresh_thing_titles = set()
            fresh_property_titles = set()
            fresh_property_strings = set() #'hello','goodbye'

            if self.try_updating_things():
                if self.DEBUG:
                    print("inject_updated_things_into_snips: self.try_updating_things done")
                    print("inject_updated_things_into_snips: injection_stopwatch delta: ", time.time() - injection_stopwatch_start)

                local_thing_titles_list = []
                full_thing_titles_list = []

                # A small helper function that checks for poorly pronouncable strings
                def too_difficult_to_pronounce(name):
                    seen_short_capitalized_before = False
                    seen_combo_before = False
                    seen_word_with_a_digit_before = False
                    words = name.split()
                    for word_index, word in enumerate(words):
                        word_has_letter = False
                        word_has_digit = False

                        if len(word) < 3 and word.isupper():
                            if seen_short_capitalized_before:
                                # Don't allow more than two very short abbrevations
                                return True
                            seen_short_capitalized_before = True

                        for c in word:
                            if c.isdigit():
                                word_has_digit = True
                                seen_word_with_a_digit_before = True
                            else:
                                if word_has_letter and word_has_digit:
                                    # this word has a letter, then a number, and then a letter again. That's bad.
                                    return True
                                word_has_letter = True

                        if word_has_letter and word_has_digit:
                            if seen_combo_before:
                                # two words with both a letter and a number in the string, that's bad
                                return True
                            seen_combo_before = True
                            if len(words) > 2 and word_index > 0 and word_index < (len(words) - 1):
                                # spotted a word in the middle of the name that has both a letter and a number in it. That's bad.
                                return True

                        if word_has_digit and seen_word_with_a_digit_before:
                            # two words with a number in it, that's bad
                            return True

                    return False

                # Add things from this controller
                for thing in self.things:
                    if 'title' in thing:
                        full_thing_titles_list.append(clean_up_thing_string(str(thing['title'])))

                    for thing_property_key in thing['properties']:
                        if 'type' in thing['properties'][thing_property_key] and 'enum' in thing['properties'][thing_property_key]:
                            if thing['properties'][thing_property_key]['type'] == 'string':
                                for word in thing['properties'][thing_property_key]['enum']:
                                    property_string_name = clean_up_thing_string(str(word)) #.strip()
                                    if len(str(property_string_name)) > 2:
                                        if too_difficult_to_pronounce(property_string_name):
                                            if self.DEBUG2:
                                                print("inject_updated_things_into_snips: skipping property value that is too difficult to pronounce: " + str(property_string_name))
                                        elif " " in property_string_name and any(char.isdigit() for char in property_string_name) and not (property_string_name[-1].isdigit() or (property_string_name[0].isdigit() and ( property_string_name[1] == " " or property_string_name[2] == " " )) ):
                                            if self.DEBUG2:
                                                print("skipping property value string with both a space and a number in it (that is not the first or last character): " + str(property_string_name))
                                        else:
                                            if len(str(property_string_name)) > 3 and property_string_name.isupper():
                                                property_string_name = property_string_name.lower()
                                                if self.DEBUG2:
                                                    print("inject_updated_things_into_snips: property_string_name should now be lower-case: ", property_string_name)
                                            fresh_property_strings.add(clean_up_thing_string(property_string_name))

                        if 'title' in thing['properties'][thing_property_key]:
                            property_title = clean_up_thing_string(str(thing['properties'][thing_property_key]['title'])) #.strip()
                            if len(property_title) > 2:
                                if property_title.startswith("Unknown ") == False:
                                    if too_difficult_to_pronounce(property_title):
                                        if self.DEBUG2:
                                            print("inject_updated_things_into_snips: skipping property_title that is too difficult to pronounce: " + str(property_title))
                                    elif " " in property_title and any(char.isdigit() for char in property_title) and not property_title[-1].isdigit():
                                        if self.DEBUG2:
                                            print("inject_updated_things_into_snips: skipping property_title with both a space and a number in it (and the number is not the last character): " + str(property_title))
                                    else:
                                        if len(str(property_title)) > 3 and property_title.isupper():
                                            property_title = property_title.lower()
                                            if self.DEBUG2:
                                                print("inject_updated_things_into_snips: property_title should now be lower-case: ", property_title)
                                        fresh_property_titles.add(property_title)

                # Add things from satellites (if this is not itself a satellite)
                # TODO: actually, satellite should be able to understand titles on main controller as well? Maybe?

                # keep a copy of the local-only thing titles list
                local_thing_titles_list = full_thing_titles_list.copy()

                if self.DEBUG:
                    print("inject_updated_things_into_snips: fresh_property_titles count: ", len(fresh_property_titles))
                    print("inject_updated_things_into_snips: injection_stopwatch delta: ", time.time() - injection_stopwatch_start)

                # add the thing titles on satellites
                for sat in self.persistent_data['satellite_thing_titles']:
                    if self.DEBUG2:
                        print("inject_updated_things_into_snips: adding: " + str(len(self.persistent_data['satellite_thing_titles'][sat])) + " , thing titles from satellite: " + str(sat))
                    for sat_thing_title in self.persistent_data['satellite_thing_titles'][sat]:
                        if not sat_thing_title in full_thing_titles_list:
                            if too_difficult_to_pronounce(sat_thing_title):
                                if self.DEBUG2:
                                    print("inject_updated_things_into_snips: skipping sat_thing_title that is too difficult to pronounce: " + str(sat_thing_title))
                            elif " " in sat_thing_title and any(char.isdigit() for char in sat_thing_title) and not sat_thing_title[-1].isdigit():
                                if self.DEBUG2:
                                    print("inject_updated_things_into_snips: skipping property_title with both a space and a number in it (and the number is not the last character): " + str(sat_thing_title))
                            else:
                                if len(str(sat_thing_title)) > 3 and sat_thing_title.isupper():
                                    sat_thing_title = sat_thing_title.lower()
                                    if self.DEBUG:
                                        print("inject_updated_things_into_snips: sat_thing_title should now be lower-case: ", sat_thing_title)

                                full_thing_titles_list.append(sat_thing_title)

                #TODO: the satellite things are now lowercase, but local things are not?

                # turn the list into a cleaned set
                for thing_name in full_thing_titles_list:
                    if len(thing_name) > 1:
                        if self.DEBUG2:
                            print("inject_updated_things_into_snips: adding thing_name from full_thing_titles_list: ", thing_name)
                        fresh_thing_titles.add(thing_name)

                # At this point:
                # - fresh_thing_titles has both local and satellite thing titles, not made into lowercase. Capital letters are important to detection.
                # - local_thing_titles_list has only the current local thing titles. It's the list that will be shared in persistent data later, and shared with other controllers

                if self.DEBUG:
                    print("inject_updated_things_into_snips: creating operations. injection_stopwatch delta: ", time.time() - injection_stopwatch_start)
                operations = []

                if self.DEBUG:
                    print("fresh_prop_strings length: ", len(fresh_property_strings))

                try:
                    thing_titles = set(self.persistent_data['all_thing_titles']) # all_thing_titles includes the previously known satellite thing titles (which might have changed)
                except:
                    if self.DEBUG:
                        print("inject_updated_things_into_snips: ERROR: couldn't load previous thing titles from persistence. If Voco was just installed then this is normal.")
                    thing_titles = set()
                    self.persistent_data['local_thing_titles'] = []
                    self.save_to_persistent_data = True #self.save_persistent_data()

                try:
                    property_titles = set(self.persistent_data['property_titles'])
                except:
                    if self.DEBUG:
                        print("inject_updated_things_into_snips: ERROR: couldn't load previous property titles from persistence. If Voco was just installed then this is normal.")
                    property_titles = set()
                    self.persistent_data['property_titles'] = []
                    self.save_to_persistent_data = True #self.save_persistent_data()

                try:
                    property_strings = set(self.persistent_data['property_strings'])
                except:
                    if self.DEBUG:
                        print("inject_updated_things_into_snips: ERROR: couldn't load previous property strings from persistence. If Voco was just installed then this is normal.")
                    property_strings = set()
                    self.persistent_data['property_strings'] = []
                    self.save_to_persistent_data = True #self.save_persistent_data()

                if self.DEBUG2:
                    print("inject_updated_things_into_snips: self.force_injection: " + str(self.force_injection))
                    print("inject_updated_things_into_snips: previous: len(thing_titles): " + str(len(thing_titles)))
                    print("inject_updated_things_into_snips: current:  len(fresh_thing_titles): " + str(len(fresh_thing_titles)))
                    print("inject_updated_things_into_snips: diff: " + str(thing_titles^fresh_thing_titles))

                if len(thing_titles^fresh_thing_titles) > 0 or self.force_injection == True: # comparing sets to detect changes in thing titles
                    if self.DEBUG:
                        if self.force_injection:
                            print("inject_updated_things_into_snips: FORCED!")
                        print("inject_updated_things_into_snips: Teaching Snips the updated thing titles:")
                        print(str(list(fresh_thing_titles)))
                        print("\ninject_updated_things_into_snips: DIFFERENT THING TITLES: " + str(thing_titles^fresh_thing_titles) )
                    #operations.append(
                    # small hack to make mass-switching of lights easier.

                    # remember the things titles list for the next injection comparision
                    self.persistent_data['local_thing_titles'] = list(local_thing_titles_list) #local_thing_titles_list
                    self.persistent_data['all_thing_titles'] = list(fresh_thing_titles)

                    for multi_thing in self.multi_things:
                        fresh_thing_titles.add(multi_thing)

                    operation = ('addFromVanilla',{"Thing" : list(fresh_thing_titles) })
                    operations.append(operation)

                if len(property_titles^fresh_property_titles) > 0 or self.force_injection == True:
                    if self.DEBUG:
                        if self.force_injection:
                            print("inject_updated_things_into_snips: FORCED!!")
                        print("inject_updated_things_into_snips: teaching Snips the updated property titles:")
                        print(str(list(fresh_property_titles)))
                        print("\ninject_updated_things_into_snips: DIFFERENT PROPERTY TITLES: " + str(property_titles^fresh_property_titles) )
                    self.persistent_data['property_titles'] = list(fresh_property_titles)

                    if self.injection_timeout_count > 1 or self.injection_level < 1:
                        if self.DEBUG:
                            print("inject_updated_things_into_snips: TRUNCATING property_titles.  self.injection_timeout_count,self.injection_level: ", self.injection_timeout_count, self.injection_level)
                        fresh_property_titles = set(['state', 'volume', 'brightness','temperature'])

                    fresh_property_titles.add('all')

                    operation = ('addFromVanilla',{"Property" : list(fresh_property_titles) })
                    operations.append(operation)

                if len(property_strings^fresh_property_strings) > 0 or self.force_injection == True:
                    if self.DEBUG:
                        if self.force_injection:
                            print("inject_updated_things_into_snips: FORCED!!!")
                        print("inject_updated_things_into_snips: teaching Snips the updated property strings:")
                        print(str(list(fresh_property_strings)))
                        print("\ninject_updated_things_into_snips: DIFFERENT PROPERTY STRINGS: " + str(property_strings^fresh_property_strings) )
                    self.persistent_data['property_strings'] = list(fresh_property_strings)

                    fresh_property_strings.add('raise')
                    fresh_property_strings.add('lower')
                    fresh_property_strings.add('higher')
                    fresh_property_strings.add('increase')
                    fresh_property_strings.add('decrease')

                    if self.injection_timeout_count > 0 or self.injection_level < 2:
                        if self.DEBUG:
                            print("inject_updated_things_into_snips: TRUNCATING PROPERTY STRING INJECTION")
                        fresh_property_strings = set(['on','off'])

                    try:
                        for final_property_string in list(fresh_property_strings):
                            if too_difficult_to_pronounce(final_property_string):
                                if self.DEBUG:
                                    print("inject_updated_things_into_snips: ERROR, spotted final_property_string that was too difficult to pronounce: ", final_property_string)
                                fresh_property_strings.remove(final_property_string)
                    except Exception as ex:
                        print("caught error pruning fresh_property_strings that are too difficult to pronounce: ", ex)

                    operation = ('addFromVanilla',{"string" : list(fresh_property_strings) })
                    operations.append(operation)

                if self.DEBUG:
                    print("inject_updated_things_into_snips: operations created. injection_stopwatch delta: ", time.time() - injection_stopwatch_start)
                    print("inject_updated_things_into_snips: len(operations): ", len(operations))
                    print("inject_updated_things_into_snips: self.force_injection: ", self.force_injection)

                # Check if Snips should be updated with fresh data
                if len(operations) > 0 or self.force_injection: # len(operations) has a maximum value of 3 (when things, properties and string all have at least one different value)
                    if self.DEBUG:
                        print("inject_updated_things_into_snips: creating injection update_request with operations: ", operations)
                    self.force_injection = False
                    update_request = {"operations":operations}

                    self.save_to_persistent_data = True

                    try:
                        if self.mqtt_second_client != None:
                            if self.DEBUG:
                                print("\n[===]---")
                                print(r"\/ self.force_injection: " + str(self.force_injection))
                                print(r"\/ len(operations): " + str(len(operations)))
                                print(r"\/")

                            self.mqtt_second_client.publish('hermes/injection/perform', json.dumps(update_request))
                            self.injection_requested = True
                            self.last_injection_request_time = int(time.time())
                            self.force_injection = False

                        if self.mqtt_client != None:
                            self.send_mqtt_ping(broadcast=True) # inform the other controllers of the updated things list that this device manages

                    except Exception as ex:
                         if self.DEBUG:
                             print("inject_updated_things_into_snips: caught ERROR during injection: " + str(ex))

                else:
                    if self.DEBUG:
                        print("inject_updated_things_into_snips: no need for injection")

            else:
                if self.DEBUG:
                    print("inject_updated_things_into_snips: self.try_updating_things returned nully, effectively skipping injection")

        except Exception as ex:
            if self.DEBUG:
                print("inject_updated_things_into_snips: caught ERROR during analysis and injection of things into Snips: " + str(ex))

        self.preparing_an_injection = False
        if self.DEBUG:
            print("inject_updated_things_into_snips: reached END")
            print("inject_updated_things_into_snips: injection_stopwatch delta: ", time.time() - injection_stopwatch_start)


    def is_snips_running(self):
        return self.is_snips_running_count() == self.intended_snips_proces_count


    def is_snips_running_count(self):
        if self.DEBUG:
            print("In is_snips_running_count")

        if self.busy_starting_snips:
            if self.DEBUG:
                print("is snips running was called while snips was busy starting.. which is a bad idea. aborting and pretending everything is ok...")
            return self.intended_snips_proces_count

        try:
            external_processes_count_before = len(self.external_processes)
            if self.DEBUG:
                print("external_processes_count_before: ", external_processes_count_before)

            i = 0
            while i < len(self.external_processes):
                if self.DEBUG:
                    print(i, ". external process returncode: ", self.external_processes[i].returncode)
                if self.external_processes[i].poll() != None:
                    if self.DEBUG:
                        print("\na subprocess has stopped/died\n")
                    del self.external_processes[i]
                else:
                    i += 1

            external_processes_count_after = len(self.external_processes)
            if self.DEBUG:
                print("external_processes_count_after: ", external_processes_count_after)
            if external_processes_count_after < external_processes_count_before:
                if self.DEBUG:
                    print("\nWARNING, self.external_processes was pruned - a subprocess has stopped/died. Subprocesses count before and after: ", external_processes_count_before, external_processes_count_after)
        except Exception as ex:
            if self.DEBUG:
                print("caught an error checking alive processes: ", ex)

        snips_actual_processes_count = self.count_snips_processes()

        try:
            if snips_actual_processes_count != 0 and snips_actual_processes_count != self.intended_snips_proces_count:
                if self.DEBUG:
                    print("Snips actual process count mismatch. Setting should_restart_snips to True")
                self.should_restart_snips = True

                if snips_actual_processes_count > 7:
                    if self.DEBUG:
                        print("WAYY TO MANY SNIPS PROCESSES SPOTTED: ", snips_actual_processes_count)
                    self.set_status_on_thing("Error, too many processes")

                    if snips_actual_processes_count > 20:
                        if self.DEBUG:
                            print("DOING EMERGENCY KILL OF SNIPS, TOO MANY REAL PROCESSES")
                        os.system("pkill -f snips")

            # satellites now run same number of snips processes as the main controller, thanks to Raspberry Pi Zero 2.

            if len(self.external_processes) == self.intended_snips_proces_count * 2:
                if self.DEBUG:
                    print("too many orphaned snips processes.. something is wrong. Setting should_restart_snips to True")
                self.should_restart_snips = True

            if len(self.external_processes) >= self.intended_snips_proces_count * 4:
                print("ERROR. Voco seems to be stuck in a loop where it is unable to start properly. Will try to restart the addon.")
                self.close_proxy() #restart the addon

        except Exception as ex:
            if self.DEBUG:
                print("caught error in is_snips_running_count: " + str(ex))

        if self.DEBUG:
            print("is_snips_running_count: returning snips_actual_processes_count: ", snips_actual_processes_count)
        return snips_actual_processes_count


    # Which parts of Snips are really running? Only looks at the programs themselves, because the word snips could also be in the options of another program.
    def list_snips_processes(self):
        programs = []
        for line in run_command('ps -eo args', 5).splitlines():
            for word in line.split()[:2]:
                if re.fullmatch(r'snips-[a-z-]+64', os.path.basename(word)):
                    programs.append(os.path.basename(word))
                    break
        return programs


    def count_snips_processes(self):
        return len(self.list_snips_processes())


    def is_mosquitto_up(self):
        return run_command('pgrep mosquitto').strip() != ''

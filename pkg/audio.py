"""Speaker, microphone and sound playback."""


import os
import re
import json
import time
import shutil
import subprocess
import threading

from .util import run_command, run_command_with_lines, get_env, get_pipewire_audio_controls, get_audio_controls


MAXIMUM_MUTE_SECONDS = 40 # listening to a command never takes this long


BEEP_SECONDS = 0.7 # how long it takes until the sound after the wake word has been heard, including starting the audio player


class AudioMixin:
    """Speaker, microphone and sound playback."""


    # set the microphone capture gain volume
    def set_microphone_gain(self, volume=80):
        try:
            if self.DEBUG:
                print("in set_microphone_gain. Volume: " + str(volume) + ", capture_card_id: " + str(self.capture_card_id))
            if int(volume) != self.persistent_data['microphone_gain']:
                if self.DEBUG:
                    print("will save changed microphone gain level to persistent data")
                self.persistent_data['microphone_gain'] = int(volume)
                self.save_to_persistent_data = True

            if self.missing_microphone == False:
                if len(self.capture_devices) != 0:
                    if self.pipewire_enabled:
                        if self.DEBUG:
                            print("setting @DEFAULT_AUDIO_SOURCE@ microphone gain with pipewire: " + str(volume) + "%")
                        os.system('wpctl set-volume @DEFAULT_AUDIO_SOURCE@ ' + str(volume) + '%')
                    else:
                        microphone_controls = run_command('amixer -c ' + str(self.capture_card_id) + ' controls')
                        for line in microphone_controls.split('\n'):
                            if 'numid=' in line.lower() and 'capture volume' in line.lower():
                                line = line.replace('numid=','')
                                line_parts = line.split(',')
                                mic_capture_volume_control = int(line_parts[0])
                                if self.DEBUG:
                                    print("mic_capture_volume_control numid: " + str(mic_capture_volume_control))
                                mic_gain_command = 'amixer -c ' + str(self.capture_card_id) + ' cset numid=' + str(mic_capture_volume_control) + ' ' + str(volume) + '%'
                                if self.DEBUG:
                                    print("mic_gain_command: " + str(mic_gain_command))
                                os.system(mic_gain_command)

                else:
                    if self.DEBUG:
                        print("Warning, cannot set microphone gain, capture devices list was empty")
            else:
                if self.DEBUG:
                    print("Warning, cannot set microphone gain, no microphone plugged in")
        except Exception as ex:
            if self.DEBUG:
                print("Error in set_microphone_gain: " + str(ex))


    def update_speaker_variables(self):
        if self.DEBUG:
            print("in update_speaker_variables")
        found_audio_control = False

        # Get the initial speaker settings
        for option in self.audio_controls:
            try:
                if str(option['human_device_name']) == str(self.persistent_data['audio_output']) or str(option['full_device_name']) == str(self.persistent_data['audio_output']):
                    if self.DEBUG:
                        print("update_speaker_variables: found matching audio control. option: " + str(option))
                    found_audio_control = True
                    self.current_card_id = option['card_id']
                    self.current_device_id = option['device_id']
                    self.current_control_name = option['control_name']

            except Exception as ex:
                print("update_speaker_variables: error getting initial Alsa audio settings: " + str(ex))
                self.current_card_id = 0
                self.current_device_id = 0
                self.current_control_name = ""

        if self.DEBUG:
            if found_audio_control == False:
                print("\nERROR, update_speaker_variables did not find target audio_output: " + str(self.persistent_data['audio_output']) + ", in: " + str(self.audio_controls))
            print("speaker variable self.current_control_name is now: " + str(self.current_control_name ))


    def bluetooth_device_check(self):
        if self.DEBUG:
            print("checking if bluetooth speaker is connected")

        try:
            aplay_pcm_check = run_command('aplay -L')

            if 'bluealsa' in aplay_pcm_check:
                if self.DEBUG:
                    print("BlueAlsa was detected as PCM option")

                if not "Bluetooth speaker" in self.audio_output_options:
                    self.audio_output_options.append( "Bluetooth speaker" )

                if self.persistent_data['bluetooth_device_mac'] != None:
                    bluetooth_check = run_command('sudo bluetoothctl info ' + self.persistent_data['bluetooth_device_mac'])
                    if 'Icon: audio-card' in bluetooth_check and 'Connected: yes' in bluetooth_check:
                        return True

                # if the current mac wasn't connected, check with the Bluetooth Pairing addon for updated information.
                with open(self.bluetooth_persistence_file_path) as f:
                    self.bluetooth_persistent_data = json.load(f)

                    if 'connected' in self.bluetooth_persistent_data: # grab the first connected speaker we find
                        if len(self.bluetooth_persistent_data['connected']) > 0:
                            for bluetooth_device in self.bluetooth_persistent_data['connected']:
                                if self.DEBUG:
                                    print("checking connected device: " + str(bluetooth_device))
                                if "type" in bluetooth_device and "address" in bluetooth_device:
                                    if bluetooth_device['type'] == 'audio-card':
                                        if self.DEBUG:
                                            print("bluetooth device is audio card")
                                        self.persistent_data['bluetooth_device_mac'] = bluetooth_device['address']
                                        self.save_to_persistent_data = True #self.save_persistent_data()
                                        return True
                        else:
                            if self.DEBUG:
                                print("No connected devices found in persistent data from bluetooth pairing addon")

            else:
                if self.DEBUG:
                    print('bluealsa is not installed, bluetooth audio output is not possible')

        except Exception as ex:
            if self.DEBUG:
                print("Bluetooth pairing addon check error: " + str(ex))

        self.persistent_data['bluetooth_device_mac'] = None
        return False


    def scan_alsa(self,device_type):
        """ Checks what audio hardware is available """
        result = []
        try:
            command = "aplay -l"
            if device_type == "capture":
                command = "arecord -l"

            card_names = {0:'Built-in microphone', 1:'Attached device', 2:'Second attached device', 3:'Third attached device'}
            if device_type == 'playback':
                card_names[0] = 'Built-in audio'

            for line in run_command_with_lines(command):
                match = re.match(r'card (\d+):.*\bdevice (\d+):', line)
                if not match:
                    continue

                card_id = int(match.group(1))
                device_id = int(match.group(2))
                if card_id not in card_names or device_id > 1:
                    continue

                # These names must match the options for the microphone in manifest.json
                if device_id == 0:
                    result.append(card_names[card_id] + ' (' + str(card_id) + ',0)')
                else:
                    result.append(card_names[card_id] + ', channel 2 (' + str(card_id) + ',1)')

                # With automatic selection the last microphone in the list is used
                if device_type == 'capture' and str(self.microphone).lower() in ['none','auto']:
                    self.capture_card_id = card_id
                    self.capture_device_id = device_id

        except Exception as e:
            if self.DEBUG:
                print("Error during ALSA scan: " + str(e))

        return result


    def set_system_volume_level(self,volume=None):
        if volume != None:
            self.system_volume_percentage = int(volume)
        if self.DEBUG:
            print("in set_system_volume_level. System audio volume percentage will be set to: " + str(self.system_volume_percentage))

        if self.system_volume_percentage >= 0 and self.system_volume_percentage <= 100:
            if self.pipewire_enabled:
                run_command("wpctl set-volume @DEFAULT_AUDIO_SINK@ " + str(self.system_volume_percentage) + "%")
                run_command("wpctl set-mute @DEFAULT_AUDIO_SINK@ 0") # Voco may have been stopped while the speaker was muted
            else:
                run_command("amixer cset numid=1 " + str(self.system_volume_percentage) + "%") # TODO: should this assume that the current selected mixer is the main output?


    def set_speaker_volume(self, volume):
        if self.DEBUG:
            print("in set_speaker_volume with " + str(volume))
        if volume != self.persistent_data['speaker_volume']:
            self.persistent_data['speaker_volume'] = int(volume)
            self.save_to_persistent_data = True #self.save_persistent_data()
        try:
            self.devices['voco'].properties['volume'].update(int(volume))

            # unmute if the audio output was muted.
            self.unmute()
        except:
            if self.DEBUG:
                print("error setting volume property on thing")


    # Called by user to change audio_output
    def set_audio_output(self, selection):
        if self.DEBUG:
            print("Setting audio_output selection to: " + str(selection))

        if selection == '':
            if self.DEBUG:
                print("ERROR: set_audio_output: selection was empty string")
            return

        if self.pipewire_enabled and selection != 'Bluetooth speaker':
            if self.set_default_pipewire_node('sinks', selection):
                self.persistent_data['audio_output'] = str(selection)
                self.save_to_persistent_data = True

        elif selection == 'Bluetooth speaker':

            # TODO: experimental: check if
            if self.bluetooth_device_check():
                self.current_card_id = 0
                self.current_device_id = 0
                self.current_control_name = ""

            self.persistent_data['audio_output'] = str(selection)
            self.save_to_persistent_data = True #self.save_persistent_data()
            if self.devices['voco'] != None:
                self.devices['voco'].properties['audio_output'].update( str(selection) )

        else:
            # Get the latest audio controls
            self.audio_controls = get_audio_controls() # get_audio_controls(True) # True = debug enabled
            if self.DEBUG:
                print("self.audio_controls: " + str(self.audio_controls))

            try:
                found_it = False
                headphone_option = ''
                for option in self.audio_controls:
                    if self.DEBUG:
                        print("comparing: " + str(selection) + " =?= " + str(option['human_device_name']))

                    if 'eadphone' in str(option['human_device_name']):
                        headphone_option = str(option['human_device_name'])

                    if str(option['human_device_name']) == str(selection):
                        found_it = True
                        self.current_card_id = option['card_id']
                        self.current_device_id = option['device_id']
                        self.current_control_name = option['control_name']

                        # Set selection in persistence data
                        self.persistent_data['audio_output'] = str(selection)
                        self.save_to_persistent_data = True #self.save_persistent_data()

                        if self.DEBUG:
                            print("new output selection on thing: " + str(selection))
                        try:
                            if self.DEBUG:
                                print("self.devices = " + str(self.devices))
                            if self.devices['voco'] != None:
                                self.devices['voco'].properties['audio_output'].update( str(selection) )
                        except Exception as ex:
                            print("Error setting new audio_output selection:" + str(ex))

                        break

                if found_it == False:
                    if self.DEBUG:
                        print("Error, could not find selected audio device again in audio options: " + str(selection))
                        print("Audio options: " + str(self.audio_controls))

                    if 'eadphone' in str(selection) and headphone_option != '' and headphone_option != str(selection):
                        if self.devices['voco'] != None:
                            if self.DEBUG:
                                print("user seems to prefer headphone jack, and that option is available. Using that instead.")

                            self.set_audio_output(str(headphone_option))

            except Exception as ex:
                if self.DEBUG:
                    print("Error in set_audio_output: " + str(ex))


    # Called by user to change the microphone. Only available with Pipewire
    def set_audio_input(self, selection):
        if self.DEBUG:
            print("Setting audio_input selection to: " + str(selection))

        if self.pipewire_enabled and self.set_default_pipewire_node('sources', selection):
            self.persistent_data['audio_input'] = str(selection)
            self.save_to_persistent_data = True
            self.set_microphone_gain(self.persistent_data['microphone_gain'])


    # Tells Pipewire which speaker ('sinks') or microphone ('sources') to use by default
    def set_default_pipewire_node(self, node_type, nice_name):
        try:
            self.pipewire_data = get_pipewire_audio_controls()
            for node_id, node in self.pipewire_data[node_type].items():
                if str(node['nice_name']) == str(nice_name):
                    if self.DEBUG:
                        print("set_default_pipewire_node: selecting node: " + str(node))
                    run_command('wpctl set-default ' + str(node_id))
                    return True

            if self.DEBUG:
                print("set_default_pipewire_node: ERROR, that device is not available (anymore): " + str(nice_name))

        except Exception as ex:
            print("Error in set_default_pipewire_node: " + str(ex))

        return False


    # play specific sound effects
    def play_sound(self,sound_file="start_of_input",intent='default'):
        try:
            if self.DEBUG:
                print("in play_sound. File: " + str(sound_file))

            if intent == 'default':
                intent = {'siteId':self.persistent_data['site_id']}

            site_id = str(intent['siteId'])

            if 'origin' in intent and intent['origin'] in ['text','matrix','signal']:
                if self.DEBUG:
                    print(" - origin was " + str(intent['origin']) + ", so not playing a sound")
                return

            # helps to avoid triggering voice detection to voco making noise itself
            self.last_sound_activity = time.time() - 1

            if site_id != 'default' and not site_id.endswith(self.persistent_data['site_id']):
                if self.DEBUG:
                    print("Play_sound is forwarding playing a sound to site_id: " + str(site_id))
                self.mqtt_client.publish("hermes/voco/" + str(site_id) + "/play",json.dumps({"sound_file":str(sound_file)}))

            if site_id == 'default' or site_id == 'everywhere' or site_id.endswith(self.persistent_data['site_id']):

                # avoid playing a sound to quickly in a row, which can happen with the new openwakeword detector
                previous_time = self.last_times_sound_played.get(sound_file, 0)
                self.last_times_sound_played[sound_file] = time.time()
                if previous_time > time.time() - 2:
                    if self.DEBUG:
                        print("WARNING: this sound was already played here very recently, aborting. sound_file: " + str(sound_file))
                    return

                # basename, as the name may have been received via MQTT
                sound_path = os.path.join(self.addon_dir_path, "sounds", os.path.basename(str(sound_file)) + '.wav')

                # The sound files are stored at full volume. The volume is applied while playing.
                self.play_wav(sound_path, int(self.persistent_data['speaker_volume']) / 100)

            else:
                if self.DEBUG:
                    print("Not playing this sound here")

        except Exception as ex:
            print("Error playing sound: " + str(ex))


    # Plays the sound after the wake word in the background, so that Voco can respond to other messages in the meantime
    def play_beep(self):
        self.beep_time = time.monotonic()
        beep_thread = threading.Thread(target=self.play_sound, args=(str(self.start_of_input_sound),))
        beep_thread.daemon = True
        beep_thread.start()

        # Looking up the speaker while the beep plays means that it can be muted right after
        self.speaker_at_beep = None
        speaker_thread = threading.Thread(target=self.look_up_speaker)
        speaker_thread.daemon = True
        speaker_thread.start()


    def look_up_speaker(self):
        if self.pipewire_enabled:
            self.speaker_at_beep = self.get_speaker()


    # Returns the PipeWire id of the current speaker, and whether it is muted
    def get_speaker(self):
        sink_match = re.search(r'id (\d+)', run_command('wpctl inspect @DEFAULT_AUDIO_SINK@'))
        if sink_match == None:
            return None, False
        sink_id = sink_match.group(1)
        return sink_id, '[MUTED]' in run_command('wpctl get-volume ' + sink_id)


    # Muting too early would silence the beep. Muting too late means a radio keeps playing while the user speaks.
    def run_after_beep(self, action, *args):
        self.cancel_run_after_beep()
        delay = self.beep_time + BEEP_SECONDS - time.monotonic()
        if delay <= 0:
            action(*args)
            return

        with self.after_beep_lock:
            this_run = self.after_beep_counter

        def delayed_action():
            with self.after_beep_lock: # an unmute that happens at the same time has to wait until this is done
                if self.after_beep_counter == this_run:
                    action(*args)

        after_beep_timer = threading.Timer(delay, delayed_action)
        after_beep_timer.daemon = True
        after_beep_timer.start()


    # Called when Snips stops listening
    def cancel_run_after_beep(self):
        with self.after_beep_lock:
            self.after_beep_counter += 1


    # Play a wave file, and wait until it's done playing. Volume is a number between 0 and 1.
    def play_wav(self, file_to_play=None, volume=1):
        try:
            if file_to_play == None:
                file_to_play = self.response_wav

            volume = max(0, min(1, float(volume)))

            if not os.path.isfile(str(file_to_play)):
                print("Error, play_wav: file does not exist: " + str(file_to_play))
                return

            if self.pipewire_enabled:
                sound_command = ["pw-play", "--volume", str(volume), str(file_to_play)]

            else:
                # Without Pipewire, ffmpeg takes care of changing the volume, as well as the sample rate if the output device doesn't support the default one.
                audio_filters = []
                if volume != 1:
                    audio_filters.append('volume=' + str(volume))
                if self.sample_rate != 16000:
                    audio_filters.append('aresample=out_sample_fmt=s16:out_sample_rate=' + str(self.sample_rate))

                if audio_filters:
                    subprocess.run(['ffmpeg','-loglevel','panic','-y','-i',str(file_to_play),'-vn','-af',','.join(audio_filters),str(self.response2_wav)], stdin=subprocess.DEVNULL, check=True)
                    file_to_play = self.response2_wav

                output_device_string = "plughw:" + str(self.current_card_id) + "," + str(self.current_device_id)
                if self.bluealsa_speaker_connected():
                    output_device_string = "bluealsa:DEV=" + str(self.persistent_data['bluetooth_device_mac'])

                sound_command = ["aplay", str(file_to_play), "-D", output_device_string]

            self.run_audio_player(sound_command)

        except Exception as ex:
            print("Error playing audio file: " + str(ex))


    # Play audio files in other formats, such as ogg files received through Matrix. Uses VLC.
    def play_audio_file(self, file_to_play):
        try:
            vlc_path = shutil.which('cvlc')
            if vlc_path == None:
                print("Error, cannot play audio file: VLC is not installed")
                return

            volume = int(self.persistent_data['speaker_volume']) / 100
            self.run_audio_player([vlc_path, "--intf", "dummy", "--no-video", "--play-and-exit", "--gain", str(volume), str(file_to_play)])

        except Exception as ex:
            print("Error playing audio file with VLC: " + str(ex))


    # Runs an audio player until it's done, or until stop_speaking is called
    def run_audio_player(self, command):
        if self.DEBUG:
            print("audio play command: " + str( ' '.join(command) ))
        start_time = time.time()

        player_process = subprocess.Popen(command, env=get_env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self.audio_player_processes.append(player_process)
        try:
            _, player_errors = player_process.communicate()
        finally:
            self.audio_player_processes.remove(player_process)

        # The return code is negative if the player was stopped on purpose
        if player_process.returncode > 0:
            print("Error, the audio player reported a problem: " + str(player_errors.decode('utf-8','replace')))
        if self.DEBUG:
            print("audio play done. It took this long: " + str(time.time() - start_time))


    # Is a Bluetooth speaker connected through BlueAlsa? Only relevant on older systems that don't have Pipewire
    def bluealsa_speaker_connected(self):
        if self.pipewire_enabled or self.persistent_data['bluetooth_device_mac'] == None:
            return False
        return len(run_command('amixer -D bluealsa scontents')) > 10


    def stop_speaking(self):
        self.voice_messages_queue.queue.clear()
        self.speaking_was_stopped = True # also stops generating speech

        for player_process in list(self.audio_player_processes):
            try:
                player_process.terminate()
            except Exception as ex:
                if self.DEBUG:
                    print("stop_speaking: could not stop audio player: " + str(ex))

        if self.DEBUG:
            self.speak("Debug. Was asked to stop speaking. ")


    # Uses the real mute switch of the speaker, so that its volume doesn't change
    def mute_pipewire(self):
        with self.mute_lock:
            speaker = self.speaker_at_beep
            self.speaker_at_beep = None
            if speaker == None or speaker[1] or time.monotonic() > self.beep_time + 5:
                speaker = self.get_speaker()

            sink_id, already_muted = speaker
            if sink_id == None:
                if self.DEBUG:
                    print("mute_pipewire: could not find the current speaker")
                return

            if sink_id == self.muted_sink_id:
                return

            self.unmute_pipewire() # the user may have switched to another speaker

            if already_muted:
                if self.DEBUG:
                    print("mute_pipewire: the speaker was already muted by someone else, leaving it alone")
                return

            run_command('wpctl set-mute ' + sink_id + ' 1')
            self.muted_sink_id = sink_id
            self.currently_muted = True


    def unmute_pipewire(self):
        with self.mute_lock:
            if self.muted_sink_id != None:
                run_command('wpctl set-mute ' + self.muted_sink_id + ' 0')
                self.muted_sink_id = None
            self.currently_muted = False


    def mute(self):
        if self.DEBUG:
            print("In mute. current_control_name: " + str(self.current_control_name))

        # Normally Snips ends the listening session, which unmutes the audio. This is a safety net in case that doesn't happen.
        with self.mute_lock:
            if self.mute_timer != None:
                self.mute_timer.cancel()
            self.mute_timer = threading.Timer(MAXIMUM_MUTE_SECONDS, self.unmute)
            self.mute_timer.daemon = True
            self.mute_timer.start()

        if self.pipewire_enabled:
            self.mute_pipewire()

        elif str(self.current_control_name) != "" and str(self.persistent_data['audio_output']) != 'Bluetooth speaker':
            if self.currently_muted == False:
                mute_command = "amixer sset " + str(self.current_control_name) + " mute"
                if self.DEBUG:
                    print(" - mute_command: " + str(mute_command))
                mute_result = run_command(mute_command)
                if self.DEBUG:
                    print(" - ran mute command. result: " + str(mute_result))
                if not 'Unable to find' in mute_result:
                    self.currently_muted = True
                else:
                    if self.DEBUG:
                        print("Mute failed! Attempting again with master control")
                    mute_result = run_command("amixer sset 'Master' 0%")
                    if not 'Unable to find' in mute_result:
                        self.currently_muted = True
                    else:
                        if self.DEBUG:
                            print("ERROR, MUTE FAILED")

            else:
                if self.DEBUG:
                    print(" - not running mute command: self.currently_muted was already true")


    def unmute(self):
        if self.DEBUG:
            print("In unmute. current_control_name: " + str(self.current_control_name))

        with self.mute_lock:
            if self.mute_timer != None:
                self.mute_timer.cancel()
                self.mute_timer = None

        if self.pipewire_enabled:
            self.unmute_pipewire()
        else:
            if str(self.current_control_name) != "" and str(self.persistent_data['audio_output']) != 'Bluetooth speaker':
                if self.currently_muted:
                    unmute_command = "amixer sset " + str(self.current_control_name) + " unmute"
                    if self.DEBUG:
                        print("actually unmuting. Command: " + str(unmute_command))
                    unmute_result = run_command(unmute_command)

                    if self.DEBUG:
                        print(" - ran unmute command. result: " + str(unmute_result))
                    if not 'Unable to find' in unmute_result:
                        self.currently_muted = False
                    else:
                        if self.DEBUG:
                            print("Unmute failed! Attempting again with master control")
                        unmute_result = run_command("amixer sset 'Master' " + str(self.system_volume_percentage) + "%")
                        if not 'Unable to find' in unmute_result:
                            self.currently_muted = False
                        else:
                            if self.DEBUG:
                                print("ERROR, UNMUTE FAILED")

                else:
                    if self.DEBUG:
                        print("not unmuting, since mute doesn't actually seem to be active")
            elif str(self.current_control_name) == "":
                if self.DEBUG:
                    print("ERROR, UNMUTE SKIPPED: current_control_name was empty string")

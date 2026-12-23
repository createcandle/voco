"""Recording voice commands and transcribing them with Whisper."""


import os
import re
import json
import time
import wave
import base64
import struct
import subprocess

import requests

from .util import get_env, clean_up_stt_result, whisper_audio_context


class SpeechToTextMixin:
    """Recording voice commands and transcribing them with Whisper."""


    # Record audio from MQTT stream
    def start_record(self,msg):
        if self.record_running:
            self.recording_counter += 1

            if self.recording_counter > self.maximum_recording_size:
                if self.DEBUG:
                    print("ERROR, audio recording was getting very large.")
                self.stop_recording()
                return

        if self.recording_state == 2:
            if self.DEBUG:
                print("      RECORDING " + str(self.recording_counter))

        riff, size, fformat = struct.unpack('<4sI4s', msg.payload[:12])
        if riff != b'RIFF':
            if self.DEBUG:
                print("RIFF parse error")
            return
        if fformat != b'WAVE':
            if self.DEBUG:
                print("FORMAT parse error")
            return

        # Data Header
        chunk_header = msg.payload[12:20]
        subchunkid, subchunksize = struct.unpack('<4sI', chunk_header)

        if (subchunkid == b'fmt '):
            aformat, channels, samplerate, byterate, blockalign, bps = struct.unpack('HHIIHH', msg.payload[20:36])

        if self.record_running == False and self.recording_state == 1:
            if self.DEBUG:
                print("\nSTARTING RECORDING")
            self.recording_counter = 0
            self.recording_state = 2
            self.record_running = True
            self.record = wave.open(self.last_recording_path, "wb") # datetime.datetime.now().strftime("%Y%m%d-%H%M%S")+
            self.record.setnchannels(channels)
            self.record.setframerate(samplerate)
            self.record.setsampwidth(2)

        chunkOffset = 52

        if str(msg.payload[52]) != '100':
            if self.DEBUG:
                print("warning, this was expected to be 100: " + str(msg.payload[52]))
            info = [msg.payload[i:i+4] for i in range(0, len(msg.payload), 4)]

            for w in range(0, len(info)):
                if (info[w] == b'data'):
                    chunkOffset = w * 4
                    break

        while (chunkOffset < size):
            subchunk2id, subchunk2size = struct.unpack('<4sI', msg.payload[chunkOffset:chunkOffset+8])
            chunkOffset += 8
            if (subchunk2id == b'data'):  # \x00\x02\x00\x00
                if(self.record_running):
                    self.record.writeframes(msg.payload[chunkOffset:chunkOffset+subchunk2size])
            else:
                if self.DEBUG:
                    print("Error, did not spot corrent 'data' position in Audio Frame")

            chunkOffset = chunkOffset + subchunk2size + 8


    def start_recording(self):
        if self.DEBUG:
            print("\n😻\nin start_recording. self.recording_state: " + str(self.recording_state))

        if self.recording_state != 0:
            if self.DEBUG:
                print("\n\nWARNING, recording state was not 0 at toggleOff. it was: " + str(self.recording_state))

            if self.record_running:
                if self.DEBUG:
                    print("\n\nWARNING, was already busy recording audio! Stopping recording first.")
                self.record.close()
                self.record_running = False
            self.recording_state = 0
            self.try_again_via_stt = False
            self.try_again_via_assistant = False

        if self.persistent_data['listening'] and self.recording_state == 0:
            if self.DEBUG:
                print("toggleOff: setting recording_state to 1, which will start audio recording from MQTT stream for LLM STT")
            self.recording_state = 1
            if self.DEBUG:
                print("subscribing to audioFrame topic: " + str(self.audio_frame_topic))
            self.mqtt_second_client.subscribe(self.audio_frame_topic)


    def stop_recording(self):
        if self.DEBUG:
            print("\n😻\nin stop_recording. self.recording_state: " + str(self.recording_state))
            self.llm_stt_stopwatch = time.time()
            self.llm_stt_stopwatch_start = time.time()
            print("\n\n⏰⏰⏰ - GO GO GO! - ⏰⏰⏰\n\n")
            print("")

        if self.recording_state == 2:
            self.recording_state = 0
            self.record_running = False
            if self.DEBUG:
                print("stop_recording: unsubscribing from audio frame topic")
            self.mqtt_second_client.unsubscribe(self.audio_frame_topic)
            try:
                self.record.close()

                # TODO: potentially pad the recording with some silence
                # https://superuser.com/questions/579008/add-1-second-of-silence-to-audio-through-ffmpeg
                # ffmpeg -i jfk-short.wav -af "apad=pad_dur=1" jfk-padded.wav

            except Exception as ex:
                print("Error closing audio recording: " + str(ex))
        else:
            if self.DEBUG:
                print("\n\nERROR, in stop_recording, but self.recording_state is not 2. It is: " + str(self.recording_state))
            if self.record_running:
                self.record.close()
                self.record_running = False
            self.recording_state = 0


    def delete_recordings(self):
        if self.DEBUG:
            print("Deleting audio recordings(s) from: " + str(self.recording_dir_path))
        if os.path.isdir(self.recording_dir_path):
            for file_name in os.listdir(self.recording_dir_path):
                if file_name.endswith('.wav'):
                    try:
                        os.remove(os.path.join(self.recording_dir_path, file_name))
                    except Exception as ex:
                        print("Error, could not delete recording: " + str(ex))


    def try_llm_stt(self,intent=None):
        if self.DEBUG:
            print("\nin try_llm_stt. intent: " + str(intent))

        if (self.llm_enabled and self.llm_stt_enabled and self.llm_stt_started) or (self.fastest_controller_id != None and self.fastest_controller_last_ping_time > time.time() - 60):
            if self.DEBUG:
                print("- try_llm_stt. calling llm_stt. Intent: " + str(intent))
            before_time = time.time()

            if intent != None and 'siteId' in intent and intent['siteId'] == self.persistent_data['site_id']:
                self.speak("One moment",intent=intent)

            if self.DEBUG:
                print("try_llm_stt: calling speak to say 'One moment' took this much time: " + str(time.time() - before_time))

            self.llm_stt(intent=intent)


    def llm_stt(self,intent=None):
        if self.DEBUG:
            print("in llm_stt. intent: " + str(intent))
            print(" - llm_stt_started: " + str(self.llm_stt_started))

        #if self.llm_models['stt']['active'] == None and self.persistent_data['is_satellite'] == False: # TODO: or just skip ahead anyway if this is a satellite, and the main controller has running TTS server running. This will need to be communicated via the pings.

        # Check if the LLM STT server is still running OK
        if self.llm_stt_process == None:
            if self.DEBUG:
                print("llm_stt: WARNING, stt process is none")
            self.llm_stt_started = False
        elif self.llm_stt_process.poll() != None:
            if self.DEBUG:
                print("llm_stt: WARNING, stt process has stopped!")
            self.llm_stt_started = False

        # Opportunity to quickly restart the STT server?

        # There may only be one controller, in which case the fastest controller may not be known
        fastest_controller_is_available = self.fastest_controller_id != None and self.fastest_controller_id != self.persistent_data['site_id'] and self.fastest_controller_last_ping_time > time.time() - 60 and self.mqtt_client != None and self.mqtt_connected

        if self.llm_enabled and self.llm_stt_enabled and self.llm_stt_started and fastest_controller_is_available == False:
            try:

                # WORKS: curl http://localhost:8046/inference -H "Content-Type: multipart/form-data" -F file="@/home/pi/.webthings/whis/whisper.cpp-master/samples/jfk.wav" -F temperature="0.0" -F temperature_inc="0.2" -F response_format="json"

                if os.path.exists(str(self.last_recording_path)):
                    if self.DEBUG:
                        print("DOING LOCAL SPEECH TO TEXT on self.last_recording_path: " + str(self.last_recording_path))
                    #./command -m ./models/ggml-tiny.en.bin -ac 768 -t 3 -c 0

                    # Direct command input from microphone. Doesnt work because the microphone is already taken. Also, focusses more on a limited list of words/commands.
                    # https://github.com/ggerganov/whisper.cpp/blob/master/examples/command/command.cpp

                    stt_result = self.query_stt_server(self.last_recording_path)

                    if self.DEBUG:
                        print("\n⏰\nSTT DONE STOPWATCH: + " + str(time.time() - self.llm_stt_stopwatch) + ', ' + str(time.time() - self.llm_stt_stopwatch_start))
                    self.llm_stt_stopwatch = time.time()

                    self.parse_llm_stt_result(stt_result, intent)

                    if self.DEBUG:
                        print("llm_stt: deleting old voice file: " + str(self.last_recording_path))
                    if os.path.exists(str(self.last_recording_path)): # may already have been deleted by parse_llm_stt_result
                        os.remove(str(self.last_recording_path))

                else:
                    if self.DEBUG:
                        print("\nERROR, STT wanted to parse an audio file that does not exist: " + str(self.last_recording_path))

            except Exception as ex:
                if self.DEBUG:
                    print("llm_stt: Error in querying STT: " + str(ex))

        elif fastest_controller_is_available:
            if self.DEBUG:
                print("\nD O _ S T T\nsending audio recording to _fastest_ controller for STT via /do_stt: " + str(self.last_recording_path))

            try:
                with open(str(self.last_recording_path), "rb") as f:
                    fileContent = f.read()

                base64_bytes = base64.b64encode(fileContent)
                base64_message = base64_bytes.decode('ascii')

                mqtt_path = "hermes/voco/" + str(self.fastest_controller_id) + '/do_stt'
                if self.DEBUG:
                    print("publishing to: " + str(mqtt_path) + ", base64: " + str(type(base64_message)) + ', length: ' + str(len(base64_message)))
                self.mqtt_client.publish(mqtt_path, json.dumps({'siteId':str(self.persistent_data['site_id']), 'wav':str(base64_message)}) )

            except Exception as ex:
                if self.DEBUG:
                    print("llm_stt: Error passing voice recording to main controller: " + str(ex))

        else:
            if self.DEBUG:
                print("WARNING, STT SERVER HAS NOT STARTED (and other controller is not an option either)")
                print(" - self.llm_stt_started: " + str(self.llm_stt_started))
                print(" - self.mqtt_connected: " + str(self.mqtt_connected))
                print(" - self.persistent_data['site_id']: " + str(self.persistent_data['site_id']))
                print(" - self.persistent_data['main_site_id']: " + str(self.persistent_data['main_site_id']))
                print(" - self.persistent_data['is_satellite']: " + str(self.persistent_data['is_satellite']))
                print(" - self.fastest_controller_id: " + str(self.fastest_controller_id))


    # Sends a wave file to the local STT server. Returns a JSON string, or None if it failed.
    def query_stt_server(self, wav_path):
        try:
            audio_ctx = whisper_audio_context(wav_path)
            with open(str(wav_path), 'rb') as f:
                stt_response = requests.post('http://' + str(self.internal_ip) + ':' + str(self.llm_stt_port) + '/inference',
                                        files={'file':('recording.wav', f, 'audio/wav')},
                                        data={'temperature':'0.2', 'temperature_inc':'0.2', 'response_format':'json', 'audio_ctx':str(audio_ctx)},
                                        timeout=30) # If this takes more than 30 seconds..
            stt_response.raise_for_status()
            return stt_response.text

        except Exception as ex:
            print("Error, the speech recognition server did not respond properly: " + str(ex))
            return None


    # Result can come from on device STT process, or from other more capable STT server on the local network.
    def parse_llm_stt_result(self, stt_result=None, intent=None):
        if self.DEBUG:
            print("in parse_llm_stt_result")

        if not self.DEBUG:
            self.delete_recordings()

        if self.DEBUG:
            print("\n\nVOCO LLM STT RESULT:  type, stt_result:" + str(type(stt_result)) + ', ' + str(stt_result))
            print("\n⏰\nSTT DONE STOPWATCH: + " + str(time.time() - self.llm_stt_stopwatch) + ', ' + str(time.time() - self.llm_stt_stopwatch_start))
            self.llm_stt_stopwatch = time.time()
            print(" - - self.try_again_via_stt: " + str(self.try_again_via_stt))
            print(" - - self.try_again_via_assistant: " + str(self.try_again_via_assistant))

        if stt_result == None or stt_result == 'None':
            if self.DEBUG:
                print("STT output was None\n\n")
            self.speak("Sorry, speech recognition failed",intent=intent)
            return

        try:
            data = json.loads(stt_result)
            if 'text' in data:
                stt_output = data['text']

                if stt_output == '':
                    if self.DEBUG: # or self.llm_stt_always_use:
                        print("stt_result was empty string. Aborting.")
                        self.speak("debug, I heard nothing",intent=intent)
                    self.send_pairing_prompt( "AI heard nothing")
                    if self.persistent_data['feedback_sounds']:
                        self.play_sound(self.end_of_input_sound)
                    return

                stt_output = clean_up_stt_result(stt_output)

                if '[' in stt_output:
                    if self.DEBUG:
                        print("removing parts in between square brackets from stt_output")
                    stt_output = re.sub(r'\[.*?\]', '', stt_output)

                if stt_output.startswith("turn on") or stt_output.startswith("turn off"):
                    if self.DEBUG:
                        print("STT output started with turn on or turn off, so should not be handled by LLM assistant")
                    self.try_again_via_assistant = False

                # Show the heard sentence in a popup
                if self.DEBUG or self.popup_heard_sentence:
                    if self.DEBUG:
                        print("llm_stt: pairing_prompt: AI heard: " + str(stt_output))
                    self.send_pairing_prompt( "AI heard: " + str(stt_output) )

                if self.llm_stt_always_use:
                    if self.DEBUG:
                        print("\nllm_stt: llm_stt_always_use is true, so calling query_intent")
                    self.query_intent(stt_output)

                elif self.try_again_via_assistant:
                    if self.DEBUG:
                        print(" - > passing LLM STT output to AI assistant")
                    self.try_again_via_stt = False
                    self.try_again_via_assistant = False

                    self.ask_ai_assistant(str(stt_output),intent=intent)

                elif self.try_again_via_stt:
                    if self.DEBUG:
                        print(" - > retrying with LLM STT output using query_intent()")
                    self.try_again_via_stt = False
                    self.last_text_command = str(stt_output)
                    self.query_intent(stt_output,intent=intent)

                else:
                    self.try_again_via_stt = False
                    self.try_again_via_assistant = False
                    if self.DEBUG:
                        print(" - > Not doing anything with LLM STT output. self.llm_assistant_started: " + str(self.llm_assistant_started))
                        print("")

            else:
                if self.DEBUG:
                    print("invalid result? No text in stt server json result")

        except Exception as ex:
            if self.DEBUG:
                print("Error parsing STT server result, invalid json? Error: " + str(ex))
                print("- intent: " + str(intent))
            if self.try_again_via_stt or self.try_again_via_assistant:
                if intent != None and 'siteId' in intent and intent['siteId'] != self.persistent_data['site_id']:
                    if self.DEBUG:
                        print("Error parsing STT server result, but the STT server was working for a satellite, so not speaking error message")
                else:
                    self.speak("Sorry, I don't understand",intent=intent)
            self.try_again_via_stt = False
            self.try_again_via_assistant = False


    def stop_llm_stt_server(self):
        if self.llm_stt_process != None and self.llm_stt_process.poll() == None:
            if self.DEBUG:
                print("stopping the STT server")
            self.llm_stt_process.kill()
            time.sleep(0.1)
            if self.llm_stt_process.poll() == None:
                if self.DEBUG:
                    print(" - resorting to .terminate to stop llm_stt subprocess")
                self.llm_stt_process.terminate()
                time.sleep(0.1)
            if self.llm_stt_process.poll() == None:
                if self.DEBUG:
                    print(" - WARNING, resorting to pkill to stop llm_stt subprocess")
                os.system('pkill -f ' + str(self.llm_stt_binary_path))

        self.llm_stt_process = None
        self.llm_stt_started = False


    def start_llm_stt_server(self):
        if self.DEBUG:
            print("in start_llm_stt_server")

        self.stop_llm_stt_server() # in case it is already running
        #/home/pi/.webthings/addons/voco/llm/stt/server -m /home/pi/.webthings/data/voco/llm/stt/ggml-base.en.bin -t 3  --host 0.0.0.0 --port 8046 --public /home/pi/.webthings/data/voco/recording/

        if str(self.persistent_data['llm_stt_model']) == 'voco':
            if self.DEBUG:
                print("llm_stt_model is set to voco, so not starting STT server")
            return

        stt_model_path = os.path.join(self.llm_stt_dir_path, str(self.persistent_data['llm_stt_model']))
        if not os.path.exists(stt_model_path):
            if self.DEBUG:
                print("not starting STT server, as the model has not been downloaded (yet): " + str(stt_model_path))
            return

        self.llm_stt_not_enough_memory = False
        self.check_available_memory()

        if self.llm_enabled and self.llm_stt_enabled:
            if self.free_memory > self.llm_stt_minimal_memory:
                if self.DEBUG:
                    print("- Enough memory to start STT server")
                my_env = get_env()

                stt_command = [
                    str(self.llm_stt_binary_path),
                    '-m',
                    str(stt_model_path),
                    '-t',
                    str(self.llm_stt_threads),
                    '--host',
                    str(self.internal_ip),
                    '--port',
                    str(self.llm_stt_port)
                ]
                # host was '0.0.0.0',
                # Hmm, 127.0.0.1 also wasn't working. Back to 0.0.0.0...

                if self.DEBUG:
                    print("STT_COMMAND: " + str(' '.join(stt_command)))

                self.llm_stt_process = subprocess.Popen(stt_command, env=my_env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                time.sleep(.1)
                self.llm_stt_running_model = str(stt_model_path)
                if self.llm_stt_process.poll() == None:
                    self.llm_stt_started = True
                    if self.DEBUG:
                        print("\n\n\n[OK]\nLLM STT process started succesfully\n\n\n")
                    self.check_if_this_is_the_fastest_controller()
                else:
                    if self.DEBUG:
                        print("\n\n\nLLM STT process immediately crashed! return code: " + str(self.llm_stt_process.returncode) + "\n\n\n")

                    if not 'stt_crashed' in self.i_will_say_this_only_once:
                        self.i_will_say_this_only_once.append('stt_crashed')
                        self.send_pairing_prompt("The Speech-To-Text AI crashed")

            else:
                if self.DEBUG2:
                    print("WARNING, not enough memory to start STT server")
                self.llm_stt_not_enough_memory = True

        else:
            if self.DEBUG:
                print("LLM or STT server DISABLED\n")

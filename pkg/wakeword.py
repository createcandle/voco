"""Optional AI wakeword detection through openWakeWord."""


import os
import json
import time
import threading


class WakewordMixin:
    """Optional AI wakeword detection through openWakeWord."""


    def start_wakeword_thread(self):
        if self.DEBUG:
            print("in start_wakeword_thread")

        # For now the openWakeWord system is disabled, and Snips handles the hotword detection
        if self.use_open_wakeword == False:
            if self.DEBUG:
                print("start_wakeword_thread: use_open_wakeword is False, aborting")
            return

        if self.llm_wakeword_started:
            if self.DEBUG:
                print("wakeword thread is already running. Attempting to stop it first.")
            self.restart_wakeword = True
            time.sleep(1)

        if self.llm_wakeword_started:
           if self.DEBUG:
               print("\nERROR, wakeword was still running after having been given time to stop")

        self.wakeword_thread = None
        self.wakeword_thread = threading.Thread(target=self.run_wakeword) #, args=(self.voice_messages_queue,))
        self.wakeword_thread.daemon = True
        self.wakeword_thread.start()


    # actual wakeword thread
    def run_wakeword(self):
        if self.DEBUG:
            print("in run_wakeword")

        try:
            # These are only imported if they are really needed
            import pyaudio
            import numpy as np
            from openwakeword.model import Model

            # Get microphone stream
            FORMAT = pyaudio.paInt16
            CHANNELS = 1
            RATE = 16000
            CHUNK = 4096
            py_audio = pyaudio.PyAudio()

            self.microphone_useful_sample_rate = 0
            spotted_microphone = -1
            spotted_microphone_device = -1
            for x in range(py_audio.get_host_api_count(),-1,-1):
                if self.DEBUG:
                    print("\n\nrun_wakeword: checking audio hardware nr: " + str(x))

                try:
                    info = py_audio.get_host_api_info_by_index(x)
                    if self.DEBUG:
                        print("run_wakeword: info of device at index x: " + str(info))
                    numdevices = info.get('deviceCount')
                    if self.DEBUG:
                        if numdevices == 0:
                            print("run_wakeword: WARNING, numdevices was 0.")
                    #for each audio device, determine if is an input or an output and add it to the appropriate list and dictionary
                    for i in range (0,numdevices):
                        devinfo = py_audio.get_device_info_by_host_api_device_index(x,i)

                        if devinfo.get('maxInputChannels')>0:
                            if self.DEBUG:
                                print("\n\nRUN_WAKEWORD: PY_AUDIO SPOTTED A MICROPHONE\n")
                                print("---------------------------------------")
                                print(str(json.dumps(devinfo,indent=4)))

                                print("run_wakeword: Device name:", devinfo.get('name'))
                                print("---------------------------------------")

                            if devinfo.get('defaultSampleRate') == 16000.0 or devinfo.get('defaultSampleRate') == 48000.0:
                                self.microphone_useful_sample_rate = devinfo.get('defaultSampleRate')
                                spotted_microphone = x
                                spotted_microphone_device = i

                                # TODO: would it be useful to set the detault input device?

                                if self.DEBUG:
                                    print("\n\nRUN_WAKEWORD: FOUND USEABLE MICROPHONE\n\n")
                                break

                except Exception as ex:
                    if self.DEBUG:
                        print('Error in pyAudio scan at hardware #: ' + str(x) + ', error: ' + str(ex))

                if spotted_microphone != -1:
                    break

            if spotted_microphone != -1 and spotted_microphone_device != -1:
                if self.microphone_useful_sample_rate:
                    try:
                        if self.DEBUG:
                            print("\n\n[OK]\nWAKEWORD: FOUND GOOD MICROPHONE")
                            print(" - host api    : " + str(spotted_microphone))
                            print(" - device id   : " + str(spotted_microphone_device))
                            print(" - default rate: " + str(self.microphone_useful_sample_rate))
                            print(" - model       : " + str(self.persistent_data['llm_wakeword_model']))

                        # So strange: how to you set/select the host api?
                        optimal_rate = False

                        if self.microphone_useful_sample_rate == RATE:
                            if self.DEBUG:
                                print("microphone's default sample rate is already the optimal sample rate: " + str(RATE))

                        try:
                            mic_stream = py_audio.open(format=FORMAT, input_device_index=spotted_microphone_device ,channels=CHANNELS, rate=RATE, input=True, frames_per_buffer=CHUNK)
                            optimal_rate = True
                        except Exception as ex:
                            if self.DEBUG:
                                print("wakeword: forcing 16000 sample rate failed: " + str(ex))
                            mic_stream = py_audio.open(format=FORMAT, input_device_index=spotted_microphone_device ,channels=CHANNELS, rate=int(self.microphone_useful_sample_rate), input=True, frames_per_buffer=CHUNK)
                            optimal_rate = False

                        if self.DEBUG:
                            print("wakeword: got optimal sample rate?: " + str(optimal_rate))

                        wakeword_model_path = os.path.join(self.wakeword_models_dir_path, str(self.persistent_data['llm_wakeword_model']))
                        if str(self.persistent_data['llm_wakeword_model']).startswith('custom'):
                            wakeword_model_path = self.custom_wakeword_model_path
                        if not wakeword_model_path.endswith('.tflite'):
                            wakeword_model_path += '.tflite'

                        # Load pre-trained openwakeword models
                        # For now "Hey Snips" is also always available as a legacy option
                        owwModel = Model(wakeword_models=[wakeword_model_path], inference_framework="tflite") # alternative is "onnx" or "tflite"

                        while not self.threads_must_stop.is_set() and self.restart_wakeword == False and self.persistent_data['listening'] == True:
                            try:
                                # Get audio
                                audio = np.frombuffer(mic_stream.read(CHUNK, exception_on_overflow = False), dtype=np.int16)
                                if optimal_rate == False:
                                    k = 3
                                    audio = audio[:-k+1:k]  # from https://stackoverflow.com/questions/56585620/how-do-i-quickly-decimate-a-numpy-array

                                if self.llm_wakeword_started == False:
                                    if self.DEBUG:
                                        print("wakeword thread: started microphone input stream.")
                                    self.llm_wakeword_started = True
                                    self.intended_snips_proces_count = 6 # snips-hotword is not used

                                # Feed to openWakeWord model
                                prediction = owwModel.predict(audio)

                                for mdl in owwModel.prediction_buffer.keys():
                                    # Add scores in formatted table
                                    scores = list(owwModel.prediction_buffer[mdl])

                                    if scores[-1] > 0.1:
                                        if self.DEBUG:
                                            print("wake? " + str(scores[-1]))

                                    if scores[-1] > self.wakeword_sensitivity:
                                        if self.DEBUG:
                                            print("\n\nWAKEWORD HEARD\n\n" + str(mdl) + " - " + str(scores[-1]) + " (sensitivity: " + str(self.wakeword_sensitivity) + ")\n\n")
                                        millis = int(round(time.time() * 1000))

                                        if millis > self.last_time_wakeword_detected + 2000:
                                            self.last_time_wakeword_detected = millis

                                            self.send_wakeword_detected_message(mdl,{'origin':'voice'})

                                            if self.stop_talking_on_wakeword:
                                                if self.DEBUG:
                                                    print("wakeword: setting last_time_stop_spoken to now")
                                                self.last_time_stop_spoken = time.time()

                                        else:
                                            if self.DEBUG:
                                                print("wakeword thread: echo of wakeword, ignoring it")

                                        continue
                            except Exception as ex:
                                if self.DEBUG:
                                    print("wakeword thread: ERROR in while loop: " + str(ex))
                                break

                        if self.restart_wakeword:
                            if self.DEBUG:
                                print("wakeword thread: beyond while loop. self.restart_wakeword was True, setting it back to False")
                            self.restart_wakeword = False

                    except Exception as ex:
                        if self.DEBUG:
                            print("wakeword thread: ERROR getting audio: " + str(ex))

                else:
                    if self.DEBUG:
                        print("\n Wakeword failed to start! Microphone found, but no useable samplerate detected")
                    self.llm_wakeword_failed = True
                    self.should_restart_snips = True

            else:
                if self.DEBUG:
                    print("\n Wakeword failed to start! No useable valid microphone detected")
                self.llm_wakeword_failed = True
                self.should_restart_snips = True

            py_audio.terminate()

        except Exception as ex:
            if self.DEBUG:
                print("run_wakeword: general ERROR: " + str(ex))
            self.llm_wakeword_failed = True

        self.llm_wakeword_started = False

        if self.DEBUG:
            print("\nEXITING WAKEWORD THREAD\n")


    def send_wakeword_detected_message(self, wakeword=None,custom_entities=None):
        if wakeword == None:
            wakeword = str(self.persistent_data['llm_wakeword_model'])
        if self.DEBUG:
            print("in send_wakeword_detected_message. wakeword: " + str(wakeword))

        if self.llm_assistant_continue_conversation > 0:
            self.llm_assistant_continue_conversation -= 1
            if self.DEBUG:
                print("self.llm_assistant_continue_conversation counter is now: " + str(self.llm_assistant_continue_conversation))

        if self.recording_state != 0 and self.llm_assistant_continue_conversation == 1:
            if self.DEBUG:
                print("\nWARNING, Already recording audio while in a conversation. Not sending additional wakeword message\n")
            return

        millis = int(round(time.time() * 1000))
        payload = {
            "modelId": wakeword,
            "modelVersion": "",
            "modelType": "universal",
            "detectionSignalMs": millis,
            "endSignalMs":millis,
            "currentSensitivity": self.wakeword_sensitivity,
            "siteId": self.persistent_data['site_id'],
            "sessionId": None,
            "sendAudioCaptured": None,
            "lang": None,
            "customEntities": custom_entities,
        }
        if self.mqtt_second_client != None and self.mqtt_second_connected:
            self.mqtt_second_client.publish("hermes/hotword/" + str(self.persistent_data['llm_wakeword_model']) + "/detected", json.dumps(payload))

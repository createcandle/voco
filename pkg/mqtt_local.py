"""The second MQTT client, which is always connected to the local Snips processes."""


import os
import json
import time

from paho.mqtt import client as mqtt


class LocalMqttMixin:
    """The second MQTT client, which is always connected to the local Snips processes."""


    # m2 2nd
    # A second mqtt client just for snips to run locally
    # The other "first" client can switch between being locally connected or connected to the main controller when in satellite mode
    def run_second_mqtt(self):
        if self.DEBUG:
            print("in run_second_mqtt")

        if self.DEBUG:
            print("starting second client")

        try:
            client_name = "voco_satellite_" + self.persistent_data['site_id']
            self.mqtt_second_client = mqtt.Client(client_id=client_name)

            self.mqtt_second_client.on_connect = self.on_second_connect
            self.mqtt_second_client.on_disconnect = self.on_second_disconnect
            self.mqtt_second_client.on_message = self.on_second_message
            self.mqtt_second_client.on_publish = self.on_second_publish

            if self.disable_security == False:
                self.mqtt_second_client.username_pw_set(username=self.mqtt_username, password=self.mqtt_password)

            self.mqtt_second_client.connect('127.0.0.1', int(self.mqtt_port), keepalive=60)

            self.mqtt_second_client.loop_start()

        except Exception as ex:
            if self.DEBUG:
                print("Error creating second MQTT client: " + str(ex))


    def on_second_connect(self, client, userdata, flags, rc):
        if self.DEBUG:
            print("in on_second_connect")

        if rc == 0:
            if self.DEBUG:
                print("good connect by second mqtt client")

            self.mqtt_second_connected = True

            self.mqtt_second_client.subscribe("hermes/hotword/#")
            self.mqtt_second_client.subscribe("hermes/intent/#")

            self.mqtt_second_client.subscribe("hermes/asr/textCaptured/#")

            if self.llm_stt_always_use:
                if self.DEBUG:
                    print("llm_stt_always_use was true, subscribing to hermes/nlu/#")

            # TODO: EXPERIMENT
            self.mqtt_second_client.subscribe("hermes/nlu/#")

            self.mqtt_second_client.subscribe("hermes/injection/#")

            if self.sound_detection:
                self.mqtt_second_client.subscribe("hermes/voiceActivity/#")

            if self.is_snips_running() == False:
                self.run_snips()

        else:
            self.recent_second_mqtt_error_count += 1
            if self.DEBUG:
                print("Error: on_second_connect: connection rc was not 0! It was: " + str(rc))
                print("- NOT STARTING SNIPS!")


    def on_second_disconnect(self, client, userdata, rc):
        if self.DEBUG:
            print("in on_second_disconnect")

        self.mqtt_second_connected = False

        if rc == 0:
            if self.DEBUG:
                print("good disconnect by second mqtt client")
        else:
            if self.DEBUG:
                print("Error, bad disconnect by second mqtt client. rc: " + str(rc))
            if rc == 7:
                if self.DEBUG:
                    print("\nVoco is likely running twice\nAttempting to self-terminate (blocked)")

            else:
                if time.time() > self.last_on_second_disconnect_time + 10:
                    self.last_on_second_disconnect_time = time.time()
                    if self.DEBUG:
                        print("\nThe second mqtt client disconnected. Stopping snips.\n")
                    self.stop_snips()
                else:
                    if self.DEBUG:
                        print("\nThe second mqtt client disconnected, but skipping calling stop_snips too often in a row\n")


    def on_second_message(self, client, userdata, msg):
        # An error that isn't caught here would stop the MQTT client
        try:
            self.handle_second_message(msg)
        except Exception as ex:
            print("Error handling local MQTT message to topic " + str(msg.topic) + ": " + str(ex))


    def handle_second_message(self, msg):
        if msg.topic == self.audio_frame_topic:
            if self.recording_state > 0:
                self.start_record(msg)
            return

        if self.DEBUG:
            print('\n\n\n===========LOCAL MESSAGE (2nd client)===========')

        self.mqtt_second_connected = True

        payload = {}
        try:
            payload = json.loads(msg.payload.decode('utf-8'))
        except Exception as ex:
            if self.DEBUG:
                print("Unable to parse payload from incoming mqtt message: " + str(ex))

        if self.DEBUG:
            print("")
            print("SECOND")
            print("MQTT SECOND message to topic: " + str(msg.topic) + ", received on: " + self.persistent_data['site_id'] + ", a.k.a. hostname: " + self.hostname)
            print("+")
            print(str(payload))
            print("+")

        if msg.topic == 'hermes/asr/textCaptured':
            self.check_early_end(payload)
            if self.DEBUG:
                print("second client: received message to hermes/asr/textCaptured")
                print("- textCaptured payload: " + str(payload))

            if self.record_running:
                if self.DEBUG:
                    print("textCaptured: record_running was true, calling self.stop_recording.")
                self.stop_recording()
            else:
                 if self.DEBUG:
                     print("\ntextCaptured -> would normally call stop recording, but audio is not being recorded? Likely a faux message. payload: " + str(payload) + "\n")

        if msg.topic.startswith('hermes/nlu/intentParsed'):
            if self.DEBUG:
                print("\nPARSED INTENT RECEIVED:")
                print("payload: " + str(payload))
            if 'id' in payload and str(payload['id']).endswith('fafafafa'): # self.llm_stt_always_use and
                if self.DEBUG:
                    print("..correction.. PARSED LLM TTS INTENT RECEIVED")
                self.intent_received = True

                intent_message = json.loads(msg.payload.decode("utf-8"))

                transfer = self.query_transfers.pop(str(payload['id']), None)
                if transfer != None:
                    if self.DEBUG:
                        print("\ndoing /parse payload transfer/fix. payload to transfer:\n" + str(json.dumps(transfer,indent=4)) + "\n")
                    if 'origin' in transfer:
                        intent_message['origin'] = transfer['origin']
                    if 'siteId' in transfer:
                        intent_message['siteId'] = transfer['siteId']
                    if 'text' in transfer:
                        intent_message['text'] = transfer['text']
                    if 'customData' in transfer and intent_message.get('customData') == None:
                        intent_message['customData'] = transfer['customData']

                # TODO: why do this?
                if not 'origin' in intent_message:
                    if self.DEBUG:
                        print("hermes/nlu/intentParsed: intent didn't have origin yet. Setting it to voice.")
                    intent_message['origin'] = 'voice'

                # TODO: this might be a bad idea. But having no site ID is even worse.
                if not 'siteId' in intent_message:
                    if self.DEBUG:
                        print("hermes/nlu/intentParsed: intent didn't have siteId. Setting it to mine.")
                    intent_message['siteId'] = self.persistent_data['site_id']

                if self.DEBUG:
                    print("\n$\n$\n$\n")
                    print("intentParsed:")
                    print(json.dumps(intent_message, indent=4, sort_keys=True))
                    print("\n$\n$\n$\n")
                    print("sending fafafafa intent message to master_intent_callback")

                    print("intent_message['sessionId']: " + str(intent_message.get('sessionId')))
                    print("self.current_snips_session_id: " + str(self.current_snips_session_id))

                self.master_intent_callback(intent_message)
            else:
                if self.DEBUG:
                    print("parsed intent ID did not end with fafa, skipping. payload: " + str(payload))

        elif msg.topic.startswith('hermes/nlu/intentNotRecognized'):
            if self.DEBUG:
                print("\ninteresting, received MQTT message at nlu/intentNotRecognized\npayload: " + str(payload))
            if 'id' in payload and str(payload['id']).endswith('fafafafa'): # self.llm_stt_always_use and
                self.intent_received = True
                if self.DEBUG:
                    print("intentNotRecognized: FAFAFAFA spotted")

                intent_message = json.loads(msg.payload.decode("utf-8"))

                transfer = self.query_transfers.pop(str(payload['id']), None)
                if transfer != None:
                    if self.DEBUG:
                        print("\ndoing /parse payload transfer/fix. payload to transfer:\n" + str(json.dumps(transfer,indent=4)) + "\n")
                    if 'origin' in transfer:
                        intent_message['origin'] = transfer['origin']
                    if 'siteId' in transfer:
                        intent_message['siteId'] = transfer['siteId']

                    if intent_message.get('customData') == None:
                        intent_message['customData'] = {}
                    intent_message['customData']['parsed'] = True

                if not 'origin' in intent_message:
                    if self.DEBUG:
                        print("Warning, incoming mqtt payload to hermes/nlu/intentNotRecognized did not contain origin. Setting to voice..")
                    intent_message['origin'] = 'voice'

                if not 'siteId' in intent_message:
                    if self.DEBUG:
                        print("Warning, incoming mqtt payload to hermes/nlu/intentNotRecognized did not contain siteId. Setting to this controller's ID.")
                    intent_message['siteId'] = self.persistent_data['site_id']

                if self.DEBUG:
                    print("intentNotRecognized: intent_message['sessionId']: " + str(intent_message.get('sessionId')))
                    print("intentNotRecognized: self.current_snips_session_id: " + str(self.current_snips_session_id))

                if 'input' in payload:
                    if self.find_assistant_controller() != None:
                        if self.DEBUG:
                            print("intentNotRecognized: an assistant is available, so will attempt that with message: " + str(payload['input']))
                        self.ask_ai_assistant(payload['input'],intent=intent_message)

            else:
                if self.DEBUG:
                    print("\nNOTE: intentNotRecognized: this may be an opportunity to send the text to the assistant.")
                    print("- payload: " + str(payload))

                if 'input' not in payload or self.is_yielded_session(payload) or self.is_early_session(payload):
                    pass

                elif self.advanced_stt_is_available() == False:
                    # Text commands are already handled above
                    site_id = payload.get('siteId') or self.persistent_data['site_id']
                    if self.persistent_data['listening'] and site_id == self.persistent_data['site_id']:
                        if self.explain_missing_stt(str(payload['input']), {'siteId':site_id,'origin':'voice'}):
                            self.intent_received = True # avoids playing the "didn't hear anything" sound

                else:
                    if self.DEBUG:
                        print("intentNotRecognized: will try_llm_stt")

                    if self.llm_assistant_continue_conversation > 0:
                        self.try_again_via_assistant = True
                    else:
                        self.try_again_via_stt = True

                    # Snips doesn't mention the site here. Without it Voco would not say "One moment".
                    request = dict(payload)
                    request['siteId'] = payload.get('siteId') or self.persistent_data['site_id']
                    if request['siteId'] == self.persistent_data['site_id'] and self.persistent_data['listening'] and len(str(payload['input']).split()) > 1:
                        request['origin'] = 'voice'
                        self.intent_received = True # avoids playing the "didn't hear anything" sound
                        self.try_llm_stt(request)
                    else:
                        self.try_llm_stt(payload)

        elif msg.topic.startswith('hermes/intent'):
            try:
                if self.DEBUG:
                    print("\n----------------------------------- hermes/I N T E N T ----------------------------")
                    print("message topic: " + str(msg.topic))
                    print(">> Received intent message.")
                    print("message received: "  + str(msg.payload.decode("utf-8")))

                intent_name = os.path.basename(os.path.normpath(msg.topic))
                if self.DEBUG:
                    print("intent_name: " + str(intent_name))
                intent_message = json.loads(msg.payload.decode("utf-8"))
                if self.DEBUG:
                    print("siteId: " + str(intent_message.get('siteId')))

                if self.is_yielded_session(intent_message):
                    if self.DEBUG:
                        print("ignoring this intent, as another controller is handling the request")
                    self.intent_received = True
                    return

                if self.is_early_session(intent_message):
                    self.intent_received = True
                    return

                # The sentence has been understood, so the session is done. Without this Snips waits about five seconds for a
                # follow-up question, and ignores the wake word until then.
                if intent_message.get('sessionId'):
                    self.mqtt_second_client.publish("hermes/dialogueManager/endSession", json.dumps({'sessionId':str(intent_message['sessionId'])}))

                # remove the 'hack' that indicated the voice analysis actually started from a text input.
                if 'siteId' in intent_message:
                    if intent_message['siteId'] != None:
                        if intent_message['siteId'].startswith('text-'):
                            if self.DEBUG:
                                print("stripping 'text-' from siteId")
                            intent_message['siteId'] = intent_message['siteId'][5:]
                            intent_message['origin'] = 'text'

                        elif intent_message['siteId'].startswith('signal-'):
                            if self.DEBUG:
                                print("stripping 'signal-' from siteId")
                            intent_message['siteId'] = intent_message['siteId'][7:]
                            intent_message['origin'] = 'signal'

                        elif intent_message['siteId'].startswith('matrix-'):
                            if self.DEBUG:
                                print("stripping 'matrix-' from siteId")
                            intent_message['siteId'] = intent_message['siteId'][7:]
                            intent_message['origin'] = 'matrix'

                        elif intent_message['siteId'].startswith('llm-stt-'):
                            if self.DEBUG:
                                print("stripping 'llm-stt-' from siteId")
                            intent_message['siteId'] = intent_message['siteId'][8:]
                            intent_message['origin'] = 'voice' # TODO: or use "llm_stt"?
                        else:
                            if self.DEBUG:
                                print("mqtt /hermes/intent: setting origin to voice")
                            intent_message['origin'] = 'voice'

                        if intent_message['siteId'] == self.persistent_data['site_id']: # and self.persistent_data['is_satellite']
                            self.intent_received = True # Used to create a 'no voice input received' sound effect if no intent was heard.

                        # If a voice activation was picked up on this device, but it shouldn't be listening, then stop handling this intent. If it's a textual command or the voice command came from another site, then continue.
                        if intent_message['siteId'] == self.persistent_data['site_id'] and self.persistent_data['listening'] == False and intent_message['origin'] == 'voice':
                            if self.DEBUG:
                                print("not handling intent that originated on this device by voice because listening is set to false.")
                            return

                    else:
                        if self.DEBUG:
                            print("siteId was in intent_message, but it was None?")
                        self.intent_received = True # Used to create a 'no voice input received' sound effect if no intent was heard.

                else:
                    if self.DEBUG:
                        print("warning, siteId not in intent_message?")
                    self.intent_received = True # Used to create a 'no voice input received' sound effect if no intent was heard.
                    # abort here?

                # Deal with the user's command

                if 'origin' in intent_message and intent_message['origin'] == 'voice' and self.persistent_data['listening'] == False and intent_message['siteId'].endswith(self.persistent_data['site_id']):
                    if self.DEBUG:
                        print("Not handling voice intent menssage that originated here because listening is set to False. Almost slipped through.")
                else:

                    if self.llm_assistant_continue_conversation or (self.llm_stt_always_use and intent_message['siteId'].startswith('llm_stt-') == False):
                        if self.DEBUG:
                            print("Forcing STT first. self.llm_assistant_continue_conversation is likely 1: " + str(self.llm_assistant_continue_conversation))
                        self.try_again_via_stt = True
                        self.try_llm_stt(intent_message)
                    else:
                        if self.DEBUG:
                            print("Not forcing STT first, sending intent message to master_intent_callback")
                        self.master_intent_callback(intent_message)
            except Exception as ex:
                print("on_second_message: error handling message to topic hermes/intent: " + str(ex))

        elif msg.topic.startswith('hermes/injection/perform'):
            self.injection_in_progress = True
            self.preparing_an_injection = False
            if self.DEBUG:
                print("INJECTION PERFORM MESSAGE RECEIVED - INJECTION IS NOW IN PROGRESS...")

        elif msg.topic.startswith('hermes/injection/complete'):
            if self.DEBUG:
                print("INJECTION COMPLETE MESSAGE RECEIVED")
            # Voco is now really ready

            if self.injection_level < 3:
                self.injection_level += 1
            self.last_succesful_injection_time = time.time()

            self.force_injection = False
            self.injection_requested = False
            self.injection_in_progress = False
            self.possible_injection_failure = False
            self.injection_timeout_count = 0
            self.last_injection_request_time = 0

            if self.initial_injection_completed == False:
                self.initial_injection_completed = True
                self.speak_welcome_message()
            self.still_busy_booting = False
            self.preparing_an_injection = False

            if self.DEBUG:
                print("self.injection_level is now: ", self.injection_level)

        # TODO: what happens if the main controller and the satellite both hear the command in this new situation?
        elif msg.topic == 'hermes/hotword/toggleOff':
            if self.DEBUG:
                print("second client MQTT message at hermes/hotword/toggleOff. Listening? " + str(self.persistent_data['listening']))

            if self.persistent_data['listening'] == False:
                if self.DEBUG:
                    print("Ignoring message to hermes/hotword/toggleOff because listening is disabled")
            else:
                if 'sessionId' in payload:
                    self.current_snips_session_id = payload['sessionId']
                    if self.DEBUG:
                        print(" - toggleOff: set current_snips_session_id to: " + str(self.current_snips_session_id))

                    if payload.get('siteId') == self.persistent_data['site_id']:
                        self.listening_start_time = time.monotonic()
                        if self.check_yield_session(payload['sessionId']):
                            return

                if self.persistent_data['listening'] == True:

                    self.run_after_beep(self.prepare_for_command, payload)

        elif msg.topic == 'hermes/hotword/toggleOn':

            # unmute if the audio output was muted.

            if payload.get('siteId') == None:
                if self.DEBUG:
                    print("strange, no siteId in toggleOn payload")
            else:
                if self.DEBUG:
                    if payload['siteId'].startswith('llm_tts-'):
                        print("toggleOn: warning, siteId starts with llm_tts-")

                if payload['siteId'].endswith(self.persistent_data['site_id']):
                    self.cancel_run_after_beep()
                    if self.DEBUG:
                        print("toggleOn: calling unmute()")
                    self.unmute()

                    if self.DEBUG:
                        print("toggleOn: self.recording_state: " + str(self.recording_state))

                    if self.recording_state == 2:
                        if self.DEBUG:
                            print("toggleOn: recording_state was 2, stopping recording")
                        self.stop_recording()

                    try:
                        if self.DEBUG:
                            print("toggleOn: unsubscribing from audio_frame_topic")

                        if self.llm_assistant_process == None:
                            if self.DEBUG:
                                print("toggleOn: WARNING, assistant process is None")
                            self.llm_assistant_started = False
                        elif self.llm_assistant_process.poll() != None:
                            if self.DEBUG:
                                print("toggleOn: WARNING, assistant process has stopped!")
                            self.llm_assistant_started = False
                        else:
                            if self.DEBUG:
                                print("toggleOn: assistant process seems to be running OK")
                            self.llm_assistant_started = True

                        if self.llm_stt_process == None:
                            if self.DEBUG:
                                print("toggleOn: WARNING, stt process is none")
                            self.llm_stt_started = False
                        elif self.llm_stt_process.poll() != None:
                            if self.DEBUG:
                                print("toggleOn: WARNING, stt process has stopped!")
                            self.llm_stt_started = False
                        else:
                            if self.DEBUG:
                                print("toggleOn: stt process seems to be running OK")
                            self.llm_stt_started = True

                        self.mqtt_second_client.unsubscribe(self.audio_frame_topic)

                    except Exception as ex:
                        if self.DEBUG:
                            print("error unsubscribing from audio frame topic on first mqtt client: " + str(ex))

            if self.persistent_data['listening'] == True:
                if self.intent_received == False: # Used to create a 'no voice input received' sound effect if no intent was heard.
                    if self.DEBUG:
                        print("No intent received")
                        print("payload " + str(payload))

                    if 'siteId' in payload:
                        if payload['siteId'] != None:
                            returned_text = False
                            if payload['siteId'].startswith('text-'):
                                payload['siteId'] = payload['siteId'].replace('text-','')
                                returned_text = True

                            elif payload['siteId'].startswith('signal-'):
                                payload['siteId'] = payload['siteId'].replace('signal-','')
                                returned_text = True
                                self.speak("?",intent={'siteId': payload['siteId'],'origin':'signal' })

                            elif payload['siteId'].startswith('matrix-'):
                                payload['siteId'] = payload['siteId'].replace('matrix-','')
                                returned_text = True
                                self.speak("?",intent={'siteId': payload['siteId'],'origin':'matrix' })

                            elif payload['siteId'].startswith('llm_tts-'):
                                payload['siteId'] = payload['siteId'].replace('llm_tts-','')

                            if returned_text == False:
                                if self.DEBUG:
                                    print("siteId was in /toggleOn payload: " + str(payload['siteId']))
                                if payload['siteId'] == self.persistent_data['site_id'] or payload['siteId'] == 'default' or payload['siteId'] == 'everywhere':
                                    if self.DEBUG:
                                        print("I should play an end-of-input sound")
                                    if self.persistent_data['feedback_sounds'] == True:
                                        self.play_sound( str(self.end_of_input_sound) )

                                else:
                                    if self.DEBUG:
                                        print("The satelite should play a toggleOn sound. Sending MQTT message to hermes/voco/" + str(payload['siteId']) + "/play")
                                    self.mqtt_client.publish("hermes/voco/" + str(payload['siteId']) + "/play",json.dumps({"sound_file":"end_of_input"}))
                        else:
                            if self.DEBUG:
                                print("toggleOn: Warning: siteId in payload, but it was None?")

                self.intent_received = False # Used to create a 'no voice input received' sound effect if no intent was heard.
                self.listen_again(payload)

                # TODO: To support satellites it might be necessary to 'throw the voice' via the Snips audio server:
        elif msg.topic.startswith('hermes/hotword/'): # + self.persistent_data['site_id']):
            if msg.topic.endswith('/detected'):
                self.intent_received = False # Used to create a 'no voice input received' sound effect if no intent was heard.

                if self.DEBUG:
                    print("(...) Hotword detected")

                if 'siteId' in payload:
                    if payload['siteId'] == self.persistent_data['site_id'] or payload['siteId'] == 'default' or payload['siteId'] == 'everywhere':
                        if self.persistent_data['listening'] == True:
                            if self.DEBUG:
                                print("I should play a detected sound")

                            if payload['siteId'].endswith(self.persistent_data['site_id']):
                                self.llm_assistant_countdown = 0
                                self.expect_command()

                                if self.claim_hotword() == False:
                                    if self.DEBUG:
                                        print("another controller handles this request, so not playing a detected sound")
                                    return

                            if self.persistent_data['feedback_sounds'] == True:
                                self.play_beep()

                    else:
                        if self.DEBUG:
                            print("Not me, but the satelite '" + str(payload['siteId']) + "' should play a detected sound")
                        self.mqtt_client.publish("hermes/voco/" + str(payload['siteId']) + "/play",json.dumps({"sound_file":"start_of_input"}))

            if msg.topic.endswith('/loaded'):
                if self.DEBUG:
                    print("Received loaded message on topic: " + str(msg.topic))
                if self.persistent_data['is_satellite']:
                    if self.DEBUG:
                        print("sending normal mqtt ping in response to mqtt loaded message")
                    time.sleep(.5)
                    self.inject_updated_things_into_snips(True) # force snips to learn all the names
                    self.send_mqtt_ping(broadcast=True,ping_type='init') # send  the list of things this satellite manages to the main voice controller

        else:
            if self.DEBUG:
                print("      -> 2nd MQTT MESSAGE FELL THROUGH. msg.topic: \n" + str(msg.topic))


    # Snips is now listening to a command
    def prepare_for_command(self, payload):
        # record audio?
        if ((self.llm_enabled and self.llm_stt_enabled and self.llm_models['stt']['active'] != None and self.llm_stt_started) or (self.fastest_controller_id != None and self.fastest_controller_last_ping_time > time.time() - 60)): #self.persistent_data['is_satellite'] == True

            try:
                if 'siteId' in payload and payload['siteId'].startswith('llm_stt-') and payload['siteId'].endswith(str(self.persistent_data['site_id'])):
                    if self.DEBUG:
                        print("toggleOff: siteId starts with llm_stt-, so not starting audio recording.")

                elif 'siteId' in payload and payload['siteId'] == self.persistent_data['site_id']:
                    if self.DEBUG:
                        print("toggleOff: calling start_recording")
                    self.start_recording()
                else:
                    if self.DEBUG:
                        print("ERROR\nrecording should be started, but /toggleOff fell through")

            except Exception as ex:
                print("Error in toggleOff start_recording check: " + str(ex))

        else:
            if self.DEBUG:
                print("Not starting an audio recording as there is no STT available")

        # Mute?
        if 'siteId' in payload and payload['siteId'] == self.persistent_data['site_id']:
            if self.DEBUG:
                print("toggleOff: calling mute()")
            self.mute()


    # React to a message departing
    def on_second_publish(self, client, userdata, msg):
        if self.DEBUG2:
            print("      -> MQTT SECOND message published succesfully. msg: " + str(msg))

"""Turning text into speech, and routing responses to where they should be heard or read."""


import os
import json
import time
import subprocess

from .countdown import EVERYWHERE
from .util import clean_up_string_for_chatting, clean_up_string_for_speaking


# From 10 in the evening until 8 in the morning
def is_night(hour):
    return hour >= 22 or hour < 8


class SpeechMixin:
    """Turning text into speech, and routing responses to where they should be heard or read."""


    # Speak using the basic voice. NanoTTS applies the volume itself, while generating the wave file.
    def nanotts_speak(self, voice_message):
        nanotts_volume = int(self.persistent_data['speaker_volume']) / 100
        nanotts_command = [self.nanotts_path,'-l',str(self.lang_path),'-v',str(self.voice_accent),'--volume',str(nanotts_volume),'--speed',str(self.voice_speed),'--pitch',str(self.voice_pitch),'-w','-o',self.response_wav]
        if self.DEBUG:
            print("NanoTTS command: " + str( ' '.join(nanotts_command) ))

        environment = os.environ.copy()
        environment["LD_LIBRARY_PATH"] = str(self.tts_path)

        nanotts_result = subprocess.run(nanotts_command, input=(str(voice_message) + '\n').encode('utf-8'), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=environment, timeout=60)
        if nanotts_result.returncode != 0:
            print("Error, NanoTTS reported a problem: " + str(nanotts_result.stderr.decode('utf-8','replace')))

        self.play_wav(self.response_wav)


    def speak_thread(self, voice_messages_queue):
        if self.DEBUG:
            print("in speak_thread")

        self.check_available_memory()

        just_spoke = False
        while not self.threads_must_stop.is_set():
            voice_message = ""

            time.sleep(.1)

            # Check if anything from the notifier should be spoken
            try:
                if voice_messages_queue.empty() == False:
                    if self.DEBUG:
                        print("speak_thread: found message in voice_messages queue")
                    next_message = voice_messages_queue.get(False)
                    if next_message != None:
                        if self.DEBUG:
                            print("speak_thread: handling next voice_message in the queue: " + str(next_message))

                        if 'voice_message' in next_message:
                            intent = {'siteId':self.persistent_data['site_id']}
                            if 'intent' in next_message:
                                intent = next_message['intent']

                            # Sometimes LLM's output ends with the word that indicates it's the user's turn to speak
                            message_to_be_spoken = str(next_message['voice_message'])
                            if len(message_to_be_spoken) > 16:
                                message_researcher_index = message_to_be_spoken.lower().rfind('researcher')
                                if message_researcher_index > len(message_to_be_spoken) - 15:
                                    if self.DEBUG:
                                        print("warning, removing 'researcher' from end of string that is about to be spoken: ", message_to_be_spoken)
                                    message_to_be_spoken = message_to_be_spoken[:message_researcher_index]

                            before_speak_time = time.time()
                            self.really_speak(message_to_be_spoken,intent)
                            if self.DEBUG:
                                print("speak_thread: speaking took this long: " + str(time.time() - before_speak_time))

                            if str(next_message['voice_message']) != self.main_controller_missing_warning:
                                if self.DEBUG:
                                    print("voice_thread: just spoke")
                                just_spoke = True

                        else:
                            if self.DEBUG:
                                print("speak_thread: error, no voice_message in queue item. next_message: " + str(next_message))

                elif just_spoke:
                    if self.DEBUG:
                        print("speak_thread: just spoke was true, but voice_message_queue is now empty again\n\n🤭 DONE TALKING\n\n")
                    just_spoke = False
                    if self.llm_assistant_continue_conversations and self.llm_tts_started:
                        self.llm_tts_waiting_for_speaking_to_finish = True
                        self.llm_tts_really_done_speaking_time = time.time() + 2 # the AI assistant could still be thinking of the next sentence

                else:
                    self.prepare_countdown_numbers()

            except Exception as ex:
                if self.DEBUG:
                    print("speak_thread: Error handling voice messages queue: " + str(ex))

            if self.llm_tts_waiting_for_speaking_to_finish and time.time() < self.llm_tts_really_done_speaking_time:
                if self.DEBUG:
                    print("Waiting for speaking to finish: " + str(self.llm_tts_really_done_speaking_time - time.time()))

            elif self.llm_tts_waiting_for_speaking_to_finish and time.time() > self.llm_tts_really_done_speaking_time:
                if self.DEBUG:
                    print("\n\n🤭 REALLY DONE SPEAKING NOW\n\n")
                self.llm_tts_waiting_for_speaking_to_finish = False
                if self.llm_assistant_continue_conversation == 2:
                    if self.DEBUG:
                        print("speak_thread: REALLY DONE SPEAKING -> in a conversation -> calling send_wakeword_detected_message")
                    self.send_wakeword_detected_message()
                elif self.llm_assistant_continue_conversation == 0:
                    if self.periodic_voco_attempts > 2:
                        if self.DEBUG:
                            print("speak_thread: not in a conversation, and the main controller is missing. Will attempt to speak warning about missing main controller.")
                        self.speak(self.main_controller_missing_warning)


    # Entry point for adding new messages that should be spoken/outputted. This adds them to the queue that speak_thread manages.
    def speak(self, voice_message="",intent='default'):
        try:
            if self.DEBUG:
                print("\nin speak.")
                print(" - voice_message: " + str(voice_message))
                print(" - intent: " + str(intent))

            if intent == None:
                intent = 'default'

            if intent == 'default':
                if self.DEBUG:
                    print("- speak: intent was not set, so setting siteId to own siteId (speaking it here)")
                intent = {'siteId':self.persistent_data['site_id']}

            if 'siteId' in intent and str(intent['siteId']).endswith(self.persistent_data['site_id']) and str(voice_message).lower().startswith('show '): # E.g. Show me a recipe for ...
                if self.DEBUG:
                    print("speak: voice message starts with 'show '. ")
                self.info_to_show = voice_message

            # Sometimes LLM's output ends with the word that indicates it's the user's turn to speak
            message_to_be_spoken = str(voice_message)
            if len(message_to_be_spoken) > 16:
                message_researcher_index = message_to_be_spoken.lower().rfind('researcher')
                if message_researcher_index > len(message_to_be_spoken) - 15:
                    if self.DEBUG:
                        print("speak: warning, removing 'researcher' from end of string that is about to be spoken: ", message_to_be_spoken)
                    voice_message = message_to_be_spoken[:message_researcher_index]

            # A message can also be spoken at a list of sites, or everywhere
            site_ids = intent.get('siteId')
            if site_ids == EVERYWHERE:
                site_ids = [self.persistent_data['site_id']] + [site_id for site_id in {other.get('siteId') for other in list(self.mqtt_others.values())} if site_id not in (None, self.persistent_data['site_id'])]
            if isinstance(site_ids,list):
                for site_id in site_ids:
                    self.voice_messages_queue.put({'voice_message':str(voice_message),'intent':{**intent,'siteId':site_id}})
            else:
                self.voice_messages_queue.put({'voice_message':str(voice_message),'intent':intent})

        except Exception as ex:
            if self.DEBUG:
                print("caught error in speak: " + str(ex))


    # Starts the process of finding to optimal way to speak/return a message
    def really_speak(self, voice_message="",intent={}):
        if self.DEBUG:
            print("\n[...]\nin really_speak")
            print(" - voice_message: " + str(voice_message))
            print(" - intent: " + str(intent))
            print("")
        try:
            if not 'origin' in intent:
                if self.DEBUG:
                    print("\n\nREALLY_SPEAK: warning, intent did not have origin")

            if not 'siteId' in intent:
                if self.DEBUG:
                    print("\n\nREALLY_SPEAK: intent did not have siteId. Setting to this one.")
                intent['siteId'] = self.persistent_data['site_id']

            site_id = intent['siteId']

            if voice_message == self.main_controller_missing_warning:
                if self.last_time_main_controller_missing_warning_spoken < time.time() - 60:
                    self.last_time_main_controller_missing_warning_spoken = time.time()
                else:
                    if self.DEBUG:
                        print("really_speak: already said that the main voco controller was missing quite recently. aborting.")
                    return

            # Make the VAD voice detection ignore Voco speaking for the next few seconds:
            self.last_sound_activity = time.time() - 1
            if self.DEBUG:
                print("Speak: site_id: " + str(site_id))

            if self.persistent_data['site_id'] == str(site_id):
                if self.DEBUG:
                    print("- really_speak: debug: this is my own site_id")
                if 'customData' in intent and \
                  intent['customData'] != None and \
                  'parsed_by' in intent['customData'] and \
                  self.persistent_data['is_satellite'] == True and \
                  self.persistent_data['main_site_id'] != self.persistent_data['site_id'] and \
                  str(intent['customData']['parsed_by']) == self.persistent_data['main_site_id']:
                    if self.DEBUG:
                        print("- really_speak: debug: this message has been parsed by the main controller")
                    self.voco_connected = True
                    self.periodic_voco_attempts = 0

            else:
                if self.DEBUG:
                    print("- really_speak: debug: this is not my own site_id? " + str(site_id))

            if self.DEBUG:
                if voice_message == '':
                    print("[...] really_speak: ERROR, voice message was empty string")
                else:
                    print("[...] really_speak:  voice_message: " + str(voice_message))

            if voice_message == '':
                if self.DEBUG:
                    print("\n\nREALLY_SPEAK: aborting, as voice_message was empty string\n\n")
                return

            if voice_message.endswith('.'):
                voice_message = voice_message[:-1]

            voice_message = voice_message.replace(" OFF", " off") # TODO: maybe add a period to these strings, to avoid damaging actual abbrevations starting with with OFF or ON?
            voice_message = voice_message.replace(" ON", " on")

            if site_id != None:
                if site_id.startswith("text-") or site_id.startswith("signal-") or site_id.startswith("matrix-") or site_id.startswith("voice-") or site_id.startswith('llm_stt-'):
                    if self.DEBUG:
                        print("speak: extracting origin from site_id. Ideally this shouldn't happen...")
                    if site_id.startswith('text-'):
                        intent['origin'] = 'text'
                        site_id = site_id.replace('text-','')
                    elif site_id.startswith('signal-'):
                        intent['origin'] = 'signal'
                        site_id = site_id.replace('signal-','')
                    elif site_id.startswith('matrix-'):
                        intent['origin'] = 'matrix'
                        site_id = site_id.replace('matrix-','')
                    elif site_id.startswith('voice-'):
                        intent['origin'] = 'voice'
                        site_id = site_id.replace('voice-','')
                    elif site_id.startswith('llm_stt-'):
                        intent['origin'] = 'voice'
                        site_id = site_id.replace('llm_stt-','')
                elif not 'origin' in intent:
                    intent['origin'] = 'voice'

            # text input from UI
            if self.DEBUG:
                print("in speak, site_id of intent is now: " + str(site_id) + " (my own is: " + str(self.persistent_data['site_id']) + ")")
                print("in speak, intent_message['origin'] = " + str(intent['origin']))

            if intent['origin'] == 'text':
                if self.DEBUG:
                    print("(...) response should be shown as text chat: '" + voice_message + "' at: " + str(site_id))
            elif intent['origin'] == 'both':
                if self.DEBUG:
                    print("(...) response should be spoken, and also sent to Signal and Matrix: '" + voice_message + "' at: " + str(site_id))
            elif intent['origin'] == 'signal':
                if self.DEBUG:
                    print("(...) response should be sent back to Signal: '" + voice_message + "' at: " + str(site_id))
            elif intent['origin'] == 'matrix':
                if self.DEBUG:
                    print("(...) response should be sent back to the matrix network: '" + voice_message + "' at: " + str(site_id))
            else:
                if self.DEBUG:
                    print("in speak, origin was not text or matrix")

            if site_id == 'everywhere' or site_id == 'default' or site_id == self.persistent_data['site_id']:
                if self.DEBUG:
                    print("handling speak for this site")

                if intent['origin'] == 'text':
                    if self.DEBUG:
                        print("appending to self.last_text_response: " + str(voice_message))
                    self.last_text_response.append(clean_up_string_for_chatting(voice_message)) # this will cause the message to be sent back to the UI.
                    return

                elif intent['origin'] == 'signal':
                    if self.DEBUG:
                        print("Origin was Signal. Sending: " + str(voice_message))

                    voice_message = clean_up_string_for_chatting(voice_message)
                    self.send_signal_message(voice_message)
                    return

                elif intent['origin'] == 'matrix':
                    if self.DEBUG:
                        print("Origin was Matrix. Sending: " + str(voice_message))

                    voice_message = clean_up_string_for_chatting(voice_message)
                    self.matrix_messages_queue.put({'title':'','message': voice_message ,'level':'Normal'})
                    return

                elif intent['origin'] == 'both':
                    if self.DEBUG:
                        print("Origin was Both. Speaking and sending to Signal and Matrix: " + str(voice_message))
                    voice_message = clean_up_string_for_chatting(voice_message)
                    self.send_signal_message(voice_message)
                    self.matrix_messages_queue.put({'title':'','message': voice_message ,'level':'Normal'})

                # TODO: should it also be possible to have text commands have a spoken response too (both meaning text+voice, instead of just matrix_voice)? Or is the text input seen as a 'silent command'?

                #
                #  BEYOND THIS POINT THE MESSAGE WILL BE SPOKEN OUT LOUD
                #

                # unmute if the audio output was muted.
                self.unmute()

                if (self.DEBUG or self.popup_heard_sentence) and intent['origin'] != 'text' and intent['origin'] != 'matrix':
                    if self.DEBUG:
                        self.send_pairing_prompt(str(intent['origin']) + " > " + str(voice_message))
                    else:
                        self.send_pairing_prompt(str(voice_message))

                # filter out characters that cause weird pronounciation.
                voice_message = clean_up_string_for_speaking(voice_message)
                if self.DEBUG:
                    print("cleaned up string for speaking: " + str(voice_message))

                found_audio_control = False
                if self.pipewire_enabled:
                    found_audio_control = True
                else:
                    for option in self.audio_controls:
                        if str(option['human_device_name']) == str(self.persistent_data['audio_output']) or str(self.persistent_data['audio_output']) == 'Bluetooth speaker':
                            found_audio_control = True
                            break

                if self.pipewire_enabled or found_audio_control == True:

                    # The basic voice is used if the natural voice is not selected, not ready yet, or has a problem
                    if self.DEBUG:
                        print("Speaking locally. llm_tts_model: " + str(self.persistent_data['llm_tts_model']) + ", llm_tts_started: " + str(self.llm_tts_started) + ", voice_message: " + str(voice_message))

                    if self.llm_enabled == False or self.phonon_speak(voice_message) == False:
                        self.nanotts_speak(voice_message)

                else:
                    if self.DEBUG:
                        print("speak: did not find valid audio output options")
                    if len(self.audio_controls) > 0:
                        self.persistent_data['audio_output'] = str(self.audio_controls[0]['human_device_name'])
                        self.save_persistent_data()
                    else:
                        self.send_pairing_prompt("Please set audio output")

            else:
                if len(voice_message) > 1 and not voice_message.lower().startswith('debug'):
                    if self.DEBUG:
                        print("speaking: site_id '" + str(site_id) + "' is not relevant for this site, will publish to MQTT: " + str(voice_message))
                    self.mqtt_client.publish("hermes/voco/" + str(site_id) + "/speak",json.dumps({"message":voice_message,"intent":intent}))

            if self.DEBUG:
                print("")

        except Exception as ex:
            if self.DEBUG:
                print("Error really speaking: " + str(ex))


    def speak_welcome_message(self):
        if self.still_busy_booting:
            self.still_busy_booting = False
            first_message = ""

            try:
                if self.persistent_data['is_satellite']:
                    first_message = "Hello, I am a satellite. "
                    if self.missing_microphone:
                        first_message += " The microphone seems to be disconnected. "

                else:
                    if self.persistent_data['listening']:
                        if self.missing_microphone:
                            first_message = "Hello. The microphone seems to be disconnected. "
                        else:
                            first_message = "Hello. I am listening. "
                    else:
                        first_message =  "Hello. Listening is disabled. "

                if self.first_run:
                    if self.missing_microphone:
                        first_message += " Once you connect a microphone you can ask me something by saying. Hey Snips. "
                    else:
                        first_message += " If you would like to ask me something, start by saying. Hey Snips. "

                # Don't wake anyone up if the controller restarts at night
                if is_night(time.localtime().tm_hour):
                    if self.DEBUG:
                        print("speak_welcome_message: it's night, so not saying: " + str(first_message))
                else:
                    self.speak(first_message,intent={'siteId':self.persistent_data['site_id']})

            except Exception as ex:
                if self.DEBUG:
                    print("Error saying hello: " + str(ex))

            self.still_busy_booting = False

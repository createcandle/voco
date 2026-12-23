"""The AI assistant (llama.cpp)."""


import re
import html
import json
import time
import signal
import threading
import subprocess

from .util import get_env
from .llm_models import ASSISTANT_SYSTEM_PROMPT


class AssistantMixin:
    """The AI assistant (llama.cpp)."""


    # Called by the 'Ask question' property
    # TODO: unfinished. It only plays the listening sound, it doesn't start listening.
    def ask_a_question(self):
        if self.DEBUG:
            print("in ask_a_question")
        self.play_sound("start_of_input")


    def stop_ai_assistant(self):
        if self.DEBUG:
            print("in stop_ai_assistant")

        try:
            if self.llm_assistant_process != None and self.llm_assistant_process.poll() == None:
                if self.DEBUG:
                    print("stop_ai_assistant: self.llm_assistant_process.pid: " + str(self.llm_assistant_process.pid))

                self.llm_assistant_process.terminate()
                try:
                    self.llm_assistant_process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    if self.DEBUG:
                        print("stop_ai_assistant: resorting to .kill to stop the assistant process")
                    self.llm_assistant_process.kill()
                    self.llm_assistant_process.wait(timeout=3)
            else:
                if self.DEBUG:
                    print("stop_ai_assistant: process already stopped?")

            with open(self.llm_assistant_output_file_path, "w") as myfile:
                myfile.write("")

            self.llm_assistant_process = None
            self.llm_assistant_started = False
            self.llm_assistant_countdown = 0
            self.llm_assistant_response_count = 0

            time.sleep(1)

        except Exception as ex:
            if self.DEBUG:
                print("caught error in stop_ai_assistant: ", ex)


    def start_ai_assistant(self):
        if self.DEBUG:
            print("\nin start_ai_assistant.  model: ", str(self.persistent_data['llm_assistant_model']))

        try:
            if self.llm_assistant_process != None:
                if self.DEBUG:
                    print("start_ai_assistant: calling stop_ai_assistant first")
                self.stop_ai_assistant()

            if str(self.persistent_data['llm_assistant_model']) == 'voco':
                if self.DEBUG:
                    print("llm_assistant_model is set to voco, so not starting AI assistant")
                self.llm_assistant_started = False
                return

            self.llm_assistant_not_enough_memory = False
            self.check_available_memory()

            if self.llm_enabled and self.llm_assistant_enabled:
                if self.free_memory > max(self.llm_assistant_minimal_memory, self.get_assistant_model_details().get('memory', 0)):
                    if self.llm_models['assistant']['active'] == None:
                        if self.DEBUG:
                            print("\nError, start_ai_assistant: active assistant model was set to None, cannot start assistant\n")
                        self.llm_assistant_not_enough_memory = self.get_assistant_model_details().get('possible') == False
                        return

                    assistant_command = self.get_assistant_command()

                    my_env = get_env()

                    if self.DEBUG:
                        print("\n--- - - +\nstart_ai_assistant: LLM assistant_command: " + str(assistant_command))

                    # Everything the assistant says ends up in the output file. Because it is opened in append mode the file can be emptied before each new question.
                    with open(self.llm_assistant_output_file_path, "w") as output_file:
                        output_file.write("")
                    with open(self.llm_assistant_output_file_path, "a") as output_file:
                        self.llm_assistant_process = subprocess.Popen(assistant_command, env=my_env, cwd=self.data_dir_path, stdin=subprocess.PIPE, stdout=output_file, stderr=subprocess.DEVNULL, text=True, bufsize=1)

                    self.llm_assistant_running_model = self.llm_models['assistant']['active']
                    self.last_assistant_output_change_time = time.time()
                    time.sleep(.1)

                    if self.llm_assistant_process.poll() == None:
                        if self.DEBUG:
                            print("\n\n\n[OK]\nLLM Assistant process started succesfully\n\n\n")
                        self.llm_assistant_started = True
                        self.check_if_this_is_the_fastest_controller()
                    else:
                        if self.DEBUG:
                            print("\n\n\nLLM Assistant process immediately crashed! return code: " + str(self.llm_assistant_process.returncode) + "\n\n\n")
                        self.llm_assistant_started = False

                else:
                    if self.DEBUG:
                        print("\nWARNING, not enough memory to start Assistant\n")
                    self.llm_assistant_not_enough_memory = True

            else:
                if self.DEBUG:
                    print("LLM or Assistant not enabled\n")

        except Exception as ex:
            print("caught error in start_ai_assistant: ", ex)


    # The details from the list of models about the selected model
    def get_assistant_model_details(self):
        for details in self.llm_models['assistant']['list'].values():
            if details['model'] == str(self.persistent_data['llm_assistant_model']):
                return details
        return {}


    # Llama.cpp places the text in the format that the model was trained on. That format is stored inside the model file.
    def get_assistant_model_options(self, context_size, maximum_length, threads):
        details = self.get_assistant_model_details()

        options = [
            str(self.llm_assistant_binary_path),
            "-m", str(self.llm_models['assistant']['active']),
            "--conversation",
            "--jinja",
            "--ctx_size", str(context_size),
            "--batch_size", "256",
            "--temp", str(self.llm_assistant_temperature),
            "--top-k", "50",
            "--repeat_penalty", "1.05",
            "-n", str(maximum_length),
            "-t", str(threads),
            "--simple-io",
            "--no-display-prompt"
        ]
        if details.get('chat_template'):
            options += ["--chat-template", details['chat_template']]
        return options


    def get_assistant_command(self):
        command = self.get_assistant_model_options(self.llm_assistant_context_size, self.llm_assistant_words_to_generate, self.llm_assistant_threads)
        if self.get_assistant_model_details().get('system_prompt', True):
            command += ["--system-prompt", ASSISTANT_SYSTEM_PROMPT]
        return command


    # Returns the text that the assistant has generated so far, and whether it is done.
    # When the assistant is ready for the next question it prints "> " on a new line.
    def read_assistant_output(self):
        with open(str(self.llm_assistant_output_file_path), "r", encoding="utf-8", errors="ignore") as f:
            text = f.read()

        text = text.replace('\x00','')
        if text.startswith('\n> '): # was still loading when the question was asked
            text = text[3:]

        complete = text.endswith('\n> ')
        if complete:
            text = text[:-3]

        text = re.sub(r"<think>.*?(</think>|$)", "", text, flags=re.DOTALL)
        text = re.sub(r"\*\*|`|^\s*(#+|[*-])\s+", "", text, flags=re.MULTILINE) # remove markdown, as it can't be spoken
        text = re.sub(r"(?<!\w)\*(?=\S)|(?<=\S)\*(?!\w)", "", text) # *italics*

        # The real answer comes after the thinking
        thoughts, separator, answer = text.rpartition("</think>")
        text = answer.strip()
        if text == '' and complete:
            text = thoughts.replace("</think>","").strip()
        return text, complete and text != ''


    # Is the assistant ready for the next question?
    def assistant_is_waiting(self):
        with open(str(self.llm_assistant_output_file_path), "r", encoding="utf-8", errors="ignore") as f:
            return f.read().endswith('\n> ')


    # Splits the text into sentences. The last one is only included once it is certain that nothing will be added to it.
    def split_assistant_sentences(self, text, complete=False):
        parts = re.split(r"(?<!\b\d\.)(?<=[.?!:])\s+|\n+", text) # keeps the "1." of a numbered list together with the text behind it
        if not complete:
            parts = parts[:-1]
        return [part.strip() for part in parts if len(part.strip()) > 1 or (complete and len(parts) == 1)]


    # Stops the assistant from generating more text, without having to load the model again. Otherwise the rest of the answer would end up in the next one.
    def interrupt_assistant_output(self):
        try:
            if self.assistant_is_waiting():
                return # Interrupting it now would make it quit

            if self.llm_assistant_process != None and self.llm_assistant_process.poll() == None:
                self.llm_assistant_process.send_signal(signal.SIGINT)
                time.sleep(.5)
                if self.llm_assistant_process.poll() != None:
                    self.restart_llm_servers = True
        except Exception as ex:
            print("Error, could not interrupt the assistant: " + str(ex))


    # TODO: this should (also) run earlier
    def check_if_message_is_for_assistant(self, message):
        if self.DEBUG:
            print("in check_if_message_is_for_assistant. message: " + str(message))
        if self.check_if_message_is_for_actuators(message):
            return False

        if self.DEBUG:
            print("no indication that this command is about the devices")
        return True


    def check_if_message_is_for_actuators(self, message):
        if self.DEBUG:
            print("in check_if_message_is_for_actuators. message: " + str(message))
        message = message.strip().lower()

        words = [word.strip('.,!') for word in message.split()]
        if len(words) == 0:
            return False

        # Whole words only: "how far away is the moon" does not end with the word "on"
        if words[0] in self.llm_assistant_first_words_to_avoid:
            if self.DEBUG:
                print("first word strongly suggests a device centric command: " + str(words[0]))
            return True

        if words[-1] in self.llm_assistant_last_words_to_avoid:
            if self.DEBUG:
                print("last word strongly suggests a device centric command: " + str(words[-1]))
            return True

        for i, word in enumerate(words):
            if self.DEBUG:
                print("word: ", i, word)
            if word in self.llm_assistant_signal1_words_to_avoid and ((i + 1 < len(words) and words[i+1] in self.llm_assistant_signal2_words_to_avoid) or words[-1] in self.llm_assistant_signal2_words_to_avoid):
                # e.g. "switch on X" or "switch X on"
                if self.DEBUG:
                    print("signal word and the one after that strongly suggest a device centric actuation command: " + str(word))
                return True

        if self.DEBUG:
            print("no hints detected that this command is for actuators")
        return False


    # CLI version seems to be much faster
    def ask_ai_assistant(self,voice_message=None,intent=None):
        if self.DEBUG:
            print("in ask_ai_assistant. voice_message: " + str(voice_message))
        self.try_again_via_stt = False
        self.try_again_via_assistant = False

        try:
            if voice_message == None:
                if self.DEBUG:
                    print(" - ask_ai_assistant: voice message was None. Aborting")
                    self.speak("debug: ask assistant received empty voice message", intent)
                return

            if len(str(voice_message)) < 4 and str(voice_message).lower() != 'why?' and str(voice_message).lower() != 'how?':
                if self.DEBUG:
                    print(" - ask_ai_assistant: voice message was very short. Aborting.  Voice message: " + str(voice_message))
                    self.speak("debug: ask assistant received very short voice message", intent)
                else:
                    self.speak("Could you be more specific?", intent)
                return

            # Another controller may have the only assistant, or a faster one
            assistant_controller_id = self.find_assistant_controller()
            if assistant_controller_id != None and assistant_controller_id != self.persistent_data['site_id']:
                mqtt_path = "hermes/voco/" + str(assistant_controller_id) + '/do_assistant'
                if self.DEBUG:
                    print(" - ask_ai_assistant: passing LLM Assistant voice command to another controller.  mqtt_path: " + str(mqtt_path))
                self.mqtt_client.publish(mqtt_path, json.dumps({'siteId':str(self.persistent_data['site_id']), 'text':str(voice_message), 'origin':(intent or {}).get('origin') or 'voice'}) )

            elif self.llm_assistant_started and self.llm_assistant_process != None and voice_message != None and len(voice_message) > 4:
                if self.llm_assistant_process.poll() != None:
                    if self.DEBUG:
                        print("\nERROR: ask_ai_assistant: self.llm_assistant_process has died? Setting self.restart_llm_servers to True")
                    self.restart_llm_servers = True
                    time.sleep(2)
                if self.DEBUG:
                    print(" - ask_ai_assistant: passing voice command to locally running LLM Assistant: " + str(voice_message))
                self.start_asking_ai_assistant(voice_message,intent)

            else:
                if self.DEBUG:
                    print("\n\nask_ai_assistant: DEAD END - cannot send voice message to an assistant\n\n")
                self.speak("Sorry, I don't understand. ", intent)
        except Exception as ex:
            if self.DEBUG:
                print("Caught error in ask_ai_assistant: " + str(ex))


    # An answer takes a while, and would otherwise block the MQTT client. That would also stop the answer from being sent to another controller.
    def start_asking_ai_assistant(self, voice_message, intent=None):
        if intent != None:
            intent = dict(intent)
        assistant_thread = threading.Thread(target=self.really_ask_ai_assistant, args=(voice_message, intent,))
        assistant_thread.daemon = True
        assistant_thread.start()


    def really_ask_ai_assistant(self,voice_message,intent=None):
        if self.DEBUG:
            print("\n\n\n*\n**\n***\n\nin really_ask_ai_assistant. \n - voice_message: " + str(voice_message))
            print(" - intent: " + str(intent))

        if intent == None:
            intent = {'siteId':self.persistent_data['site_id'], 'origin':'voice'}

        origin = 'voice'
        if intent != None and 'origin' in intent: # and intent['origin'] == 'voice':
            origin = intent['origin']

        if self.llm_assistant_countdown > 0 and self.last_assistant_output_change_time > time.time() - 5:
            if self.DEBUG:
                print("\n\nASSISTANT IS ALREADY BUSY. ABORTING. self.llm_assistant_countdown: " + str(self.llm_assistant_countdown) + " \n\n")

            if origin != 'voice':
                self.speak("Sorry, the assistant is busy. ",intent)
            elif self.DEBUG:
                self.speak("Debug: the assistant is busy. ",intent)
            return

        voice_message = voice_message.strip()
        original_voice_message = voice_message
        lowercase_voice_message = voice_message.lower()
        self.llm_assistant_countdown = 0

        if self.check_if_message_is_for_assistant(voice_message):
            if voice_message == 'Hello, I am listening.':
                if self.DEBUG:
                    print("heard 'Hello, I am listening', aborting parsing by Assistant.")
                return

            if not voice_message.endswith('?') and (
                                lowercase_voice_message.startswith('who ')
                                or lowercase_voice_message.startswith('what ')
                                or lowercase_voice_message.startswith('where ')
                                or lowercase_voice_message.startswith('how ')
                                or lowercase_voice_message.startswith('can ')
                                ):
                if voice_message.endswith('.') or voice_message.endswith("!"):
                    voice_message = voice_message[:-1]
                voice_message = voice_message + "?"
                if self.DEBUG:
                    print("really_ask_ai_assistant: added question mark to voice message: " + str(voice_message))

            display = False
            display_test = voice_message.lower()
            display_output = ''
            if ' show me ' in display_test or display_test.startswith('show ') or display_test.startswith('show us ') or display_test.startswith('please show ') or display_test.startswith('can you show ') or display_test.startswith('display ') or display_test.startswith('please display ') or display_test.startswith('can you display ') or display_test.startswith('can you please display '):
                if self.DEBUG:
                    print("\n\nDISPLAY\nTHE ASSISTANT OUTPUT SHOULD BE SHOWN ON A DISPLAY\n")
                display = True
                if origin == 'voice':
                    old_intent = intent.copy()
                    self.speak('OK, I will show you on a display',old_intent)
                origin = 'text'
                intent['origin'] = 'text'
                display_output = '<span class="extension-voco-display-text-query">' + html.escape(str(original_voice_message)) + '</span>'

            # Each line would be seen as a separate question. A slash or backslash at the end has a special meaning for llama.cpp.
            voice_message = ' '.join(voice_message.split()).rstrip('/\\')

            if self.DEBUG:
                print("really_ask_ai_assistant: to stdin: " + str(voice_message))

            if self.llm_assistant_process == None:
                if self.DEBUG:
                    print("self.llm_assistant_process is still None")

            if self.llm_assistant_process != None: # and self.llm_assistant_process.poll() == None:
                try:
                    if self.llm_assistant_process.poll() == None:
                        if self.DEBUG:
                            print("OK, self.llm_assistant_process is still running")
                    else:
                        if self.DEBUG:
                             print("\n\nYikes, the llm_assistant_process exists, but has died\n\n")

                except Exception as ex:
                    print("caught error checking if the llm_assistant_process has died: ", ex)

                # Once the model has been loaded it prints "> " for the first time
                model_loaded = self.llm_assistant_response_count > 0 or self.assistant_is_waiting()

                if self.DEBUG:
                    print("CLEARING ASSISTANT_OUTPUT.TXT")
                with open(str(self.llm_assistant_output_file_path), "w") as myfile:
                    myfile.write("")

                if self.llm_assistant_process.poll() == None:
                    if self.DEBUG:
                        print("\n⏰\nSTOPWATCH: + " + str(time.time() - self.llm_stt_stopwatch) + ', ' + str(time.time() - self.llm_stt_stopwatch_start))
                    self.llm_stt_stopwatch = time.time()

                    if self.DEBUG:
                        print("\nWRITING \nWRITING \nWRITING TO ASSISTANT:\n" + str(voice_message))

                    self.llm_assistant_process.stdin.write(voice_message)
                    self.llm_assistant_process.stdin.write('\n')
                    self.llm_assistant_process.stdin.flush()
                    if self.DEBUG:
                        print("")

                    self.llm_assistant_response_count += 1

                    self.got_assistant_output = False
                    spoken_sentences = []
                    previous_output = ''
                    complete = False
                    already_tried_again = False
                    may_think = self.get_assistant_model_details().get('may_think', False)

                    if self.DEBUG:
                        print("STARTING ASSISTANT RESPONSE WAIT COUNTDOWN")
                    self.last_assistant_output_change_time = time.time()
                    for self.llm_assistant_countdown in range(120, 1,-1):
                        time.sleep(.2)

                        try:
                            now_stamp = time.time()
                            # If the user interupts, stop speaking.
                            if now_stamp - self.last_time_stop_spoken < 4:
                                if self.DEBUG:
                                    print("ABORTING SPEAKING ASSISTANT OUTPUT, user interupted the process")
                                break

                            if self.llm_assistant_process == None or self.llm_assistant_process.poll() != None:
                                if self.DEBUG:
                                    print("The assistant process stopped while answering")
                                self.restart_llm_servers = True
                                break

                            output, complete = self.read_assistant_output()

                            # Very rarely a model gives an empty answer
                            if output == '' and model_loaded and self.assistant_is_waiting():
                                if already_tried_again:
                                    complete = True
                                    self.speak("Sorry, I don't know.", intent)
                                    break
                                already_tried_again = True
                                with open(str(self.llm_assistant_output_file_path), "w") as myfile:
                                    myfile.write("")
                                self.llm_assistant_process.stdin.write(voice_message + '\n')
                                self.llm_assistant_process.stdin.flush()
                                continue

                            if output == previous_output and not complete:
                                if self.got_assistant_output and self.last_assistant_output_change_time + self.llm_assistant_maximum_no_new_output_duration < now_stamp:
                                    if self.DEBUG:
                                        print("The assistant was speaking, but hasn't said anything new for a while. Breaking.")
                                    break
                                continue

                            previous_output = output
                            self.last_assistant_output_change_time = now_stamp
                            self.got_assistant_output = True
                            self.assistant_loop_counter = 0
                            if self.DEBUG:
                                print("assistant output. ⏰ stopwatch: " + str(now_stamp - self.llm_stt_stopwatch_start) + "\n+ + + + + +\n" + str(output) + "\n+ + + + + +\n")

                            if may_think and not complete:
                                continue

                            sentences = self.split_assistant_sentences(output, complete)

                            # generate HTML to show in an overlay
                            if display:
                                self.info_to_show = display_output + ''.join(['<span class="extension-voco-display-text-sentence">' + html.escape(sentence) + ' </span>' for sentence in sentences])

                            # Each sentence is spoken as soon as it is finished
                            for sentence in sentences:
                                if sentence not in spoken_sentences:
                                    if self.DEBUG:
                                        print("SPEAKING NEW SENTENCE: " + str(sentence))
                                    spoken_sentences.append(sentence)
                                    self.speak(sentence, intent)

                            if complete:
                                self.llm_assistant_countdown = 0
                                if self.DEBUG:
                                    print("ASSISTANT IS DONE! command origin: " + str(origin) + ", intent: " + str(intent))

                                if self.llm_assistant_continue_conversations and origin == 'voice' and self.llm_wakeword_started and 'siteId' in intent and intent['siteId'] == self.persistent_data['site_id']:
                                    if self.DEBUG:
                                        print("setting self.llm_assistant_continue_conversation to True")
                                    self.llm_assistant_continue_conversation = 2

                                break

                        except Exception as ex:
                            if self.DEBUG:
                                print("Caught error in ask_ai_assistant: " + str(ex))

                    self.interrupt_assistant_output()

                else:
                    if self.DEBUG:
                        print("really_ask_ai_assistant: YIKES, the assistant has already stopped")

        else:
            if self.DEBUG:
                print("really_ask_ai_assistant: almost computed/sent a message to assistant that is more likely to be a device command: " + str(original_voice_message))
            if origin != 'voice':
                self.speak("Sorry, I don't understand. ",intent)
            self.llm_assistant_continue_conversation = 0

        self.llm_assistant_countdown = 0

        with open(self.llm_assistant_output_file_path, "w") as myfile:
            myfile.write("")

        if self.DEBUG:
            print("\n\nEND OF ASK_AI_ASSISTANT\n\n\n\n")


    # TODO: A summarization function? Does anything use this? The playground function became papeg.ai I guess
    # TODO: this has to be changed, since it makes no sense to start the assistant a second time.
    def llm_generate_text(self,prompt,action='generate'):
        if self.DEBUG:
            print("in llm_generate_text.")
            print(" - prompt: " + str(prompt))
            print(" - will write to file: " + str(self.llm_generated_text_file_path))

        if self.llm_busy_generating:
            if self.DEBUG:
                print(" -  was already busy generating a text. Aborting.")
            return

        if action == 'stop':
            self.stop_ai_assistant()
            return

        if len(str(prompt)) <= 10:
            if self.DEBUG:
                print("llm_generate_text: provided prompt not long enough: ", prompt)
            return

        self.check_available_memory()
        if self.free_memory < 1500 or self.llm_models['assistant']['active'] == None:
            self.llm_generated_text = "Not enough free memory, sorry."
            if self.llm_models['assistant']['active'] == None:
                self.llm_generated_text = "Please select an AI assistant model first."
            with open(self.llm_generated_text_file_path, "w") as myfile:
                myfile.write(self.llm_generated_text)
            return

        self.llm_busy_generating = True
        try:
            if action == 'summarize':
                prompt = 'Please summarize the following text: \n\n"""\n' + str(prompt) + '\n"""\n\nSummary:\n'

            generate_text_command = self.get_assistant_model_options(4096, 512, 3) + ["--single-turn", "-p", str(prompt)]
            if self.DEBUG:
                print("generate_text_command: " + str(generate_text_command))

            # The API handler reads the file while it's being generated
            with open(self.llm_generated_text_file_path, "w") as output_file:
                subprocess.run(generate_text_command, stdin=subprocess.DEVNULL, stdout=output_file, stderr=subprocess.DEVNULL, timeout=300)

            with open(self.llm_generated_text_file_path, "r") as output_file:
                self.llm_generated_text = output_file.read().replace('[end of text]','').strip()

        except Exception as ex:
            print("Caught exception in llm_generate_text: " + str(ex))

        finally:
            self.llm_busy_generating = False

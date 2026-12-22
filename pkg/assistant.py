"""The AI assistant (llama.cpp)."""


import os
import re
import json
import time
import subprocess

from .util import get_env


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
                if self.free_memory > self.llm_assistant_minimal_memory:
                    if self.llm_models['assistant']['active'] == None:
                        if self.DEBUG:
                            print("\nError, start_ai_assistant: active assistant model was set to None, cannot start assistant\n")
                        return

                    if str(self.persistent_data['llm_assistant_model']) == 'ggml-model-i2_s.gguf':
                        assistant_command = self.get_bitnet_command()
                    else:
                        assistant_command = self.get_assistant_command()

                    if assistant_command == None:
                        self.llm_assistant_started = False
                        return

                    my_env = get_env()
                    my_env["LD_LIBRARY_PATH"] = str(self.llm_assistant_addon_dir_path)

                    if self.DEBUG:
                        print("\n--- - - +\nstart_ai_assistant: LLM assistant_command: " + str(assistant_command))

                    # Everything the assistant says ends up in the output file. Because it is opened in append mode the file can be emptied before each new question.
                    with open(self.llm_assistant_output_file_path, "w") as output_file:
                        output_file.write("")
                    with open(self.llm_assistant_output_file_path, "a") as output_file:
                        self.llm_assistant_process = subprocess.Popen(assistant_command, env=my_env, cwd=self.data_dir_path, stdin=subprocess.PIPE, stdout=output_file, stderr=subprocess.DEVNULL, text=True, bufsize=1)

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


    # BitNet models need a special version of llama.cpp
    def get_bitnet_command(self):
        return [
            str(self.llm_assistant_bitnet_binary_path),
            '-m', str(self.llm_models['assistant']['active']),
            '-n', '128',
            '-t', str(self.llm_assistant_threads),
            '-p', 'You are a helpful assistant.',
            '-ngl', '0',
            '-c', '2048',
            '--temp', '0.8',
            '-b', '1',
            '-cnv'
        ]


    def get_assistant_command(self):
        protocol = self.get_assistant_protocol()
        if self.DEBUG:
            print("get_assistant_command: protocol: ", protocol)

        assistant_prompt = protocol['system'].replace("{system_prompt}", protocol['system_prompt'])
        assistant_prompt = assistant_prompt.replace("{reverse_prompt}", protocol['reverse_prompt'])

        return [
            str(self.llm_assistant_binary_path),
            "-m", str(self.llm_models['assistant']['active']),
            "-p", self.fill_in_names(assistant_prompt, protocol),
            "--interactive",
            "--interactive-first",
            "--batch_size", "256",
            "--ctx_size", str(self.llm_assistant_context_size),
            "--repeat_penalty", "1.1",
            "-n", str(self.llm_assistant_words_to_generate * 2),
            "--keep", "-1", # keep all tokens from the initial prompt
            "--temp", str(self.llm_assistant_temperature),
            "--mirostat", "2",
            "--in-prefix", self.fill_in_names(protocol['in_prefix'], protocol),
            "--in-suffix", self.fill_in_names(protocol['in_suffix'], protocol),
            "--reverse-prompt", self.fill_in_names(protocol['reverse_prompt'], protocol),
            "-t", str(self.llm_assistant_threads)
        ]


    # The protocol describes how the conversation should be formatted. Different models are trained on different formats.
    def get_assistant_protocol(self):
        if str(self.persistent_data['llm_assistant_protocol']) not in self.llm_assistant_protocols:
            if self.DEBUG:
                print("ERROR, that protocol is not available. Setting to basic instead: " + str(self.persistent_data['llm_assistant_protocol']))
            self.persistent_data['llm_assistant_protocol'] = 'basic'
            self.save_to_persistent_data = True

        return self.llm_assistant_protocols[ str(self.persistent_data['llm_assistant_protocol']) ]


    def fill_in_names(self, text, protocol):
        return text.replace("{user_name}", protocol['user_name']).replace("{assistant_name}", protocol['assistant_name']).replace('\\n','\n')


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

        for first_word in self.llm_assistant_first_words_to_avoid:
            if message.startswith(first_word):
                if self.DEBUG:
                    print("first word strongly suggests a device centric command: " + str(first_word))
                return True

        for last_word in self.llm_assistant_last_words_to_avoid:
            if message.endswith(last_word):
                if self.DEBUG:
                    print("last word strongly suggests a device centric command: " + str(last_word))
                return True

        words = message.split()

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

            # If there is a faster controller, let it handle the query
            if self.mqtt_client != None and self.mqtt_connected and self.fastest_controller_id != None and self.fastest_controller_id != self.persistent_data['site_id'] and self.fastest_controller_last_ping_time + 60 > time.time():
                mqtt_path = "hermes/voco/" + str(self.fastest_controller_id) + '/do_assistant'
                if self.DEBUG:
                    print(" - ask_ai_assistant: passing LLM Assistant voice command to fastest controller.  mqtt_path: " + str(mqtt_path))
                self.mqtt_client.publish(mqtt_path, json.dumps({'siteId':str(self.persistent_data['site_id']), 'text':str(voice_message)}) )

            elif self.llm_assistant_started and self.llm_assistant_process != None and voice_message != None and len(voice_message) > 4:
                if self.llm_assistant_process.poll() != None:
                    if self.DEBUG:
                        print("\nERROR: ask_ai_assistant: self.llm_assistant_process has died? Setting self.restart_llm_servers to True")
                    self.restart_llm_servers = True
                    time.sleep(2)
                if self.DEBUG:
                    print(" - ask_ai_assistant: passing voice command to locally running LLM Assistant: " + str(voice_message))
                self.really_ask_ai_assistant(voice_message,intent=intent)

            else:
                if self.DEBUG:
                    print("\n\nask_ai_assistant: DEAD END - cannot send voice message to an assistant\n\n")
                    self.speak("debug: assistant dead end", intent)
        except Exception as ex:
            if self.DEBUG:
                print("Caught error in ask_ai_assistant: " + str(ex))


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
                display_output = '<span class="extension-voco-display-text-query">' + str(original_voice_message) + '</span>'

            protocol = self.get_assistant_protocol()
            if self.DEBUG:
                print("really_ask_ai_assistant: protocol: " + str(protocol))

            # The parts that llama.cpp places around the actual response
            reverse_prompt = self.fill_in_names(protocol['reverse_prompt'], protocol).strip()
            in_suffix = self.fill_in_names(protocol['in_suffix'], protocol).strip()

            voice_message = protocol['user'].replace('{user_message}', voice_message)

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

                if self.DEBUG:
                    print("CLEARING ASSISTANT_OUTPUT.TXT")
                with open(str(self.llm_assistant_output_file_path), "w") as myfile:
                    myfile.write("")

                if os.path.exists(str(self.llm_assistant_output_file_path)):
                    self.last_assistant_output_change_time = os.stat(str(self.llm_assistant_output_file_path)).st_mtime
                if self.DEBUG:
                    print("self.last_assistant_output_change_time: " + str(self.last_assistant_output_change_time))

                if self.llm_assistant_process.poll() == None:
                    if self.DEBUG:
                        print("\n⏰\nSTOPWATCH: + " + str(time.time() - self.llm_stt_stopwatch) + ', ' + str(time.time() - self.llm_stt_stopwatch_start))
                    self.llm_stt_stopwatch = time.time()

                    if self.DEBUG:
                        print("\nWRITING \nWRITING \nWRITING TO ASSISTANT:\n" + str(voice_message))

                    if self.persistent_data['llm_assistant_model'] == 'ggml-model-i2_s.gguf':    #.lower().startswith('bitnet'):
                        self.llm_assistant_process.stdin.write(original_voice_message)
                    else:
                        self.llm_assistant_process.stdin.write(voice_message)
                    self.llm_assistant_process.stdin.write('\n')
                    self.llm_assistant_process.stdin.flush()
                    if self.DEBUG:
                        print("")

                    self.llm_assistant_response_count += 1

                    self.got_assistant_output = False
                    already_sent_sentences = []
                    repeated_the_question = False

                    if self.DEBUG:
                        print("STARTING ASSISTANT RESPONSE WAIT COUNTDOWN")
                    self.last_assistant_output_change_time = os.stat(str(self.llm_assistant_output_file_path)).st_mtime
                    for self.llm_assistant_countdown in range(120, 1,-1):
                        if self.DEBUG:
                            print(self.llm_assistant_countdown)
                        time.sleep(.2)

                        try:
                            now_stamp = time.time()
                            # If the user interupts, stop speaking.
                            if now_stamp - self.last_time_stop_spoken < 4:
                                if self.DEBUG:
                                    print("ABORTING SPEAKING ASSISTANT OUTPUT, user interupted the process")
                                break

                            if self.got_assistant_output and self.last_assistant_output_change_time + self.llm_assistant_maximum_no_new_output_duration < now_stamp:
                                if self.DEBUG:
                                    print("The assistant was speaking, but hasn't said anything new for a while. Breaking.")
                                break

                            stamp = os.stat(str(self.llm_assistant_output_file_path)).st_mtime
                            if stamp != self.last_assistant_output_change_time:
                                self.last_assistant_output_change_time = stamp
                                if self.DEBUG:
                                    print("OUTPUT FILE CHANGED (" + str(self.llm_assistant_output_file_path) + ")")
                                if repeated_the_question == False:
                                    if self.DEBUG:
                                        print("ignoring first output from assistant, since it's likely a repeat of the user's question.")
                                    repeated_the_question = True
                                else:
                                    self.got_assistant_output = True
                                self.assistant_loop_counter = 0
                                if self.DEBUG:
                                    print("\n\nstamp changed. ⏰ stopwatch:" + str(time.time() - self.llm_stt_stopwatch_start))

                                with open(str(self.llm_assistant_output_file_path), "r") as f:
                                    full = f.read() #lines()
                                    full = full.strip()

                                    if self.DEBUG:
                                        print("full:\n+ + + + + +\n" + str(full))
                                        print("+ + + + + +\n")

                                    if '\n\n' in full:
                                        if self.DEBUG:
                                            print("spotted two consecutive newlines in a row in full STT output")

                                    if reverse_prompt != '' and full.startswith(reverse_prompt):
                                        full = full[len(reverse_prompt):]
                                        if self.DEBUG:
                                            print("WARNING, Stripped reverse_prompt ('" + str(reverse_prompt) + "') from beginning of full:\n" + str(full))

                                        if voice_message in full:
                                            if self.DEBUG:
                                                print("WARNING, ALSO SPOTTED THE QUERY IN THE ASSISTANT'S OUTPUT. Removing it.")
                                            full = full.replace(voice_message,'')
                                        elif voice_message.lower() in full:
                                            if self.DEBUG:
                                                print("WARNING, ALSO SPOTTED THE LOWERCASE QUERY IN THE ASSISTANT'S OUTPUT. Removing it.")
                                            full = full.replace(voice_message.lower(),'')

                                    # Once the assistant is done talking the output ends with the reverse prompt
                                    response_complete = reverse_prompt in full

                                    if len(full) > 20:
                                        if len(reverse_prompt) > 4:
                                            message_reverse_prompt_index = full.rfind(reverse_prompt)
                                            if message_reverse_prompt_index > len(full) - 15:
                                                if self.DEBUG:
                                                    print("warning, removing reverse_prompt from end of assistant response at message_reverse_prompt_index: ", message_reverse_prompt_index, reverse_prompt, full)
                                                full = full[:message_reverse_prompt_index]

                                        message_researcher_index = full.lower().rfind('researcher')
                                        if message_researcher_index > len(full) - 15:
                                            if self.DEBUG:
                                                print("warning, removing 'researcher' from end of assistant response at message_researcher_index: ", message_researcher_index, full)
                                            full = full[:message_researcher_index]

                                    full = full.strip()

                                    if full.startswith(voice_message):
                                        full = full.removeprefix(voice_message)

                                    if len(voice_message) > 20:
                                        full = full.replace(voice_message,'')

                                    if full.startswith("The following is a conversation between"):
                                        if self.DEBUG:
                                            print("Error, the assistant started outputting the system prompt.")
                                        if origin != 'voice':
                                            self.last_text_response.append('[!] Sorry, AI Assistant went off script. Restarting it.')
                                        self.force_reset_assistant()
                                        return

                                    if len(in_suffix) > 1 and full.startswith(in_suffix):
                                        full = full[len(in_suffix):] #.split(in_suffix)[1]
                                        if self.DEBUG2:
                                            print("Stripped in_suffix (" + str(in_suffix) + ") from beginning of full:\n" + str(full))

                                    elif len(in_suffix) > 1 and in_suffix in full:
                                        if self.DEBUG:
                                            print("warning, in_suffix (" + str(in_suffix) + ") was spotted in full assistant output, but not at the beginning (where it should be)")
                                        # sometimes the assistant halucinates another question by the user
                                        before_assistant = full.split(in_suffix)[0]
                                        if len(original_voice_message) > 1 and len(before_assistant) > 3 and len(before_assistant) > len(in_suffix) and not str(original_voice_message[:-1]) in before_assistant:
                                            if self.DEBUG:
                                                print("\nWARNING, the assistant might be halucinating a conversation?\n - before_assistant:" + str(before_assistant) + "\n")
                                                print(" - original_voice_message not in before_assistant: " + str(original_voice_message[:-1]))
                                            self.speak("Sorry, the AI assistant was hallucinating. It's restarting.", intent)
                                            self.force_reset_assistant()
                                            return

                                        chars_to_remove = full.index(in_suffix) + len(in_suffix)
                                        full = full[chars_to_remove:] #.split(in_suffix)[1]
                                        if self.DEBUG:
                                            print("Split full to only use the part after in suffix ()" + str(in_suffix) + "). Full:\n" + str(full))

                                    if "is a language model trained on the sum of human knowledge." in full:
                                        if self.DEBUG:
                                            print("\nWARNING, the assistant might be going off the rails\n" + str(full) + "\n")
                                        self.speak("Sorry, the AI assistant was hallucinating. It's restarting.", intent)

                                        self.force_reset_assistant()
                                        return

                                    # On a fast controller allow output to be split up earlier, by comma, before the first sentence has been fully generated.
                                    if ((origin == 'voice' and '.' in full or ', ' in full or '?' in full or '!' in full or ':' in full and self.controller_pi_version > 4) or
                                        (origin != 'voice' and '.' in full or '?' in full or '!' in full or ':' in full)):
                                        if self.DEBUG:
                                            print("BINGO!\nIt seems the response will have more than one sentence. In theory the first sentence could already be sent to the speak_thread")

                                        if display or (origin == 'voice' and self.controller_pi_version < 5) or self.llm_assistant_do_not_split_on_comma:
                                            pre_lines = re.split(r"([.?!:]+)", full)
                                        else:
                                            pre_lines = re.split(r"(,\s|[.?!:]+)", full)

                                        if self.DEBUG:
                                            print("pre_lines: " + str(pre_lines))

                                        if pre_lines[0] == '':
                                            if self.DEBUG:
                                                print("removed first pre_lines item that was an empty string ")
                                            del pre_lines[0]

                                        if pre_lines[-1] == '':
                                            if self.DEBUG:
                                                print("removed last pre_lines item that was an empty string ")
                                            del pre_lines[-1]

                                        # generate HTML to show in an overlay
                                        if display:
                                            if self.DEBUG2:
                                                print("generating display HTML")
                                            new_info_to_show = display_output
                                            display_line_nr = 0
                                            previous_display_line_class = 'first'
                                            display_line_counter = 0
                                            for display_line in pre_lines:
                                                display_line_counter += 1
                                                if len(reverse_prompt) > 2 and (reverse_prompt in display_line or reverse_prompt[:-1] in display_line):
                                                    if display_line_nr == 0:
                                                        if self.DEBUG:
                                                            print("Error, first line of display text already contained the reverse prompt. Setting info_to_show to empty string.")
                                                        new_info_to_show = ''
                                                    break

                                                if in_suffix in display_line:
                                                    if self.DEBUG:
                                                        print("note: removing in_suffix from display_line: ->" + str(in_suffix) + "<-")
                                                    display_line = display_line.replace(in_suffix,'')

                                                display_line = display_line.lstrip()
                                                if display_line != '':
                                                    display_line_class = 'sentence'
                                                    if display_line == '.':
                                                        display_line_class = 'period'
                                                    elif display_line == ', ':
                                                        display_line_class = 'comma'
                                                    elif display_line == '?':
                                                        display_line_class = 'questionmark'
                                                    elif display_line == '!':
                                                        display_line_class = 'exclamationmark'
                                                    elif display_line == ':':
                                                        display_line_class = 'colon'
                                                    elif display_line.isdigit():
                                                        display_line_class = 'digit'

                                                    if len(pre_lines) > 5 and display_line_counter > len(pre_lines) - 4:
                                                        if display_line == 'Researcher':
                                                            continue
                                                        elif display_line == ':':
                                                            continue
                                                        elif display_line == '>':
                                                            continue

                                                    new_info_to_show += '<span class="extension-voco-display-text-' + str(display_line_class) + ' extension-voco-display-text-previous-' + str(previous_display_line_class) + '">' + str(display_line) + '</span>'
                                                    display_line_nr += 1
                                                    previous_display_line_class = display_line_class
                                            self.info_to_show = new_info_to_show

                                        lines = []
                                        for i in range(0,len(pre_lines),2):
                                            try:
                                                if len(pre_lines) > 1 and pre_lines[1] == ', ': # origin == 'voice' and
                                                    if len(pre_lines[0]) < 10 and len(pre_lines) < 4:
                                                        if self.DEBUG:
                                                            print("very first part of assistant response is very short and ends with a comma. Let's wait until the response it slightly longer to avoid a strange speech delay")
                                                        break

                                                if i+1 < len(pre_lines):
                                                    joined_line = str(pre_lines[i]).strip() + str(pre_lines[i+1])
                                                    joined_line = joined_line.lstrip()
                                                    if reverse_prompt in joined_line:
                                                        if self.DEBUG:
                                                            print(" - joined_line contained reverse prompt. Breaking: " + str(joined_line))
                                                        break

                                                    if in_suffix in joined_line:
                                                        if self.DEBUG:
                                                            print(" - WARNING, joined line contained suffix. Removing suffix from joined_line.")
                                                        joined_line = joined_line.replace(in_suffix,'')

                                                        if voice_message in joined_line:
                                                            if self.DEBUG:
                                                                print(" - WARNING, joined line also contained voice message")
                                                            joined_line = joined_line.replace(voice_message,'')

                                                    joined_line = joined_line.strip()

                                                    if joined_line == '':
                                                        if self.DEBUG:
                                                            print("joined line was whitled down to an empty string")
                                                    else:
                                                        if not joined_line.endswith(' '):
                                                            joined_line += ' '
                                                        if self.DEBUG:
                                                            print("joined_line: " + str(joined_line))

                                                        lines.append(joined_line)

                                                else:
                                                    if self.DEBUG:
                                                        print("\n[zzz]\nlast line didn't have an ending punctuation mark yet: " + str(pre_lines[i]))
                                                        print("")
                                            except Exception as ex:
                                                if self.DEBUG:
                                                    print("assistant: error concatenating lines: " + str(ex))

                                        line_count = len(lines)
                                        if self.DEBUG:
                                            print("lines count: " + str(line_count))

                                        if line_count != 0:
                                            if 'is not commonly used in English' in lines[0]:
                                                if origin == 'text':
                                                    self.last_text_response.append('[!] Sorry, AI Assistant was failing. Please try again.')
                                                self.llm_assistant_countdown = 0
                                                return

                                            line_index = 0
                                            for line in lines:
                                                line_index += 1
                                                line = line.strip()
                                                if self.DEBUG:
                                                    print(". line: " + str(line))
                                                if line_index <= line_count: # TODO: adding the equal sign here disabled the complex waiting system

                                                    if reverse_prompt in line:
                                                        if self.DEBUG:
                                                            print("\nSPOTTED REVERSE PROMPT IN LINE: " + str(reverse_prompt))
                                                        line = line.replace(reverse_prompt,'')
                                                        line = line.strip()

                                                    if len(line) > 1:
                                                        if line in already_sent_sentences:
                                                            pass
                                                        else:
                                                            if self.DEBUG:
                                                                print(str(line_index) + ". NEW LINE: " + str(line))
                                                            already_sent_sentences.append(line)
                                                            if self.DEBUG:
                                                                print("SPEAKING IT.\n - already_sent_sentences is now: " + str(already_sent_sentences))
                                                            self.speak(line,intent)
                                                    else:
                                                        if self.DEBUG:
                                                            print("line was too short: -->" + str(line) + "<--")

                                    if response_complete:
                                        self.llm_assistant_countdown = 0

                                        if self.DEBUG:
                                            print("REVERSE PROMPT IN OUTPUT")
                                            print("DONE!")
                                            print("command origin: " + str(origin))
                                            print("intent: " + str(intent))

                                        full = full.replace(reverse_prompt,'')
                                        full = full.strip()

                                        if full == "":
                                            if self.DEBUG:
                                                print("WARNING, The full assistant output boils down to an empty string")

                                        elif len(already_sent_sentences) == 0:
                                            # For example a very short answer, without a period at the end
                                            self.speak(full, intent)

                                        if full != "" and self.llm_assistant_continue_conversations and origin == 'voice' and self.llm_wakeword_started and 'siteId' in intent and intent['siteId'] == self.persistent_data['site_id']:
                                            if self.DEBUG:
                                                print("setting self.llm_assistant_continue_conversation to True")
                                            self.llm_assistant_continue_conversation = 2

                                        break

                        except Exception as ex:
                            if self.DEBUG:
                                print("Caught error in ask_ai_assistant: " + str(ex))

                else:
                    if self.DEBUG:
                        print("really_ask_ai_assistant: YIKES, the assistant has already stopped")

        else:
            if self.DEBUG:
                print("really_ask_ai_assistant: almost computed/sent a message to assistant that is more likely to be a device command: " + str(original_voice_message))
            self.llm_assistant_continue_conversation = 0

        self.llm_assistant_countdown = 0

        with open(self.llm_assistant_output_file_path, "w") as myfile:
            myfile.write("")

        if self.DEBUG:
            print("\n\nEND OF ASK_AI_ASSISTANT\n\n\n\n")


    def force_reset_assistant(self):
        if self.DEBUG:
            print("in force_reset_assistant")
        if self.last_time_llm_assistant_reset > time.time() - 20:
            if self.DEBUG:
                print(" - Assistant was already reset very recently. Aborting reset.")
            return
        self.last_time_llm_assistant_reset = time.time()
        with open(self.llm_assistant_output_file_path, "w") as myfile:
            myfile.write("")
        self.llm_assistant_countdown = 0
        self.llm_assistant_continue_conversation = 0
        self.stop_ai_assistant()
        self.restart_llm_servers = True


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

            # Place the prompt in the format that the model has been trained on
            for details in self.llm_models['assistant']['list'].values():
                if details['model'] == self.persistent_data['llm_assistant_model'] and 'prompts' in details:
                    prompt = details['prompts']['user'].replace('\\n','\n').replace('{user_prompt}',str(prompt))

            generate_text_command = [
                str(self.llm_assistant_binary_path),
                "-m", str(self.llm_models['assistant']['active']),
                "-p", str(prompt),
                "-n", "512",
                "-t", "3"
            ]
            if self.DEBUG:
                print("generate_text_command: " + str(generate_text_command))

            # The API handler reads the file while it's being generated
            with open(self.llm_generated_text_file_path, "w") as output_file:
                subprocess.run(generate_text_command, stdin=subprocess.DEVNULL, stdout=output_file, stderr=subprocess.DEVNULL, timeout=300)

            with open(self.llm_generated_text_file_path, "r") as output_file:
                self.llm_generated_text = output_file.read()

        except Exception as ex:
            print("Caught exception in llm_generate_text: " + str(ex))

        finally:
            self.llm_busy_generating = False

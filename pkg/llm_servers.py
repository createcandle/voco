"""Downloading AI models, and starting and stopping the AI processes."""


import os
import time
import shutil
import threading

from .util import download_file


class LlmServersMixin:
    """Downloading AI models, and starting and stopping the AI processes."""


    def kill_llm(self):
        if self.DEBUG:
            print("in kill_llm")
        if self.llm_stt_process != None:
            self.llm_stt_process.kill()

        self.stop_phonon()
        # Without '-dotprod' this matches both speech recognition programs, so also one that an older version of Voco left running
        os.system('pkill -f ' + str(os.path.join(self.addon_dir_path,'llm','stt', self.llm_stt_binary_name)))
        os.system('pkill -f ' + str(self.llm_assistant_binary_path))

        for file_path in [self.llm_generated_text_file_path, self.llm_assistant_output_file_path]:
            if os.path.exists(str(file_path)):
                os.remove(str(file_path))

        self.delete_recordings()


    def check_available_memory(self):
        self.total_memory, self.used_memory, self.free_memory = map(
            int, os.popen('free -t -m').readlines()[-1].split()[1:])

        self.free_memory = self.total_memory - self.used_memory

        self.llm_assistant_possible = self.free_memory > self.llm_assistant_minimal_memory

        if self.DEBUG2:
            print("check_available_memory: free_memory: " + str(self.free_memory))


    # Large assistant models are only offered on controllers with enough memory
    def update_assistant_details(self):
        total_memory = self.get_memory_info('MemTotal')
        for details in self.llm_models['assistant']['list'].values():
            details['possible'] = total_memory >= details.get('minimal_total_memory', 0)


    # Checks which models have been downloaded, and downloads the preferred ones if they are missing
    def download_llm_models(self):
        if self.DEBUG:
            print("\nin download_llm_models")
        try:
            self.llm_busy_downloading_models = 0
            self.llm_not_enough_disk_space = False
            self.update_downloaded_models() # a download can take a while

            for key in ['tts', 'stt', 'assistant']:
                self.llm_busy_downloading_models += 1
                self.free_disk_space = int(shutil.disk_usage(self.llm_data_dir_path).free / 1000000) # in MB

                preferred_model = str(self.persistent_data['llm_' + key + '_model'])
                self.llm_models[key]['active'] = None
                if self.DEBUG:
                    print("\n\n" + str(self.llm_busy_downloading_models) + '. ' + key + ". Preferred model: " + preferred_model)

                if key == 'tts':
                    self.prepare_phonon()
                    continue

                for model_name, details in self.llm_models[key]['list'].items():
                    model_file_name = str(details['model'])

                    if model_file_name == 'voco':
                        continue

                    model_path = os.path.join(self.llm_data_dir_path, key, model_file_name)

                    if model_file_name == preferred_model and details.get('possible') == False:
                        print("Warning, this controller does not have enough memory for this AI model: " + str(model_name))
                        self.llm_assistant_not_enough_memory = True

                    elif model_file_name == preferred_model:
                        if not os.path.exists(model_path):
                            self.download_llm_model(key, details, model_path)

                        if os.path.exists(model_path):
                            if self.DEBUG:
                                print("ACTIVE MODEL: " + str(key) + ': ' + str(model_path))
                            self.llm_models[key]['active'] = model_path

                    elif self.free_disk_space < 2500 and os.path.exists(model_path):
                        if self.DEBUG:
                            print("Deleting LLM model that isn't currently used because disk space is low: " + str(model_path))
                        os.remove(model_path)

                    details['downloaded'] = os.path.exists(model_path)

            # Use the newly selected speech recognition model right away
            self.llm_stt_enabled = str(self.persistent_data['llm_stt_model']) != 'voco'
            if self.llm_stt_process != None and self.llm_stt_running_model != self.llm_models['stt']['active']:
                self.stop_llm_stt_server()
            if self.llm_stt_enabled and self.llm_stt_process == None:
                self.restart_llm_servers = True

            # Use the newly selected assistant model right away
            self.llm_assistant_enabled = str(self.persistent_data['llm_assistant_model']) != 'voco'
            if self.llm_assistant_process != None and self.llm_assistant_running_model != self.llm_models['assistant']['active']:
                self.stop_ai_assistant()
            if self.llm_assistant_enabled and self.llm_assistant_process == None:
                self.restart_llm_servers = True

        except Exception as ex:
            print("Error downloading LLM models: " + str(ex))

        self.llm_busy_downloading_models = 0
        self.llm_models_update_counter += 1 # lets the web interface know that it should refresh the lists of models
        self.save_to_persistent_data = True
        if self.DEBUG:
            print("\n\ndownload_llm_models DONE\n\n")


    def update_downloaded_models(self):
        for key in ['stt', 'assistant']:
            for details in self.llm_models[key]['list'].values():
                details['downloaded'] = details['model'] == 'voco' or os.path.exists(os.path.join(self.llm_data_dir_path, key, str(details['model'])))


    # Returns True if the model was downloaded
    def download_llm_model(self, key, details, model_path):
        model_url = str(details.get('model_url') or '')
        if not model_url.startswith('http'):
            if self.DEBUG:
                print("cannot download model, as there is no download URL for it: " + str(details['model']))
            return False

        if self.free_disk_space < int(details.get('size', 1000)) + 200: # keep a little bit of space available for other things
            print("Error, not enough disk space to download AI model: " + str(model_path))
            self.llm_not_enough_disk_space = True
            self.persistent_data['llm_' + key + '_model'] = 'voco'
            return False

        if self.DEBUG:
            print("DOWNLOADING MODEL: " + str(model_url) + " --> " + str(model_path))

        return download_file(model_url, model_path)


    def start_llm_servers_thread(self):
        if self.llm_enabled and self.s == None:
            self.s = threading.Thread(target=self.start_llm_servers)
            self.s.daemon = True
            self.s.start()


    def start_llm_servers(self):
        if self.DEBUG:
            print("\nin start_llm_servers thread")
            print("self.llm_should_download   : ", self.llm_should_download)
            print("self.llm_tts_enabled       : ", self.llm_tts_enabled)
            print("self.llm_stt_enabled       : ", self.llm_stt_enabled)
            print("self.llm_assistant_enabled : ", self.llm_assistant_enabled)

        if self.llm_enabled == False:
            if self.DEBUG:
                print("start_llm_servers thread: ABORTING, LLM is fully disabled")
            return

        # Make sure LLM models are downloaded first
        if self.llm_should_download:
            if self.DEBUG:
                print("start_llm_servers: llm_enabled and llm_should_download was True. Calling download_llm_models")
            self.llm_should_download = False
            self.download_llm_models()

        # Start the natural voice
        if self.llm_tts_enabled:
            self.start_phonon()

        # Start the STT server
        if self.llm_stt_enabled:
            self.start_llm_stt_server()
        else:
            if self.DEBUG:
                print("\n!\n\nWARNING, STT IS DISABLED\n\n!\n")

        # Next, start the assistant
        if self.DEBUG:
            print("self.llm_assistant_possible? " + str(self.llm_assistant_possible))

        if self.llm_assistant_enabled:
            if self.llm_assistant_possible == False:
                if self.DEBUG:
                    print("\nNOT STARTING LLM ASSISTANT because llm_assistant_possible is False")
            else:
                self.start_ai_assistant()
        else:
            if self.DEBUG:
                print("\n!\n\nWARNING, ASSISTANT IS DISABLED\n\n!\n")

        self.assistant_loop_counter = 0 # how often the current assistant process has answered a question. It may get less coherent over time, so restarts are done when possible

        while not self.threads_must_stop.is_set():

            # Download LLM models if a new on has been selected.
            if self.llm_enabled and self.llm_should_download:
                if self.DEBUG:
                    print("start_llm_servers: llm_enabled and llm_should_download was True")
                self.llm_should_download = False
                self.download_llm_models()
                if self.llm_tts_enabled:
                    self.start_phonon()

            # TODO: satellites should be allowed to run their own STT and Assistant if they are powerful enough.

            self.assistant_loop_counter += 1
            if self.assistant_loop_counter == self.llm_servers_watchdog_interval or self.restart_llm_servers == True:
                self.assistant_loop_counter = 0
                if self.DEBUG:
                    print("at assistant periodic restart check. self.llm_assistant_response_count: " + str(self.llm_assistant_response_count))

                try:
                    if self.llm_tts_enabled:
                        self.start_phonon() # does nothing if it's already running

                    if self.llm_stt_enabled:
                        if self.llm_stt_process == None or (self.llm_stt_process != None and self.llm_stt_process.poll() != None):
                            if self.DEBUG:
                                print("\nLLM servers thread: STT server doesn't seem to be running. Attempting restart\n")
                            self.llm_stt_started = False
                            self.start_llm_stt_server()

                    if self.llm_assistant_enabled:
                        if self.llm_assistant_process == None or (self.llm_assistant_process != None and self.llm_assistant_process.poll() != None):
                            if self.DEBUG:
                                print("\nLLM servers thread: assistant doesn't seem to be running. Attempting restart\n")
                            self.llm_assistant_started = False
                            self.last_assistant_output_change_time = time.time()
                            self.start_ai_assistant()

                        elif self.llm_assistant_response_count > 2 and (time.time() - self.llm_assistant_reset_delay) > self.last_assistant_output_change_time: # 90 seconds
                            if self.DEBUG:
                                print("\no\noo\nooo\nLLM servers thread: attemping to restart/refresh assistant process\nooo\noo\no\n")
                            self.llm_assistant_response_count = 0
                            self.llm_assistant_started = False
                            self.last_assistant_output_change_time = time.time()
                            self.start_ai_assistant()

                except Exception as ex:
                    if self.DEBUG:
                        print("start_llm_servers: caught error: " + str(ex))

                self.restart_llm_servers = False
            time.sleep(.5)

            if self.running == False:
                break

        if self.DEBUG:
            print("EXITING LLM SERVERS WHILE LOOP / THREAD")

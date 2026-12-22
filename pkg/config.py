"""Add-on settings and persistent data."""


import os
import json

from gateway_addon import Database

from .util import download_file


class ConfigMixin:
    """Add-on settings and persistent data."""


    # Read the settings from the add-on settings page
    def add_from_config(self):
        """Attempt to add all configured devices."""
        try:
            database = Database('voco')
            if not database.open():
                print("Error, Voco could not open settings database")
                self.close_proxy()
                return

            config = database.load_config()
            database.close()

        except Exception as ex:
            print("Error! Failed to open settings database. Closing proxy. Error: " + str(ex))
            self.close_proxy()
            return

        if not config:
            print("Error loading config from database")
            self.close_proxy()
            return

        if 'Debugging' in config:
            self.DEBUG = bool(config['Debugging'])
            if self.DEBUG:
                print("Debugging enabled")
                print("config: " + str(config))

        # Disable security
        try:
            if 'Disable security' in config:
                self.disable_security = bool(config['Disable security'])
                if self.disable_security:
                    self.mqtt_port = 1883 # might still be overridden by the user, but 1883 is now the default.
                    print("WARNING, VOCO SECURITY HAS BEEN DISABLED")

        except Exception as ex:
            if self.DEBUG:
                print("Error loading disable security setting(s) from config: " + str(ex))

        try:
            if 'Microphone' in config:
                if self.DEBUG:
                    print("--Using microphone from config: " + str(config['Microphone']))
                self.microphone = str(config['Microphone'])

            if 'Speaker' in config:
                if str(config['Speaker']) != '':
                    self.speaker = str(config['Speaker'])               # If the prefered device in config also exists in hardware, then select it.

        except Exception as ex:
            if self.DEBUG:
                print("Error loading microphone settings: " + str(ex))

        # Voice and Hotword
        try:
            if 'Voice accent' in config:
                self.voice_accent = str(config['Voice accent'])
                if self.DEBUG:
                    print("-Voice accent is present in the config data.")

            if 'Voice pitch' in config:
                self.voice_pitch = str(config['Voice pitch'])
                if self.DEBUG:
                    print("-Voice pitch is present in the config data.")

            if 'Voice speed' in config:
                self.voice_speed = str(config['Voice speed'])
                if self.DEBUG:
                    print("-Voice speed is present in the config data.")

            if 'Hotword sensitivity' in config:
                self.wakeword_sensitivity = float(config['Hotword sensitivity'])
                if self.DEBUG:
                    print("-Hotword sensitivity is present in the config data: " + str(self.wakeword_sensitivity))

            if 'Hey Candle' in config:
                if bool(config['Hey Candle']) == False:
                    self.toml_path = os.path.join(self.models_path,"snips.toml") # only respond to "Hey Snips"
                if self.DEBUG:
                    print("-Hey Candle preference is present in the config data: " + str(config['Hey Candle']))

        except Exception as ex:
            if self.DEBUG:
                print("Error loading voice setting(s) from config: " + str(ex))

        # Metric or Imperial
        try:
            if 'Metric' in config:
                self.metric = bool(config['Metric'])
                if self.DEBUG:
                    print("-Metric preference is present in the config data: " + str(self.metric))

            if 'Allow notifications when chat is disabled' in config:
                self.allow_notifications_when_chat_is_disabled = bool(config['Allow notifications when chat is disabled'])
                if self.DEBUG:
                    print("-Allow notifications when chat is disabled preference is present in the config data: " + str(self.allow_notifications_when_chat_is_disabled))

        except Exception as ex:
            if self.DEBUG:
                print("Error loading locale information from config: " + str(ex))

        # Api token
        try:
            if 'Authorization token' in config:
                if str(config['Authorization token']) != "":
                    self.token = str(config['Authorization token'])
                    self.persistent_data['token'] = str(config['Authorization token'])
                    if self.DEBUG:
                        print("-Authorization token is present in the config data.")
        except Exception as ex:
            if self.DEBUG:
                print("Error loading api token from settings: " + str(ex))

        try:
            # Voice detection
            if 'Sound detection' in config:
                self.sound_detection = bool(config['Sound detection'])
                if self.DEBUG:
                    print("-Sound detection preference is present in the config data: " + str(self.sound_detection))

        except Exception as ex:
            if self.DEBUG:
                print("Error loading sound detection preference from settings: " + str(ex))

        # System audio volume
        try:
            if 'System audio volume' in config:
                if self.DEBUG:
                    print("Volume should be set to initial value of: " + str(int(config['System audio volume'])))
                if config['System audio volume'] != None:
                    self.system_volume_percentage = int(config['System audio volume'])
                    if self.system_volume_percentage == 0: # not even possible anymore as the minimum is now set to 10 in manifest.json
                        if self.DEBUG:
                            print("Warning: volume level was set to 0. It will be changed to 85 instead.")
                        self.system_volume_percentage = 85
                    self.set_system_volume_level()

                if self.DEBUG:
                    print("-Raise the volume is present in the config data.")
        except Exception as ex:
            print("Error while raising the volume: " + str(ex))

        # Satellite should react to intent. This would allow users to control devices connected to satellites as well.
        try:
            if 'Satellite device control' in config:
                if bool(config['Satellite device control']) == True:
                    self.satellite_should_act_on_intent = True
                    if self.DEBUG:
                        print("-Satellite device control is enabled")
        except Exception as ex:
            if self.DEBUG:
                print("Error loading Satellite device control preference from settings: " + str(ex))

        # Audio sample rate
        try:
            if 'Audio sample rate' in config:
                if self.DEBUG:
                    print("-Audio sample rate is present in the config data.")
                self.sample_rate = int(config['Audio sample rate'])

        except Exception as ex:
            print("Error loading audio sample rate from config: " + str(ex))

        # LLM AI options
        try:

            # Advanced LLM AI
            if 'Do not use advanced AI' in config:
                self.llm_enabled = not bool(config['Do not use advanced AI'])
                if self.DEBUG:
                    print("-Do not use advanced AI preference is present in the config data: " + str(self.llm_enabled))

            custom_wakeword_url = str(config.get('Custom wake word model URL') or '')
            if custom_wakeword_url.startswith('http') and custom_wakeword_url.lower().endswith('.tflite'):
                self.llm_wakeword_models['Custom']['model_url'] = custom_wakeword_url
                if self.DEBUG:
                    print("-Custom wakeword model URL is present in the config data: " + str(custom_wakeword_url))
                if not os.path.exists(self.custom_wakeword_model_path):
                    if self.DEBUG:
                        print("Attempting download of custom wakeword model")
                    self.llm_wakeword_models['Custom']['downloaded'] = download_file(custom_wakeword_url, self.custom_wakeword_model_path)

            if 'Custom AI assistant model URL' in config:
                if str(config['Custom AI assistant model URL']).startswith('http'):
                    self.llm_assistant_models['Custom']['model_url'] = str(config['Custom AI assistant model URL'])
                if self.DEBUG:
                    print("-Custom AI assistant model URL is present in the config data: " + str(self.llm_assistant_models['Custom']['model_url']))

            if 'Assistant threads' in config:
                self.llm_assistant_threads = int(config['Assistant threads'])
                if self.DEBUG:
                    print("-AI assistant thread count was in the config data: " + str(self.llm_assistant_threads))

            if 'Do not break up AI assistant sentences' in config:
                self.llm_assistant_do_not_break_up_sentences = bool(config['Do not break up AI assistant sentences'])
                if self.DEBUG:
                    print("-Do not break up AI assistant sentences preference is present in the config data: " + str(self.llm_assistant_do_not_break_up_sentences))

        except Exception as ex:
            print("Error loading custom AI settings from config: " + str(ex))

        # MQTT port
        try:
            if 'MQTT port' in config:
                mqtt_port = str(config['MQTT port'])
                if mqtt_port != None and mqtt_port != '':
                    port = int(mqtt_port)
                    if port > 0:
                        self.mqtt_port = port
                        if self.DEBUG:
                            print("-MQTT port was present in the config data: " + str(self.mqtt_port))

        except Exception as ex:
            if self.DEBUG:
                print("Error loading mqtt port from config: " + str(ex))

        # Matrix
        try:
            if 'Send chat control notifications' in config:
                self.send_chat_access_messages = bool(config['Send chat control notifications'])
                if self.DEBUG:
                    print("-Send chat control notifications preference was present in the config data: " + str(self.send_chat_access_messages))

            if 'Show the sentence that Voco heard' in config:
                self.popup_heard_sentence = bool(config['Show the sentence that Voco heard'])
                if self.DEBUG:
                    print("-Show the sentence that Voco heard preference was present in the config data: " + str(self.popup_heard_sentence))

        except Exception as ex:
            print("Error loading Matrix config: " + str(ex))

        # LLM
        try:
            if 'AI Speech-To-Text threads' in config:
                self.llm_stt_threads = int(config['AI Speech-To-Text threads'])
                if self.DEBUG:
                    print("-AI Speech-To-Text threads preference was present in the config data: " + str(self.llm_stt_threads))

            if 'AI Assistant threads' in config:
                self.llm_assistant_threads = int(config['AI Assistant threads'])
                if self.DEBUG:
                    print("-AI Assistant threads preference was present in the config data: " + str(self.llm_assistant_threads))

            if 'AI Assistant creativity' in config:
                self.llm_assistant_temperature = int(config['AI Assistant creativity'])/10
                if self.DEBUG:
                    print("-AI Assistant creativity preference was present in the config data: " + str(self.llm_assistant_temperature))

        except Exception as ex:
            print("Error loading AI config: " + str(ex))


    def save_persistent_data(self):
        if self.DEBUG:
            print("save_persistent_data: Saving to persistence data store at path: " + str(self.persistence_file_path))

        try:
            # By first writing to a temporary file the actual file can never be left half-written, for example if the power goes out
            with self.persistent_data_lock:
                json_string = json.dumps(self.persistent_data, indent=4)
                temporary_file_path = str(self.persistence_file_path) + '.new'
                with open(temporary_file_path, 'w') as f:
                    f.write(json_string)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(temporary_file_path, self.persistence_file_path)

            if self.DEBUG:
                print("save_persistent_data: Data stored")
            return True

        except Exception as ex:
            print("\nError: save_persistent_data: could not store data in persistent store: " + str(ex) )
            if self.DEBUG:
                print("- Not written: " + str(self.persistent_data))
            return False

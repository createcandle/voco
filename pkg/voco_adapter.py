"""Voco adapter for Candle Controller."""

# A future release will no longer show privacy sensitive information via the debug option.
# For now, during early development, it will be available. Please be considerate of others if you use this in a home situation.

# TODO: add site groups
# snipsdialogue:  --site-group <SITE_IDS>...
#            [EXPERIMENTAL] List of site ids (comma separated) that should be in the same hotword coalescing group, pass
#            the argument multiple times to create multiple groups
# LD_LIBRARY_PATH=/home/pi/.webthings/addons/voco/snips64 /home/pi/.webthings/addons/voco/snips64/snips-dialogue64 --help

from . import environment # must be the first import

import os
import re
import copy
import json
import math
import time
import wave
import queue
import shutil
import threading

from gateway_addon import Adapter

from . import llm_models
from .util import run_command, cpu_has_feature, get_pipewire_audio_controls, get_audio_controls, avahi_detect_gateways, generate_random_string, randomWord, randomPassword, generate_matrix_device_id

from .voco_device import VocoDevice
from .voco_notifier import VocoNotifier
from .voco_api_handler import VocoAPIHandler

# The adapter is split up into parts, which can each be found in their own file
from .audio import AudioMixin
from .countdown import CountdownMixin
from .curtains import CurtainsMixin
from .hotword_claim import HotwordClaimMixin
from .early_end import EarlyEndMixin
from .echo_filter import EchoFilterMixin
from .speech import SpeechMixin
from .phonon import PhononMixin
from .config import ConfigMixin
from .connection import ConnectionMixin
from .snips import SnipsMixin
from .wakeword import WakewordMixin
from .clock import ClockMixin
from .gateway_api import GatewayApiMixin
from .mqtt_local import LocalMqttMixin
from .mqtt_network import NetworkMqttMixin
from .controllers import ControllersMixin
from .intent_router import IntentRouterMixin
from .thing_scanner import ThingScannerMixin
from .llm_servers import LlmServersMixin
from .speech_to_text import SpeechToTextMixin
from .assistant import AssistantMixin
from .signal_chat import SignalMixin
from .matrix import MatrixMixin


class VocoAdapter(AudioMixin, SpeechMixin, PhononMixin, ConfigMixin, ConnectionMixin, SnipsMixin, WakewordMixin, ClockMixin, CountdownMixin, GatewayApiMixin, LocalMqttMixin, NetworkMqttMixin, ControllersMixin, HotwordClaimMixin, EarlyEndMixin, EchoFilterMixin, IntentRouterMixin, ThingScannerMixin, CurtainsMixin, LlmServersMixin, SpeechToTextMixin, AssistantMixin, SignalMixin, MatrixMixin, Adapter):
    """Adapter for Voice Control"""


    def __init__(self, verbose=True):
        """
        Initialize the object.

        verbose -- whether or not to enable verbose logging
        """
        self.pairing = False
        self.DEBUG = False
        self.DEBUG2 = False # extra debug info
        self.addon_name = 'voco'
        self.name = self.__class__.__name__ # VocoAdapter
        Adapter.__init__(self, self.addon_name, self.addon_name, verbose=verbose)

        # Stop any processes that are left over from a previous run
        os.system("pkill -f snips")

        self.set_initial_values()
        self.set_paths()
        self.load_persistent_data()
        self.load_llm_models_lists()

        self.last_recording_path = os.path.join(self.recording_dir_path, str(self.persistent_data['site_id']) + ".wav")
        self.audio_frame_topic = 'hermes/audioServer/' + str(self.persistent_data['site_id']) + '/audioFrame'

        self.kill_llm()
        time.sleep(.1)

        self.check_hardware()
        self.check_audio_hardware()

        # load config
        try:
            self.add_from_config()
        except Exception as ex:
            print("Error loading config: " + str(ex))

        if self.DEBUG:
            print("WARNING - VOICE RECORDING(S) WILL NOT BE DELETED WHILE IN DEBUG MODE")
            print("self.audio_output_options = " + str(self.audio_output_options))
            print("self.persistent_data is now:")
            print(str(self.persistent_data))
        else:
            # If debugging is disabled, then give the other addons time to load first before Voco scoops up all memory
            time.sleep(5)

        # If Bluealsa is detected, then this will add bluetooth as an option to the output dropdown of the thing
        self.bluetooth_device_check()

        self.voice_messages_queue = queue.Queue()
        self.matrix_messages_queue = queue.Queue()
        self.matrix_invite_queue = queue.Queue()
        self.matrix_kick_queue = queue.Queue()

        # Create Voco device
        try:
            self.voco_device = VocoDevice(self, self.audio_output_options, self.audio_input_options)
            self.handle_device_added(self.voco_device)
            self.voco_device.add_event('event test',{'meta':True})
            self.voco_device.connected = True
            self.voco_device.connected_notify(True)
            if self.DEBUG:
                print("Voco thing created")
        except Exception as ex:
            print("Could not create voco device: " + str(ex))

        # Create notifier
        try:
            self.notifier = VocoNotifier(self,self.voice_messages_queue,verbose=True) # TODO: It could be nice to move speech completely to a queue system so that voice never overlaps.
        except Exception as ex:
            print("Error creating notifier: " + str(ex))

        # Create the API handler, which is used by the user interface
        try:
            self.extension = VocoAPIHandler(self, verbose=True)
            self.manager_proxy.add_api_handler(self.extension)
            if self.DEBUG:
                print("Extension API handler initiated")
        except Exception as ex:
            print("Failed to start API handler: " + str(ex))

        self.select_audio_devices()

        self.update_timezone_offset()

        self.satellite_targets = avahi_detect_gateways()

        # Snips is started by the clock thread, once a connection to the MQTT server exists.
        # Even if there is no microphone Snips can still host satellites and handle text messages.
        if self.DEBUG:
            print("Init: starting the internal clock")

        # Handles timers, and regularly checks if everything is still up and running
        self.t = threading.Thread(target=self.clock)
        self.t.daemon = True
        self.t.start()

        # Speaks out loud the messages from the notifier
        self.spt = threading.Thread(target=self.speak_thread, args=(self.voice_messages_queue,))
        self.spt.daemon = True
        self.spt.start()

        time.sleep(1.14)

        if self.llm_stt_enabled or self.llm_tts_enabled or self.llm_assistant_enabled:
            self.start_llm_servers_thread()

        self.update_timer_counts() # updates counters properties on the thing

        if self.pipewire_enabled:
            self.set_system_volume_level()
        self.unmute()

        if self.DEBUG:
            print("\nAT END OF INIT, calling signal_init and start_matrix")
        try:
            self.signal_init()
        except Exception as ex:
            print("Voco adapter init: caught error starting Signal: " + str(ex))
        try:
            # The Matrix client keeps running, so it gets its own thread
            threading.Thread(target=self.start_matrix, daemon=True).start()
        except Exception as ex:
            print("Voco adapter init: caught error starting Matrix: " + str(ex))


    #
    #  INIT PARTS
    #

    def set_initial_values(self):
        self.running = True
        self.internal_ip = "127.0.0.1"
        self.hostname = "candle"
        self.ip_address = None
        self.api_server = 'http://127.0.0.1:8080' # Where can the Gateway API be found? this will be replaced with https://127.0.0.1:4443 later on, if a test call to the api fails.

        self.threads_must_stop = threading.Event()

        self.i_will_say_this_only_once = [] # Used to avoid spamming repeat warnings.

        # Open Wakeword
        self.use_open_wakeword = False
        self.llm_wakeword_enabled = False
        self.wakeword_thread = None
        self.llm_wakeword_started = False
        self.llm_wakeword_failed = False
        self.restart_wakeword = False
        self.microphone_useful_sample_rate = 0
        self.last_time_wakeword_detected = 0
        self.stop_talking_on_wakeword = True

        # LLM AI
        self.llm_enabled = True

        self.try_again_via_stt = False
        self.try_again_via_assistant = False

        self.llm_servers_watchdog_interval = 40 # should be at least 2
        self.restart_llm_servers = False

        # Downloading models
        self.llm_should_download = True
        self.llm_busy_downloading_models = 0
        self.llm_not_enough_disk_space = False

        self.fastest_controller_id = None # which Voco device in the network has the fastest hardware and should ideally be used to run LLM models
        self.fastest_controller_last_ping_time = 0
        self.main_controller_last_ping_received_time = 0
        self.last_ping_time = 0
        self.last_pong_time = 0

        # TTS
        self.llm_tts_enabled = False
        self.llm_tts_minimal_memory = 450 # MB that must be available before the natural voice is started. It uses about 300.
        self.llm_tts_not_enough_memory = False
        self.llm_tts_started = False
        self.llm_tts_waiting_for_speaking_to_finish = False

        self.phonon_minimal_total_memory = 1500 # MB. Controllers with 1 GB of memory always use the basic voice.
        self.phonon_threads = 2
        self.phonon_process = None
        self.phonon_lock = threading.Lock()
        self.phonon_start_attempts = 0
        self.phonon_streaming = True
        self.phonon_speed = None # how many seconds of speech are generated each second
        self.phonon_cache = {} # short sentences that were spoken before
        self.phonon_countdown_cache = {} # the last ten numbers of a countdown
        self.speaking_was_stopped = False

        # STT
        self.llm_stt_enabled = False
        self.llm_stt_binary_name = 'whisper_server'
        self.llm_stt_fast_binary_name = 'whisper_server-dotprod' # uses instructions that the processor of the Raspberry Pi 5 has
        self.llm_stt_minimal_memory = 600
        self.llm_stt_not_enough_memory = False
        self.llm_stt_always_use = False # EXPERIMENTAL. always let STT figure out the spoken sentence instead of Snips. Slower, but more accurate.
        self.llm_stt_port = 8046
        self.llm_stt_threads = 3
        self.llm_stt_process = None
        self.llm_stt_running_model = None # path of the model that the process has loaded
        self.llm_models_update_counter = 0
        self.llm_stt_started = False
        self.s = None # holds the thread that manages the STT and Assistant processes

        self.record_running = False
        self.record = wave.Wave_write
        self.recording_state = 0 # changes to 1 (hotword detected, should record), 2 (busy recording), 3 (hotword toggleoff), and then to 0 again (recording done)
        self.recording_counter = 0
        self.maximum_recording_size = 700
        self.llm_stt_stopwatch = 0 # measure how long stt takes
        self.llm_stt_stopwatch_start = 0 # measure how long stt takes

        # Assistant
        self.llm_assistant_enabled = False
        self.llm_assistant_continue_conversations = True
        self.llm_assistant_do_not_break_up_sentences = False
        self.llm_assistant_continue_conversation = 0
        self.llm_assistant_binary_name = 'llama-completion64' # llama.cpp
        self.llm_assistant_fast_binary_name = 'llama-completion64-dotprod' # uses instructions that the processor of the Raspberry Pi 5 has
        self.llm_assistant_countdown = 0
        self.llm_assistant_minimal_memory = 600 # was 1100
        self.llm_assistant_not_enough_memory = False
        self.llm_assistant_possible = False
        self.llm_assistant_started = False
        self.llm_assistant_process = None
        self.llm_assistant_running_model = None # path of the model that the process has loaded
        self.llm_assistant_threads = 2
        self.assistant_loop_counter = self.llm_servers_watchdog_interval - 10
        self.llm_assistant_response_count = 0
        self.last_assistant_output_change_time = 0
        self.llm_assistant_conversation_seconds_threshold = 30 # If another intent comes it with X seconds after the previous assistant interaction, take it as a strong hint that this is a dialogue to be continued.
        self.got_assistant_output = False # only briefly becomes true while the assistant is outputting text
        self.llm_assistant_maximum_no_new_output_duration = 3 # As a fall-back, if the assistant goes quiet for this many seconds, assume it's done talking.
        self.info_to_show = '' # text that will be shown in a big overlay in the UI
        self.llm_assistant_reset_delay = 90 # how many seconds after the user has stopped chatting with the assistant should it fully reset itself
        self.llm_assistant_words_to_generate = 300 # The longest possible answer
        self.llm_assistant_context_size = 2048 # How much of the conversation the assistant can remember
        self.llm_assistant_temperature = 0.1 # use 0.7 for more unpredictable/creative output

        self.llm_assistant_first_words_to_avoid = ['disable','stop','enable','start','create','set']
        self.llm_assistant_last_words_to_avoid = ['light','lights','off','on']
        self.llm_assistant_signal1_words_to_avoid = ['turn', 'switch','toggle']
        self.llm_assistant_signal2_words_to_avoid = ['on','off']

        # Assistant playground
        self.llm_busy_generating = False
        self.llm_generated_text = ""


        self.main_controller_missing_warning = 'Sorry, the main Voco controller is not responding. '

        # SIGNAL CHAT

        self.signal_started = False
        self.signal_qr_code = ''
        self.signal_accounts = []
        self.signal_link_start_timestamp = 0
        self.signal_link_messages = []

        # MATRIX CHAT
        self.async_client = None
        self.matrix_server = None
        self.matrix_federate = True # If the room should be accessible via all servers in the Matrix network, or just the home server
        self.matrix_started = False
        self.matrix_logged_in = None
        self.user_account_created = False
        self.currently_chatting = None
        self.matrix_room_members = []
        self.refresh_matrix_members = True
        self.allow_notifications_when_chat_is_disabled = False
        self.last_matrix_room_load_time = 0
        self.matrix_busy_registering = False
        self.matrix_config = None
        self.send_chat_access_messages = False
        self.candle_user_id = ""

        # Used to guess opposite values. This is also used for enum values (string properties with a set number of options, which are often shown as a dropdown)
        self.opposites = {}
        for value, opposite_value in {
                "on":"off",
                "off":"on",
                "open":"close",
                "closed":"open",
                "close":"open",
                "lock":"unlock",
                "unlock":"lock",
                "locked":"unlocked",
                "unlocked":"locked",
                "start":"stop",
                "stop":"start",
                "play":"pause",
                "pause":"play",
                "playing":"paused",
                "paused":"playing"
                }.items():
            self.opposites[value] = opposite_value
            self.opposites[value.capitalize()] = opposite_value.capitalize()
            self.opposites[value.upper()] = opposite_value.upper()

        # property names that, if no exact property is specified for the thing scanner, will be deemed as likely to be what the user cares about.
        self.unimportant_properties = ['data blur', 'data mute', 'battery', 'signal strength', 'child lock', 'sunrise minute', 'sunrise hour', 'sunset minute', 'sunset hour']

        self.multi_things = ['lights','curtains','blinds','shutters']

        self.this_is_main_controller = True
        self.metric = True
        self.things = []
        self.token = None
        self.timer_counts = {'timer':0,'alarm':0,'reminder':0}


        # Microphone
        self.microphone = 'Auto'
        self.capture_card_id = 1 # 0 is internal, 1 is usb.
        self.capture_device_id = 0 # Which channel
        self.capture_devices = []

        # Speaker
        self.speaker = 'Auto'
        self.current_control_name = ""
        self.current_card_id = 0
        self.current_device_id = 0
        self.sample_rate = 16000 # 48000
        self.currently_muted = True
        self.system_volume_percentage = 80
        self.muted_sink_id = None # the Pipewire speaker that Voco has muted
        self.mute_timer = None
        self.mute_lock = threading.RLock()
        self.beep_time = -100
        self.speaker_at_beep = None
        self.after_beep_counter = 0
        self.after_beep_lock = threading.RLock()

        self.last_times_sound_played = {} # avoid playing the same sound too many times in a row
        self.audio_player_processes = [] # sounds and speech that are currently being played

        # Snips settings
        self.busy_starting_snips = False # only true while run_snips is active
        self.still_busy_booting = True # will be set to false on the first completed run_snips. Used to only say "hello I am listening" once.
        self.external_processes = [] # Will hold all the spawned processes
        self.current_snips_session_id = ''
        self.intended_snips_proces_count = 7
        self.wakeword_sensitivity = 0.5
        self.intent_received = False # Used to create a 'no voice input received' sound effect if no intent was heard.
        self.missing_microphone = False # If the user disconnects a USB microphone, and this was the actual input device used, this is set to true.
        self.last_sound_activity = 0
        self.last_text_command = "" # for text input instead of voice input
        self.last_text_response = []
        self.stop_snips_on_microphone_unplug = False # should remain active for handling text messages
        self.popup_heard_sentence = False # show the sentence that voco heard in a quick popup
        self.last_time_stop_spoken = 0 # avoid rambling on when the user says "stop"
        self.snips_stderr_messages = [] # holds messages received from snips subprocesses stderr

        # Satellite
        self.satellite_targets = {}
        self.gateways_ip_list = [] #list of IP addresses only
        self.currently_scanning_for_missing_mqtt_server = False # satellites can brute-force search for the main server if that server has suddenly gotten a new IP address.
        self.satellite_should_act_on_intent = True # Usually only the main server handles the parsing of intents, to avoid weird doubling or actions.
        self.connected_satellites = {}
        self.prepare_early_end()
        self.prepare_hotword_claim() # decides which controller handles a request
        self.prepare_connection() # keeps a satellite connected to its main controller
        self.prepare_echo_filter() # avoids doing things twice if multiple controllers hear the same command
        self.main_controller_goodbye_timestamp = 0


        # MQTT client
        self.mqtt_client = None
        self.mqtt_port = 1885
        self.mqtt_connected = False
        self.mqtt_connected_to_ip = None
        self.last_run_mqtt_time = 0
        self.run_mqtt_lock = threading.Lock()
        self.removed_action_times = set() # timers that were removed before their time had come
        self.share_action_times_timer = None
        self.recent_first_mqtt_error_count = 0
        self.recent_second_mqtt_error_count = 0

        self.voco_connected = True
        self.mqtt_others = {}
        self.should_restart_mqtt = True
        self.mqtt_busy_connecting = False
        self.mqtt_connected_succesfully_at_least_once = False
        self.mqtt_last_disconnect_timestamp = 0
        self.disable_security = False
        self.mqtt_username = 'candle'
        self.mqtt_password = 'smarthome'

        self.query_transfers = {} # details about sentences that Snips is currently analyzing

        # SECOND MQTT CLIENT
        self.mqtt_second_client = None
        self.mqtt_second_connected = False
        self.last_on_second_disconnect_time = 0 # attempt to avoid snips restart loops

        # Things
        self.got_good_things_list = False # will be true after the first sucesful call to the API

        self.periodic_mqtt_attempts = 0
        self.periodic_voco_attempts = 0
        self.last_time_main_controller_missing_warning_spoken = 0
        self.should_restart_snips = False
        self.last_things_update_time = 0 # The try_updating_things method is limited to run at most once a minute

        # Things scanner
        self.confidence_score_threshold = 0.5

        # Voice settings
        self.voice_accent = "en-GB"
        self.voice_pitch = "1.2"
        self.voice_speed = "0.9"
        self.sound_detection = False

        self.generic_properties = ["level","levels","value","values","states","all values","all levels"]
        self.numeric_property_names = ["first","second","third","fourth","fifth","sixth","seventh"]

        self.get_all_properties_allowed_list = ['temperature','humidity','weather prediction','weather','song','artist','raining','snowing','playing'] # if the user asks for these properties, then allow properties to be listed from all devices
        self.get_all_properties_not_allowed_list = ['state','level','value'] # because they are too vague, the user cannot ask for a list of all values/states of these property names

        self.time_zone = str(time.tzname[0])
        self.seconds_offset_from_utc = 7200 # Used for quick calculations when dealing with timezones.
        self.last_slow_loop_time = time.time()
        self.addon_start_time = time.time()

        self.slow_loop_interval = 15 # seconds.
        self.current_utc_time = 0

        # Injection
        self.snips_clear_injections_first = True
        self.minimum_injection_interval = 120  # Minimum amount of seconds between new thing/property name injection attempts.
        self.last_injection_request_time = 0 #time.time() - self.minimum_injection_interval #datetime.utcnow().timestamp() #0 # The last time the things/property names list was sent to Snips.
        self.last_succesful_injection_time = time.time() - (3600 * 12)
        self.force_injection = True # On startup, force an injection of all the names
        self.injection_level = 0 # increases as long as a more complicated injections keeps succeeding

        self.preparing_an_injection = False
        self.injection_requested = False # becomes true once an injection message has been sent to MQTT
        self.injection_in_progress = False # becomes true after an MQTT message is received that snips is injecting
        self.initial_injection_completed = False # Snips can't really understand the device and their properties until this is complete.

        self.possible_injection_failure = False

        self.injection_timeout_count = 0

        #


    def set_paths(self):
        self.addon_dir_path = os.path.join(self.user_profile['addonsDir'], self.addon_name)
        self.data_dir_path = os.path.join(self.user_profile['dataDir'], self.addon_name)
        self.persistence_file_path = os.path.join(self.data_dir_path, 'persistence.json')
        self.bluetooth_persistence_file_path = os.path.join(self.user_profile['dataDir'], 'bluetoothpairing', 'persistence.json')
        self.external_picture_drop_dir = os.path.join(self.data_dir_path, 'sendme')

        # Wakeword
        self.llm_data_dir_path = os.path.join(self.data_dir_path, 'llm')
        self.wakeword_models_dir_path = os.path.join(self.addon_dir_path,'llm','wakeword')
        self.wakeword_data_dir = os.path.join(self.llm_data_dir_path,'wakeword')
        self.hey_candle_wakeword_model_path = os.path.join(self.wakeword_models_dir_path,'hey_candle.tflite')
        self.custom_wakeword_model_path = os.path.join(self.wakeword_data_dir,'custom.tflite')

        # Text to speech
        self.nanotts_path = os.path.join(self.addon_dir_path,'tts64','nanotts64')
        self.tts_path = os.path.join(self.addon_dir_path,'tts64')
        self.llm_tts_dir_path = os.path.join(self.llm_data_dir_path, 'tts')
        self.phonon_dir_path = os.path.join(self.llm_tts_dir_path, 'phonon')
        self.response_wav = os.path.join(os.sep,"tmp","response.wav")
        self.response2_wav = os.path.join(os.sep,"tmp","response2.wav")

        # Speech to text
        self.recording_dir_path = os.path.join(self.data_dir_path, 'recording')
        self.llm_stt_dir_path = os.path.join(self.llm_data_dir_path, 'stt')
        self.llm_stt_binary_path = os.path.join(self.addon_dir_path,'llm','stt', self.llm_stt_binary_name)
        fast_stt_binary_path = os.path.join(self.addon_dir_path,'llm','stt', self.llm_stt_fast_binary_name)
        if cpu_has_feature('asimddp') and cpu_has_feature('asimdhp') and os.path.isfile(fast_stt_binary_path):
            self.llm_stt_binary_path = fast_stt_binary_path

        # Assistant
        self.llm_assistant_addon_dir_path = os.path.join(self.addon_dir_path,'llm','assistant')
        self.llm_assistant_data_dir_path = os.path.join(self.llm_data_dir_path, 'assistant')
        self.llm_assistant_binary_path = os.path.join(self.llm_assistant_addon_dir_path,self.llm_assistant_binary_name)
        if cpu_has_feature('asimddp'):
            self.llm_assistant_binary_path = os.path.join(self.llm_assistant_addon_dir_path,self.llm_assistant_fast_binary_name)
        self.llm_generated_text_file_path = '/tmp/assistant_generated.txt'
        self.llm_assistant_output_file_path = '/tmp/assistant_output.txt'

        # Snips
        self.snips_path = os.path.join(self.addon_dir_path,'snips64')
        self.models_path = os.path.join(self.addon_dir_path,"models")
        self.lang_path = os.path.join(self.models_path,"lang") # this is actually used by nanotts, so may be in a strange location at the moment.
        self.assistant_path = os.path.join(self.models_path,"assistant")
        self.g2p_models_path = os.path.join(self.models_path,"g2p-models")
        self.work_path = os.path.join(self.data_dir_path,'work')
        self.snips_data_injections_dir_path = os.path.join(self.work_path,'injections')
        self.toml_path = os.path.join(self.models_path,"candle.toml") # let Snips also respond to 'hey Candle'

        # Matrix
        self.matrix_data_store_path = self.data_dir_path
        self.matrix_keys_store_path = os.path.join(self.matrix_data_store_path, "keys.txt")
        self.matrix_temp_ogg_file = os.path.join(os.sep, "tmp","matrix_audio_file.ogg")

        # Signal
        self.local_share_dir_path = os.path.join(os.path.expanduser("~"),'.local','share')
        self.signal_cli_share_path = os.path.join(self.local_share_dir_path,'signal-cli')
        self.signal_cli_local_share_data_path = os.path.join(self.signal_cli_share_path,'data')
        self.signal_cli_path = os.path.join(self.addon_dir_path,"signal","signal-cli64")
        self.signal_cli_accounts_file_path = os.path.join(self.data_dir_path,'data','accounts.json')

        # Sound effects. These are the names of files in the sounds folder
        self.start_of_input_sound = "start_of_input"
        self.end_of_input_sound = "end_of_input"
        self.alarm_sound = "alarm"

        # Make sure all the folders exist
        for dir_path in [self.data_dir_path, self.wakeword_data_dir, self.llm_tts_dir_path, self.recording_dir_path, self.llm_stt_dir_path, self.llm_assistant_data_dir_path, self.work_path, self.local_share_dir_path]:
            try:
                os.makedirs(dir_path, exist_ok=True)
            except Exception as ex:
                print("Error, could not create folder " + str(dir_path) + ": " + str(ex))

        # Make sure all binaries exist and are executable
        binary_paths = [self.llm_assistant_binary_path, self.llm_stt_binary_path, self.nanotts_path, self.signal_cli_path]
        if os.path.isdir(self.snips_path):
            for file_name in os.listdir(self.snips_path):
                if file_name.startswith('snips'):
                    binary_paths.append(os.path.join(self.snips_path, file_name))
        else:
            print("ERROR, Snips folder is missing: " + str(self.snips_path))

        for binary_path in binary_paths:
            if os.path.isfile(binary_path):
                try:
                    os.chmod(binary_path, 0o755)
                except Exception as ex:
                    print("Error, could not make file executable: " + str(ex))
            else:
                print("ERROR, missing file: " + str(binary_path))

        if not os.path.exists(self.hey_candle_wakeword_model_path):
            print("\nERROR, missing hey_candle wakeword model")

        try:
            self.link_signal_data_dir()
        except Exception as ex:
            print("Error, could not create a link for the Signal data: " + str(ex))


    # Signal-cli stores its data in .local/share/signal-cli. Here that is turned into a symlink to Voco's data folder, so that it's part of backups.
    def link_signal_data_dir(self):
        if os.path.islink(self.signal_cli_share_path):
            if os.path.realpath(self.signal_cli_share_path) == os.path.realpath(self.data_dir_path):
                return
            os.remove(self.signal_cli_share_path) # points to the wrong folder

        elif os.path.isdir(self.signal_cli_share_path):
            target_data_path = os.path.join(self.data_dir_path,'data')
            if os.path.isfile(os.path.join(self.signal_cli_local_share_data_path,'accounts.json')) and not os.path.isfile(self.signal_cli_accounts_file_path):
                print("signal-cli: copying data dir from .local/share/signal-cli to Voco data dir")
                shutil.copytree(self.signal_cli_local_share_data_path, target_data_path, dirs_exist_ok=True)
            shutil.rmtree(self.signal_cli_share_path)

        os.symlink(self.data_dir_path, self.signal_cli_share_path)


    def load_persistent_data(self):
        self.save_to_persistent_data = False
        self.persistent_data_lock = threading.Lock()
        self.persistent_data = {}
        self.first_run = False

        if os.path.isfile(self.persistence_file_path):
            try:
                with open(self.persistence_file_path) as f:
                    self.persistent_data = json.load(f)
            except Exception as ex:
                print("caught ERROR parsing loaded persistent data: " + str(ex))
                # keep a copy of the damaged file, as it will be overwritten
                shutil.copyfile(self.persistence_file_path, self.persistence_file_path + '.damaged')

        if not isinstance(self.persistent_data, dict) or len(self.persistent_data) == 0:
            self.first_run = True
            self.persistent_data = {}

        try:
            self.update_network_info()
            print("self.ip_address: ", self.ip_address)
        except Exception as ex:
            print("Error getting ip address: " + str(ex))

        self.matrix_display_name = "Candle"
        if not "candle" in self.hostname.lower():
            self.matrix_display_name += " " + str(self.hostname)

        matrix_device_name = self.matrix_display_name
        if matrix_device_name == 'Candle':
            matrix_device_name = "candle_" + randomWord()

        site_id = self.persistent_data.get('site_id') or generate_random_string(8)

        # Add some things to the persistent data if they aren't in there already.
        defaults = {
            'site_id': site_id,
            'listening': True,
            'feedback_sounds': True,
            'assistant': True, # may the assistant be used to answer questions?
            'chatting': True, # is chatting via the Matrix network allowed?
            'action_times': [],
            'speaker_volume': 70,
            'microphone_gain': 80,
            'audio_output': None,
            'audio_input': None,
            'bluetooth_device_mac': None,

            'is_satellite': False,
            'mqtt_server': self.internal_ip,
            'main_site_id': site_id, # satellites use this to remember what the main voco server is
            'main_controller_hostname': self.hostname,
            'main_controller_ip': self.internal_ip,
            'local_thing_titles': [], # the previously known thing titles of this controller
            'all_thing_titles': [], # the previously known thing titles in the entire local network (including satellites)

            'signal_type': 'link', # other option would be 'account', if the user provides a phone number for new signal account
            'signal_linked': False,
            'signal_phone_number': None,
            'signal_group_id': '',

            'matrix_candle_username': "candle_" + randomWord(6),
            'matrix_candle_password': randomPassword(16),
            'matrix_device_name': matrix_device_name,
            'matrix_device_id': generate_matrix_device_id(), # 10 uppercase characters

            'llm_wakeword_model': 'voco',
            'llm_tts_model': 'voco',
            'llm_stt_model': 'voco',
            'llm_assistant_model': 'voco',
        }
        for key, value in defaults.items():
            if key not in self.persistent_data:
                self.persistent_data[key] = value
                self.save_to_persistent_data = True

        for key in ['mqtt_server','main_controller_ip']:
            if self.persistent_data[key] in ['localhost','0.0.0.0','127.0.0.1']:
                self.persistent_data[key] = self.internal_ip

        if self.persistent_data['is_satellite'] == False and self.persistent_data['main_controller_hostname'] != self.hostname:
            self.persistent_data['main_controller_hostname'] = self.hostname
            self.persistent_data['main_controller_ip'] = self.internal_ip
            self.save_to_persistent_data = True

        # a dictionary with per-satellite lists of thing titles received from those satellites. Rebuilt after each restart
        self.persistent_data['satellite_thing_titles'] = {}

        self.replace_old_voice()
        self.replace_old_assistant()

        # Which of the more advanced AI models does the user want to use?
        self.llm_wakeword_enabled = str(self.persistent_data['llm_wakeword_model']) != 'voco'
        self.llm_stt_enabled = str(self.persistent_data['llm_stt_model']) != 'voco'
        self.llm_tts_enabled = str(self.persistent_data['llm_tts_model']) != 'voco'
        self.llm_assistant_enabled = str(self.persistent_data['llm_assistant_model']) != 'voco'

        # Get token from persistent data. A config setting will still override it.
        self.token = self.persistent_data.get('token')


    # Voco used to have voices from Kitten TTS and Piper. If one of those was selected, then switch to the basic voice, which always works.
    def replace_old_voice(self):
        if self.persistent_data['llm_tts_model'] not in [details['model'] for details in llm_models.TTS_MODELS.values()]:
            print("The voice " + str(self.persistent_data['llm_tts_model']) + " no longer exists. Switching to the basic voice.")
            self.persistent_data['llm_tts_model'] = 'voco'
            self.save_to_persistent_data = True

        # Remove what Voco downloaded for the old voices
        try:
            shutil.rmtree(os.path.join(self.llm_tts_dir_path, 'kittentts'), ignore_errors=True)
            shutil.rmtree(os.path.join(self.llm_data_dir_path, 'tts_cache'), ignore_errors=True)
            for file_name in os.listdir(self.llm_tts_dir_path):
                if file_name.endswith(('.onnx','.onnx.json')):
                    os.remove(os.path.join(self.llm_tts_dir_path, file_name))
        except Exception as ex:
            print("Error, could not remove the files of the old voices: " + str(ex))


    # The list of assistant models changes over time. Don't leave the user without an assistant if theirs is no longer on it.
    def replace_old_assistant(self):
        if self.persistent_data['llm_assistant_model'] not in [details['model'] for details in llm_models.ASSISTANT_MODELS.values()]:
            print("The assistant model " + str(self.persistent_data['llm_assistant_model']) + " no longer exists. Switching to " + str(llm_models.DEFAULT_ASSISTANT_MODEL))
            self.persistent_data['llm_assistant_model'] = llm_models.DEFAULT_ASSISTANT_MODEL
            self.save_to_persistent_data = True

        for file_name in llm_models.OLD_ASSISTANT_MODELS:
            try:
                model_path = os.path.join(self.llm_assistant_data_dir_path, file_name)
                if os.path.exists(model_path):
                    print("Deleting an old assistant model: " + str(file_name))
                    os.remove(model_path)
            except Exception as ex:
                print("Error, could not remove an old assistant model: " + str(ex))


    def load_llm_models_lists(self):
        self.llm_wakeword_models = llm_models.get_wakeword_models(self.wakeword_models_dir_path, self.custom_wakeword_model_path)
        self.llm_tts_models = copy.deepcopy(llm_models.TTS_MODELS)
        self.llm_stt_models = copy.deepcopy(llm_models.STT_MODELS)
        self.llm_assistant_models = copy.deepcopy(llm_models.ASSISTANT_MODELS)

        if os.path.exists(self.custom_wakeword_model_path):
            self.llm_wakeword_models['Custom']['downloaded'] = True

        self.llm_models = {
            'wakeword': {'list':self.llm_wakeword_models,'active':self.persistent_data['llm_wakeword_model']},
            'tts': {'list':self.llm_tts_models,'active':self.persistent_data['llm_tts_model']},
            'stt': {'list':self.llm_stt_models,'active':self.persistent_data['llm_stt_model']},
            'assistant': {'list':self.llm_assistant_models,'active':self.persistent_data['llm_assistant_model']}
        }
        self.update_phonon_details()
        self.update_assistant_details()


    # Figure out how powerful this controller is
    def check_hardware(self):
        self.controller_model = str(run_command("cat /proc/device-tree/model")).replace('\x00','').strip()
        self.controller_pi_version = 3
        if 'aspberry' in self.controller_model:
            model_match = re.search(r'Raspberry Pi (?:Compute Module )?(\d+)', self.controller_model) # "Raspberry Pi 4 Model B", "Raspberry Pi Compute Module 4". The Zero 2 is comparable to a Pi 3.
            if model_match:
                self.controller_pi_version = int(model_match.group(1))

        self.total_memory = 0
        self.used_memory = None
        self.free_memory = 0
        self.check_available_memory()

        self.hardware_score = (self.controller_pi_version * 5) + math.floor(self.total_memory / 1000)
        self.fastest_controller_score = 0

        if self.controller_pi_version > 4 and self.total_memory > 5000:
            self.llm_assistant_words_to_generate = 500

        self.free_disk_space = int(shutil.disk_usage(self.llm_tts_dir_path).free / 1000000) # in MB


    # Find the available speakers and microphones
    def check_audio_hardware(self):
        self.pipewire_data = {'sinks':{},'sources':{},'default_audio_sink_name':None,'default_audio_sink_nice_name':None,'default_audio_sink_id':None,'default_audio_source_name':None,'default_audio_source_nice_name':None,'default_audio_source_id':None}
        self.pipewire_enabled = 'bin/pipewire' in run_command('ps aux').lower()
        if self.pipewire_enabled:
            self.pipewire_data = get_pipewire_audio_controls(False) # True = debug

        self.audio_controls = get_audio_controls(False) # True = debug enabled

        # create list of human readable audio-only output options for thing property
        self.audio_input_options = []
        self.audio_output_options = []
        if self.pipewire_enabled:
            self.audio_input_options = [str(source['nice_name']) for source in self.pipewire_data['sources'].values()]
            self.audio_output_options = [str(sink['nice_name']) for sink in self.pipewire_data['sinks'].values()]

            # The names that Pipewire uses can be different from the names that were used in the past
            if self.persistent_data['audio_output'] not in self.audio_output_options and self.pipewire_data['default_audio_sink_nice_name'] != None:
                self.persistent_data['audio_output'] = str(self.pipewire_data['default_audio_sink_nice_name'])
                self.save_to_persistent_data = True

            if self.persistent_data['audio_input'] not in self.audio_input_options and self.pipewire_data['default_audio_source_nice_name'] != None:
                self.persistent_data['audio_input'] = str(self.pipewire_data['default_audio_source_nice_name'])
                self.save_to_persistent_data = True

        else:
            self.audio_output_options = [str(option['human_device_name']) for option in self.audio_controls]

        if self.persistent_data['audio_output'] == None:
            self.persistent_data['audio_output'] = 'Built-in headphone jack'
            if len(self.audio_output_options) > 0:
                self.persistent_data['audio_output'] = self.audio_output_options[0]
            self.save_to_persistent_data = True

        self.capture_devices = self.scan_alsa('capture')


    # Switch to the speaker and microphone that the user prefers
    def select_audio_devices(self):
        self.update_speaker_variables()

        if self.DEBUG:
            print("detected microphones: \n" + str(self.capture_devices))

        # first, the microphone
        if len(self.capture_devices) == 0:
            if self.DEBUG:
                print("Missing microphone (no attached microphones spotted)")
            self.missing_microphone = True

        elif self.microphone == 'Auto':
            self.microphone = self.capture_devices[ len(self.capture_devices) - 1 ] # select the last microphone from the list, which will match the initial record card ID and record device ID that scan_alsa has extracted earlier.
            if self.DEBUG:
                print("Microphone was auto-detected. Set to: " + str(self.microphone))

        if not self.microphone in self.capture_devices:
            if self.DEBUG:
                print("Warning, the selected microphone doesn't seem to be available in the list of detected microphones. Setting missing microphone to true.")
            self.missing_microphone = True

        try:
            # The names of the microphones end with the card ID and the device ID. For example: "Attached device, channel 2 (1,1)"
            microphone_ids = re.search(r'\((\d+),(\d+)\)$', str(self.microphone))
            if microphone_ids:
                self.capture_card_id = int(microphone_ids.group(1))
                self.capture_device_id = int(microphone_ids.group(2))

            if self.pipewire_enabled == False:
                # Force the audio_output. The default on the WebThings image is HDMI.
                speaker_ids = {'Auto':0, 'Headphone jack':1, 'HDMI':2}
                if self.speaker == "Bluetooth speaker":
                    time.sleep(10) # give BluetoothPairing some time to reconnect to the speaker
                    if self.bluetooth_device_check() == False:
                        self.speaker = 'Auto'

                if self.speaker in speaker_ids:
                    if self.DEBUG:
                        print("Setting Pi audio_output to: " + str(self.speaker))
                    run_command("amixer cset numid=3 " + str(speaker_ids[self.speaker]))
                    self.set_system_volume_level()

        except Exception as ex:
            print("error setting initial audio_output settings: " + str(ex))

        # Set the correct initial speaker and microphone gain volume
        try:
            self.set_speaker_volume(self.persistent_data['speaker_volume'])
            self.set_microphone_gain(self.persistent_data['microphone_gain'])
        except Exception as ex:
            print("Could not set initial audio volume: " + str(ex))

        if self.missing_microphone == True:
            self.set_status_on_thing("No microphone")


    def set_status_on_thing(self,status_string):
        """Set a string to the status property of the snips thing """
        if self.DEBUG:
            print("Setting status on thing to: " +str(status_string))
        try:
            if self.devices['voco'] != None:
                self.devices['voco'].properties['status'].update( str(status_string) )
        except:
            if self.DEBUG:
                print("Error setting status of voco device")


    # Turn Snips services on or off
    def set_snips_state(self, active=False):
        if self.persistent_data['listening'] != active:
            if self.DEBUG:
                print("Changing listening state to: " + str(active))
            self.persistent_data['listening'] = active
            self.save_to_persistent_data = True #self.save_persistent_data()
            if self.devices['voco'] != None:
                self.devices['voco'].properties['listening'].update( bool(active) )

        if self.token != None:
            try:
                if active == True:
                    self.set_status_on_thing("Listening")
                else:
                    self.set_status_on_thing("Not listening")
            except Exception as ex:
                print("Error setting listening state: " + str(ex))
        else:
            self.set_status_on_thing("Open the Voco page first")

        if active and self.llm_enabled and self.llm_wakeword_enabled and self.llm_wakeword_started == False:
            if self.DEBUG:
                print("listening state was enabled, so restarting wakeword thread: ")
            self.start_wakeword_thread()


    def set_feedback_sounds(self,state):
        if self.DEBUG:
            print("User wants to switch feedback sounds to: " + str(state))
        try:
            self.devices['voco'].properties['feedback-sounds'].update( bool(state) )
            if bool(self.persistent_data['feedback_sounds']) != bool(state):
                self.persistent_data['feedback_sounds'] = bool(state)
                self.save_to_persistent_data = True #self.save_persistent_data()
        except Exception as ex:
            if self.DEBUG:
                print("Error settings Snips feedback sounds preference: " + str(ex))


    # Whether or not (voice) commands may be parsed by the AI assistant
    def set_assistant(self,state):
        if self.DEBUG:
            print("User wants to switch assistant to: " + str(state))
        try:
            self.devices['voco'].properties['assistant'].update( bool(state) )
            if bool(self.persistent_data['assistant']) != bool(state):
                self.persistent_data['assistant'] = bool(state)
                self.save_to_persistent_data = True #self.save_persistent_data()
        except Exception as ex:
            if self.DEBUG:
                print("Error settings AI assistant command parsing preference: " + str(ex))


    def set_sound_detected(self,state):
        if self.DEBUG:
            print("Updating sound detected property to: " + str(state))
        try:
            self.devices['voco'].properties['sound_detected'].update( bool(state) )
        except Exception as ex:
            if self.DEBUG:
                print("Error updating sound detection property: " + str(ex))


    def remove_thing(self, device_id):
        try:
            obj = self.get_device(device_id)
            self.handle_device_removed(obj)                     # Remove voco thing from device dictionary
            if self.DEBUG:
                print("User removed Voco device")
        except:
            if self.DEBUG:
                print("Could not remove things from devices")


    def start_pairing(self, timeout):
        """
        Start the pairing process. This starts when the user presses the + button on the things page.

        timeout -- Timeout in seconds at which to quit pairing
        """
        if self.pairing:
            return

        self.pairing = True
        return


    def cancel_pairing(self):
        """Cancel the pairing process."""
        self.pairing = False
        if self.DEBUG:
            print("End of pairing process. Checking if a new injection is required.")

        self.last_things_update_time = 0
        # Get all the things via the API.
        self.try_updating_things()


    def unload(self):
        if self.DEBUG:
            print("")
            print("In unload. Shutting down Voco.")
            print("")

        self.running = False
        self.send_mqtt_ping(broadcast=True,ping_type='goodbye')

        # inform main server we're no longer up and running. We ask the main server to ignore our things.
        if self.persistent_data['is_satellite']:
            self.satellite_should_act_on_intent = False

        self.threads_must_stop.set()
        self.unmute()

        self.kill_llm()
        if self.DEBUG:
            print("unload: beyond kill_llm")

        if self.matrix_started:
            self.matrix_started = False
            if self.DEBUG:
                print("should send message to Matrix that Voco is going offline")
            time.sleep(.5)

        self.save_persistent_data()
        os.system('(sleep 1; pkill -f snips) &')
        self.stop_snips()
        if self.DEBUG:
            print("unload: beyond stop_snips")

        if self.mqtt_client != None:
            self.mqtt_client.loop_stop()
            self.mqtt_client.disconnect() # disconnect
            time.sleep(1)

        if self.DEBUG:
            print("VOCO shutdown complete. Talk to you later!")
            print("")

"""Voco API handler."""

import os
import sys
import json
import time
import socket
import threading
from datetime import datetime, timezone

from .util import avahi_detect_gateways
from .llm_models import PHONON_PREFIX

try:
    from gateway_addon import APIHandler, APIResponse
except:
    print("Import APIHandler and APIResponse from gateway_addon failed. Use at least WebThings Gateway version 0.10")
    sys.exit(1)


class VocoAPIHandler(APIHandler):
    """Voco API handler."""

    def __init__(self, adapter, verbose=False):
        """Initialize the object."""

        self.adapter = adapter
        self.addon_name = 'voco-handler'
        self.DEBUG = self.adapter.DEBUG
        self.DEBUG2 = self.adapter.DEBUG2

        if self.DEBUG:
            print("initial hostname: " + str(socket.gethostname()))

        # Intiate extension addon API handler
        try:
            manifest_fname = os.path.join(
                os.path.dirname(__file__),
                '..',
                'manifest.json'
            )

            with open(manifest_fname, 'rt') as f:
                manifest = json.load(f)

            APIHandler.__init__(self, manifest['id'])

            if self.DEBUG:
                print("self.manager_proxy = " + str(self.manager_proxy))
                print("Created new API HANDLER: " + str(manifest['id']))

        except Exception as e:
            print("Error, failed to init UX extension API handler: " + str(e))

#
#  HANDLE REQUEST
#
    def json_response(self, data, status=200):
        return APIResponse(
            status=status,
            content_type='application/json',
            content=json.dumps(data),
        )


    def handle_request(self, request):
        """
        Handle a new API request for this handler.

        request -- APIRequest object
        """

        try:
            if request.method == 'GET' and request.path == '/ping':
                return self.json_response({'state': True, 'satellite_targets':self.adapter.satellite_targets, 'site_id':self.adapter.persistent_data['site_id'] })

            if request.method != 'POST':
                return APIResponse(status=404)

            if self.DEBUG2:
                print("API handler is being called: " + str(request.path))

            path_handlers = {
                '/init': self.handle_init,
                '/poll': self.handle_poll,
                '/overlay_poll': self.handle_overlay_poll,
                '/parse': self.handle_parse,
                '/update': self.handle_update,
            }

            ajax_handlers = {
                'matrix_init': self.ajax_matrix_init,
                'create_matrix_account': self.ajax_create_matrix_account,
                'provide_matrix_account': self.ajax_provide_matrix_account,
                'invite': self.ajax_invite,
                'kick': self.ajax_kick,
                'refresh_matrix_members': self.ajax_refresh_matrix_members,
                'close_proxy': self.ajax_close_proxy,
                'exit': self.ajax_exit,
                'llm_init': self.ajax_llm_init,
                'set_llm': self.ajax_set_llm,
                'delete_llm': self.ajax_delete_llm,
                'llm_reset_assistant': self.ajax_llm_reset_assistant,
                'clear_info_to_show': self.ajax_clear_info_to_show,
                'llm_generate_text': self.ajax_llm_generate_text,
                'speak': self.ajax_speak,
                'link_signal': self.ajax_link_signal,
                'link_signal_poll': self.ajax_link_signal,
                'after_link_signal': self.ajax_after_link_signal,
            }

            handler = path_handlers.get(request.path)
            if request.path == '/ajax':
                handler = ajax_handlers.get(str(request.body['action']))

            if handler == None:
                if self.DEBUG:
                    print("API got request at an unsupported path: ", request.path)
                return APIResponse(status=404)

            return handler(request)

        except Exception as ex:
            print("Voco API handler: failed to handle API request: " + str(ex))
            return self.json_response("API Error", status=500)


    def ajax_matrix_init(self, request):
        matrix_candle_username = self.adapter.persistent_data['matrix_candle_username']

        matrix_server = "..."
        if 'matrix_server' in self.adapter.persistent_data:
            matrix_server = str(self.adapter.persistent_data['matrix_server'])
            matrix_candle_username = '@' + str(self.adapter.persistent_data['matrix_candle_username']) + ':' + str(self.adapter.persistent_data['matrix_server'])

        matrix_username = "..."
        if 'matrix_username' in self.adapter.persistent_data:
            matrix_username = str(self.adapter.persistent_data['matrix_username'])

        has_matrix_token = False
        if 'matrix_token' in self.adapter.persistent_data:
            has_matrix_token = True

        return self.json_response({'state': True,
                    'matrix_server': matrix_server,
                    'matrix_username': matrix_username,
                    'matrix_candle_username': matrix_candle_username,
                    'has_matrix_token': has_matrix_token})


    def ajax_create_matrix_account(self, request):
        state = False
        if self.DEBUG:
            print('ajax handling create_matrix_account')

        try:
            if 'matrix_password' in request.body and 'matrix_username' in request.body and 'matrix_server' in request.body:
                self.adapter.matrix_busy_registering = True

                create_account_for_user = False

                self.adapter.persistent_data['matrix_server'] = str(request.body['matrix_server'])
                self.adapter.matrix_server = 'https://' + str(request.body['matrix_server'])

                if 'matrix_username' in request.body and 'matrix_password' in request.body:
                    create_account_for_user = True
                    self.adapter.persistent_data['matrix_username'] = str(request.body['matrix_username']) # this is only the first, local part of the ID (between @ and :)

                # TODO: isn't the first invite a separate api call now?
                elif 'invite_username' in request.body:
                    if request.body['invite_username'].startswith("@") and ":" in request.body['invite_username']:
                        self.adapter.persistent_data['matrix_invite_username'] = str(request.body['invite_username']) # this is the full username on a (likely different) server. E.g. @user:example.org

                if self.DEBUG:
                    print("api handler: calling create_matrix_account")
                state = self.adapter.create_matrix_account(str(request.body['matrix_password']),create_account_for_user)
                if self.DEBUG:
                    print("api handler: state from create_matrix_account: " + str(state))

                self.adapter.matrix_busy_registering = False

            else:
                if self.DEBUG:
                    print("not all required parameters for creating an account were provided")

        except Exception as ex:
            print("Error handling create new Matrix account: " + str(ex))

        return self.json_response({'state' : state, 'message' : '','matrix_candle_username':self.adapter.persistent_data['matrix_candle_username'] })


    def ajax_provide_matrix_account(self, request):
        state = False
        if self.DEBUG:
            print('ajax handling provide_matrix_account')

        try:
            if 'invite_username' in request.body and 'matrix_server' in request.body:
                self.adapter.matrix_busy_registering = True

                if self.DEBUG:
                    print("request.body['matrix_server']: " + str(request.body['matrix_server']))

                self.adapter.persistent_data['matrix_server'] = str(request.body['matrix_server'])
                self.adapter.matrix_server = 'https://' + str(request.body['matrix_server'])
                if self.DEBUG:
                    print("self.adapter.persistent_data['matrix_server']: " + str(self.adapter.persistent_data['matrix_server']))

                self.adapter.persistent_data['matrix_invite_username'] = str(request.body['invite_username'])

                if self.DEBUG:
                    print("api handler: calling create_matrix_account")
                state = self.adapter.create_matrix_account("no_account_needed", False) # False, as in don't also create an account for the user. The password here isn't needed, since the value from persistent data will be used.
                if self.DEBUG:
                    print("api_handler: returned state from provide_matrix_account: " + str(state))

                self.adapter.matrix_busy_registering = False

                # TODO: is adding the username to the invite queue overkill? Isn't the user already invited through the room creation process?
                if state:
                    # oddly, the matrix really had never been started before, the create_account call would have now run endless, resulting in a timeout of this api request.
                    # So if we end up here, the main loop must already have been running when the create_account api call happened. In this case it turns into a normal invite.
                    self.adapter.matrix_invite_queue.put( str(request.body['invite_username']) )
            else:
                if self.DEBUG:
                    print("not all required parameters for creating an account were provided")

        except Exception as ex:
            print("Error handling create new Matrix account: " + str(ex))

        return self.json_response({'state' : state, 'message' : '' })


    def ajax_invite(self, request):
        state = False
        if self.DEBUG:
            print('ajax handling matrix user invite')

        try:
            if 'username' in request.body:
                username = str(request.body['username'])
                if username.startswith('@') and ":" in username:
                    candle_username = '@' + str(self.adapter.persistent_data['matrix_candle_username']) + ':' + str(self.adapter.persistent_data['matrix_server'])

                    if username != candle_username:
                        if self.DEBUG:
                            print("adding invited user into invite queue: " + str(username))
                        self.adapter.matrix_invite_queue.put(username)
                        state = True
                else:
                    if self.DEBUG:
                        print("not a valid matrix username")

            else:
                if self.DEBUG:
                    print("not all required parameters for inviting a user were provided")

        except Exception as ex:
            print("Error handling invite matrix user: " + str(ex))

        return self.json_response({'state' : state, 'message' : '' })


    def ajax_kick(self, request):
        state = False
        if self.DEBUG:
            print('ajax handling matrix user kick')

        try:
            if 'username' in request.body:
                username = str(request.body['username'])
                if username.startswith('@') and ":" in username:
                    candle_username = '@' + str(self.adapter.persistent_data['matrix_candle_username']) + ':' + str(self.adapter.persistent_data['matrix_server'])

                    if username != candle_username:
                        if self.DEBUG:
                            print("adding user into kick queue: " + str(username))
                        self.adapter.matrix_kick_queue.put(username)
                        state = True
                else:
                    if self.DEBUG:
                        print("not a valid matrix username")

            else:
                if self.DEBUG:
                    print("not all required parameters for kicking a user were provided")

        except Exception as ex:
            print("Error handling kick matrix user: " + str(ex))

        return self.json_response({'state' : state, 'message' : '' })


    def ajax_refresh_matrix_members(self, request):
        state = True
        if self.DEBUG:
            print('ajax handling refresh_matrix_members request')
        self.adapter.refresh_matrix_members = True

        return self.json_response({'state' : state, 'message' : '' })


    def ajax_close_proxy(self, request):
        if self.DEBUG:
            print('ajax handling close_proxy request')
        self.adapter.close_proxy()

        return self.json_response({'state' : True})


    def ajax_exit(self, request):
        if self.DEBUG:
            print('ajax handling exit request')
        # The gateway will start the addon again. The short delay is there so that the response can still be sent.
        threading.Timer(1, os._exit, [1]).start()

        return self.json_response({'state' : True})


    def ajax_llm_init(self, request):
        state = True
        if self.DEBUG:
            print('ajax handling llm init')

        self.adapter.check_available_memory()

        return self.json_response({
                  'state' : state,
                  'message' : '',
                  'mqtt_others': self.adapter.mqtt_others,
                  'llm_enabled':self.adapter.llm_enabled,

                  'controller_model': self.adapter.controller_model,
                  'controller_pi_version': self.adapter.controller_pi_version,
                  'device_total_memory': self.adapter.total_memory,
                  'device_free_memory': self.adapter.free_memory,

                  'llm_not_enough_disk_space':self.adapter.llm_not_enough_disk_space,
                  'llm_busy_downloading_models':self.adapter.llm_busy_downloading_models,

                  'llm_models':self.adapter.llm_models,

                  'llm_wakeword_models': self.adapter.llm_wakeword_models,
                  'llm_wakeword_model': self.adapter.persistent_data['llm_wakeword_model'],
                  'llm_wakeword_started': self.adapter.llm_wakeword_started,

                  'llm_tts_enabled':self.adapter.llm_tts_enabled,
                  'llm_tts_minimal_memory':self.adapter.llm_tts_minimal_memory,
                  'llm_tts_not_enough_memory':self.adapter.llm_tts_not_enough_memory,
                  'llm_tts_started': self.adapter.llm_tts_started,

                  'llm_stt_enabled':self.adapter.llm_stt_enabled,
                  'llm_stt_minimal_memory':self.adapter.llm_stt_minimal_memory,
                  'llm_stt_not_enough_memory':self.adapter.llm_stt_not_enough_memory,
                  'llm_stt_started': self.adapter.llm_stt_started,

                  'llm_assistant_enabled':self.adapter.llm_assistant_enabled,
                  'llm_assistant_minimal_memory':self.adapter.llm_assistant_minimal_memory,
                  'llm_assistant_not_enough_memory':self.adapter.llm_assistant_not_enough_memory,
                  'llm_assistant_started': self.adapter.llm_assistant_started

              })


    def ajax_set_llm(self, request):
        state = False
        if self.DEBUG:
            print('ajax handling set_llm')
        try:
            if 'llm_wakeword_model' in request.body:
                if self.DEBUG:
                    print("set_llm: wakeword")
                if str(self.adapter.persistent_data['llm_wakeword_model']) != str(request.body['llm_wakeword_model']):
                    self.adapter.persistent_data['llm_wakeword_model'] = str(request.body['llm_wakeword_model'])
                    if self.DEBUG:
                        print("self.adapter.persistent_data['llm_wakeword_model'] is now: " + str(self.adapter.persistent_data['llm_wakeword_model']))
                    self.adapter.llm_should_download = True
                    self.adapter.restart_wakeword = True
                    self.adapter.llm_wakeword_failed = False
                    self.adapter.should_restart_snips = True

            if 'llm_tts_model' in request.body:
                if self.DEBUG:
                    print("set_llm: TTS:  ", self.adapter.persistent_data['llm_tts_model'], " -> ", str(request.body['llm_tts_model']))
                known_voices = [details['model'] for details in self.adapter.llm_tts_models.values()]
                if str(request.body['llm_tts_model']) not in known_voices:
                    print("Error, unknown voice: " + str(request.body['llm_tts_model']))
                elif self.adapter.persistent_data['llm_tts_model'] != str(request.body['llm_tts_model']):
                    self.adapter.persistent_data['llm_tts_model'] = str(request.body['llm_tts_model'])
                    if self.DEBUG:
                        print("self.adapter.persistent_data['llm_tts_model'] is now: ", self.adapter.persistent_data['llm_tts_model'])

                    self.adapter.phonon_voice_changed()
                    self.adapter.llm_should_download = True

            if 'llm_stt_model' in request.body:
                if self.DEBUG:
                    print("set_llm: STT")
                self.adapter.persistent_data['llm_stt_model'] = str(request.body['llm_stt_model'])
                self.adapter.llm_should_download = True

            if 'llm_assistant_model' in request.body:
                if self.DEBUG:
                    print("set_llm: Assistant")
                self.adapter.persistent_data['llm_assistant_model'] = str(request.body['llm_assistant_model'])
                self.adapter.llm_should_download = True

            self.adapter.save_persistent_data()

            if self.adapter.llm_should_download:
                self.adapter.start_llm_servers_thread() # not running yet if only basic options were selected until now

            state = True

        except Exception as ex:
            print("Error in set_llm: " + str(ex))

        return self.json_response({'state' : state})


    def ajax_delete_llm(self, request):
        state = False
        if self.DEBUG:
            print('ajax handling delete_llm')
        try:
            if 'model_type' in request.body and 'model_name' in request.body:
                if str(request.body['model_name']).startswith(PHONON_PREFIX):
                    # The voices share the same files
                    if self.adapter.get_phonon_voice() == None:
                        self.adapter.delete_phonon()
                        state = True
                    return self.json_response({'state' : state})

                # basename makes sure that only files in the models folder can be deleted
                model_path = os.path.join(self.adapter.llm_data_dir_path, os.path.basename(str(request.body['model_type'])), os.path.basename(str(request.body['model_name'])))
                if os.path.isfile(model_path):
                    if self.DEBUG:
                        print("found model file to delete: " + str(model_path))
                    os.remove(model_path)
                    state = True

            # Active models cannot be deleted, but could perhaps do a download of models just to be safe?

        except Exception as ex:
            print("Error in delete_llm: " + str(ex))

        return self.json_response({'state' : state})


    def ajax_llm_reset_assistant(self, request):
        if self.DEBUG:
            print("API got request to reset assistant")
        self.adapter.stop_ai_assistant()
        self.adapter.restart_llm_servers = True
        return self.json_response({'state' : True})


    def ajax_clear_info_to_show(self, request):
        if self.DEBUG:
            print("API got request to clear info_to_show")
        self.adapter.info_to_show = ''
        return self.json_response({'state' : True})


    def ajax_llm_generate_text(self, request):
        state = False
        if 'prompt' in request.body and 'llm_action' in request.body:
            self.adapter.llm_generate_text(str(request.body['prompt']), str(request.body['llm_action']))
            state = True

        return self.json_response({'state' : state})


    def ajax_speak(self, request):
        state = False
        if 'sentence' in request.body and str(request.body['sentence']) != "":
            self.adapter.speak(str(request.body['sentence']))
            state = True

        return self.json_response({'state' : state})


    def ajax_link_signal(self, request):
        action = str(request.body['action'])
        state = False
        if action == 'link_signal':
            if 'phone_number' in request.body and str(request.body['phone_number']).startswith('+') and len(str(request.body['phone_number'])) > 8:
                self.adapter.link_signal(str(request.body['phone_number']))
                state = True
        else:
            state = True

        link_seconds_to_go = round(self.adapter.signal_link_start_timestamp - time.time())

        if self.DEBUG:
            print("link_signal/link_signal_poll:  link_seconds_to_go: ", link_seconds_to_go)

        return self.json_response({
                'state': state,
                'signal_accounts': self.adapter.signal_accounts,
                'signal_accounts_length':len(self.adapter.signal_accounts),
                'signal_started': self.adapter.signal_started,
                'signal_linked': self.adapter.persistent_data['signal_linked'],
                'signal_link_seconds_to_go': link_seconds_to_go,
                'signal_link_messages': self.adapter.signal_link_messages
                })


    def ajax_after_link_signal(self, request):
        state = self.adapter.after_link_signal()

        return self.json_response({
                'state': state,
                'signal_linked':self.adapter.persistent_data['signal_linked'],
                'signal_started':self.adapter.signal_started,
                'signal_accounts': self.adapter.signal_accounts,
                'signal_accounts_length':len(self.adapter.signal_accounts)
                })


    def handle_init(self, request):
        if self.DEBUG:
            print("Handling request to /init")

        try:
            if 'token' in request.body:
                token = str(request.body['token'])
                token = token.replace("\n", "")
                if len(token) > 20:
                    self.adapter.token = token
                    self.adapter.persistent_data['token'] = token
                    self.adapter.save_persistent_data()
            # reset text response in UI
            else:
                print("Error, no jwt in incoming /init request")

            self.adapter.last_text_response = []
            self.adapter.refresh_matrix_members = True

            # Update IP address and hostname
            self.adapter.update_network_info()

            # Ask for latest info from other Voco instances
            if self.adapter.mqtt_client != None:
                self.adapter.mqtt_client.publish("hermes/voco/ping",json.dumps({'ip':self.adapter.ip_address,'site_id':self.adapter.persistent_data['site_id']}))

            self.adapter.satellite_targets = avahi_detect_gateways()
            if self.DEBUG:
                print("self.adapter.satellite_targets: " + str(self.adapter.satellite_targets))

            # Token
            has_token = self.adapter.token != "" and self.adapter.token != None

            # Is satellite
            is_sat = False
            try:
                is_sat = self.adapter.persistent_data['is_satellite']
            except:
                print("Error getting is_satellite from persistent data")

            if self.adapter.persistent_data['mqtt_server'] not in self.adapter.gateways_ip_list and self.adapter.persistent_data['mqtt_server'] != 'localhost' and self.adapter.persistent_data['mqtt_server'] != '0.0.0.0' and self.adapter.persistent_data['mqtt_server'] != '127.0.0.1':
                if self.DEBUG:
                    print("Warning, the current persistent_data['mqtt_server'] IP was not actually spotted in the network by the ARP scan: " + str(self.adapter.persistent_data['mqtt_server']) )

            if self.DEBUG:
                print("- self.adapter.satellite_targets: " + str(self.adapter.satellite_targets))
                print("- has_token: " + str(has_token))
                print("- is_satellite: " + str(is_sat))
                print("- hostname: " + str(self.adapter.hostname))
                print("- mqtt_server: " + str(self.adapter.persistent_data['mqtt_server']))

            # Matrix

            matrix_server = "..."
            if 'matrix_server' in self.adapter.persistent_data:
                matrix_server = str(self.adapter.persistent_data['matrix_server'])

            matrix_username = "..."
            if 'matrix_username' in self.adapter.persistent_data:
                matrix_username = str(self.adapter.persistent_data['matrix_username'])

            has_matrix_token = False
            if 'matrix_token' in self.adapter.persistent_data:
                has_matrix_token = True

            if 'main_controller_hostname' not in self.adapter.persistent_data:
                if self.DEBUG:
                    print("ERROR, needed a strange fix for main_controller_hostname")
                self.adapter.persistent_data['main_controller_hostname'] = self.adapter.hostname

            return self.json_response({'state': True,
                                    'satellite_targets': self.adapter.satellite_targets, # avahi scan results
                                    'connected_satellites': self.adapter.connected_satellites, # controllers in satellite mode that have pinged this controller
                                    'hostname': self.adapter.hostname,
                                    'has_token':has_token,
                                    'is_satellite':is_sat,
                                    'site_id':self.adapter.persistent_data['site_id'],
                                    'main_site_id':self.adapter.persistent_data['main_site_id'],
                                    'mqtt_others': self.adapter.mqtt_others,
                                    'main_controller_hostname':self.adapter.persistent_data['main_controller_hostname'],
                                    'mqtt_server':self.adapter.persistent_data['mqtt_server'],
                                    'mqtt_connected':self.adapter.mqtt_connected,
                                    'mqtt_connected_succesfully_at_least_once':self.adapter.mqtt_connected_succesfully_at_least_once,
                                    'possible_injection_failure':self.adapter.possible_injection_failure,
                                    'matrix_server': matrix_server,
                                    'matrix_username': matrix_username,
                                    'has_matrix_token': has_matrix_token,
                                    'controller_model': self.adapter.controller_model,
                                    'hardware_score': self.adapter.hardware_score,
                                    'llm_assistant_started': self.adapter.llm_assistant_started,
                                    'signal_linked':self.adapter.persistent_data['signal_linked'],
                                    'signal_accounts':self.adapter.signal_accounts,
                                    'debug':self.adapter.DEBUG
                                    })
        except Exception as ex:
            if self.DEBUG:
                print("Error getting init data: " + str(ex))
            return self.json_response({'state': False, 'satellite_targets':{} }, status=500)


    def handle_poll(self, request):
        if self.DEBUG2:
            print("Getting the poll data")

        state = True

        try:
            if self.adapter.matrix_busy_registering == False:
                if 'refresh_matrix_members' in request.body:
                    if bool(request.body['refresh_matrix_members']) == True:
                        self.adapter.refresh_matrix_members = True

            # get generated text
            if self.adapter.llm_busy_generating:
                with open(self.adapter.llm_generated_text_file_path, "r") as f:
                    self.adapter.llm_generated_text = f.read() #generated_text

            llm_folder_size = 0
            try:
                for folder_path, _, file_names in os.walk(self.adapter.llm_data_dir_path):
                    for file_name in file_names:
                        file_path = os.path.join(folder_path, file_name)
                        if os.path.isfile(file_path):
                            llm_folder_size += os.path.getsize(file_path)
                llm_folder_size = round(llm_folder_size / 1024) # in kilobytes

            except Exception as ex:
                print("Error getting llm folder size: " + str(ex))

            action_count = len( self.adapter.persistent_data['action_times'] )

            for i in range(action_count):
                try:
                    utc_timestamp = int(self.adapter.persistent_data['action_times'][i]['moment'])
                    localized_timestamp = int(utc_timestamp) + int(self.adapter.seconds_offset_from_utc)
                    hacky_datetime = datetime.fromtimestamp(localized_timestamp, timezone.utc)

                    clock = {}
                    clock['month'] = hacky_datetime.month
                    clock['day'] = hacky_datetime.day
                    clock['hours'] = hacky_datetime.hour
                    clock['minutes'] = hacky_datetime.minute
                    clock['seconds'] = hacky_datetime.second
                    clock['seconds_to_go'] = utc_timestamp - int(time.time()) #self.adapter.current_utc_time
                    self.adapter.persistent_data['action_times'][i]['clock'] = clock

                except Exception as ex:
                    if self.DEBUG:
                        print("Error calculating time: " + str(ex))
                    state = False

            has_matrix_token = False
            if 'matrix_token' in self.adapter.persistent_data:
                has_matrix_token = True

            matrix_server = "..."
            if 'matrix_server' in self.adapter.persistent_data:
                matrix_server = str(self.adapter.persistent_data['matrix_server'])

            fastest_controller_last_ping_seconds_ago = 0
            if self.adapter.fastest_controller_last_ping_time != 0:
                fastest_controller_last_ping_seconds_ago = int(time.time()) - self.adapter.fastest_controller_last_ping_time

            main_controller_last_ping_seconds_ago = 0
            if self.adapter.main_controller_last_ping_received_time != 0:
                main_controller_last_ping_seconds_ago = int(time.time()) - self.adapter.main_controller_last_ping_received_time

            last_ping_time_seconds_ago = 0
            if self.adapter.last_ping_time != 0:
                last_ping_time_seconds_ago = int(time.time()) - self.adapter.last_ping_time

            last_pong_time_seconds_ago = 0
            if self.adapter.last_pong_time != 0:
                last_pong_time_seconds_ago = int(time.time()) - self.adapter.last_pong_time

            main_controller_goodbye_seconds_ago = 0
            if self.adapter.main_controller_goodbye_timestamp != 0:
                main_controller_goodbye_seconds_ago = int(time.time()) - self.adapter.main_controller_goodbye_timestamp

            last_injection_request_seconds_ago = 0
            if self.adapter.last_injection_request_time != 0:
                last_injection_request_seconds_ago = int(time.time()) - self.adapter.last_injection_request_time

            last_mqtt_disconnect_seconds_ago = 0
            if self.adapter.mqtt_last_disconnect_timestamp != 0:
                last_mqtt_disconnect_seconds_ago = int(time.time()) - self.adapter.mqtt_last_disconnect_timestamp

            return self.json_response({'state': state,
                                    'update': '',
                                    'still_busy_booting':self.adapter.still_busy_booting,
                                    'busy_starting_snips': self.adapter.busy_starting_snips,
                                    'own_ip_address':self.adapter.ip_address,
                                    'mqtt_server':self.adapter.persistent_data['mqtt_server'],
                                    'mqtt_connected':self.adapter.mqtt_connected,
                                    'mqtt_connected_succesfully_at_least_once':self.adapter.mqtt_connected_succesfully_at_least_once,
                                    'periodic_mqtt_attempts':self.adapter.periodic_mqtt_attempts,
                                    'main_controller_hostname':self.adapter.persistent_data['main_controller_hostname'],
                                    'main_controller_ip':self.adapter.persistent_data['main_controller_ip'],
                                    'main_controller_goodbye_seconds_ago':main_controller_goodbye_seconds_ago,
                                    'mqtt_connected_to_ip':self.adapter.mqtt_connected_to_ip,
                                    'mqtt_busy_connecting':self.adapter.mqtt_busy_connecting,
                                    'last_mqtt_disconnect_seconds_ago':last_mqtt_disconnect_seconds_ago,
                                    'internal_ip':self.adapter.internal_ip,
                                    'last_ping_time_seconds_ago':last_ping_time_seconds_ago,
                                    'last_pong_time_seconds_ago':last_pong_time_seconds_ago,
                                    'voco_connected':self.adapter.voco_connected,
                                    'items': self.adapter.persistent_data['action_times'],
                                    'mqtt_others': self.adapter.mqtt_others,
                                    'current_time':self.adapter.current_utc_time,
                                    'text_response':self.adapter.last_text_response,
                                    'llm_busy_generating':self.adapter.llm_busy_generating,
                                    'llm_generated_text':self.adapter.llm_generated_text,
                                    'info_to_show': self.adapter.info_to_show,
                                    'injection_level':self.adapter.injection_level,
                                    'last_injection_request_seconds_ago':last_injection_request_seconds_ago,
                                    'injection_in_progress':self.adapter.injection_in_progress,
                                    'initial_injection_completed':self.adapter.initial_injection_completed,
                                    'missing_microphone':self.adapter.missing_microphone,
                                    'matrix_started':self.adapter.matrix_started,
                                    'matrix_room_members':self.adapter.matrix_room_members,
                                    'has_matrix_token': has_matrix_token,
                                    'matrix_server': matrix_server,
                                    'matrix_logged_in': self.adapter.matrix_logged_in,
                                    'matrix_busy_registering':self.adapter.matrix_busy_registering,
                                    'user_account_created':self.adapter.user_account_created,
                                    'is_satellite':self.adapter.persistent_data['is_satellite'],
                                    'connected_satellites': self.adapter.connected_satellites,
                                    'periodic_voco_attempts':self.adapter.periodic_voco_attempts,
                                    'currently_scanning_for_missing_mqtt_server':self.adapter.currently_scanning_for_missing_mqtt_server,
                                    'llm_busy_downloading_models':self.adapter.llm_busy_downloading_models,
                                    'llm_folder_size':llm_folder_size,
                                    'llm_not_enough_disk_space':self.adapter.llm_not_enough_disk_space,
                                    'llm_models_update_counter':self.adapter.llm_models_update_counter,
                                    'free_memory':self.adapter.free_memory,
                                    'fastest_controller_id':str(self.adapter.fastest_controller_id),
                                    'fastest_controller_score':self.adapter.fastest_controller_score,
                                    'fastest_controller_last_ping_seconds_ago':fastest_controller_last_ping_seconds_ago,
                                    'main_controller_last_ping_seconds_ago':main_controller_last_ping_seconds_ago,
                                    'llm_tts_started': self.adapter.llm_tts_started,
                                    'llm_stt_started': self.adapter.llm_stt_started,
                                    'llm_wakeword_started': self.adapter.llm_wakeword_started,
                                    'llm_assistant_started': self.adapter.llm_assistant_started,
                                    'signal_qr_code':self.adapter.signal_qr_code,
                                    'signal_started':self.adapter.signal_started,
                                    'signal_accounts_length':len(self.adapter.signal_accounts),
                                    'got_good_things_list':self.adapter.got_good_things_list,
                                    })

        except Exception as ex:
            if self.DEBUG:
                print("Error getting init data: " + str(ex))
            return self.json_response({'state' : False, 'update': "Poll error", 'items' : [], 'current_time':0}, status=500)


    def handle_overlay_poll(self, request):
        if self.DEBUG2:
            print("Getting the overlay_poll data")

        return self.json_response({
                                'state' : True,
                                'info_to_show': self.adapter.info_to_show
                                })


    def handle_parse(self, request):
        try:
            if self.DEBUG:
                print("handling /parse. Incoming text: " + str(request.body['text']))
            self.adapter.last_text_response = []
            self.adapter.last_text_command = str(request.body['text'])
            origin_type = str(request.body['origin_type'])

            self.adapter.parse_text(site_id=self.adapter.persistent_data['site_id'],origin=origin_type) # "text")
            return self.json_response({'state' : True})
        except Exception as ex:
            if self.DEBUG:
                print("Error handling parse data: " + str(ex))
            return self.json_response({'state' : False, 'update': "Internal error while handling text command"}, status=500)


    def handle_update(self, request):
        if self.DEBUG:
            print("handling /update")
        state = False
        try:
            action = str(request.body['action'])
            update = ""

            if self.DEBUG:
                print("update action: " + str(action))

            # DELETE
            if action == 'delete':
                try:
                    state = self.adapter.broadcast_remove_action_time(request.body)
                except Exception as ex:
                    print("error /update -> deleting: " + str(ex))

            # TOKEN
            elif action == 'token':
                if self.DEBUG:
                    print("saving token")

                state = False
                update = 'Unable to store token'

                try:
                    token = str(request.body['token'])
                    token = token.replace("\n", "")
                    if len(token) > 10:
                        self.adapter.token = token
                        self.adapter.persistent_data['token'] = token
                        self.adapter.save_persistent_data()
                        state = True
                        update = "Token saved"

                    else:
                        if self.DEBUG:
                            print("bad token")
                        update = 'Token is too short. Is it an actual token?'

                except Exception as ex:
                    if self.DEBUG:
                        print("error updating token: " + str(ex))
                    state = False

            # SATELLITE
            # called when the user switches satellite mode on or off, or selects a different satellite in the list.
            elif action == 'satellite':
                if self.DEBUG:
                    print("handling satellite command")

                update = 'Unable to update satellite preference'
                if 'is_satellite' in request.body and 'main_controller_hostname' in request.body:

                    # If a device should become a satellite, the user should first change the hostname into something else
                    try:
                        hostname = socket.gethostname()
                        if self.DEBUG:
                            print("hostname: " + str(hostname))
                        if bool(request.body['is_satellite']) == True and hostname.lower() == 'candle':
                            if self.DEBUG:
                                print("error, cannot turn into satellite: hostname is still Candle")
                            return self.json_response({'state' : False,
                                                    'update':"Please change the hostname first"
                                                    })

                    except Exception as ex:
                        if self.DEBUG:
                            print("Error checking if hostname is something other than 'candle': " + str(ex))

                    try:
                        if self.adapter.persistent_data['is_satellite'] != bool(request.body['is_satellite']):
                            self.adapter.persistent_data['is_satellite'] = bool(request.body['is_satellite'])

                            if self.adapter.persistent_data['is_satellite']:
                                self.adapter.persistent_data['main_controller_hostname'] = str(request.body['main_controller_hostname'])

                                if self.adapter.llm_assistant_started:
                                    self.adapter.stop_ai_assistant() # satellites let the main controller handle questions

                                if self.DEBUG:
                                    print("self.adapter.satellite_targets: " + str(self.adapter.satellite_targets))
                                main_controller_ip = self.adapter.find_reachable_ip(self.adapter.satellite_targets, self.adapter.persistent_data['main_controller_hostname'])
                                if main_controller_ip == None: # perhaps its address has changed
                                    self.adapter.satellite_targets = avahi_detect_gateways()
                                    main_controller_ip = self.adapter.find_reachable_ip(self.adapter.satellite_targets, self.adapter.persistent_data['main_controller_hostname'])

                                if main_controller_ip != None:
                                    self.adapter.persistent_data['mqtt_server'] = main_controller_ip
                                    self.adapter.save_to_persistent_data = True
                                    self.adapter.stop_snips()
                                    self.adapter.connected_satellites = {} # forget which satellites are connected to this controller
                                    self.adapter.initial_injection_completed = False
                                    self.adapter.addon_start_time = time.time()
                                    self.adapter.should_restart_mqtt = True
                                    self.adapter.run_mqtt()
                                    time.sleep(1)
                                    self.adapter.send_mqtt_ping(True)
                                    self.adapter.run_snips() # this stops Snips first
                                    state = True
                                    update = 'Satellite mode enabled'
                                    if self.DEBUG:
                                        print("- Satellite mode enabled")

                                else:
                                    if self.DEBUG:
                                        print("ERROR, satellite mode enabled, but no known IP for target controller (yet)")
                                    update = 'Error: could not find IP address of prefered controller'
                            else:
                                if self.DEBUG:
                                    print("- Satellite mode disabled")

                                # No longer a satellite
                                self.adapter.persistent_data['mqtt_server'] = self.adapter.internal_ip
                                self.adapter.persistent_data['main_controller_ip'] = self.adapter.internal_ip
                                self.adapter.persistent_data['main_controller_hostname'] = self.adapter.hostname
                                self.adapter.persistent_data['main_site_id'] = self.adapter.persistent_data['site_id'] #reset to default
                                if self.DEBUG:
                                    print("- Satellite mode disabled, and mqtt_server reset to self.internal_ip: ", self.adapter.internal_ip)
                                self.adapter.save_to_persistent_data = True
                                self.adapter.initial_injection_completed = False
                                self.adapter.addon_start_time = time.time()
                                self.adapter.should_restart_mqtt = True
                                self.adapter.run_mqtt()
                                self.adapter.run_snips() # this stops Snips first

                                if self.adapter.llm_enabled and self.adapter.llm_assistant_enabled:
                                    self.adapter.check_available_memory()
                                    if self.adapter.llm_assistant_possible:
                                        self.adapter.llm_should_download = True
                                        self.adapter.assistant_loop_counter = self.adapter.llm_servers_watchdog_interval - 2

                                state = True
                                update = 'Satellite mode disabled'

                    except Exception as ex:
                        if self.DEBUG:
                            print("caught error changing satellite mode: " + str(ex))

                    self.adapter.save_persistent_data()

                    if self.DEBUG:
                        print("update: " + str(update))
                        print("changing satellite mode: self.adapter.persistent_data['mqtt_server'] is now: " + str(self.adapter.persistent_data['mqtt_server']))
                else:
                    if self.DEBUG:
                        print("Missing values in request body")

            return self.json_response({
                        'state': state,
                        'update': update,
                        'llm_assistant_started': self.adapter.llm_assistant_started
                        })
        except Exception as ex:
            print("caught error updating: " + str(ex))
            return self.json_response({'state': False, 'update': "Server error"}, status=500)

"""The first MQTT client, which connects to this controller or to the main controller."""


import os
import re
import json
import time
import base64
import threading

from paho.mqtt import client as mqtt


class NetworkMqttMixin:
    """The first MQTT client, which connects to this controller or to the main controller."""


    # Can be called by the clock, the connection thread and the API handler
    def run_mqtt(self):
        with self.run_mqtt_lock:
            self.really_run_mqtt()


    def really_run_mqtt(self):
        # Create first mqtt client, which is connected to the main Voco controller.
        if self.DEBUG:
            print("\nin run_mqtt")
            print("self.persistent_data['mqtt_server']: " + str(self.persistent_data['mqtt_server']))
            print("is_satellite: " + str(self.persistent_data['is_satellite']))

        if self.last_run_mqtt_time > int(time.time()) - 10:
            if self.DEBUG:
                print("Error, run_mqtt was already called less than 10 seconds ago. Aborting.")
            return

        if self.persistent_data['is_satellite'] and str(self.persistent_data['mqtt_server']) == self.ip_address:
            if self.DEBUG:
                print("\nError, the MQTT server IP address was the device's own IP address. Because this is a satellite, this shouldn't be the case.")
        elif self.persistent_data['is_satellite'] == False and str(self.persistent_data['mqtt_server']) != '127.0.0.1' and str(self.persistent_data['mqtt_server']) != '0.0.0.0':
            if self.DEBUG:
                print("\nError, not a satellite, but self.persistent_data['mqtt_server'] was not 127.0.0.1 / 0.0.0.0: ", self.persistent_data['mqtt_server'])
                print("Setting it to self.internal_ip: ", self.internal_ip)
            self.persistent_data['mqtt_server'] = self.internal_ip

        self.last_run_mqtt_time = int(time.time())

        # First, close any existing MQTT client
        try:
            if self.mqtt_client != None:
                if self.DEBUG:
                    print("run_mqtt: MQTT Client already existed. Not stopping and restarting it, it will keep trying by itself.")

                if self.should_restart_mqtt:
                    try:
                        if self.DEBUG:
                            print("run_mqtt: disconnecting mqtt first")
                        self.mqtt_client.loop_stop()
                        self.mqtt_client.disconnect() # disconnect
                        time.sleep(1)
                    except Exception as ex:
                        if self.DEBUG:
                            print("run_mqtt: restart: caught error closing existing MQTT client: " + str(ex))

                elif self.persistent_data['is_satellite'] and self.mqtt_connected_to_ip != str(self.persistent_data['mqtt_server']):
                    if self.DEBUG:
                        print("run_mqtt: satellite is connected to the wrong MQTT server IP. Disconnecting.  self.mqtt_connected_to_ip,str(self.persistent_data['mqtt_server']: ", str(self.mqtt_connected_to_ip), str(self.persistent_data['mqtt_server']))
                    self.mqtt_client.loop_stop()
                    self.mqtt_client.disconnect() # disconnect
                    time.sleep(1)

                elif self.persistent_data['is_satellite'] == False and self.mqtt_connected_to_ip != str(self.internal_ip):
                    if self.DEBUG:
                        print("run_mqtt: satellite is not a satellite (anymore), and MQTT client is connected to the wrong IP. Disconnecting.  self.mqtt_connected_to_ip, self.internal_ip: ", str(self.mqtt_connected_to_ip), str(self.internal_ip))
                    self.mqtt_client.loop_stop()
                    self.mqtt_client.disconnect() # disconnect
                    time.sleep(1)

                else:
                    if self.mqtt_client.is_connected():
                        if self.DEBUG:
                            print("run_mqtt: MQTT client already exists and says it is already connected to the correct server. Aborting run_mqtt")
                        return

            if self.mqtt_client == None:
                if self.DEBUG:
                    print("run_mqtt: self.mqtt_client does not exists yet, creating it now")

                if self.persistent_data['is_satellite']:
                    if str(self.persistent_data['mqtt_server']) == self.ip_address:
                        if self.DEBUG:
                            print("\nERROR: run_mqtt: the MQTT server IP address was the device's own IP address. Because this is a satellite, this shouldn't be the case. Continuing anyway.")

                try:
                    client_name = "voco_" + self.persistent_data['site_id']
                    if self.DEBUG:
                        print("run_mqtt: creating self.mqtt_client with client_name: ", client_name)
                    self.mqtt_client = mqtt.Client(client_id=client_name,clean_session=True)
                except Exception as ex:
                    if self.DEBUG:
                        print("caught error creating MQTT client: ", ex)

                if not self.mqtt_client:
                    if self.DEBUG:
                        print("ERROR, creating MQTT client failed")
                    return

                self.mqtt_client.reconnect_delay_set(min_delay=2, max_delay=60)
                self.mqtt_client.on_connect = self.on_connect
                self.mqtt_client.on_connect_fail = self.on_connect_fail
                self.mqtt_client.on_disconnect = self.on_disconnect
                self.mqtt_client.on_message = self.on_message
                self.mqtt_client.on_publish = self.on_publish
                self.mqtt_client.on_subscribe = self.on_subscribe
                self.mqtt_client.on_unsubscribe = self.on_unsubscribe
                if self.disable_security == False:
                    self.mqtt_client.username_pw_set(username=self.mqtt_username, password=self.mqtt_password)
                if self.DEBUG:
                    print("run_mqtt: self.persistent_data['mqtt_server'] = " + str(self.persistent_data['mqtt_server']))

            # self.mqtt_client should now exist

            if self.mqtt_client:
                self.mqtt_connected = self.mqtt_client.is_connected()
                if self.mqtt_connected:
                    if self.persistent_data['is_satellite'] and self.mqtt_connected_to_ip == str(self.persistent_data['mqtt_server']):
                        if self.DEBUG:
                            print("run_mqtt: aborting, satellite and already connected to the correct server?: ", self.mqtt_connected_to_ip)
                        return
                    if self.persistent_data['is_satellite'] == False and self.mqtt_connected_to_ip == str(self.internal_ip):
                        if self.DEBUG:
                            print("run_mqtt: aborting, already connected to the correct server? ", self.mqtt_connected_to_ip)
                        return

                    try:
                        if self.DEBUG:
                            print("run_mqtt: disconnecting mqtt first")
                        self.mqtt_client.loop_stop()
                        self.mqtt_client.disconnect() # disconnect
                        time.sleep(1)
                    except Exception as ex:
                        if self.DEBUG:
                            print("run_mqtt: caught error closing existing MQTT client: " + str(ex))

                self.should_restart_mqtt = False
                self.mqtt_busy_connecting = True
                if self.persistent_data['is_satellite']:
                    self.mqtt_connected_to_ip = str(self.persistent_data['mqtt_server'])
                    self.mqtt_client.connect(str(self.persistent_data['mqtt_server']), int(self.mqtt_port), keepalive=30)
                else:
                    self.mqtt_connected_to_ip = str(self.internal_ip)
                    self.mqtt_client.connect(str(self.internal_ip), int(self.mqtt_port), keepalive=30)

            if self.should_restart_mqtt:
                self.should_restart_mqtt = False
                if self.DEBUG:
                    print("run_mqtt: MQTT client loop (re)started. set self.should_restart_mqtt back to false")

            # self.mqtt_client.tls_set(certfile='/home/pi/.webthings/ssl/certificate.crt') ?
            # certificate.crt  certificate.pem  csr.pem  privatekey.pem

            # loop_forever() (foreground) or loop_start() (background thread)
            self.mqtt_client.loop_start()

        except Exception as ex:
            if self.DEBUG:
                print("run_mqtt: caught error creating MQTT client connection: " + str(ex))
            self.mqtt_connected = False
            self.voco_connected = False
            self.mqtt_busy_connecting = False

            if '111' in str(ex): # [Errno 111] Connection refused
                if self.DEBUG:
                    print("- MQTT connection was refused. The clock thread should restart the connection process automatically.")

            elif '113' in str(ex):
                if self.DEBUG:
                    print("- Error 113 - failed to connect to main voco controller (No route to host)")
                    print("- - self.currently_scanning_for_missing_mqtt_server: " + str(self.currently_scanning_for_missing_mqtt_server))
                    print("- - self.persistent_data['is_satellite']: " + str(self.persistent_data['is_satellite']))
                    print("- - self.periodic_voco_attempts: " + str(self.periodic_voco_attempts))
                if self.persistent_data['is_satellite']:
                    self.main_controller_missing_shown = True
                    self.set_status_on_thing("Error connecting to main Voco controller")
                    self.periodic_voco_attempts += 1
                        # Satellites may attempt to find the new IP address of the MQTT server

            time.sleep(1)
            if self.DEBUG:
                print("run_mqtt error -> setting should_restart_mqtt to True")
            self.should_restart_mqtt = True


    # Disconnect for the first MQTT client, which can be connected to an external controller
    # THIS CALLBACK MUST ONLY BE USED FOR OBSERVATION, do not run time.sleep or call reconnection functions in here
    # See https://www.emqx.com/en/blog/how-to-use-mqtt-in-python
    def on_disconnect(self, client, userdata, rc):
        if self.DEBUG:
            print("MQTT on_disconnect")
        if self.mqtt_connected:
            self.mqtt_last_disconnect_timestamp = int(time.time())
        self.mqtt_connected = False
        self.voco_connected = False
        self.mqtt_busy_connecting = False
        self.should_restart_mqtt = True

        if rc == 0:
            if self.DEBUG:
                print("In on_disconnect, and MQTT return code was 0 - (disconnected cleanly)")

        elif rc != 0:
            self.recent_first_mqtt_error_count += 1
            if self.DEBUG:
                print("In on_disconnect, and MQTT return code was NOT 0 - (disconnect error!). It was: " + str(rc))
                print("on_disconnect: self.mqtt_connected: " + str(self.mqtt_connected))
            if rc == 7:
                self.set_status_on_thing("Error, please reboot") # Could be multiple instances of Voco active at the same time

            if rc == 16:
                if self.DEBUG:
                    print("on_disconnect: rc is 16")


    # Subscribe to the important messages
    def on_connect(self, client, userdata, flags, rc): # rc = 'reason_code'
        if self.DEBUG:
            print("In on_connect (mqtt). rc: " + str(rc))
        self.mqtt_connected_succesfully_at_least_once = True
        self.mqtt_busy_connecting = False
        self.should_restart_mqtt = False

        if rc == 0:
            if self.DEBUG:
                print("In on_connect, and MQTT connect return code was 0 - (everything is ok)")

            if self.mqtt_connected == False: # If it's a fresh (re)connection, send out a broadcast ping to ask for the hostnames and site_id's of the other voco devices on the network
                if self.DEBUG:
                    print("-Connection to MQTT (re)established at self.persistent_data['mqtt_server']: " + str(self.persistent_data['mqtt_server']))

            # if this is a satellite, then connecting to MQTT could just be a test of going over multiple controllers in an attempt to find the main one

            try:
                if self.persistent_data['is_satellite'] == False:
                    if self.DEBUG:
                        print("-on_connect: ** I am not a satellite")

                if self.DEBUG:
                    print("-on_connect: subscribing to topics")

                # TODO: experiment with moving this to the satellite too

                self.mqtt_client.subscribe("hermes/asr/#")

                self.mqtt_client.subscribe("hermes/dialogueManager/sessionStarted/#")
                self.mqtt_client.subscribe("hermes/dialogueManager/sessionEnded/#")

                self.mqtt_client.subscribe("hermes/voiceActivity/#")

                self.mqtt_client.subscribe("hermes/voco/ping")
                self.mqtt_client.subscribe("hermes/voco/pong")

                self.mqtt_client.subscribe("hermes/voco/parse")
                self.mqtt_client.subscribe("hermes/voco/heard")
                self.mqtt_client.subscribe("hermes/voco/hotword")

                self.mqtt_client.subscribe("hermes/voco/add_action")
                self.mqtt_client.subscribe("hermes/voco/remove_action")
                self.mqtt_client.subscribe("hermes/voco/countdown_sites")

                self.mqtt_client.subscribe("hermes/voco/" + self.persistent_data['site_id'] + "/#")

            except Exception as ex:
                print("Error subscribing to Voco MQTT with sitename: " + self.persistent_data['site_id'] + ", error: " + str(ex))

            if self.DEBUG:
                print("-sending broadcast ping.")
            self.mqtt_connected = True
            self.last_mqtt_message_time = time.monotonic()
            self.send_mqtt_ping(broadcast=True,ping_type='init') # broadcast ping. Shout out to all devices connected to this MQTT server. By setting 'init' the other controllers will immediately respond
            self.share_action_times()

        else:
            if self.DEBUG:
                print("-Error: on_connect: MQTT connect return code was NOT 0. It was: " + str(rc))
            if self.mqtt_connected:
                self.mqtt_last_disconnect_timestamp = int(time.time())
            self.mqtt_connected = False
            self.voco_connected = False


    # only called following an automatic (re)connection made by loop_start() and loop_forever()
    # See: https://pypi.org/project/paho-mqtt/
    def on_connect_fail(self, client, userdata):
        if self.DEBUG:
            print("in on_connect_fail")


    def on_subscribe(self, client, userdata, mid, granted_qos):
        if self.DEBUG:
            print("in on_subscribe")


    # "The callback called when the broker responds to an unsubscribe request"
    def on_unsubscribe(self, client, userdata, mid, *args):
        if self.DEBUG:
            print("in on_unsubscribe")


    # Process an mqtt message as it arrives
    def on_message(self, client, userdata, msg):
        # An error that isn't caught here would stop the MQTT client
        try:
            self.handle_message(msg)
        except Exception as ex:
            print("Error handling MQTT message to topic " + str(msg.topic) + ": " + str(ex))


    def handle_message(self, msg):
        if self.DEBUG2:
            if self.persistent_data['is_satellite']:
                print('\n\n\n------------SATELLITE: IN ON_MESSAGE (LISTENING ON MAIN MQTT CONTROLLER) --------------')
            else:
                print('\n\n\n------------MAIN CONTROLLER: IN ON_MESSAGE (FIRST MESSAGE)--------------')

        if msg.topic == self.audio_frame_topic:
            print("\n\nWARNING, got audio frame topic at first MQTT client\n\n")
            return

        payload = {}
        try:
            payload = json.loads(msg.payload.decode('utf-8'))
        except Exception as ex:
            if self.DEBUG:
                print("Error, unable to parse payload from incoming mqtt message: " + str(ex))

        if self.DEBUG:
            print("")
            print("")
            print("MQTT message to topic: " + str(msg.topic) + ", received on: " + self.persistent_data['site_id'] + ", a.k.a. hostname: " + self.hostname)
            print("+")
            print(str(payload))
            print("+")

        self.periodic_mqtt_attempts = 0
        self.last_mqtt_message_time = time.monotonic()
        self.mqtt_connected = True

        # Handle broadcast ping and pong messages. Broadcast pings are sent continously.

        if msg.topic.startswith('hermes/voco/ping'):
            if self.DEBUG:
                print("received ping at topic: ", msg.topic)

            if 'siteId' in payload:
                if self.DEBUG:
                    print(" - message payload['siteId']           : ", str(payload['siteId']))
                    print(" - self.persistent_data['site_id']     : ", str(self.persistent_data['site_id']))
                    print(" - self.persistent_data['main_site_id']: ", str(self.persistent_data['main_site_id']))

                if payload['siteId'] == self.persistent_data['site_id']:
                    if self.DEBUG:
                        print("spotted the ping that I sent") # What we want is to receive a pong from the main controller

                # not received the site ID of the main controller yet, but this ping is supplying it
                elif self.persistent_data['is_satellite'] == True and self.persistent_data['main_site_id'] == self.persistent_data['site_id'] and payload['siteId'] != self.persistent_data['site_id'] and 'hostname' in payload and payload['hostname'] == self.persistent_data['main_controller_hostname']:
                    if self.DEBUG:
                        print("spotted first ping sent by the main controller; received main_site_id for hostname: ", self.persistent_data['main_controller_hostname'], " --> ", payload['siteId'])
                    self.voco_connected = True
                    self.periodic_voco_attempts = 0
                    self.parse_ping(payload,ping_type="ping")
                    self.send_mqtt_ping(broadcast=False, ping_type="pong", target_site_id=payload['siteId'])
                elif self.persistent_data['is_satellite'] == True and self.persistent_data['main_site_id'] != self.persistent_data['site_id'] and payload['siteId'] == self.persistent_data['main_site_id']:
                    if self.DEBUG:
                        print("spotted a ping sent by the main controller")
                    self.voco_connected = True
                    self.periodic_voco_attempts = 0
                    self.parse_ping(payload,ping_type="ping")
                    self.send_mqtt_ping(broadcast=False, ping_type="pong", target_site_id=payload['siteId'])
                else:
                    if self.DEBUG:
                        print("spotted ping received from some other controller.  payload: ", payload)
                    if payload.get('main_controller') == self.persistent_data['main_site_id']:
                        self.parse_ping(payload,ping_type="ping") # another satellite of the same main controller
            else:
                if self.DEBUG:
                    print("no siteId in received ping payload: ", payload)

        elif msg.topic.startswith('hermes/voco/pong'):
            if self.DEBUG:
                print("received pong at topic: ", msg.topic)

            if 'siteId' in payload:
                if payload['siteId'] == self.persistent_data['site_id']:
                    if self.DEBUG:
                        print("spotted the pong that I sent") # What we want is to receive a pong from the main controller
                elif self.persistent_data['is_satellite'] == True and self.persistent_data['main_site_id'] != self.persistent_data['site_id'] and payload['siteId'] == self.persistent_data['main_site_id']:
                    if self.DEBUG:
                        print("spotted a pong sent by the main controller")
                    self.voco_connected = True
                    self.periodic_voco_attempts = 0
                    self.parse_ping(payload,ping_type="pong")
                else:
                    if self.DEBUG:
                        print("spotted pong from some other controller.  payload: ", payload)
            else:
                if self.DEBUG:
                    print("no siteId in received pong payload: ", payload)

        elif msg.topic == 'hermes/voco/hotword':
            self.receive_hotword_claim(payload)

        elif msg.topic == 'hermes/voco/heard':
            self.receive_command_claim(payload)

        elif msg.topic == 'hermes/voco/parse':
            if self.DEBUG:
                print("hermes/voco/parse: payload: " + str(payload))
            if 'siteId' in payload and 'text' in payload and 'origin' in payload:
                if self.persistent_data['is_satellite']:
                    if payload['siteId'].endswith(self.persistent_data['site_id']):
                        if self.DEBUG:
                            print("in /parse, is satellite, and site_id matches with mine")

                        if 'unknownword' in payload['text']:
                            if self.DEBUG:
                                print("in hermers/voco/parse, is satellite, and site_id matches with mine, but 'unknownword' in sentence. ABORTING")
                            self.last_text_command = ''
                            return

                        if payload['text'] == 'set':
                            if self.DEBUG:
                                print("in hermers/voco/parse, is satellite, and site_id matches with mine, but sentence is 'set'. ABORTING")
                            self.last_text_command = ''
                            return

                        self.last_text_command = payload['text']
                        self.parse_text(site_id=payload['siteId'],origin=payload['origin'])
                    else:
                        if self.DEBUG:
                            print("ignoring /parse message on this satellite")
                else:
                    self.last_text_command = payload['text']
                    self.parse_text(site_id=payload['siteId'],origin=payload['origin'])

        # this is used to catch when a session has been started to parse text input
        elif msg.topic == 'hermes/dialogueManager/sessionStarted':
            if self.DEBUG:
                print("\n======\ndetected a session start on first MQTT client. self.last_text_command: " + str(self.last_text_command))

            if self.persistent_data['is_satellite']:
                if self.DEBUG:
                    print("I am a satellite, and detected a session start.  payload: " + str(payload))

            self.check_available_memory()

            if 'siteId' in payload and 'sessionId' in payload:
                if payload['siteId'] == None:
                    if self.DEBUG:
                        print("\nError, siteId was None. Aborting.\n")
                    return

                elif payload['siteId'].endswith(self.persistent_data['site_id']):
                    if self.DEBUG:
                        print("A dialogue session was succesfully started for this site_id.")
                        print(" - payload['siteId']: " + str(payload['siteId']))
                        print(" - payload['sessionId']: " + str(payload['sessionId']))

                    if isinstance(payload['sessionId'],str) and len(payload['sessionId']) > 10:
                        self.current_snips_session_id = payload['sessionId']

                    if (self.last_text_command != '' and payload['siteId'].startswith("text-")) or payload['siteId'].startswith("signal-") or payload['siteId'].startswith("matrix-") or payload['siteId'].startswith("llm_stt-") or (self.persistent_data['is_satellite'] and self.mqtt_connected and self.periodic_voco_attempts < 3):
                        if self.DEBUG:
                            print("Creating faux textcaptured. self.last_text_command:\n\n (FAUX)-> " + str(self.last_text_command))
                            print("\n")
                        # Split manually entered text string into array of words
                        text_words = self.last_text_command.split()
                        fake_tokens = []
                        at_word = 0
                        range_start = 0
                        for word in text_words:
                            fake_tokens.append({"value":word,"confidence":1.0,"rangeStart":range_start,"rangeEnd":range_start + len(word),"time":{"start":float(at_word),"end":float(at_word + 1)}})
                            at_word += 1
                            range_start += len(word) + 1
                        if self.DEBUG:
                            print("sessionStarted: generated fake ASR tokens to send to textCaptured: " + str(fake_tokens))

                        if self.last_text_command != "":
                            self.mqtt_client.publish("hermes/asr/textCaptured",json.dumps( {"text":self.last_text_command,"likelihood":1.0,"tokens":fake_tokens,"seconds":float(at_word),"siteId":payload['siteId'],"sessionId":str(payload['sessionId']),"customData":"custom_data_test"} ))
                            #mosquitto_pub -t 'hermes/asr/textCaptured' -m '{"text":"what time is it","likelihood":1.0,"tokens":[{"value":"what","confidence":1.0,"rangeStart":0,"rangeEnd":4,"time":{"start":0.0,"end":1.0799999}},{"value":"time","confidence":1.0,"rangeStart":5,"rangeEnd":9,"time":{"start":1.0799999,"end":1.14}},{"value":"is","confidence":1.0,"rangeStart":10,"rangeEnd":12,"time":{"start":1.14,"end":1.29}},{"value":"it","confidence":1.0,"rangeStart":13,"rangeEnd":15,"time":{"start":1.29,"end":2.1}}],"seconds":2.0,"siteId":"nfhnlpva","sessionId":"c79b1488-167b-45f1-8005-b6bd22a31bfa"}'

                        self.last_text_command = ""

                    else:
                        if self.DEBUG:
                            print("was a voice start? Or not a satellite? Or self.last_text_command was empty string? Not sending faux textCaptured.")
                            print(" - self.last_text_command: " + str(self.last_text_command))
                            print(" - payload['siteId']: " + str(payload['siteId']))
                            print(" - self.persistent_data['is_satellite']: " + str(self.persistent_data['is_satellite']))

                else:
                    if self.DEBUG:
                        print("voice session start detected for other controller")

            else:
                if self.DEBUG:
                    print("- misssing siteId and/or sessionId in payload")

        elif msg.topic == 'hermes/dialogueManager/sessionEnded':
            if payload.get('siteId') == None:
                if self.DEBUG:
                    print("\nError, sessionEnded: siteId was None")
                return
            elif payload['siteId'].endswith(self.persistent_data['site_id']) and 'sessionId' in payload:
                if self.DEBUG:
                    print("Received dialogueManager/sessionEnded.  sessionId: ", str(payload['sessionId']))
                if str(payload['sessionId']) == self.current_snips_session_id:
                    if self.DEBUG:
                        print("clearing current_snips_session_id")
                    self.current_snips_session_id = ''

        # Voice activity.

        elif msg.topic.startswith('hermes/voiceActivity/' + self.persistent_data['site_id']):
            if self.sound_detection and self.persistent_data['listening'] == True:
                if msg.topic.endswith('/vadUp'):
                    if self.DEBUG:
                        print("detected sound")
                    if time.time() > self.last_sound_activity + 10:
                        if self.DEBUG:
                            print("detected sound.. and toggling property to on")
                        self.set_sound_detected(True)
                    self.last_sound_activity = time.time()

        # Messages from satelites are always parsed. They manage their own listening settings.

        #
        #  Handling VOCO messages that are also sent over MQTT
        #

        # deprecated
        elif msg.topic.startswith("hermes/voco/gettime"):
            if not self.persistent_data['is_satellite']:
                if self.DEBUG:
                    print("provide time in milliseconds to AtomEcho")
                self.mqtt_client.publish("hermes/voco/time", int(round(time.time() * 1000)))

        elif msg.topic.startswith("hermes/voco/add_action"):
            if self.DEBUG:
                print("first MQTT client received message on hermes/voco/add_action: \n")
                print(" - payload: " + str(payload))
            self.add_action_time(payload)

        elif msg.topic.startswith("hermes/voco/remove_action"):
            self.remove_action_time(payload)

        elif msg.topic == "hermes/voco/countdown_sites":
            self.on_countdown_sites(payload)

        # If this is a Voco message targetted at this specific device...
        if msg.topic.startswith("hermes/voco/" + self.persistent_data['site_id']):
            if self.DEBUG:
                print(">> received Voco MQTT message targetted to this device")
            try:
                if msg.topic.endswith('/detected'):
                    if self.persistent_data['feedback_sounds'] == True:
                        if self.DEBUG:
                            print("playing detected sound: " + str(self.start_of_input_sound))
                        self.play_sound( self.start_of_input_sound )

                elif msg.topic.endswith('/play'):
                    if self.DEBUG:
                        print("message ends in /play")
                    if 'sound_file' in payload:
                        if self.DEBUG:
                            print("Playing soundfile: " + payload['sound_file'])

                        if payload['sound_file'] != 'start_of_input':
                            if self.DEBUG:
                                print("soundfile was not start_of_input, so unmuting")
                            self.unmute()

                        self.play_sound(payload['sound_file'])
                    else:
                        print("Error in /play: no sound file name provided")

                elif msg.topic.endswith('/speak'):
                    if self.DEBUG:
                        print("message to hermes/voco ends in /speak")
                    if 'message' in payload and 'intent' in payload:
                        if self.DEBUG:
                            print("This device received /speak mqtt command: " + payload['message'] + "\n - with intent: " + str(payload['intent']))
                        self.speak(voice_message=payload['message'],intent=payload['intent']) #,intent={'siteId':self.persistent_data['site_id']})
                    else:
                        if self.DEBUG:
                            print("Should speak, but no message to be spoken and/or no intent data provided?")

                # currently not used. Switched to sending broadcast pings every 15 seconds.
                elif msg.topic.endswith('/ping'):
                    if self.DEBUG:
                        print("received ping specifically targetted at this controller")
                    self.parse_ping(payload,ping_type="ping")

                    # Send back a pong message
                    self.send_mqtt_ping(broadcast=False, ping_type="pong", target_site_id=payload['siteId'])

                elif msg.topic.endswith('/pong'):
                    if self.DEBUG:
                        print("- - - received pong specifically targetted at this controller: a voco server is responding with IP and site_id combination")

                    self.parse_ping(payload,ping_type="pong")

                elif msg.topic.endswith('/parse'):
                    if self.DEBUG:
                        print("Received /parse request specifically for this controller.  text: " + str(payload['text']))
                        print("payload: " + str(json.dumps(payload,indent=4)))
                    if 'siteId' in payload and 'text' in payload and 'origin' in payload:
                        if self.DEBUG:
                            print("/parse: all required attributes are present")

                        # Check/set customData for 'parsed' attribute
                        if not 'customData' in payload or ('customData' in payload and payload['customData'] == None):
                            if self.DEBUG:
                                print("/parse: adding customData to indicate this intent arrived via /parse")
                            payload['customData'] = {}

                        if 'parsed' in payload['customData']:
                            if self.DEBUG:
                                print("ERROR/WARNING, this message to /parse already had 'parsed' set in the payload customData: " + str(payload['customData']))
                            if payload['customData']['parsed']:
                                if self.DEBUG:
                                    print("\nPARSED WAS ALREADY TRUE, ABORTING\n")
                                return
                        else:
                            payload['customData']['parsed'] = True
                            payload['customData']['parsed_by'] = self.persistent_data['site_id']

                        # TODO: check if this is really true
                        # using query_intent seems to generate a session if it doesn't exist yet, greatly simplifying custom text parsing.
                        self.query_intent(sentence=payload['text'],intent=payload,transfer=payload)

                # LLM STT Voco MQTT messages

                elif msg.topic.endswith('/do_stt'):
                    if self.DEBUG:
                        print("message to hermes/voco ends in /do_stt")
                    if 'siteId' in payload and 'wav' in payload:
                        target_site_id = str(payload['siteId'])
                        if self.DEBUG:
                            print("got WAV data and origin siteId: " + str(target_site_id))

                        # Transcribing takes a while, and would otherwise block the MQTT client
                        do_stt_thread = threading.Thread(target=self.do_stt_for_other_controller, args=(target_site_id, payload['wav'],))
                        do_stt_thread.daemon = True
                        do_stt_thread.start()

                elif msg.topic.endswith('/stt_done'):
                    if self.DEBUG:
                        print("got message on /stt_done.  payload: " + str(payload))
                    if 'stt_result' in payload:
                        self.parse_llm_stt_result(payload['stt_result'])

                # LLM Assistant Voco MQTT messages

                elif msg.topic.endswith('/do_assistant'):
                    if self.DEBUG:
                        print("message to hermes/voco ends in /do_assistant")
                    if 'siteId' in payload and 'text' in payload:
                        voice_message = str(payload['text'])
                        if self.DEBUG:
                            print(" - voice_message: " + str(voice_message))
                            print(" - self.llm_assistant_started: " + str(self.llm_assistant_started))
                        if self.llm_assistant_started and self.llm_assistant_process != None and voice_message != None and len(voice_message) > 1:
                            if self.DEBUG:
                                print("/do_assistant: calling really_ask_ai_assistant.  voice_message: " + str(voice_message))
                            self.really_ask_ai_assistant(voice_message,intent=payload)
                        else:
                            if self.DEBUG:
                                print("incoming MQTT message to /do_assistant, but cannot handle it")
                                self.speak("Debug. The assistant cannot be used",intent=payload)
                    else:
                        if self.DEBUG:
                            print("incoming MQTT message to /do_assistant has invalid payload: " + str(payload))

            except Exception as ex:
                print("Error handling incoming Voco MQTT message: " + str(ex))


    # Turn a voice recording from another controller into text, and send back the result
    def do_stt_for_other_controller(self, target_site_id, base64_wav):
        try:
            stt_result = None
            if self.llm_stt_started:
                # The site id is received via the network, so make sure it's safe to use as a filename
                wav_path = os.path.join(self.recording_dir_path, re.sub(r'[^A-Za-z0-9_-]', '', str(target_site_id)) + "_remote.wav")
                with open(wav_path, "wb") as f:
                    f.write(base64.b64decode(base64_wav))

                stt_result = self.query_stt_server(wav_path)

                if os.path.exists(wav_path):
                    os.remove(wav_path)

            if stt_result != None:
                try:
                    stt_data = json.loads(stt_result)
                    if 'text' in stt_data:
                        stt_data['text'] = stt_data['text'].strip()
                        stt_result = json.dumps(stt_data)
                except ValueError:
                    if self.DEBUG:
                        print("STT result was not valid json: " + str(stt_result))
                    stt_result = None

            if self.DEBUG:
                print("publishing STT result back to:  hermes/voco/" + str(target_site_id) + "/stt_done. Result: " + str(stt_result))
            self.mqtt_client.publish("hermes/voco/" + str(target_site_id) + "/stt_done", json.dumps( {"stt_result":str(stt_result),"siteId":str(target_site_id)} ))

        except Exception as ex:
            print("Caught error in do_stt_for_other_controller: " + str(ex))


    # React to a message departing
    def on_publish(self, client, userdata, msg):
        if self.DEBUG2:
            print("      -> MQTT message published succesfully. msg: " + str(msg))

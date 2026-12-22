"""Decides which controller handles a request if several controllers hear the wake word.

Each controller announces via hermes/voco/hotword, on the MQTT broker of the main controller, that it heard the wake word.

- If the main controller heard it, then the main controller handles the request. It never has to wait.
- If only satellites heard it, then the satellite whose announcement reached the broker first handles it.
- A satellite that lost ends its own session. It doesn't play a sound, and doesn't respond.
- If the main controller can't be reached, then every controller just handles what it hears.

If this goes wrong, for example because a message is late, then echo_filter.py still avoids doing things twice.
"""


import json
import time
import threading


CLAIM_WAIT = 0.3 # how long a satellite waits before it starts listening
CLAIM_WINDOW = 1.5 # wake words that are heard within this many seconds of each other belong to the same request


class HotwordClaimMixin:
    """Decides which controller handles a request if several controllers hear the wake word."""


    def prepare_hotword_claim(self):
        self.hotword_lock = threading.Lock()
        self.hotword_time = 0 # when this controller last heard the wake word
        self.hotword_lost = False # another controller handles the request
        self.hotword_claim_delivered = False # has the broker passed along our own announcement?
        self.hotword_lost_event = threading.Event()
        self.hotword_session_id = None
        self.other_hotword_time = 0 # when another controller last announced that it heard the wake word
        self.yielded_sessions = [] # Snips sessions that this controller should ignore
        self.wake_word_times = {} # when each controller announced that it heard the wake word


    # Called when this controller hears the wake word. Returns False if another controller handles the request.
    def claim_hotword(self):
        with self.hotword_lock:
            self.hotword_time = time.monotonic()
            self.hotword_claim_delivered = False
            self.hotword_session_id = None
            self.hotword_lost_event.clear()
            self.hotword_lost = False

        if self.mqtt_client == None or self.mqtt_connected == False or self.other_controllers_available() == False:
            return True

        is_satellite = self.persistent_data['is_satellite']
        self.mqtt_client.publish("hermes/voco/hotword", json.dumps({'siteId':self.persistent_data['site_id'], 'satellite':is_satellite}))
        if is_satellite == False:
            return True

        with self.hotword_lock:
            if time.monotonic() - self.other_hotword_time < CLAIM_WINDOW:
                self.hotword_lost = True
                return False

        self.hotword_lost_event.wait(CLAIM_WAIT)
        return self.hotword_lost == False


    # Handles messages to hermes/voco/hotword, including the ones sent by this controller
    def receive_hotword_claim(self, payload):
        self.wake_word_times[str(payload['siteId'])] = time.monotonic()
        if payload['siteId'] == self.persistent_data['site_id']:
            self.hotword_claim_delivered = True
            return

        if self.persistent_data['is_satellite'] == False:
            return

        session_id = None
        with self.hotword_lock:
            now = time.monotonic()
            self.other_hotword_time = now
            heard_it_too = now - self.hotword_time < CLAIM_WINDOW
            other_was_first = payload['satellite'] == False or self.hotword_claim_delivered == False
            if heard_it_too == False or self.hotword_lost or other_was_first == False:
                return
            self.hotword_lost = True
            session_id = self.hotword_session_id
            self.hotword_lost_event.set()

        if session_id != None: # this controller already started listening
            self.yield_session(session_id)


    # Called when Snips starts listening. Returns True if the session was ended because another controller handles the request.
    def check_yield_session(self, session_id):
        with self.hotword_lock:
            if time.monotonic() - self.hotword_time > 5:
                return False # this session was not started by the wake word
            self.hotword_session_id = session_id
            if self.hotword_lost == False:
                return False
        self.yield_session(session_id)
        return True


    def yield_session(self, session_id):
        if self.DEBUG:
            print("yield_session: another controller handles this request. Ending session: " + str(session_id))
        self.intent_received = True # avoids playing the "didn't hear anything" sound
        self.yielded_sessions = self.yielded_sessions[-10:] + [str(session_id)]
        self.mqtt_second_client.publish("hermes/dialogueManager/endSession", json.dumps({'sessionId':str(session_id)}))


    def is_yielded_session(self, payload):
        return str(payload.get('sessionId')) in self.yielded_sessions

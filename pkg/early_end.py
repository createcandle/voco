"""Listens again if Snips stopped listening before the user could say something.

Snips can take the beep, or the end of the wake word, for a word. If the user then waits for a moment, Snips thinks that the sentence is complete.
In that case Voco starts a new listening session, without a beep. This happens at most once per wake word.
"""


import json
import time


EARLY_SECONDS = 3 # a session with a real command normally takes longer than this
CERTAIN_ENOUGH = 0.6 # how sure Snips has to be about a single word
SINGLE_WORD_COMMANDS = ['stop', 'hello', 'goodbye']


class EarlyEndMixin:
    """Listens again if Snips stopped listening before the user could say something."""


    def prepare_early_end(self):
        self.listening_start_time = 0
        self.can_listen_again = False
        self.early_session_id = None # the session that ended too early
        self.should_listen_again = False


    # Called when this controller hears the wake word
    def expect_command(self):
        self.can_listen_again = True
        self.early_session_id = None
        self.should_listen_again = False


    # Called when Snips has turned speech into text, before it tries to understand it
    def check_early_end(self, payload):
        if self.can_listen_again == False or payload.get('siteId') != self.persistent_data['site_id'] or not payload.get('sessionId'):
            return

        self.can_listen_again = False
        if time.monotonic() - self.listening_start_time > EARLY_SECONDS or self.is_yielded_session(payload):
            return

        words = [word for word in str(payload.get('text') or '').lower().split() if word != 'unknownword']
        if len(words) > 1:
            return
        if len(words) == 1 and (words[0] in SINGLE_WORD_COMMANDS or float(payload.get('likelihood') or 0) >= CERTAIN_ENOUGH):
            return

        if self.DEBUG:
            print("check_early_end: Snips stopped listening too early, so will listen again")
        self.early_session_id = str(payload['sessionId'])
        self.should_listen_again = True
        self.intent_received = True # avoids playing the "didn't hear anything" sound
        self.mqtt_second_client.publish("hermes/dialogueManager/endSession", json.dumps({'sessionId':self.early_session_id}))


    def is_early_session(self, payload):
        return self.early_session_id != None and str(payload.get('sessionId')) == self.early_session_id


    # Called when Snips waits for the wake word again. That message doesn't always mention the session.
    def listen_again(self, payload):
        if self.should_listen_again and payload.get('siteId') == self.persistent_data['site_id']:
            self.should_listen_again = False
            self.mqtt_second_client.publish("hermes/dialogueManager/startSession", json.dumps({'init':{'type':'action','canBeEnqueued':True}, 'siteId':self.persistent_data['site_id']}))

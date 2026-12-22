"""Makes sure that a voice command which was heard by multiple controllers is only handled once.

Each controller runs its own copy of Snips, connected to its own MQTT broker. That means the "hotword coalescing"
feature that is built into Snips never sees the hotwords from the other controllers, and can't do this job.

- Commands about things: whichever controller has the thing carries out the command. It may hear the command itself,
  and also receive it from other controllers via hermes/voco/[site_id]/parse. Only the first one is acted on.
- Other commands, such as timers and "what time is it": the controllers tell each other what they heard via
  hermes/voco/heard. The MQTT broker of the main controller delivers these messages to all controllers in the same
  order, so they all agree on who was first.
"""


import json
import time
import threading

from .util import randomHex, simpler_fuzz


ECHO_SECONDS = 8 # how much later the same command may still arrive. Speech to text can take a while.
WAKE_WORD_SECONDS = 3 # if two controllers heard the wake word further apart than this, then someone really said it twice
CLAIM_TIMEOUT = 0.5 # how long to wait for the main controller to deliver our own message

THING_INTENTS = ['get_value','set_value','set_state','get_boolean']
COMPARED_SLOTS = ['boolean','number','percentage','string','color','timer_type','timer_last','time_string']

# If one sentence has one of these words and the other doesn't, then they are different commands
IMPORTANT_WORDS = {'on','off','open','close','lock','unlock','up','down','increase','decrease','raise','lower','not'}


def get_command_details(sentence, intent_name, slots):
    words = "".join([c if c.isalnum() else ' ' for c in str(sentence).lower()]).split()
    details = {'sentence':' '.join(words), 'intent':str(intent_name), 'thing':None, 'values':{}}
    if slots.get('thing') != None:
        details['thing'] = str(slots['thing']).lower()
    for slot_name in COMPARED_SLOTS:
        if slots.get(slot_name) != None:
            details['values'][slot_name] = str(slots[slot_name]).lower()
    return details


# Two microphones may hear the same command slightly differently
def is_same_command(first, second):
    if first['sentence'] == second['sentence']:
        return True
    if first['intent'] != second['intent'] or first['values'] != second['values']:
        return False
    if IMPORTANT_WORDS & set(first['sentence'].split()) != IMPORTANT_WORDS & set(second['sentence'].split()):
        return False
    if (first['thing'] == None) != (second['thing'] == None):
        return False
    if first['thing'] != None and simpler_fuzz(first['thing'], second['thing']) < 80:
        return False
    return simpler_fuzz(first['sentence'], second['sentence']) > 75


class HeardCommands:
    """Remembers recent voice commands, and which controller heard them first."""

    def __init__(self):
        self.commands = []
        self.lock = threading.Lock()

    # Returns True if another controller already heard this command
    # wake_word_time is when that controller announced that it heard the wake word, or None if that's unknown
    def add(self, site_id, details, wake_word_time=None):
        now = time.monotonic()
        if wake_word_time != None and now - wake_word_time > 30:
            wake_word_time = None # too long ago to belong to this command
        with self.lock:
            self.commands = [x for x in self.commands if now - x['time'] < ECHO_SECONDS]

            # Only look at the latest command from each controller. If someone said "turn on", and then "turn off", then another "turn on" is a new command.
            latest_commands = {x['site_id']:x for x in self.commands}
            for command in latest_commands.values():
                if wake_word_time != None and command['wake_word_time'] != None and abs(wake_word_time - command['wake_word_time']) > WAKE_WORD_SECONDS:
                    continue
                if command['site_id'] != site_id and is_same_command(command['details'], details):
                    # There can only be one echo per controller. After that somebody is really repeating the command.
                    if site_id not in command['echoes']:
                        command['echoes'].append(site_id)
                        return True

            self.commands.append({'site_id':site_id, 'details':details, 'time':now, 'wake_word_time':wake_word_time, 'echoes':[]})
            return False


class EchoFilterMixin:
    """Makes sure that a voice command which was heard by multiple controllers is only handled once."""


    def prepare_echo_filter(self):
        self.heard_thing_commands = HeardCommands()
        self.heard_other_commands = HeardCommands()
        self.command_claims = {} # claims on commands that this controller is waiting for


    # Should this voice command be ignored, because it was already heard by another controller?
    def is_echo(self, intent_message, sentence, intent_name, slots):
        try:
            if intent_message.get('origin') != 'voice':
                return False

            details = get_command_details(sentence, intent_name, slots)

            if intent_name in THING_INTENTS:
                site_id = str(intent_message['siteId']).split('-')[-1] # without prefixes, such as 'llm_stt-'
                echo = self.heard_thing_commands.add(site_id, details, self.wake_word_times.get(site_id))
            else:
                echo = self.claim_command(details) == False

            if echo and self.DEBUG:
                print("is_echo: another controller already heard this command, ignoring it: " + str(sentence))
            return echo

        except Exception as ex:
            print("Error in is_echo: " + str(ex))
            return False


    def other_controllers_available(self):
        return any(int(other.get('last_seen', 0)) > time.time() - 60 for other in list(self.mqtt_others.values()))


    # Returns False if another controller was first
    def claim_command(self, details):
        if self.mqtt_client == None or self.mqtt_connected == False:
            return True

        if self.other_controllers_available() == False:
            return True

        claim_id = randomHex(16)
        claim = {'received':threading.Event(), 'echo':False}
        self.command_claims[claim_id] = claim
        try:
            self.mqtt_client.publish("hermes/voco/heard", json.dumps({'siteId':self.persistent_data['site_id'], 'claim_id':claim_id, 'details':details}))
            if claim['received'].wait(CLAIM_TIMEOUT) == False:
                if self.DEBUG:
                    print("claim_command: the main controller did not respond in time, so handling the command here")
                return True
            return claim['echo'] == False
        finally:
            self.command_claims.pop(claim_id, None)


    # Handles messages to hermes/voco/heard, including the ones sent by this controller
    def receive_command_claim(self, payload):
        echo = self.heard_other_commands.add(str(payload['siteId']), payload['details'], self.wake_word_times.get(str(payload['siteId'])))
        claim = self.command_claims.get(payload['claim_id'])
        if claim != None:
            claim['echo'] = echo
            claim['received'].set()

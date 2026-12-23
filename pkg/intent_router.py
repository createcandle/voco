"""Turning a sentence or Snips intent into an action."""


import json
import time

from .util import randomHex, should_try_next_intent, simpler_fuzz
from .curtains import is_curtain_command, use_spoken_stop_for_curtains
from .intentions import intent_get_date, intent_get_time, intent_set_timer, intent_get_timer_count, intent_list_timers, intent_stop_timer, intent_get_value, intent_set_state, intent_set_value, intent_get_boolean


class IntentRouterMixin:
    """Turning a sentence or Snips intent into an action."""


    # Snips strips some details from the sentences it analyzes. Details provided via 'transfer' are restored once Snips is done.
    def query_intent(self, sentence='', intent=None, session_id=None, transfer=None):
        if self.DEBUG:
            print("in query_intent")
            print(" - session_id: " + str(session_id))
        try:
            sentence = sentence.strip()
            if len(sentence) > 1:
                if self.DEBUG:
                    print(" - sentence: " + str(sentence))

                if session_id == None and self.current_snips_session_id != '':
                    if self.DEBUG:
                        print("query_intent: setting self.current_snips_session_id as session id")
                    session_id = self.current_snips_session_id

                query_id = 'b3faa0ff-39e8-' + str(randomHex(4)) + '-' + str(randomHex(4)) + '-' + str(randomHex(4)) + 'fafafafa' #8e0e

                query = {
                        "input": str(sentence),
                        "id": query_id,
                        "sessionId": str(self.current_snips_session_id),
                    }

                if intent != None:
                    if 'customData' in intent and intent['customData'] != None:
                        query['customData'] = intent['customData']

                    if 'origin' in intent:
                        query['origin'] = intent['origin']

                    if 'siteId' in intent:
                        query['siteId'] = intent['siteId']

                    if 'sessionId' in intent:
                        query['sessionId'] = intent['sessionId']
                    elif session_id != None:
                        query['sessionId'] = session_id
                    else:
                        if self.DEBUG:
                            print("query_intent: cannot set sessionId")
                        query['sessionId'] = None
                    #
                        #'intentFilter': ['createcandle:stop_timer', 'createcandle:get_time', 'createcandle:set_timer', 'createcandle:get_timer_count', 'createcandle:get_value', 'createcandle:list_timers', 'createcandle:get_boolean', 'createcandle:set_state', 'createcandle:set_value'],

                        #'by':'llm_tts'

                text_words = sentence.split()
                fake_tokens = []
                at_word = 0
                range_start = 0
                for word in text_words:
                    fake_tokens.append({"value":word,"confidence":1.0,"rangeStart":range_start,"rangeEnd":range_start + len(word),"time":{"start":float(at_word),"end":float(at_word + 1)}})
                    at_word += 1
                    range_start += len(word) + 1
                if self.DEBUG:
                    print("query_intent: generated fake ASR tokens to send to hermes/nlu/query: " + str(fake_tokens))
                    print("")

                query['asrTokens'] = fake_tokens
                if self.DEBUG:
                    print("Publishing this to hermes/nlu/query: " + str(json.dumps( query,indent=4)))
                if transfer != None:
                    while len(self.query_transfers) > 20: # sentences that Snips never responded to
                        self.query_transfers.pop(next(iter(self.query_transfers)), None)
                    self.query_transfers[query_id] = transfer
                self.mqtt_second_client.publish("hermes/nlu/query",json.dumps( query ))
                    # {"text":self.last_text_command,"likelihood":1.0,"tokens":fake_tokens,"seconds":float(at_word),"siteId":payload['siteId'],"sessionId":str(payload['sessionId'])}
                    #mosquitto_pub -t 'hermes/asr/textCaptured' -m '{"text":"what time is it","likelihood":1.0,"tokens":[{"value":"what","confidence":1.0,"rangeStart":0,"rangeEnd":4,"time":{"start":0.0,"end":1.0799999}},{"value":"time","confidence":1.0,"rangeStart":5,"rangeEnd":9,"time":{"start":1.0799999,"end":1.14}},{"value":"is","confidence":1.0,"rangeStart":10,"rangeEnd":12,"time":{"start":1.14,"end":1.29}},{"value":"it","confidence":1.0,"rangeStart":13,"rangeEnd":15,"time":{"start":1.29,"end":2.1}}],"seconds":2.0,"siteId":"nfhnlpva","sessionId":"c79b1488-167b-45f1-8005-b6bd22a31bfa"}'
            else:
                if self.DEBUG:
                    print("query_intent: WARNING, provided sentence was empty string: " + str(sentence))
                # TODO: Maybe play "hear nothing" sound?

        except Exception as ex:
            if self.DEBUG:
                print("caught error in query_intent: " + str(ex))


    # Triggered everytime Snips succesfully recognizes a voice intent,
    # and is also fed from other sources, like hermes/voco/parse and query_intent()
    def master_intent_callback(self, intent_message=None, try_alternative=False):
        if self.DEBUG:
            print("in master_intent_callback")

        if intent_message == None:
            if self.DEBUG:
                print("\nERROR in master_intent_callback: intent_message was None. Aborting.")
            return

        if not 'input' in intent_message:
            if self.DEBUG:
                print("\nERROR in master_intent_callback: missing 'input' (the sentence) in intent_message. Aborting.")
            return

        if self.DEBUG:
            print("\n\n\n     ---- In MASTER INTENT CALLBACK ----")
            print(str(intent_message))
            print("\n\n\n")
            print("intent_message['origin']: " + str(intent_message['origin']))

        final_test = False # there is a main incoming intent, and potentially some alternatives that can ale be tested. If we're on the last alternative (and still haven't gotten a good match), then this will cause various failure-related voice message to be spoken.
        this_is_origin_site = False # Whether the origin site of the intent (e.g. a satellite or the main controller) is the same site as this controller.
        found_thing_on_satellite = False # If this is a satellite that handles intents for things, then it matters whether there was an good match with the likely desired thing. If there wasn't, then saying "sorry, the thing was not found" is not important, as it would be the main controller's job to figure that out.
        best_confidence_score = 0

        voice_message = ""
        word_count = 1
        sentence = str(intent_message['input']).lower() # TODO: is it smart to make the sentence lowercase?

        if sentence == "":
            if self.DEBUG:
                print("\nERROR in master_intent_callback: sentence is empty string. Aborting.")
            return

        try:
            came_from_targetted_parse = False
            if 'customData' in intent_message and intent_message['customData'] != None and 'parsed' in intent_message['customData'] and intent_message['customData']['parsed'] == True:
                if self.DEBUG:
                    print("NOTE: master_intent_callback: This message was itself already received from another controller via hermes/voco/[site_id]/parse, so should not be passed on any further (to avoid loops)")
                came_from_targetted_parse = True
            if self.DEBUG:
                print("master_intent_callback: came_from_targetted_parse: " + str(came_from_targetted_parse))

        except Exception as ex:
            if self.DEBUG:
                print("master_intent_callback: error setting up alternatives loop: " + str(ex))

        try:
            all_possible_intents = []
            all_possible_intents_data = {}
            most_likely_intent = str(intent_message['intent']['intentName']).replace('createcandle:','')
            best_confidence_score = intent_message['intent']['confidenceScore']

            if self.DEBUG:
                print("confidence threshold: " + str(self.confidence_score_threshold))
                print("\nBEST confidenceScore: " + str(best_confidence_score) + '  -> ' + str(most_likely_intent))

            if best_confidence_score > 0.3: #self.confidence_score_threshold:
                if self.find_assistant_controller() != None and most_likely_intent == 'get_time' and 'time' not in sentence and best_confidence_score < 0.9:
                    if self.DEBUG:
                        print("Skipping testing get_time intent that doesn't have the word 'time' in it because an assistant is available")
                else:
                    all_possible_intents.append(most_likely_intent)
                    all_possible_intents_data[most_likely_intent] = self.extract_slots(intent_message['slots'], sentence)

            if 'alternatives' in intent_message:
                index = 0
                for key in intent_message['alternatives']:
                    alt_intent_name = str(intent_message['alternatives'][index]['intentName']).replace('createcandle:','')
                    if self.DEBUG:
                        print("\nconfidenceScore: " + str(intent_message['alternatives'][index]['confidenceScore']) + ' -> ' + str(alt_intent_name))
                    if intent_message['alternatives'][index]['confidenceScore'] > self.confidence_score_threshold:
                        if self.llm_assistant_started and alt_intent_name == 'get_time' and 'time' not in sentence and best_confidence_score < 0.9:
                            if self.DEBUG:
                                print("Skipping get_time intent that doesn't have the word 'time' in it because the assistant is running")
                        elif alt_intent_name != 'None':
                            all_possible_intents.append( alt_intent_name )
                            all_possible_intents_data[alt_intent_name] = self.extract_slots(intent_message['alternatives'][index]['slots'], sentence)

                        else:
                            if self.DEBUG:
                                print("master_intent_callback: Strange, intent is None?")

                    else:
                        if self.DEBUG:
                            print(" - alternative intent had a too low probability")

                    index += 1
        except Exception as ex:
            if self.DEBUG:
                print("caught ERROR in master_intent_callback: getting list of possible intents failed: " + str(ex))

        if intent_message['input'] == None:
            if self.DEBUG:
                print("master_intent_callback: aborting - intent message had no input??: " + str(intent_message))
            return

        sentence = str(intent_message['input']).lower() # TODO: is it smart to make the sentence lowercase?

        if len(all_possible_intents) == 0 and self.persistent_data['is_satellite'] == False:
            if self.DEBUG:
                print("POSSIBLE INTENTS LIST IS EMPTY")
            is_exact_text = intent_message.get('origin') != 'voice' or str(intent_message.get('id')).endswith('fafafafa')
            if is_exact_text: # It was typed, or AI speech recognition has already been used. There is no recording to listen to again.
                if self.find_assistant_controller() != None:
                    self.ask_ai_assistant(sentence,intent=intent_message)
                else:
                    self.speak("Sorry, I don't understand. ",intent=intent_message)
            elif self.advanced_stt_is_available():
                self.try_again_via_assistant = True
                if intent_message.get('siteId') == self.persistent_data['site_id']:
                    self.try_llm_stt(intent_message)
                else:
                    self.try_llm_stt()
            else:
                self.explain_missing_stt(sentence, intent_message)
            return
        else:
            if self.DEBUG:
                print("\nall_possible_intents: " + str(all_possible_intents))

        try:
            if self.DEBUG:
                print("")
                print(">>")
                print("//////////////////////////////////////////////////")

                print(">>")
                print(">> sentence          : " + str(sentence))
                print(">>")
                print(">> site ID           : " + str(intent_message['siteId']))
                print(">> session ID        : " + str(intent_message['sessionId']))
                print(">>")

            # check if there are multiple words in the sentence

            if intent_message['siteId'] == self.persistent_data['site_id']:
                if self.DEBUG:
                    print("master_intent_callback: got intent at the site where it was spoken/created")
                this_is_origin_site = True

            for i in sentence:
                if i == ' ':
                    word_count += 1
            if self.DEBUG:
                print("word count: " + str(word_count))

            if word_count == 1:
                if 'hello' in sentence.lower() or 'allow' in sentence or 'alarm' in sentence:
                    if this_is_origin_site:
                        self.speak("Hello",intent=intent_message)
                        return

                elif 'goodbye' in sentence.lower():
                    if this_is_origin_site:
                        self.speak("Goodbye",intent=intent_message)
                        return

                elif 'stop' in sentence.lower():
                    if self.DEBUG:
                        print("stopping speaking and clearing the queue to be spoken")
                    self.last_time_stop_spoken = time.time()
                    self.info_to_show = ''
                    self.stop_speaking()
                    return
                else:
                    if self.DEBUG:
                        print("Heard just one word, but not 'hello'. Ignoring.")
                        self.speak("Debug. Heard just one word. ",intent=intent_message)

                return

            elif word_count < 3 and 'unknownword' in sentence:
                if self.DEBUG:
                    print("heard short unclear snippet of text. Aborting. Heard sentence was: " + str(sentence))
                if self.advanced_stt_is_available() and 'id' in intent_message and not intent_message['id'].endswith('fafafafa'):
                    if self.DEBUG:
                        print("Perhaps STT can still make something of this")
                    self.try_again_via_stt = True
                    self.try_llm_stt(intent_message)
                else:
                    if self.DEBUG:
                        print("STT not a possibility, aborting.")
                    self.speak("Sorry, I didn't quite get that",intent=intent_message)
                    self.try_again_via_stt = False
                    return

            else:
                if 'unknownword' in sentence:
                    if self.DEBUG:
                        print("spotted unknownword in sentence")

                    if this_is_origin_site:
                        if self.advanced_stt_is_available() and 'origin' in intent_message and intent_message['origin'] == 'voice':
                            if self.DEBUG:
                                print("\n⏰\nSTOPWATCH: + " + str(time.time() - self.llm_stt_stopwatch) + ', ' + str(time.time() - self.llm_stt_stopwatch_start))
                                print("Setting try_again_via_stt to True")
                            self.try_again_via_stt = True
                            self.try_llm_stt(intent_message)
                        else:
                            # Show the heard sentence in a popup
                            if self.DEBUG or self.popup_heard_sentence:
                                self.send_pairing_prompt( "misheard: " + str(sentence) )
                            if self.DEBUG:
                                print("Not trying again via LLM STT")
                            self.speak("Sorry, I didn't quite get that",intent=intent_message)
                            self.try_again_via_stt = False
                    else:
                        if self.DEBUG:
                            print("master_intent_callback: unkownword in sentenca, and this is not origin site. Aborting.")
                        self.try_again_via_stt = False
                    return

                else:
                    self.try_again_via_stt = False
                    # Show the heard sentence in a popup
                    if self.DEBUG or self.popup_heard_sentence:
                        self.send_pairing_prompt( "heard: " + str(sentence) )

            # Did another controller already hear this command?
            if len(all_possible_intents) > 0 and self.is_echo(intent_message, sentence, all_possible_intents[0], all_possible_intents_data[all_possible_intents[0]]):
                return

            # Date
            if 'hat date is it' in sentence \
                        or 'hat is the date' in sentence \
                        or sentence == "what 's at eight" \
                        or sentence == 'what month is it' \
                        or sentence == 'what is it' \
                        or sentence == 'what is the data' \
                        or sentence == 'yesterday today' \
                        or sentence == 'what is it today' \
                        or sentence == 'what is at today' \
                        or sentence == 'what is the date today' \
                        or sentence == 'tell me the date':
                if self.DEBUG:
                    print("Handling date intent")
                slots = []
                voice_message = intent_get_date(self, slots, intent_message)
                self.speak(voice_message,intent=intent_message)
                return

            # TODO: could be an option to try and parse the sentence, despite having an unknown word. And if that fails, then say "I didn't quite get that". It could be an unimportant word?

        except Exception as ex:
            print("Error at beginning of master intent callback: " + str(ex))

        first_test = True
        first_voice_message = ""
        stop_looping = False
        found_on_satellite = False
        multi_thing_command = False
        message_passed_to_other_controller = False
        all_possible_intents_count = len(all_possible_intents)
        if self.DEBUG:
            print("all_possible_intents_count: " + str(all_possible_intents_count))

        self.is_this_main_controller() # also updates self.this_is_main_controller

        if all_possible_intents_count == 0:
            # TODO: doesn't this cause a return earlier in the code? Superfluous?
            self.try_again_via_assistant = True

        x = 0
        for incoming_intent, slots in all_possible_intents_data.items():
            if x > 0:
                first_test = False

            if x == all_possible_intents_count:
                final_test = True

            if self.DEBUG:
                print("\n\n\n.")
                print("..")
                print("...")
                print("TEST #" + str(x))
                print("final_test: " + str(final_test))
                print("intent: " + str(all_possible_intents[x]))
                print("all_possible_intents: " + str(all_possible_intents))

            if stop_looping:
                if self.DEBUG:
                    print("top_looping was true. Aborting loop")
                break

            if incoming_intent == None or incoming_intent == 'None':
                if self.DEBUG:
                    print("intent was None")
                voice_message = "Sorry, I don't understand your intention."
                continue #break # TODO: could also continue? Maybe the next one is OK again

            # If the thing title is on a satellite, stop processing here.

            # Some custom heuristics to avoid strange situations
            try:
                # Deal with some odd things
                if slots['start_time'] != None:
                    if slots['start_time'] < time.time():
                        if self.DEBUG:
                            print("Error, start time in slots was before the current time. Setting start_time slot to None")
                        slots['start_time'] = None

                if self.llm_assistant_started and 'about' in sentence and incoming_intent == 'get_time':
                    if self.DEBUG:
                        print("Applying ugly heuristic to more likely send second query to assistant again. sentence: " + str(sentence))
                        # e.g. "What about Germany?"
                    continue #break

                # 'lower' is often recognised as 'load'
                if sentence.startswith('load ') and incoming_intent == 'get_value':
                    if self.DEBUG:
                        print("Applying ugly heuristic to allow for value decrease ('load the' detected at start of sentence)")
                    incoming_intent = 'set_value'

                if ((sentence.startswith('turn on ')
                        or sentence.startswith('turn off ')
                        or sentence.startswith('switch off ')
                        or sentence.startswith('switch on ')
                        or (sentence.startswith('turn ') and (sentence.endswith(' on') or sentence.endswith(' off')) )
                        or (sentence.startswith('switch ') and (sentence.endswith(' on') or sentence.endswith(' off')) )
                        )
                        and (incoming_intent == 'get_value' or incoming_intent == 'get_boolean')):
                    if self.DEBUG:
                        print("Sentence starts with 'turn on' or 'turn off', so the intent cannot be 'get_value'. Changing to 'set_value' instead... ") # TODO: this might not be a good change

                    if incoming_intent == 'get_value':
                        incoming_intent = 'set_value'
                    elif incoming_intent == 'get_boolean':
                        incoming_intent = 'set_state'

                if incoming_intent == 'set_state' and slots['start_time'] != None and slots['end_time'] != None and sentence.endswith(' night') and (not sentence.endswith(' at night') and not sentence.endswith(' the night') and not sentence.endswith(' all night')):
                    if self.DEBUG:
                        print("light was likely misheard as night: " + str(sentence))
                    sentence = sentence.replace('night','light')
                    slots['sentence'] = sentence
                    slots['time_string'] = None
                    slots['start_time'] = None
                    slots['end_time'] = None

                if incoming_intent == 'set_timer' and word_count < 4:
                    if self.DEBUG:
                        print("Error, not enough words for set timer")
                    continue #break

                if (incoming_intent == 'get_value' or incoming_intent == 'set_value' or incoming_intent == 'set_state' or incoming_intent == 'get_boolean') and slots['thing'] == None and slots['property'] == None and slots['boolean'] == None and slots['number'] == None and slots['percentage'] == None and slots['string'] == None:
                    if self.DEBUG:
                        print("pretty much everything was missing.")
                        print("__first_test: " + str(first_test))
                        print("__word_count: " + str(word_count))
                        print("__self.llm_stt_enabled: " + str(self.llm_stt_enabled))
                        print("__self.llm_stt_started: " + str(self.llm_stt_started))
                        print("__self.llm_assistant_enabled: " + str(self.llm_assistant_enabled))
                        print("__self.llm_assistant_started: " + str(self.llm_assistant_started))

                    # TODO: check if this is a good idea
                    if ((first_test and word_count == 3) or (word_count < 4 and time.time() - self.last_assistant_output_change_time < self.llm_assistant_conversation_seconds_threshold)) and self.llm_enabled and self.llm_stt_enabled and self.llm_stt_started and self.llm_assistant_enabled and self.llm_assistant_started and self.persistent_data['assistant'] == True:
                        if self.DEBUG:
                            print("pretty much everything was missing. Making it so that this short command after a recent interaction with the assistant will also be quickly redirected to the assistant. A bit of a gamble.")
                        self.try_again_via_assistant = True
                        continue

                    # Very hacky way of adding "increase volume" and "decrease volume", which is often misheard since the model wasn't designed to handle it.
                    if incoming_intent == 'set_value' and (sentence.startswith('increase ') or sentence.startswith('decrease ') or sentence.startswith('degrees ') or sentence.startswith('lower ') or sentence.startswith('load ') or sentence.startswith('raise ')):
                        relative_change_word = sentence.split()[0]
                        if self.DEBUG:
                            print("no wait, user may want a relative value change: " + str(relative_change_word))
                            print("slots['thing']: " + str(slots['thing']))
                        if slots['thing'] != None and slots['thing'] != 'volume' and slots['thing'] != 'brightness':
                            if relative_change_word == 'increase' or relative_change_word == 'raise':
                                slots['number'] = -123456789
                            else:
                                slots['number'] = -123456788
                        else:
                            if final_test:
                                voice_message = "Sorry, I don't understand which thing you want to change. "
                                break
                            else:
                                if first_test:
                                    first_voice_message = "Sorry, I don't understand which thing you want to change. "
                                continue

                    else:
                        if final_test:
                            voice_message = "Sorry, I don't understand. "
                            break
                        else:
                            if first_test:
                                first_voice_message = "Sorry, I don't understand. "
                            continue

                # if intent is thing related, but no thing or property name is provided, or no value, then the intent must be wrong.
                elif (incoming_intent == 'get_value' or incoming_intent == 'set_value' or incoming_intent == 'set_state' or incoming_intent == 'get_boolean'):
                    if self.DEBUG:
                        print("get or set, a value or boolean")

                    # no thing details
                    if slots['thing'] == None and slots['property'] == None:
                        if self.DEBUG:
                            print("Error, both thing and property were empty")

                        # This can't happen. TODO: should switch to alternative.
                        if final_test:
                            if not self.persistent_data['is_satellite']:
                                voice_message = "Sorry, I don't understand. "
                            if self.DEBUG:
                                print("did not understand the change based on these slots: " + str(slots))
                            continue
                        else:
                            if first_test:
                                if not self.persistent_data['is_satellite']:
                                    first_voice_message = "Sorry, I don't understand what you wanted to change. "
                            continue

                    # Specially for "what is the livingroom temperature", which gets recognised as a "set state" intent without a property slot
                    elif slots['thing'] != None and slots['property'] == None:
                        if "temperature" in sentence and ("temperature" not in slots['thing'] or slots['thing'].endswith(' temperature') ):
                            if self.DEBUG:
                                print("Hackily setting 'temperature' as slots property")
                            slots['property'] = 'temperature'
                            slots['thing'] = slots['thing'].replace(' temperature','')

                        if "humidity" in sentence and ("humidity" not in slots['thing'] or slots['thing'].endswith(' humidity') ):
                            if self.DEBUG:
                                print("Hackily setting 'humidity' as slots property")
                            slots['property'] = 'humidity'
                            slots['thing'] = slots['thing'].replace(' humidity','')

                    # no desired value
                    if (incoming_intent == 'set_value' or incoming_intent == 'set_state') and slots['boolean'] == None and slots['number'] == None and slots['percentage'] == None and slots['string'] == None  and slots['color'] == None:
                        if self.DEBUG:
                            print("No desired value? sentence: " + str(sentence))

                        if incoming_intent == 'set_state' and sentence.startswith('turn') and (sentence.endswith(' off') or sentence.endswith(' on')):
                            if self.DEBUG:
                                print("no wait, 'turn' and 'on/off' were at opposite ends in the sentence")
                            if sentence.endswith(' off'):
                                slots['boolean'] = 'off'
                            else:
                                slots['boolean'] = 'on'

                        elif incoming_intent == 'set_value' and (sentence.startswith('increase ') or sentence.startswith('decrease ') or sentence.startswith('degrees ') or sentence.startswith('lower ')  or sentence.startswith('load ') or sentence.startswith('raise ')):
                            relative_change_word = sentence.split()[0]
                            if self.DEBUG:
                                print("no wait, user may want a relative value change: " + str(relative_change_word))
                            if relative_change_word == 'increase' or relative_change_word == 'raise':
                                slots['number'] = -123456789
                            else:
                                slots['number'] = -123456788

                        else:
                            # This can't happen. TODO: should switch to alternative.
                            if final_test:
                                if not self.persistent_data['is_satellite']:
                                    first_voice_message = "Sorry, I don't understand the change you wanted. "
                                continue
                            else:
                                if first_test:
                                    first_voice_message = "Sorry, I don't understand the change you wanted. "
                                continue

            except Exception as ex:
                if self.DEBUG:
                    print("Error massaging data: " + str(ex))

            # Alternative routing. Some heuristics, since Snips sometimes chooses the wrong intent.
            try:

                # Alternative route to get_boolean.
                try:
                    if incoming_intent == 'get_value' and str(slots['property']) == "state":
                        if self.DEBUG:
                            print("using alternative route to get_boolean")
                        incoming_intent = 'get_boolean'

                    # Alternative route to set state
                    # TODO: Should I not trust Snips to have good alternative routes instead?

                    if incoming_intent == 'set_timer' and sentence.startswith("turn"):
                        if sentence.lower().startswith("turn on"):
                            incoming_intent = 'set_state'
                            slots['boolean'] = True
                            if self.DEBUG:
                                print("using alternative route to set state")
                        elif sentence.lower().startswith("turn off"):
                            incoming_intent = 'set_state'
                            slots['boolean'] = False
                            if self.DEBUG:
                                print("using alternative route to set state")

                    if incoming_intent == 'set_value' and slots['color'] == None and slots['number'] == None and slots['percentage'] == None and slots['string'] == None:
                        if slots['boolean'] != None:
                            if self.DEBUG:
                                print("Error, intent was set_value but no values were present. However, a boolean value was present. trying alternative if possible.")
                            incoming_intent = 'set_state' # Switch to another intent type which has a better shot.

                        else:
                            if self.DEBUG:
                                print("request did not contain a valid value to set to")

                            if final_test == False:
                                if first_test:
                                    first_voice_message = "Sorry, I don't understand what value you wanted to change. "
                                continue

                except Exception as ex:
                    print("intent redirect failed: " + str(ex))

                # Normal timer routing. Satellites delegate this to the central server.
                # TODO: it might make sense to let things like wake-up alarms be handled on the satellite. Then it still works if the connection to the main controller is down.
                # Update: Attempted it, but it's complex. both voco and mqtt could be down. In those cases it's probably best to essentially switch off the satallite function, and in the background keep looking for the main controller to return. That might need a third MQTT client...

                # Skip some impossible timers
                if incoming_intent == 'list_timers' and slots['timer_type'] == None: # and self.persistent_data['is_satellite'] == False:
                    if self.DEBUG:
                        print("list_timers intent, but no timer type in slots, so cannot be correct intent")
                    if final_test == False:
                        if first_test:
                            first_voice_message = "Sorry, I don't understand the type of timer. "
                        continue

                if incoming_intent == 'set_timer' and (slots['duration'] == None or slots['end_time'] == None) and slots['time_string'] == None: # and self.persistent_data['is_satellite'] == False:
                    if self.DEBUG:
                        print("The spoken sentence did not contain a time")
                    voice_message = "Sorry, I don't understand the time. "
                    if final_test == False:
                        if first_test:
                            first_voice_message = "Sorry, I don't understand the time. "
                        continue

                # If not a satellite, then timer intents are allowed to be handled
                if incoming_intent == 'get_time':
                    if self.DEBUG:
                        print("incoming intent is get_time")
                    voice_message = intent_get_time(self, slots, intent_message)
                    if not should_try_next_intent(voice_message):
                        stop_looping = True
                        break
                elif incoming_intent == 'set_timer':
                    if "timer" in sentence or "alarm" in sentence or "countdown" in sentence or "wake" in sentence or "remind" in sentence:
                        voice_message = intent_set_timer(self, slots, intent_message)
                        if not should_try_next_intent(voice_message):
                            stop_looping = True
                            break
                    else:
                        voice_message = ""
                        break
                elif incoming_intent == 'get_timer_count':
                    voice_message = intent_get_timer_count(self, slots, intent_message)
                    if not should_try_next_intent(voice_message):
                        stop_looping = True
                        break
                elif incoming_intent == 'list_timers':
                    voice_message = intent_list_timers(self, slots, intent_message)
                    if not should_try_next_intent(voice_message):
                        stop_looping = True
                        break
                elif incoming_intent == 'stop_timer':
                    voice_message = intent_stop_timer(self, slots, intent_message)
                    if not should_try_next_intent(voice_message):
                        stop_looping = True
                        break
                elif self.token == "" or self.token == None:
                    voice_message = "Sorry, you cannot control devices until you open the Voco page in your Candle controller."
                    if first_test:
                        first_voice_message = voice_message
                    break

                # Normal things control routing. Only four of the intents require searching for properties
                if incoming_intent == 'get_value' or incoming_intent == 'set_value' or incoming_intent == 'set_state' or incoming_intent == 'get_boolean':

                    # If this is a satellite, stop processing the incoming thing-related message.
                    if self.persistent_data['is_satellite']:
                        if self.satellite_should_act_on_intent == False:
                            if self.DEBUG:
                                print("acting on thing intents is not allowed for this satellite. Aborting.")
                            return

                    # get a list of potential matching properties
                    found_properties = self.check_things(incoming_intent,slots)
                    if self.DEBUG:
                        print("Found properties: " + str(found_properties))
                    if self.persistent_data['is_satellite'] and len(found_properties) > 0 and slots['thing'] != None:
                        if self.DEBUG:
                            print('found at least one property on a satellite with an intent that was about changing things, and slots[thing] was not None (so not a vague request). Setting found_thing_on_satellite to True')
                        found_thing_on_satellite = True
                    else:
                        if self.DEBUG:
                            print("Vague or no match, so NOT setting found_thing_on_satellite to True") # TODO: eh?

                    # Check if the satellite should handle this thing.
                    if self.DEBUG:
                        print("======+++++========++++======+++========++++======")
                    target_thing_title = ""
                    found_on_satellite = False
                    satellites_with_the_thing = []
                    curtain_command = False

                    #if self.persistent_data['is_satellite'] == False: # no harm in a satellite checking if another satellite should handle it?

                    try:
                        if slots['thing'] != None:
                            if self.DEBUG:
                                print("thing title in slots: " + str(slots['thing']))
                            target_thing_title = slots['thing']
                            if 'space' in slots:
                                if self.DEBUG:
                                    print("space in slots: " + str(slots['space']))
                                if slots['space'] != None:
                                    target_thing_title = slots['space'] + " " + target_thing_title
                            if self.DEBUG:
                                print("target_thing_title = " + str(target_thing_title))
                                print("self.persistent_data['satellite_thing_titles'] = " + str(self.persistent_data['satellite_thing_titles']))

                            # TODO: this is prioritizing satellites. Ideally the thing scanner would go first.

                            # create list of lowercase thing titles for easy comparison
                            all_thing_titles_list_lowercase = [] # all existing property titles in a list, all lowercase for easy comparison
                            for thing_titlex in self.persistent_data['local_thing_titles']:
                                all_thing_titles_list_lowercase.append(thing_titlex.lower())

                            if is_curtain_command(incoming_intent, slots):
                                satellites_with_the_thing = self.find_curtains_on_other_controllers(slots)
                                found_on_satellite = len(satellites_with_the_thing) > 0
                                curtain_command = True

                            elif not target_thing_title.lower() in all_thing_titles_list_lowercase:
                                if self.DEBUG:
                                    print("target_thing_title was not in all_thing_titles_list_lowercase")

                                # Check if a satellite has this thing
                                for satellite_id in self.persistent_data['satellite_thing_titles']:
                                    if target_thing_title.lower() in self.multi_things:
                                        if self.DEBUG:
                                            print("This is a multi-thing command")
                                        multi_thing_command = True

                                        # Tell all the other controllers about it
                                        if not satellite_id in satellites_with_the_thing:
                                            satellites_with_the_thing.append(satellite_id)
                                    else:
                                        for satellite_thing_title in self.persistent_data['satellite_thing_titles'][satellite_id]:
                                            if target_thing_title != None:
                                                if satellite_thing_title.lower() == target_thing_title.lower():
                                                    if self.DEBUG:
                                                        print("A satellite has this thing (" + str(target_thing_title) + "), it should (also) handle it: " + str(satellite_id))
                                                    found_on_satellite = True
                                                    if not satellite_id in satellites_with_the_thing:
                                                        satellites_with_the_thing.append(satellite_id)
                                                    break
                                                elif len(found_properties) == 0: # if there isn't a match with a local thing, then try a little harder, and allow fuzzy matching with satellite thing titles
                                                    fuzz_ratio = simpler_fuzz(str(target_thing_title), satellite_thing_title)
                                                    if self.DEBUG:
                                                        print("satellite thing: " + str(satellite_thing_title) + ", fuzz: "+ str(fuzz_ratio))
                                                    if fuzz_ratio > 85:
                                                        if self.DEBUG:
                                                            print("possible fuzzy match with satellite thing title")
                                                        found_on_satellite = True
                                                        if not satellite_id in satellites_with_the_thing:
                                                            satellites_with_the_thing.append(satellite_id)
                                                        break

                    except Exception as ex:
                        if self.DEBUG:
                            print("Error testing thing title against satellite titles: " + str(ex))

                    # TODO: add the reverse too, where a satellite stops if the main controller (or even another satellite) has a better thing title match. DONE?

                    if found_on_satellite == False and len(satellites_with_the_thing) > 0:
                        if self.DEBUG:
                            print("there are other controllers with the vague thing/multi-thing (e.g.'lights')")

                        if len(found_properties) == 0:
                            if self.DEBUG:
                                print("didn't find any relevant multi-thing on this controller")
                    # Reaching out to other controllers

                    if found_on_satellite or (found_on_satellite == False and len(satellites_with_the_thing) > 0): #and (self.persistent_data['is_satellite'] or self.this_is_main_controller == True): # TODO: are these secondary checks necessary?
                        if self.DEBUG:
                            print("This thing title exists on a satellite / another controller. It should handle it")

                        if self.persistent_data['listening'] == False and 'origin' in intent_message and intent_message['origin'] == 'voice':
                            if self.DEBUG:
                                 print("not passing voice command to main/other controller as listening is disabled")
                            return

                        if came_from_targetted_parse == False:
                            reachable_controllers = [site_id for site_id in satellites_with_the_thing if self.mqtt_connected and self.controller_recently_spotted(site_id)]
                            if len(reachable_controllers) > 0:
                                if message_passed_to_other_controller == False:
                                    message_passed_to_other_controller = True
                                    if self.DEBUG:
                                        print("\npassing to other controllers")
                                        print("this message should be handled by another controller that has the desired device. Passing command on to main/other controller: " + str(sentence))
                                        print(" - came_from_targetted_parse: " + str(came_from_targetted_parse))
                                        print(" - message_passed_to_other_controller: " + str(message_passed_to_other_controller))

                                    session_id = None
                                    if 'sessionId' in intent_message:
                                        session_id = intent_message['sessionId']
                                    elif self.current_snips_session_id != None and self.current_snips_session_id != '':
                                        session_id = self.current_snips_session_id

                                    origin = 'voice'
                                    if 'origin' in intent_message:
                                        origin = intent_message['origin']

                                    # Avoids that multiple controllers say that they are closing the curtains
                                    parse_data = None
                                    if curtain_command and len(found_properties) > 0:
                                        parse_data = {'already_answered':True}

                                    for satellite_id in reachable_controllers:
                                        mqtt_path = "hermes/voco/" + str(satellite_id) + "/parse"
                                        if self.DEBUG:
                                            print("telling other Voco controller about this command:\n - mqtt_path: " + str(mqtt_path) + "\n - origin: " + str(origin) + "\n - sentence: " + str(sentence))
                                        self.mqtt_client.publish(mqtt_path,json.dumps({ "siteId":str(self.persistent_data['site_id']), "text":sentence, 'origin':origin, 'sessionId': session_id, 'customData':parse_data}))
                                else:
                                    if self.DEBUG:
                                        print("not passing to other controllers (likely already just passed)")

                            else:
                                if self.DEBUG:
                                    print("should pass command on to main/other controller, but it can't be reached")
                                # With "turn off the lights" it's enough if the lights that can be reached turn off
                                if len(found_properties) == 0 and message_passed_to_other_controller == False:
                                    message_passed_to_other_controller = True
                                    if self.persistent_data['is_satellite'] and self.persistent_data['main_site_id'] in satellites_with_the_thing:
                                        self.speak("Sorry, I can't reach the main controller. ", intent_message)
                                    else:
                                        self.speak("Sorry, I can't reach the controller with the " + str(slots['thing']) + ". ", intent_message)
                        else:
                            if self.DEBUG:
                                print("STOP\nthis was an already parsed message, so should not be sent to yet another controller\n")

                    if len(found_properties) == 0:
                        if self.DEBUG:
                            print("found_properties length was 0")
                        if found_on_satellite == False:
                            if curtain_command and came_from_targetted_parse == False:
                                voice_message = "Sorry, I couldn't find the " + str(slots['thing']) + ". "
                            elif (first_test and best_confidence_score == 1):
                                if self.DEBUG:
                                    print("didn't find any matching properties in the first intent test, even though best_confidence_score was 1.")
                                voice_message = "Sorry, I couldn't find a match. "
                            elif final_test:
                                if self.DEBUG:
                                    print("didn't find any matching properties in the final intent test. Giving up.")
                                voice_message = "Sorry, I couldn't find a match. "

                        break #return

                    elif self.token != "":
                        if incoming_intent == 'get_value':
                            voice_message = intent_get_value(self, slots, intent_message,found_properties)
                        elif incoming_intent == 'set_state':
                            voice_message = intent_set_state(self, slots, intent_message,found_properties)
                            if came_from_targetted_parse and intent_message['customData'].get('already_answered') == True: # the other controller speaks
                                return
                        elif incoming_intent == 'set_value':
                            voice_message = intent_set_value(self, slots, intent_message,found_properties)
                        elif incoming_intent == 'get_boolean':
                            voice_message = intent_get_boolean(self, slots, intent_message,found_properties)

                        if self.DEBUG:
                            print("intention parser returned voice message: " + str(voice_message))

            except Exception as ex:
                print("Error during routing: " + str(ex))

            if self.DEBUG:
                print("loop done: #" + str(x))
                print("- voice_message: " + str(voice_message))
                print("- first_voice_message: " + str(first_voice_message))

            if voice_message == "":
                if self.DEBUG:
                    print("voice message was empty string")
                if not final_test:
                    if self.DEBUG:
                        print("- empty string, and not final test, so doing continue")
                    continue
                elif self.persistent_data['is_satellite']:
                    if self.DEBUG:
                        print("voice message was empty string, and I am a satellite, so I am calling it a day")
                    return
                else:
                    voice_message = "Sorry, I don't understand. "

            if first_test:
                first_voice_message = voice_message

            if voice_message.startswith('OK'):
                if self.DEBUG:
                    print("voice message from loop started with OK, so we are definitely done.")
                break

            elif should_try_next_intent(voice_message):
                if final_test == False:
                    if self.DEBUG:
                        print("Voice message starts with 'Sorry'. But this is not yet the final test. Doing 'continue'.")
                    continue
            else:
                if self.DEBUG:
                    print("Message does not start with 'sorry'. Should we stop after this loop? Dubio. Breaking.")
                # TODO: is it ok to break off the testing here? Any error could heave already lead to a "continue" command.
                break

            x += 1

        if self.DEBUG:
            print("\n\nEND OF FOR LOOP IN master_intent_callback\n\n")
            print("END OF FOR LOOP voice_message: " + str(voice_message))

        if voice_message == "":
            if first_voice_message != "":
                voice_message = first_voice_message

        if should_try_next_intent(voice_message):
            # restore the error from the first loop, which is probably more useful
            if first_voice_message != "":
                if self.DEBUG:
                    print("restoring first voice response")
                voice_message = first_voice_message

        if final_test == False:
            if self.DEBUG:
                print("Note: end of thing scanner, but final_test was false. Intent testing loop must have ended early.")
            # The for-loop was existed with a break. This can be good or bad.

        if first_test == True and len(all_possible_intents) > 1:
            if self.DEBUG:
                print("hole in one")

       #
       #    END OF MASTER_INTENT_CALLBACK
       #
       #    PASS TO ASSISTANT ?
       #

        try:

            # If I am a satellite, should the central controller speak my message?
            if self.DEBUG:
                print("End of master_intent_callback")
                print(" * found_thing_on_satellite: " + str(found_thing_on_satellite))
                print(" * this_is_origin_site     : " + str(this_is_origin_site))
                print(" * multi_thing_command     : " + str(multi_thing_command))
                print(" * is_satellite            : " + str(self.persistent_data['is_satellite']))

            # TODO: doesn't this cause some results to strand here that should go on to the AI Assistant?
            if self.persistent_data['is_satellite'] and this_is_origin_site == False and found_thing_on_satellite == False and should_try_next_intent(voice_message):
                if self.DEBUG:
                    print("\n\nI am a satellite that handles thing intents, but couldn't find a good thing match, so I won't ask the main controller to speak my sorry message\n\nEND\n\n")
                # this is a satellite, and the voice request did not originate here, and checking for a matching thing failed here
                # TODO: maybe satellites that handle things should be restricted to exact uniquely named things or perfect things+property matches? # DONE
                # Maybe the satellites could also track which devices are on the main controller, and not do a thing scan if the desired title was in the list of things on the main controller. # DONE

            else:
                if self.DEBUG:
                    print("\n(...) " + str(voice_message))
                    print("self.llm_assistant_started? " + str(self.llm_assistant_started))

                # Snips can be very sure about a wrong interpretation, because it only knows a limited number of words
                if ((best_confidence_score != 1 or self.check_if_message_is_for_actuators(sentence) == False)
                    and self.llm_enabled
                    and (voice_message == ''
                        or voice_message.startswith("Sorry, I don't understand")
                        or voice_message.startswith("Sorry, I couldn't find a match"))
                    and message_passed_to_other_controller == False
                    and multi_thing_command == False
                    and self.find_assistant_controller() != None
                    ):
                    if self.DEBUG:
                        print("\nThe final message was empty or 'Sorry, I don't understand', and an assistant is available, so the AI assistant can take a shot at it\n")
                        try:
                            print(" - intent_message: " + str(intent_message))
                        except Exception as ex:
                            print("Error showing final message choice details: " + str(ex))

                    # TODO: does this cause things to be spoken too often? added satellite check.

                    # if the intent's sentence has already been parsed by STT, then the sentence can be piped to the assistant straight away.
                    if self.llm_stt_always_use == True or ('siteId' in intent_message and intent_message['siteId'].startswith('llm_stt-')):
                        if self.DEBUG:
                            print("an intent that was based on LLM STT fell through, so it can be routed directly to the assistant")
                        self.ask_ai_assistant(sentence,intent=intent_message)

                    # same as above. The LLM STT process has already been performed.
                    elif 'id' in intent_message and intent_message['id'].endswith('fafafafa'):
                        if self.DEBUG:
                            print("spotted a retried intent query. It's sentence will be routed directly to the assistant")
                        self.ask_ai_assistant(sentence,intent=intent_message)

                    # If the origin of the sentence is text chat, then there is no need to perform STT first. The sentence can be piped into the assistant.
                    elif isinstance(intent_message,dict) and 'origin' in intent_message and intent_message['origin'] != 'voice':
                        if self.DEBUG:
                            print("intent was not of type voice (so text input), sending sentence directly to assistant: " + str(sentence))
                            print("intent_message['origin']: " + str(intent_message['origin']))
                        self.ask_ai_assistant(sentence,intent=intent_message)

                    # self.llm_stt_done is no longer needed. It was used as a flag when the STT process started in paralel, as soon as the audio recording was complete.
                    # TODO: also check if main controller has assistant up and running? Then it could handle that too if an assistant is not available locally.
                    elif self.advanced_stt_is_available():
                        if self.DEBUG:
                            print("intent has undefined origin, or origin was voice. setting self.try_again_via_assistant to true")
                        self.try_again_via_assistant = True
                        self.try_llm_stt(intent=intent_message)

                    elif self.explain_missing_stt(sentence, intent_message) == False and self.persistent_data['is_satellite'] == False:
                        self.speak(voice_message,intent=intent_message)

                    if self.DEBUG:
                        print("\n⏰\nSTOPWATCH: + " + str(time.time() - self.llm_stt_stopwatch) + ', ' + str(time.time() - self.llm_stt_stopwatch_start))

                    # TODO: timing is a potential issue. This code assumes this master_intent_callback always finishes long before the STT AI extracts text from the audio.
                    # UPDATE: So far this assumption seems correct

                else:
                    # We end up here if, for example, the confidence was 1, or if the fastest_controller_last_ping_time delta was more than 60
                    if self.DEBUG:
                        print("no need/ability to use LLM Assistant.")
                        print(" - voice_message: " + str(voice_message))
                        print(" - best_confidence_score: " + str(best_confidence_score))
                        print(" - llm_stt_started: " + str(self.llm_stt_started))
                        print(" - llm_assistant_started: " + str(self.llm_assistant_started))
                        print(" - fastest_controller_id: " + str(self.fastest_controller_id))
                        print(" - fastest_controller_score: " + str(self.fastest_controller_score))
                        print(" - fastest_controller_last_ping_time delta: " + str(int(time.time() - self.fastest_controller_last_ping_time)))
                        print(" - message_passed_to_other_controller: " + str(message_passed_to_other_controller))
                    if should_try_next_intent(voice_message) and not voice_message.startswith("Sorry, I couldn't find the "): # that one is about curtains
                        if intent_message.get('origin') != 'voice' and message_passed_to_other_controller == False:
                            self.speak(voice_message,intent=intent_message) # a typed command should always get a response
                        elif self.DEBUG:
                            self.speak("Debug, almost spoke: " + str(voice_message), intent=intent_message)
                    else:
                        self.speak(voice_message,intent=intent_message)

        except Exception as ex:
            print("Error handling resulting voice response: " + str(ex))


    # This function parses the data coming from Snips and turned it into an easy to use dictionary.
    def extract_slots(self,incoming_slots, sentence):
        """Parses incoming data from Snips into an easy to use dictionary"""

        # TODO: better handle 'now' as a start time. E.g. Turn on the lamp from now until 5 o'clock. Although it does already work ok.

        slots = {"sentence":None,       # The full original sentence
                "thing":None,           # Thing title
                "property":None,        # Property title
                "space":None,           # Room name
                "boolean":None,         # On or Off, Open or Closed, Locked or Unlocked
                "number":None,          # A number
                "percentage":None,      # A percentage
                "string":None,          # E.g. to set the value of a dropdown. For now should only be populated by an injection at runtime, based on the existing dropdown values.
                "time_string":None,     # the snippet of the sentence describing the time the user spoke.
                "color":None,           # E.g. 'green'. Similar to the string.
                "start_time":None,      # If this exists, there is also an end-time.
                "end_time":None,        # An absolute time
                "special_time":None,    # relative times like "sunrise"
                "duration":None,        # E.g. 5 minutes
                "period":None,          # Can only be 'in' or 'for'. Used to distinguish "turn on IN 5 minutes" or "turn on FOR 5 minutes"
                "timer_type":None,      # Can be timer, alarm, reminder, countdown, wake
                "timer_last":None       # Used to deterine how many timers a user wants to manipulate. Can only be "all" or "last". E.g. "The last 5 timers"
                }

        if self.DEBUG:
            print("behind the time?: " + str(int(time.time()) - self.current_utc_time))

        try:
            slots['sentence'] = sentence
        except Exception as ex:
            print("Could not extract full sentence into a slot: " + str(ex))

        for item in incoming_slots: #intent_message['slots']:
            try:
                if self.DEBUG:
                    print("extracting slot: " + str(item['value']['kind']) + " -> " + str(item['slotName']))
                    if 'value' in item['value']:
                        print( " with value: " + str(item['value']['value']) )

                if item['value']['kind'] == 'InstantTime':
                    if self.DEBUG:
                        print("handling instantTime")

                    try:
                        slots['time_string'] = item['rawValue'] # The time as it was spoken
                        ignore_timezone = True
                        if slots['time_string'].startswith("in"):
                            ignore_timezone = False
                        utc_timestamp = int( self.string_to_utc_timestamp(item['value']['value'],ignore_timezone) )

                        if utc_timestamp > self.current_utc_time: # Only allow moments in the future
                            slots['end_time'] = utc_timestamp
                        else:
                            slots['end_time'] = utc_timestamp + 43200 # add 12 hours

                    except Exception as ex:
                        print("instantTime extraction error: " + str(ex))

                elif item['value']['kind'] == 'TimeInterval':
                    if self.DEBUG:
                        print('handling time interval')
                    try:
                        slots['time_string'] = item['rawValue'] # The time as it was spoken
                        try:
                            utc_timestamp = int( self.string_to_utc_timestamp(item['value']['to']) )
                            if utc_timestamp > self.current_utc_time: # Only allow moments in the future
                                slots['end_time'] = utc_timestamp
                            else:
                                slots['end_time'] = utc_timestamp + 43200 # add 12 hours
                        except Exception as ex:
                            print("timeInterval end time extraction error" + str(ex))
                        try:
                            utc_timestamp = int( self.string_to_utc_timestamp(item['value']['from']) )
                            if utc_timestamp > self.current_utc_time: # Only allow moments in the future
                                slots['start_time'] = utc_timestamp
                            else:
                                slots['start_time'] = utc_timestamp + 43200 # add 12 hours
                        except Exception as ex:
                            print("timeInterval start time extraction error" + str(ex))
                    except Exception as ex:
                        print("timeInterval extraction error: " + str(ex))

                elif item['value']['kind'] == 'Duration':
                    if self.DEBUG:
                        print("handling duration")
                        print("extract_slots: trying to manipulate duration. rawValue: " + str(item['rawValue']))
                    slots['time_string'] = item['rawValue'] # The time as it was spoken
                    target_time_delta = int(item['value']['seconds']) + (int(item['value']['minutes']) * 60) + (int(item['value']['hours']) * 3600) + (int(item['value']['days']) * 86400) + (int(item['value']['weeks']) * 604800) # TODO: Could also support years, in theory..
                    if self.DEBUG:
                        print("extract slots: target_time_delta: " + str(target_time_delta))
                    # Turns the duration into the absolute time when the duration ends
                    if target_time_delta != 0:
                        slots['duration'] = self.current_utc_time + int(target_time_delta)

                elif item['slotName'] == 'special_time':
                    if self.DEBUG:
                        print("Voco cannot handle special times (like 'sundown') and holidays yet")
                    # TODO here we could handle things like 'at dawn', 'at sundown' and 'at sunrise', as long as those could be calculated without looking it up online somehow.

                elif item['slotName'] == 'pleasantries':
                    if self.DEBUG:
                        print("\n\nslotname pleasantries spotted\n\n")
                    if item['value']['value'].lower() != "please":
                        slots['pleasantries'] = item['value']['value'] # For example, it the sentence started with "Can you" it could be nice to respond with "I can" or "I cannot".

                else:
                    if slots[item['slotName']] == None:
                        slots[item['slotName']] = item['value']['value']
                    else:
                        if self.DEBUG:
                            print("+ + +")
                            print("adding slotname and value together. slotName: " + str(item['slotName'])) # is this the room?
                        slots[item['slotName']] = slots[item['slotName']] + " " + item['value']['value'] # TODO: in the future multiple thing titles should be handled separately. All slots should probably be lists.

            except Exception as ex:
                print("Error getting while looping over incoming slots data: " + str(ex))

        use_spoken_stop_for_curtains(slots, incoming_slots)
        return slots


    # Note: this gets fed from both hermes/voco/parse (broadcast) and hermes/voco/[site_id]/parse (targetted to this controller), and from UI text chat commands
    # Currently the broadcast route doesn't seem to be used, with satellites surgically passing along intent messages to only the relevant controllers (that have the targetted things)
    # (Before, all satellites would receive all intents, and just stay quiet if they couldn't do anything with it).
    def parse_text(self, origin=None, site_id=None):
        if self.DEBUG:
            print("\nin PARSE_TEXT.\n - origin: " + str(origin) + "\n - site_id: " + str(site_id))
            print(" - self.last_text_command: " + str(self.last_text_command))

        if site_id == None:
            site_id = str(self.persistent_data['site_id'])

        if 'unknownword' in self.last_text_command:
            if self.DEBUG:
                print("Error, got message to parse_text, but the message contained 'unknownword'")
            self.last_text_command = ''

        if self.last_text_command == 'set':
            self.last_text_command = ''

        # messages can be returned to the web interface (text), Signal (signal), or the Matrix chat room (matrix)
        if self.last_text_command == "":
            if self.DEBUG:
                print("Error, ignoring parse_text run: self.last_text_command is empty")
            return

        self.last_text_command = self.last_text_command.strip()

        #  Here 'signal-' or 'matrix-' is prepended to the siteId
        modified_site_id = str(site_id)
        if origin != None:
            if origin != 'voice':
                modified_site_id = origin + "-" + modified_site_id

        if self.DEBUG:
            print("parse_text: modified_site_id: " + str(modified_site_id))

        # TODO: this is ugly routing. text/signal/matrix input should be routed more cleanly. Unfortunately, snips sometimes strips 'customData', which resulted in this 'hack' of the siteId field.
        if site_id == str(self.persistent_data['site_id']):
            if self.DEBUG:
                print("parse_text: local command")

            # If the response should be spoken there is no prefix, and Snips would then start listening to the microphone
            if self.current_snips_session_id == '' and origin != 'voice':
                if self.DEBUG:
                    print("experimental: parse_text: calling startSession")
                self.mqtt_client.publish("hermes/dialogueManager/startSession",json.dumps({"init":{"type":"action","canBeEnqueued": False},"siteId":modified_site_id, "customData":{'origin':origin,"last_text_command":self.last_text_command,"should":"parse_text"} }))

            if origin == 'text' or origin == 'signal' or origin == 'matrix' or origin == 'llm_stt' or origin == 'voice':
                details = {'siteId':str(self.persistent_data['site_id']),'origin':origin}
                self.query_intent(self.last_text_command, details, transfer=details)
                if origin == 'voice':
                    self.last_text_command = ''

        elif self.mqtt_second_connected:
            if self.persistent_data['is_satellite'] == False:
                if self.DEBUG:
                    print("handling a parse_text with a remote site_id, and I am not a satellite, so it must be a satellite asking me to parse text. Starting faux local session...")
                self.mqtt_client.publish("hermes/dialogueManager/startSession",json.dumps({"init":{"type":"action","canBeEnqueued": True},"siteId":modified_site_id }))
            else:
                if self.DEBUG:
                    print("parse_text: handling parse_text with a remote site_id. I am a satellite. Doing nothing for now.")
        else:
            if self.DEBUG:
                print("\nERROR, parse_text: not connected to second MQTT broker?\n")

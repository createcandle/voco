"""Finding the things and properties that a voice command refers to."""


import json

from .curtains import is_curtain_command
from .util import clean_up_for_comparison, get_api_url, make_comparable, simpler_fuzz


class ThingScannerMixin:
    """Finding the things and properties that a voice command refers to."""


    # This function looks up things that might be a match to the things names or property names that the user mentioned in their request.
    def check_things(self, intent, slots):
        if self.DEBUG:
            print("\n[?] in thing scanner [?]")
            print("intent: " + str(intent))
            print("searching for matching thing. Scan slots: " + str(slots))

        if is_curtain_command(intent, slots):
            return self.find_curtains(slots)

        best_matched_found_property = None # during pruning it may whittle down to a single found_property

        boolean_related = False
        if intent == 'set_state' or intent == 'get_boolean':
            boolean_related = True

        set_related = False
        if intent == 'set_state' or intent == 'set_value':
            set_related = True

        #
        #  PRE CHECKING AND FIXING
        #

        all_thing_titles_list_lowercase = [] # all existing property titles in a list, all lowercase for easy comparison
        for thing_titlex in self.persistent_data['local_thing_titles']:
            all_thing_titles_list_lowercase.append(thing_titlex.lower())

        all_property_titles_list_lowercase = [] # all existing property titles in a list, all lowercase for easy comparison
        for property_titlex in self.persistent_data['property_titles']:
            all_property_titles_list_lowercase.append(property_titlex.lower())

        if self.DEBUG2:
            print("# all_thing_titles_list_lowercase: " + str(all_thing_titles_list_lowercase))
            print("# all_property_titles_list_lowercase: " + str(all_property_titles_list_lowercase))

        # do a pre-check that may split up long thing titles into a thing and property, but only if there is a perfect match, and only works for one-word titles and properties. #TODO could be improved by actually looking inside things to see if the property is present.
        thing_is_known = False
        thing_is_known_as_property = False
        if slots['thing'] != None:
            if slots['thing'].lower() in all_thing_titles_list_lowercase:
                thing_is_known = True

            if slots['thing'].lower() in all_property_titles_list_lowercase:
                thing_is_known_as_property = True

        # If there is a thing title provided, but not property title, let's check if there is a more optimal configuration.
        if slots['property'] == None and slots['thing'] != None: # and not slots['thing'] in self.persistent_data['local_thing_titles']:
            if thing_is_known == False:
                if self.DEBUG:
                    print(" *  *  *   *")
                    print("property was none, and thing title exists, but was not directly found in things titles list")
                    print("self.persistent_data['local_thing_titles']: " + str(self.persistent_data['local_thing_titles']))
                    print("self.persistent_data['property_titles']: " + str(self.persistent_data['property_titles']))
                    print("self.get_all_properties_allowed_list: " + str(self.get_all_properties_allowed_list))
                    print(" *  *  *  *")

                # Maybe we can find the property title based on the thing title
                if thing_is_known_as_property:
                    if self.DEBUG:
                        print("thing title not found, but there is a property with that exact name...: " + str(slots['thing']))
                    if slots['thing'].lower() not in self.get_all_properties_not_allowed_list:
                        slots['property'] = slots['thing']
                        slots['thing'] = None
                        if self.DEBUG:
                            print("Setting property title from the thing title, and clearing thing title")

                    else:
                        if self.DEBUG:
                            print("not allowing too vague title to become the property")

                    if slots['property'] != None and slots['property'].lower() in self.get_all_properties_allowed_list: # not used currently.
                         if self.DEBUG:
                             print("note: this property was in the list of properties that are likely to be generally asked for")

                # Maybe splitting up the thing title will reveal that it is a mix of thing title an property title
                else:
                    old_title_parts = slots['thing'].split(' ') #.partition(" ") #partition splits into two parts. Also useful, but not here.

                    if len(old_title_parts) > 1:
                        if self.DEBUG:
                            print("old_title_parts: " + str(old_title_parts))

                        for word in old_title_parts:
                            if len(word) > 3:
                                if self.DEBUG:
                                    print("word: " + str(word))

                                for thing in self.things:
                                    if word == clean_up_for_comparison(thing['title']):
                                        if self.DEBUG:
                                            print("THING TITLE MATCH: " + str(word))
                                            print("thing['properties']: " + json.dumps(thing['properties'], indent=4))
                                        for word2 in old_title_parts:
                                            if word2 != word and len(word2) > 3: # the current word is already taken by the thing now
                                                if self.DEBUG:
                                                    print(" -word2: " + str(word2))
                                                for thing_property_key in thing['properties']:
                                                    if self.DEBUG:
                                                        print(" - > ? : " + str( clean_up_for_comparison( thing['properties'][thing_property_key]['title'] ) ))
                                                    if word2 == clean_up_for_comparison( thing['properties'][thing_property_key]['title'] ):
                                                        slots['thing'] = word
                                                        slots['property'] = word2
                                                        if self.DEBUG:
                                                            print("---> managed to split a thing string into thing and property strings")
                                                        break

        # Check if the property name is even possible. It not, set it to None.
        # TODO: is the property title checked for validity three times?? This also leaves no room for fuzzing. And how does this work with satellites? Should voco check if a property is present on a satellite?
        only_allow_one_thing_scanner_result = False
        if slots['property'] != None:
            if self.DEBUG:
                print("self.persistent_data['property_titles'] all lowercase for comparison??" + str(self.persistent_data['property_titles']))
            if slots['property'] == 'all': # and slots['thing'] != None:
                # user wants to target multiple devices
                if self.DEBUG:
                    print("user wants to target multiple devices")
            elif not slots['property'].lower() in all_property_titles_list_lowercase:  #self.persistent_data['property_titles']:
                if slots['property'].lower() in self.generic_properties and slots['thing'] != None: # "what are the levels of the climate sensor" should still return multiple properties
                    pass
                elif slots['thing'] != None and self.persistent_data['is_satellite'] == False:
                    found_partial_property_title_match = False
                    if len(slots['property']) > 3:
                        for check_prop_title in all_property_titles_list_lowercase:
                            if slots['property'].lower() in check_prop_title:
                                found_partial_property_title_match = True
                                if self.DEBUG:
                                    print("Found a partial property title match between: " + str(slots['property'].lower()) + ", and: " + str(check_prop_title))
                                break

                    if found_partial_property_title_match == False:
                        if self.DEBUG:
                            print("setting invalid property name to None: " + str(slots['property']))
                            print("  ...because it was not in all_property_titles_list_lowercase: " + str(all_property_titles_list_lowercase))
                        slots['property'] = None
                        only_allow_one_thing_scanner_result = True # only allow the result to only be a single property, or bust
                        # remember that we set the property to None. Now the outcome of the scanner is only valid if there is one result, and there is no ambiguity. No risk of toggling the wrong property.
                    else:
                        if intent == 'set_state' or intent == 'set_value':
                            if self.DEBUG:
                                print("partial property match with the intent to set a state or value, so result must be a single property")
                            only_allow_one_thing_scanner_result = True # only allow the result to only be a single property, or bust

        target_thing_title = slots['thing'] # TODO: Snips seems to already provide lower case names, so no need to lower this in case of a valid string.. right?
        target_property_title = slots['property']
        target_space = slots['space']
        sentence = ""
        try:
            if 'sentence' in slots:
                sentence = slots['sentence']
        except Exception as ex:
            if self.DEBUG:
                print("No sentence available in things scanner. Error: " + str(ex))

        if self.DEBUG:
            if sentence == "":
                print("\n\nTHING SCANNER: SENTENCE IS EMPTY STRING")

        if target_thing_title == None and target_property_title == None and target_space == None:
            if self.DEBUG:
                print("No useful input available for a search through the things. Cancelling...")
            return []

        # Get all the things data via the API
        try:
            if self.try_updating_things():
                if self.DEBUG:
                    print("check_things: things list was succesfully updated")
        except Exception as ex:
            if self.DEBUG:
                print("Error, couldn't load things: " + str(ex))

        result = [] # This will hold all found matches

        if target_thing_title == None:
            if self.DEBUG:
                print("No thing title supplied. Will try to find matching properties in all devices.")
        else:
            target_thing_title = str(target_thing_title).lower()
            if self.DEBUG:
                print("-> target thing title is: " + str(target_thing_title))

        thing_must_have_capability = None
        property_must_have_capability = None
        # Experimental: switch multiple devices at once
        if intent == 'set_state' and (slots['thing'] == 'lights' or slots['thing'] == 'the lights') and slots['space'] == None and slots['boolean'] != None:
            if slots['property'] == 'all' or (slots['property'] == None and ' the lights' in sentence):
                if self.DEBUG:
                    print("user requested a mass-switching of lights")
                target_thing_title = None
                slots['property'] = 'all'
                target_property_title = 'state'
                thing_must_have_capability = 'Light'
                property_must_have_capability = 'OnOffProperty'
                only_allow_one_thing_scanner_result = False

        if target_property_title == None:
            if self.DEBUG:
                print("-> No property title provided. Will try to get relevant properties.")
        else:
            target_property_title = str(target_property_title).lower()
            if self.DEBUG:
                print("-> target property title is: " + str(target_property_title))

        if target_space != None:
            if self.DEBUG:
                print("-> target space is: " + str(target_space))

        try:
            if self.things == None:
                if self.DEBUG:
                    print('ERROR, things was None')
                return []

            if len(self.things) == 0:
                if self.DEBUG:
                    print("ERROR, the things dictionary was empty. perhaps the API key was missing?")
                return []

            for thing in self.things:
                probable_thing_title_confidence = 0
                # TITLE

                 #and slots['boolean'] != None
                    # search based on capability instead.

                try:
                    current_thing_title = str(thing['title']).lower()

                    probable_thing_title = None    # Used later, by the back-up way of finding the correct thing.

                except:
                    if self.DEBUG:
                        print("Notice: thing had no title")

                    try:
                        current_thing_title = str(thing['name']).lower()
                    except:
                        if self.DEBUG:
                            print("Warning: thing had no name either. Skipping it.")
                        continue

                try:
                    if self.DEBUG:
                        print("___" + current_thing_title)

                    probable_thing_title_confidence = 0

                    if target_thing_title == None:  # If no thing title provided, we go over every thing and let the property be leading in finding a match.

                        # slots['thing'] == 'lights' and (current_thing_title.endswith(' light') or current_thing_title.endswith(' lamp')) and ('OnOffSwitch' in thing['@type'] or 'SmartPlug' in thing['@type']):

                        # Check if there is a desired capability or selectedCapability
                        try:
                            if thing_must_have_capability != None:
                                if '@type' in thing:
                                    if not thing_must_have_capability in thing['@type']:
                                        if thing_must_have_capability == 'Light' and ('OnOffSwitch' in thing['@type'] or 'SmartPlug' in thing['@type']):
                                            if not ' light' in current_thing_title.lower() and not ' lamp' in current_thing_title.lower():
                                                if self.DEBUG:
                                                    print("Looking for a thing with Light capacibility, and this OnOffSwitch/SmartPlug did not have a title with 'light' or 'lamp' (" + str(current_thing_title) + "). Skipping.")
                                                continue
                                            else:
                                                if self.DEBUG:
                                                    print("allowing a thing with OnOffSwitch or SmartPlug capability to masquerade as a Light because its title contained light or lamp: " + str(current_thing_title))
                                        else:
                                            if self.DEBUG:
                                                print("skipping thing without desired capability: " + str(current_thing_title))
                                            continue # skip things without the desired capability.
                                    else:
                                        if self.DEBUG:
                                            print("thing has needed capability: " + str(thing_must_have_capability) + ", all thing's @types: " + str(thing['@type']))
                                            print("full thing: " + str(json.dumps(thing,indent=4)))

                                        try:
                                            if 'selectedCapability' in thing:
                                                if self.DEBUG:
                                                    print("thing selectedCapability: " + str(thing['selectedCapability']) )
                                                if thing['selectedCapability'] and thing['selectedCapability'] != thing_must_have_capability:
                                                    if thing_must_have_capability == 'Light':
                                                        if not 'light' in current_thing_title and not 'lamp' in current_thing_title:
                                                            if self.DEBUG:
                                                                print("thing had required capability (" + str(thing_must_have_capability) + "), but it was not selected (" + str(thing['selectedCapability']) + "), and no hints were found in the thing title either (" + current_thing_title + "). Skipping.")
                                                            continue
                                            else:
                                                if self.DEBUG:
                                                    print("Thing did not have a selectedCapability: " + str(thing))
                                        except Exception as ex:
                                            print("Error checking selectedCapability: " + str(ex))

                                        if self.DEBUG:
                                            print("allowing thing with capability: " + str(current_thing_title) )

                                else:
                                    if self.DEBUG:
                                        print('thing must have capability, but this one has none, so skipping')
                                    continue
                            else:
                                if self.DEBUG:
                                    print('no target_thing_title, so will look at all properties')

                                if self.hostname.lower() in str(current_thing_title).lower():
                                    if self.DEBUG:
                                        print('Found hostname in current thing title, giving it a confidence of +1: ' + str(current_thing_title))
                                    probable_thing_title_confidence += 1 # could be the kicker to prefer a found property over others in case of a very generic query like "what is the temperature". If the hostname is "bedroom", then a device with 'bedroom' in the title will get an edge.
                                pass

                        except Exception as ex:
                            if self.DEBUG:
                                print("Error checking selectedCapability: ", ex)

                    elif target_thing_title == current_thing_title:   # If the thing title is a perfect match
                        probable_thing_title = current_thing_title
                        probable_thing_title_confidence = 100
                        result = [] # here the results are cleared, since the existence of a thing title implies that only one exact thing is desired to change
                        if self.DEBUG:
                            print("FOUND THE CORRECT THING: " + str(current_thing_title))

                    elif thing_is_known:
                        continue

                    else:

                        # for satellites the matching is much more strict. This is to avoid satellite responsing when they shouldn't
                        if simpler_fuzz(str(target_thing_title), current_thing_title) > 85 and self.persistent_data['is_satellite'] == False:  # If the title is a fuzzy match
                            if self.DEBUG:
                                print("This thing title is pretty similar, so it could be what we're looking for: " + str(current_thing_title))
                            probable_thing_title = current_thing_title
                            probable_thing_title_confidence += 90
                            result = []

                        elif target_space != None:
                            space_title = str(target_space) + " " + str(target_thing_title)
                            if self.DEBUG:
                                print("space title = " + str(target_space) + " + " + str(target_thing_title))
                            if simpler_fuzz(space_title, current_thing_title) > 85 and self.persistent_data['is_satellite'] == False: # Perhaps there is a title match if the room name is taken into consideration. E.g. Kitchen + radio = kitchen radio
                                if self.DEBUG:
                                    print("using the space title (combo of space + thing title) after a fuzzy match. space_title: " + str(space_title))
                                probable_thing_title = current_thing_title #str(target_space) + " " + str(current_thing_title) #space_title
                                probable_thing_title_confidence += 90
                                result = []

                        elif str(current_thing_title) in sentence and len(current_thing_title) > 4:
                            if self.DEBUG:
                                print("spotted '" + str(current_thing_title) + "' verbatim in sentence: " + str(sentence)) # sometimes words like 'light' or 'sensor' aren't passed along in the thing title properly. So if the property we're checking is literally in the sentence, it might just be what we're looking for.
                            probable_thing_title = current_thing_title
                            probable_thing_title_confidence += 80

                        elif current_thing_title.startswith(target_thing_title):
                            if self.DEBUG:
                                print("partial starts-with match:" + str(len(current_thing_title) / len(target_thing_title)))
                            if len(current_thing_title) / len(target_thing_title) < 2:
                                # The strings mostly start the same, so this might be a match.
                                if self.DEBUG:
                                    print("titles started the same, and length wasn't too different. Setting confidence for this thing to +25")
                                probable_thing_title = current_thing_title
                                probable_thing_title_confidence += 25
                            else:
                                if self.DEBUG:
                                    print("titles started the same, but length was very different. Setting confidence for this thing to +11")
                                probable_thing_title = current_thing_title
                                probable_thing_title_confidence += 11
                        else:
                            # A title was provided, but we were not able to match it to the current things. Perhaps we can get a property-based match.
                            continue

                except Exception as ex:
                    if self.DEBUG:
                        print("Thing scanner: ERROR while trying to match title: " + str(ex))

                # PROPERTIES

                exact_property_title_match = None # TODO: overlaps with only_allow_one_thing_scanner_result, which also indicates a no-match of only partial match with the property title
                all_property_names_lowercase = []

                try:
                    if self.DEBUG:
                        print("target_property_title: " + str(target_property_title))

                    # Pre-check if there is an exact property title match. If there is, then only get that. Also populate the list of property titles

                    for pre_thing_property_key in thing['properties']:
                        pre_check_lowercase_property_title = thing['properties'][pre_thing_property_key]['title'].lower()
                        all_property_names_lowercase.append(pre_check_lowercase_property_title)

                        if target_property_title != None:
                            if pre_check_lowercase_property_title == target_property_title:
                                if self.DEBUG:
                                    print("Exact property title match spotted: " + str(target_property_title))
                                exact_property_title_match = target_property_title

                    # Are any of the properies of this thing a perfect match? If not, then continue to the next thing.
                    if exact_property_title_match == None:
                        if target_property_title != None and target_property_title != 'all':

                            # Currently the property discovery here has gotten more strict. If a property title is defined, it must be a perfect match.
                            # In the old way of doing it (which is still in the code below), a fuzzy match was also ok. Perhaps the old way was better?

                            if self.DEBUG:
                                print("NO exact property title match spotted.")

                            if probable_thing_title_confidence < 80:
                                if self.DEBUG2:
                                    print("Thing title was set, as was a property title, but this thing has less than 80% confidence of being the correct thing, as contains no perfect property title match, so skipping all its properties")
                                continue

                        # TODO: why not also fuzzy title matching for properties? Wait, that's actually how it worked before..

                    for thing_property_key in thing['properties']:
                        if exact_property_title_match != None and thing['properties'][thing_property_key]['title'].lower() != target_property_title:
                            continue

                        if self.DEBUG:
                            print("thing_property_key = " + str(thing_property_key))
                            print("check_things__loop__ Property details: " + str(thing['properties'][thing_property_key]))

                        if slots['number'] != None:
                            if self.DEBUG:
                                print("make_comparable number: " + make_comparable(slots['number']))
                        if slots['percentage'] != None:
                            if self.DEBUG:
                                print("make_comparable percentage: " + make_comparable(slots['percentage']))
                        if slots['string'] != None:
                            if self.DEBUG:
                                print("make_comparable string: " + make_comparable(slots['string']))
                        if slots['color'] != None:
                            if self.DEBUG:
                                print("make_comparable color: " + make_comparable(slots['color']))

                        # If we're looking for a boolean, and it's not, skip it. # TODO: does this impact enum properties with on and off values??
                        if boolean_related and (thing['properties'][thing_property_key]['type'] != 'boolean' and 'enum' not in thing['properties'][thing_property_key]):
                            if self.DEBUG:
                                print("boolean_related, and this is not a boolean (or enum) property. Skipping: " + str(thing_property_key))
                            continue

                        # deprecated? since by now every thing should use the Title attribute (instead of 'label') for the human-readable name
                        try:
                            current_property_title = str(thing['properties'][thing_property_key]['title']).lower()
                            if self.DEBUG:
                                print("_____"  + str(thing['properties'][thing_property_key]['title']) + "_____" )
                        except:
                            if self.DEBUG:
                                print("could not extract title from WebThings property data. try Name instead.")
                            try:
                                current_property_title = str(thing['properties'][thing_property_key]['name']).lower()
                            except:
                                current_property_title = str(thing_property_key)
                                if self.DEBUG:
                                    print("Couldn't find a property name either. Title has now been set to key: " + str(current_property_title))

                        # Get basic info

                        if probable_thing_title_confidence == None:
                            probable_thing_title_confidence = 10

                        # This dictionary holds properties of the potential match. There can be multiple matches, for example if the user wants to hear the temperature level of all things.
                        match_dict = {
                                "thing": probable_thing_title,
                                "property": current_property_title,
                                "confidence": probable_thing_title_confidence,
                                "property_confidence": 0,
                                "type": None,
                                "readOnly": None,
                                "@type": None,
                                "enum": None,
                                "enum_off_opposite": None, # Only gets filled in rare circumstances: if the property is vaguely defined, then when the user says "turn on the fireplace", it could necessitate to switch an enum to the opposite of "off". E.g. "heat". This is only allowed if the enum has only two values, and one of them is off.
                                'unit':None,
                                "options": None, #thing['properties'][thing_property_key],
                                "property_url": None
                                }

                        if match_dict['thing'] == None:
                            if self.DEBUG:
                                print("replacing 'None' match_dict thing title with: " + str(current_thing_title)) # TODO: must be sure that the thing title in match_dict is not supposed to be lowercase, since this might put a capitalised thing title in its place
                            match_dict['thing'] = current_thing_title

                        if 'forms' in thing['properties'][thing_property_key]:
                            match_dict['property_url'] = get_api_url(thing['properties'][thing_property_key]['forms'])
                        else:
                            match_dict['property_url'] = get_api_url(thing['properties'][thing_property_key]['links'])

                        # get type
                        try:
                            if 'type' in thing['properties'][thing_property_key]:
                                match_dict['type'] = thing['properties'][thing_property_key]['type']
                            else:
                                match_dict['type'] = None # This is a little too careful, since the type should theoretically always be defined?
                        except Exception as ex:
                            if self.DEBUG:
                                print("Error while checking property type: "  + str(ex))
                            match_dict['type'] = None

                        # get capability
                        try:
                            if '@type' in thing['properties'][thing_property_key]:
                                if thing['properties'][thing_property_key]['@type'] != None:
                                    if self.DEBUG:
                                        print("this property has a an @type, so it's probably important. Confidence +11.")
                                    match_dict['property_confidence'] += 11
                                    match_dict['@type'] = thing['properties'][thing_property_key]['@type'] # Looking for things like "OnOffProperty"
                        except Exception as ex:
                            if self.DEBUG:
                                print("Error looking up capability @type: "  + str(ex))
                            pass

                        # get enum
                        if 'enum' in thing['properties'][thing_property_key]:
                            if self.DEBUG:
                                print("this property is an enum: " + str(thing_property_key))
                            match_dict['enum'] = thing['properties'][thing_property_key]['enum']

                        # get unit
                        try:
                            if 'unit' in thing['properties'][thing_property_key]:
                                if self.DEBUG:
                                    print("has unit: " + str(thing['properties'][thing_property_key]['unit']))
                                match_dict['unit'] = str(thing['properties'][thing_property_key]['unit'])

                                if str(thing['properties'][thing_property_key]['unit']).startswith('percent') or str(thing['properties'][thing_property_key]['unit']) == "%":
                                    if self.DEBUG:
                                        print("--spotted percent unit")
                                    match_dict['unit'] = "percent"

                                if slots['percentage'] != None:
                                    if thing['properties'][thing_property_key]['unit'].startswith('percent') or thing['properties'][thing_property_key]['unit'] == '%':
                                        if self.DEBUG:
                                            print("spotted a percentage property. very high likelyhood of a match")
                                        match_dict['property_confidence'] += 20
                                    else:
                                        if self.DEBUG:
                                            print("looking for a percentage, and this property has a unit, but it's not percentage.")
                                        # looking for a percentage, but the property has a unit, and it's not percentage -> skip.
                                        continue

                        except Exception as ex:
                            if self.DEBUG:
                                print("Error looking for percentage unit property: "  + str(ex))
                            pass

                        #  Figure out if the property is likely read-only.
                        likely_readOnly = False
                        try:

                            # if it's defined, it's easy
                            if 'readOnly' in thing['properties'][thing_property_key]:
                                if thing['properties'][thing_property_key]['readOnly'] == True:
                                    likely_readOnly = True
                                match_dict['readOnly'] = likely_readOnly

                            # an @type can provide a strong hint
                            elif '@type' in thing['properties'][thing_property_key]:
                                never_read_only = ['ColorTemperatureProperty','BrightnessProperty','OnOffProperty']
                                if match_dict['@type'] in never_read_only:
                                    pass
                                # TODO: 'LevelProperty' could also be checked, but needs additional checking of the thing capability list, which should then not have 'MultiLevelSensor'
                                # some of the above are not always read-only, so we may have to switch some back:
                                elif '@type' in thing:
                                    if match_dict['@type'] == 'ColorProperty' and 'ColorSensor' in thing['@type']  and not 'ColorControl' in thing['@type']:
                                        likely_readOnly = True
                                    if match_dict['@type'] == 'LevelProperty' and 'MultiLevelSensor' in thing['@type']  and not 'MultiLevelSwitch' in thing['@type']:
                                        likely_readOnly = True

                            if self.DEBUG:
                                print("likely_readOnly?: " + str(likely_readOnly))
                            if set_related and likely_readOnly:
                                if self.DEBUG:
                                    print("- set_related. so skipping readOnly prop")
                                continue
                        except Exception as ex:
                            if self.DEBUG:
                                print("Error conjuring likely_readOnly value: "  + str(ex))

                        # It the property title is a perfect match, add it to the results asap
                        if exact_property_title_match == current_property_title:
                            match_dict['property_confidence'] = 100
                            result.append(match_dict.copy())
                            if self.DEBUG:
                                print("added perfect property match to results")
                            continue # TODO: jumping out this early means some data is not in the match dict, such as the enum_off_opposite. This means you currently can't say "turn on the [thing title] [property title]" for an enum without also being very precise about the intended string.

                        try:

                            # VAGUE PROPERTY

                            # Vaguely defined property, which means each property will get a likelyhood score.
                            if target_property_title == None:
                                if self.DEBUG:
                                    print("thing_property_key: " + str(thing_property_key))
                                    print("property title: " + str(thing['properties'][thing_property_key]['title']))
                                # TODO: compare this to self.unimportant_properties list?
                                if str(thing['properties'][thing_property_key]['title']).lower() in self.unimportant_properties:
                                    if self.DEBUG:
                                        print("skiping this unimportant property because property title is undefined, and the one we're looking at is unimportant: " + str(thing['properties'][thing_property_key]['title']).lower())
                                    continue

                                if thing_property_key == 'data_collection' or thing_property_key == 'data_transmission' or thing_property_key == 'data_blur' or thing_property_key == 'linkquality':
                                    # If the data collection property isn't called explicitly, ignore it. It's never the primary property people want to change through a vague command.
                                    if self.DEBUG:
                                        print("property is None, so not adding data_collection or data_transmission or connection strength")
                                    continue

                                if boolean_related and current_property_title == 'state':
                                    match_dict['property_confidence'] += 20

                                if current_property_title == 'connection strength' or current_property_title == 'data collection' or current_property_title == 'data transmission'  or current_property_title == 'data blur':
                                    match_dict['property_confidence'] -= 20

                            # partial property title match increases confidence score
                            if target_property_title != None:
                                if len(target_property_title) > 3 and target_property_title in current_property_title.lower() and target_property_title.lower() != current_property_title.lower():
                                    if self.DEBUG:
                                        print("the provided property title was a part of this property's title: " + str(target_property_title) + ", was in: " + str(current_property_title))
                                    match_dict['property_confidence'] += 10

                            # giving enum properties a confidence score
                            if 'enum' in thing['properties'][thing_property_key]:
                                if self.DEBUG:
                                    print("this property is an enum: " + str(thing_property_key))

                                if thing['properties'][thing_property_key]['enum'] == None:
                                    if self.DEBUG:
                                        print("Error: enum is None instead of array?? Aborting.")
                                    continue

                                match_dict['enum'] = thing['properties'][thing_property_key]['enum']
                                if self.DEBUG:
                                    print("match_dict['enum']: " + str(match_dict['enum']))

                                comparable_enum_strings_list = []
                                for enum_string in thing['properties'][thing_property_key]['enum']:
                                    if self.DEBUG:
                                        print("trying to add to comparable_enum_strings_list: " + str(enum_string))
                                    comparable_enum_strings_list.append( make_comparable(enum_string) )

                                if (intent == 'get_boolean' or intent == 'set_state') and likely_readOnly == False and len(thing['properties'][thing_property_key]['enum']) == 2:
                                    if match_dict['property_confidence'] >= 0:
                                        if self.DEBUG:
                                            print("giving non-read-only enum with two options a +11 confidence boost: " + str(thing_property_key))
                                        match_dict['property_confidence'] += 11
                                    else:
                                        if self.DEBUG:
                                            print("Would give non-read-only enum with two options a +11 confidence boost, but it already had a confidence below zero: " + str(thing_property_key))

                                if slots['number'] != None:
                                    if make_comparable(slots['number']) not in comparable_enum_strings_list:
                                        if self.DEBUG:
                                            print("string version of the number was not spotted in the enum list: " + str(make_comparable(slots['number'])) + ", in: " + str(thing['properties'][thing_property_key]['enum']))
                                        continue
                                    else:
                                        match_dict['property_confidence'] += 40
                                        if self.DEBUG:
                                            print("perfect match of the number in the enum list!")

                                if slots['string'] != None:
                                    if make_comparable(slots['string']) not in comparable_enum_strings_list:
                                        if self.DEBUG:
                                            print("string slot was not spotted in the enum list: " + str(make_comparable(slots['string'])) + ", in: " + str(comparable_enum_strings_list))
                                        continue
                                    else:
                                        if make_comparable(slots['string']) not in self.opposites:
                                            match_dict['property_confidence'] += 50
                                            if self.DEBUG:
                                                print("Found a match of the string with enum! It's NOT a generic opposite word. Confidence +50. list: " + str(slots['string']))
                                        else:
                                            match_dict['property_confidence'] += 30
                                            if self.DEBUG:
                                                print("Found a match of the string with enum! It's a generic opposite word though (on,off,etc). Confidence +30. list: " + str(slots['string']))

                                if slots['boolean'] != None:
                                    if self.DEBUG:
                                        print("enum, and boolean slot was not empty. Looking for: " + str(slots['boolean']))
                                        print("make_comparable(slots['boolean']): " + str(make_comparable(slots['boolean'])))
                                        print("is it in the enum values list?: " + str(thing['properties'][thing_property_key]['enum']))

                                    comparable_boolean_slot_string = make_comparable(slots['boolean'])
                                    if comparable_boolean_slot_string in comparable_enum_strings_list:
                                        if self.DEBUG:
                                            print("The boolean is (also) a value in an enum: " + str(slots['boolean']))
                                        # If the boolean is more of a string like "open", then it may be in this enum.
                                        # If it is, and the property title is not defined, then this may be the things's main boolean (often called 'state') that we're looking for.
                                        # if it's called state, then use it. If it's not called 'state', but there is also no other property called state which could be a better match, then use it all the same.
                                        if target_property_title == None:

                                            # figure out what index the matched enum string has in the list. We'll need to find the original, properly capitalised version and set that as th boolean slot value. E.g. "open" might need to become "OPEN" for IKEA curtains
                                            enum_index = comparable_enum_strings_list.index(comparable_boolean_slot_string)
                                            if self.DEBUG:
                                                print("found correct enum string for slot replacement: " + str( thing['properties'][thing_property_key]['enum'][enum_index] ))

                                            if current_property_title == 'state':
                                                if self.DEBUG:
                                                    print("The boolean is (also) a value in an enum, and that enum property is called 'state'. Also, property slot is None. This must be it. ")
                                                match_dict['property_confidence'] += 100
                                                slots['boolean'] = thing['properties'][thing_property_key]['enum'][enum_index]
                                                result.append(match_dict.copy())
                                                continue

                                            elif 'state' not in all_property_names_lowercase:
                                                if self.DEBUG:
                                                    print("The boolean is (also) a value in an enum, and while that enum property is not called 'state', there is also no other 'state' property on this thing. Also, property slot is None. This is a good candidate. ")

                                                if intent == 'set_state' and likely_readOnly == True:
                                                    if self.DEBUG:
                                                        print("But wait, the intent is to set state, and this property is read-only. Skip.")
                                                else:
                                                    if self.DEBUG:
                                                        print("Found correct enum string, and sanity checking did not block, so giving this a high confidence. +72")
                                                    match_dict['property_confidence'] += 72
                                                    slots['boolean'] = thing['properties'][thing_property_key]['enum'][enum_index]
                                                    result.append(match_dict.copy())
                                                    continue

                                            elif boolean_related:
                                                if self.DEBUG:
                                                    print("looking for a vaguely defined boolean property, but this enum seems unlikely to be that boolean, since 'state' is already an actual property of this thing")
                                                # TODO: not happy about this 'fix'. Use confidence instead?
                                                continue

                                    else:
                                        if target_property_title == None:

                                            # the boolean was not found in the enum. Doing one final check to see if the "strange" off-opposite might apply.
                                            # E.g. for a thermostat with an enum "off,heat", that heat value could be seen as "on"
                                            # TODO: could also implement the same for a strange on-oppsite

                                            if intent == 'set_state' and comparable_boolean_slot_string == 'on' and 'off' in comparable_enum_strings_list and len(comparable_enum_strings_list) == 2:
                                                if comparable_enum_strings_list[0] == 'off':
                                                    match_dict['enum_off_opposite'] = str(comparable_enum_strings_list[1])
                                                elif comparable_enum_strings_list[1] == 'off':
                                                    match_dict['enum_off_opposite'] = str(comparable_enum_strings_list[0])
                                                if self.DEBUG:
                                                    print("strange off opposite was likely. enum_off_opposite is now: " + str(match_dict['enum_off_opposite']))
                                                match_dict['property_confidence'] += 1

                                            elif intent == 'get_boolean' and 'off' in comparable_enum_strings_list and len(comparable_enum_strings_list) == 2:
                                                if self.DEBUG:
                                                    print("- confidence +1 because 'off' was spotted in enum with length 2")
                                                match_dict['property_confidence'] += 1
                                            else:
                                                if self.DEBUG:
                                                    print("this enum is probably not the intended property, since the desired value is not in the list. confidence -1")
                                                match_dict['property_confidence'] -= 1

                        except Exception as ex:
                            if self.DEBUG:
                                print("Error while checking property type: "  + str(ex))

                        # The initial match dict is now somewhat complete

                        if exact_property_title_match == None:
                            # if a target number is set, skip boolean properties
                            try:
                                if (slots['number'] != None or slots['percentage'] != None) and thing['properties'][thing_property_key]['type'] == 'boolean':
                                    if self.DEBUG:
                                        print("sanity skipping boolean")
                                    continue

                                # if a target string is set, skip number properties
                                if (slots['string'] != None or slots['color'] != None) and thing['properties'][thing_property_key]['type'] == 'integer':
                                    if self.DEBUG:
                                        print("sanity skipping integer")
                                    continue

                                if (slots['percentage'] != None or slots['number'] != None) and thing['properties'][thing_property_key]['type'] == 'string':
                                    if self.DEBUG:
                                        print("sanity skipping string")
                                    continue

                                if boolean_related and (thing['properties'][thing_property_key]['type'] == 'boolean' or match_dict['enum'] != None):
                                    pass
                                else:
                                    if self.DEBUG:
                                        print("sanity skipping unbooleans")

                                if self.DEBUG:
                                    print("sanity check complete")

                            except Exception as ex:
                                if self.DEBUG:
                                    print("Error while doing some early sanity/pruning checkes on the property: "  + str(ex))

                            # if @type is present
                            try:
                                if property_must_have_capability != None:
                                    if self.DEBUG:
                                        print("property should have capability: " + str(property_must_have_capability))
                                    if not '@type' in thing['properties'][thing_property_key]:
                                        if self.DEBUG:
                                            print("this property has no @type, but should. skipping.")
                                        continue

                                    elif match_dict['@type'] != property_must_have_capability:
                                        if self.DEBUG:
                                            print("Skipping property without correct capability: ")
                                        continue
                                    else:
                                        if self.DEBUG:
                                            print("allowing property with correct capability: " + str(thing_property_key))
                                        result.append(match_dict.copy())
                                        continue

                            except Exception as ex:
                                if self.DEBUG:
                                    print("Error looking up capability @type: "  + str(ex))
                                pass

                            # TODO: add proper ordinal support via the built-in Snips slot
                            numerical_index = None
                            try:
                                numerical_index = self.numeric_property_names.index(target_property_title)
                            except:
                                if self.DEBUG:
                                    print("name was not in numerical index list (so not 'third' or 'second')")
                                pass

                        # Avoid properties that the add-on can't deal with.
                        if match_dict['@type'] == "VideoProperty" or match_dict['@type'] == "ImageProperty":
                            if self.DEBUG:
                                print("skipping image or video property")
                            continue

                        try:

                            # tries to look at vaguely defined property titles first, such as "levels", which could result in multiple properties as output.

                            # No target property title set
                            if match_dict['thing'] != None and (target_property_title in self.generic_properties or target_property_title == None):
                                if current_property_title in self.unimportant_properties:
                                    if self.DEBUG:
                                        print("Property title was not or abstractly supplied, and was in the unimportant_properties list, so adding with very low confidence: " + str(match_dict['property']))
                                    match_dict['property_confidence'] += 5
                                else:
                                    if self.DEBUG:
                                        print("Property title was not or abstractly supplied, so giving only +9 (read-only) or +10 (writable) confidence: " + str(match_dict['property']))
                                    if likely_readOnly:
                                        match_dict['property_confidence'] += 9
                                    else:
                                        match_dict['property_confidence'] += 10
                                result.append(match_dict.copy())
                                continue

                            # If we found the thing and it only has one property, then use that.
                            elif match_dict['thing'] != None and target_property_title != None and len(thing['properties'].keys()) == 1:
                                if self.DEBUG:
                                    print("Correct thing found, and it only has one property, so adding that")
                                result.append(match_dict.copy())
                                continue

                            # Looking for a state inside a matched thing. Matches all booleans if 'state' is the property we're looking for
                            elif target_property_title == 'state' and match_dict['thing'] != None: # TODO maybe first check if 'state' is a literal property of this thing, and if so, skip adding all booleans.
                                if self.DEBUG:
                                    print("looking for a 'state' (a.k.a. boolean type)")
                                if thing['properties'][thing_property_key]['type'] == 'boolean': # Superfluous? this filtering should already have taken place earlier now?
                                    # While looking for state, found a boolean
                                    result.append(match_dict.copy())
                                    continue

                            # If a device doesn't have 'state' but does have 'playing', use that.
                            ##elif target_property_title == 'state' and match_dict['thing'] != None: # TODO maybe first check if 'state' is a literal property of this thing, and if so, skip adding all booleans.
                            #    #print("type:" + str(thing['properties'][thing_property_key]['type']))
                            #        # While looking for state, found a boolean

                            # Looking for a level inside a matched thing.
                            elif target_property_title == 'level' and match_dict['thing'] != None:
                                if self.DEBUG:
                                    print("looking for a 'level'")
                                if thing['properties'][thing_property_key]['type'] != 'boolean':
                                    # While looking for level, found a non-boolean
                                    result.append(match_dict.copy())
                                    continue

                            # Looking for a value
                            elif target_property_title == 'value' and match_dict['thing'] != None:
                                result.append(match_dict.copy())
                                continue

                            # Looking for 'all' properties
                            elif target_property_title == 'all' and match_dict['thing'] != None:
                                #If all properties are desired, add all properties
                                result.append(match_dict.copy())
                                continue

                            # We found a good matching property title and already found a good matching thing title.
                            elif target_property_title != None and simpler_fuzz(current_property_title, target_property_title) > 85:
                                if self.DEBUG:
                                    print("FOUND A PROPERTY WITH THE MATCHING FUZZY NAME")
                                if match_dict['thing'] == None:
                                    if self.DEBUG:
                                        print("property matched. Setting match_dict['thing'] to: " + str(current_thing_title))
                                    match_dict['thing'] = current_thing_title
                                    result.append(match_dict.copy())
                                else:
                                    if self.DEBUG:
                                        print("found a very likely property match, and the thing name also seemingly provided: " + str(current_thing_title))
                                    result = [] # Since this is a really good match, we remove any older properties we may have found.
                                    result.append(match_dict.copy())
                                    break

                            # if the property name we're checking is in the sentence, it might be a match
                            elif str(current_property_title) in sentence:
                                if self.DEBUG:
                                    print("spotted property '" + str(current_property_title) + "' verbatim in sentence: " + str(sentence)) # sometimes words like 'light' or 'sensor' aren't passed along in the thing title properly. So if the property we're checking is literally in the sentence, it might just be what we're looking for.
                                result.append(match_dict.copy())

                            # if the property name we're checking has a substring match
                            elif target_thing_title != None and target_property_title != None and (current_property_title.startswith(target_property_title) or current_property_title.endswith(target_property_title)):
                                if self.DEBUG:
                                    print("partial property starts-with or ends-with match:" + str(len(current_thing_title) / len(target_thing_title)))
                                if len(current_thing_title) / len(target_thing_title) < 2:
                                    # The strings mostly start or end the same, so this might be a match.
                                    result.append(match_dict.copy())

                            # We're looking for a numbered property (e.g. moisture 5), and this property has that number in it. Here we favour sensors. # TODO: add ordinal support?
                            elif numerical_index != None and str(numerical_index) in current_property_title and target_thing_title != None:
                                result.append(match_dict.copy())

                            else:
                                if self.DEBUG:
                                    print("no useful property match")

                        except Exception as ex:
                            if self.DEBUG:
                                print("Error while elif-ing over property: " + str(ex))

                except Exception as ex:
                    if self.DEBUG:
                        print("Error while looping over property: " + str(ex))

                if probable_thing_title_confidence >= 90: # If the thing has very likely been spotted, there is no need to loop over the other things.
                    if self.DEBUG:
                        print("probable_thing_title_confidence is 90 or higher. Thing has very likely been spotted, there is no need to loop over the other thing")
                    break

            #
            # PRUNING
            #
            # After looping over all the likely things and/or properties, a list of dictionaries is returned.
            # Each item is a potential match for the query, and consists of at least a thing and property name.
            # If there is more than one candidate, its time to prune the results.

            try:
                if result != None:
                    if self.DEBUG:
                        print("will prune this full thing scan result: " + str(json.dumps(result, indent=4)))
                    # If the thing title matches and we found at least one property, then we're done.

                    if thing_must_have_capability == None and property_must_have_capability == None:
                    #if result != None: # Just a quick hack
                        if self.DEBUG:
                            print("potential thing-property matches found: " + str(len(result)) )
                        boolean_count = 0 # doing an inventory off the available boolean properties, used for additional pruning later.
                        boolean_at_type_count = 0
                        boolean_non_at_type_count = 0
                        things_spotted = []
                        highest_confidence_match = -1
                        best_matched_thing = None

                        for i in range(len(result) - 1, -1, -1):
                            found_property = result[i]

                            total_confidence = int(found_property['confidence']) + int(found_property['property_confidence'])

                            if self.DEBUG:
                                print("\n>cut?<\nfound_property: " + str(found_property))
                                print("confidence thing   : " + str(found_property['confidence']))
                                print("confidence property: " + str(found_property['property_confidence']))
                                print("confidence total   : " + str(total_confidence))

                            # While we're looping, look for the thing (title) with the highest probability of being the one. Later, if there are multiple things and we only want one, then we can remove the lesser matches
                            if total_confidence > highest_confidence_match:
                                highest_confidence_match = total_confidence
                                best_matched_thing = found_property['thing']
                                best_matched_property = found_property['property']
                                best_matched_found_property = found_property
                                if self.DEBUG:
                                    print("+++ found_property with an even higher confidence level: " + str(best_matched_thing) + " - " + str(best_matched_property))

                            if found_property['thing'] not in things_spotted:
                                if self.DEBUG:
                                    print("found_property['thing'] was not in things_spotted, adding it now: " + str(found_property['thing']))
                                things_spotted.append(found_property['thing']) # creates a list of all thing titles in the results. Allows to count how many things are a match.

                            if boolean_related == True:
                                if self.DEBUG:
                                    print("boolean related")
                                    print("found_property['type']: " + str(found_property['type']))
                                    print("slots['boolean']: " + str(slots['boolean']))

                                if slots['boolean'] != None:
                                    if found_property['type'] == 'boolean':
                                        if self.DEBUG:
                                            print("this bool can stay: " + str(found_property['property']) )
                                        boolean_count += 1
                                        if found_property['@type'] != None:
                                            if boolean_related and found_property['@type']: # in self.boolean_related_at_types:
                                                boolean_at_type_count += 1
                                        else:
                                            boolean_non_at_type_count += 1

                                    elif found_property['enum'] != None: # and slots['string'] != None:
                                        comparable_enum = [make_comparable(enum_value) for enum_value in found_property['enum']]
                                        if "on" in comparable_enum or "off" in comparable_enum or make_comparable(slots['boolean']) in comparable_enum:
                                            if self.DEBUG:
                                                print("this enum has 'on', 'off' or the desired value, so it can stay: " + str(found_property['enum']) )
                                        else:
                                            if self.DEBUG:
                                                print("this enum doesn't have the desired value, so deleting it: " + str(found_property['enum']) )
                                            del result[i]
                                    else:
                                        if self.DEBUG:
                                            print("boolean_related, so deleting non-boolean / non-enum property: " + str(found_property['property']) )
                                        del result[i]

                            # Not boolean related
                            else:

                                # Remove non-boolean items from the results
                                if found_property['type'] == 'boolean': # Remove property if it's not the type we're looking for
                                    if self.DEBUG:
                                        print("not a boolean_related intent, so deleting boolean found_property: " + str(found_property['property']) )
                                    #if int(found_property['confidence']) < 100: # TODO: this is wishy washy
                                    del result[i]

                        # If two things were spotted, choose the one with the best match percentage
                        if target_property_title != 'all' and (slots['thing'] != None or target_property_title != None):
                            if len(things_spotted) > 1:
                                if self.DEBUG:
                                    print("after pruning, more than one thing's properties have been spotted. Selecting best matched thing. best_matched_thing: " + str(best_matched_thing))
                                for i in range(len(result) - 1, -1, -1):
                                    found_property = result[i]
                                    if found_property['thing'] != best_matched_thing:
                                        if self.DEBUG:
                                            print("deleting a property that was not the best match: " + str(found_property))
                                        if len(result) > 1:
                                            del result[i]

                            if self.DEBUG:
                                print("boolean_at_type_count: " + str(boolean_at_type_count))
                                print("boolean_non_at_type_count: " + str(boolean_non_at_type_count))

                            # If after that first pruning there is still more than one result, do some additional pruning.

                            # Prefer properties with a defined @type if there are properties with and without them.

                            if len(result) > 1:
                                if self.DEBUG:
                                    print("Amount of candidates remaining after initial pruning is still more than one: " + str(len(result)))
                                    print("candidates: " + str(result))
                                    print("boolean_at_type_count: " +str(boolean_at_type_count))
                                    print("boolean_non_at_type_count: " +str(boolean_non_at_type_count))
                                if boolean_at_type_count > 0 and boolean_non_at_type_count > 0:
                                    if self.DEBUG:
                                        print('both boolean types exists. Will remove non-@type properties')

                                    for i in range(len(result) - 1, -1, -1):
                                        found_property = result[i]
                                        if self.DEBUG:
                                            print("looking at: " + str(i) + ". " + str(found_property))
                                        if found_property['type'] == 'boolean' and boolean_related == True and found_property['@type'] == None: # Remove boolean property if it's not an @type
                                            if self.DEBUG:
                                                print("pruning boolean property without @type")
                                            del result[i]

                                    if len(result) > 1:
                                        for i in range(len(result) - 1, -1, -1):
                                            found_property = result[i]
                                            if found_property['property_confidence'] < 0:
                                                del result[i]

                        if boolean_related and slots['thing'] != None and slots['thing'] not in self.multi_things and slots['property'] == None:
                            if self.DEBUG:
                                print("A singular thing was desired. Pruning back to the most likely property")
                            if best_matched_found_property != None:
                                if self.DEBUG:
                                    print("thing scanner chose best matched property:" + str(best_matched_found_property) + "\n")
                                result = [best_matched_found_property]
                            elif len(result) > 0:
                                if self.DEBUG:
                                    print("thing scanner is selecting first result... pretty random :-(\n")
                                result = [result[0]] # TODO: nasty, this just picks the first result...
                            else:
                                if self.DEBUG:
                                    print("thing scanner is returning no results\n")
                                result = []

            except Exception as ex:
                print("Error while pruning: " + str(ex))

            # TODO: better handling of what happens if the thing title was not found. The response could be less vague than 'no match'.

        except Exception as ex:
            print("Error while looking for match in things: " + str(ex))

        # TODO: there seems to be some code duplication here
        # if the originally provided property title did not exist, we may only return an outcome is the search still only resulted in a single likely property.
        if len(result) > 1 and only_allow_one_thing_scanner_result: # one specific property was intended, so only one result is allowed.
            if self.DEBUG:
                print("only_allow_one_thing_scanner_result was spotted (property title was not a perfect match), so only one result is allowed. Yet there were multiple results.")

            # TODO: doesn't the thing scanner already do this at the end? See a few lines above..
            if best_matched_found_property != None:
                if self.DEBUG:
                    print("- doing a hardcore reduction to property with the highest confidence match because property title was not a perfect match")
                result = [best_matched_found_property]
            else:
                if self.DEBUG:
                    print("- THERE WERE RESULTS, BUT NOT RETURNING ANY") # TODO: why return none? The thing scanner above selects the first item on the list.
                result = []

        elif len(result) > 1 and set_related and slots['property'] == None and thing_must_have_capability == None and property_must_have_capability == None:
            # property is only allowed to be vague AND have multiple results if the goal is to toggle multiple devices.
            if self.DEBUG:
                print("more than one result, and no (valid) property name provided. Since intent is to set something, that's too dubious.")
            if best_matched_found_property != None:
                if self.DEBUG:
                    print("- doing a hardcore reduction to property with the highest confidence match")
                result = [best_matched_found_property]
            else:
                if self.DEBUG:
                    print("- THERE WERE RESULTS, BUT NOT RETURNING ANY")
                result = []

        if set_related == False and len(result) > 6:
            if self.DEBUG:
                print("- Wow, that's still a lot of results in a non set_related query. To avoid speaking them all, let's prune everything with a confidence of 10 or lower and see what the result of that is.")
            alt_result = []
            for i in range(len(result) - 1, -1, -1):
                found_property = result[i]

                total_confidence = int(found_property['confidence']) + int(found_property['property_confidence'])

                if self.DEBUG:
                    print("\n>more cut?<\nfound_property: " + str(found_property))
                    print("confidence total   : " + str(total_confidence))

                if total_confidence > 110:
                    alt_result.append(found_property)
            if len(alt_result) > 0:
                alt_result = sorted(alt_result, key=lambda d: d['property_confidence'], reverse=True)

                if self.DEBUG:
                    print("returning extra pruned alt_result:")
                    print(str(json.dumps(alt_result, indent=4)))
                return alt_result

        return result

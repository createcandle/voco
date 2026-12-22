"""Opening, closing and stopping curtains, blinds and shutters. All of them at once, those in one room, or a single one.

Curtains come in different forms, so for each one the value that opens or closes it is looked up. In order of preference:
- a choice, such as OPEN / CLOSE / STOP
- a position, where the highest value is open. Unless the name of the property says otherwise, such as "closed percentage".
- a switch. Following the rest of Voco, on means closed. Unless the name of the property says otherwise, such as "open".
"""


import re
import time
import threading

from .util import get_api_url, make_comparable


CURTAIN_WORDS = ['curtain','blind','shutter','shade','drape']

DIRECTIONS = {
        'open':'open', 'opened':'open',
        'close':'closed', 'closed':'closed', 'shut':'closed',
        'stop':'stopped', 'stopped':'stopped'
    }
ACTION_WORDS = {'open':'Opening', 'closed':'Closing', 'stopped':'Stopping'}

SWITCH_TITLES = ['state','on/off','on','power','switch','open','opened','closed','close']

CURTAIN_WORD_PATTERN = re.compile(r'\b(' + '|'.join(CURTAIN_WORDS) + r')s?\b')
SPOKEN_CURTAIN_PATTERN = re.compile(r'(?:(.+) )?(' + '|'.join(CURTAIN_WORDS) + r')(s?)')


# Returns 'open', 'closed', 'stopped' or None
def get_curtain_direction(word):
    if word == None:
        return None
    return DIRECTIONS.get(str(make_comparable(word)))


# Is this a command to open or close a curtain?
def is_curtain_command(intent, slots):
    if intent != 'set_state' or slots.get('thing') == None or get_curtain_direction(slots.get('boolean')) == None:
        return False
    if slots.get('property') != None and str(slots['property']).lower() not in ['all','state','position']:
        return False
    return CURTAIN_WORD_PATTERN.search(str(slots['thing']).lower()) != None


# Snips turns "stop" into "off", and for a curtain with a switch that would mean "open". So look at what was really said.
def use_spoken_stop_for_curtains(slots, incoming_slots):
    if slots.get('thing') == None or CURTAIN_WORD_PATTERN.search(str(slots['thing']).lower()) == None:
        return
    for item in incoming_slots:
        if item.get('slotName') == 'boolean' and get_curtain_direction(item.get('rawValue')) == 'stopped':
            slots['boolean'] = 'stop'


# From a list of device titles, select the ones that the user is talking about
def select_curtain_titles(titles, slots):
    titles = [title for title in titles if CURTAIN_WORD_PATTERN.search(str(title).lower())]
    spoken = re.sub(r'^(all )?(the )?', '', str(slots['thing']).lower()).strip()
    space = slots.get('space')

    match = SPOKEN_CURTAIN_PATTERN.fullmatch(spoken)
    is_plural = match != None and match.group(3) == 's'

    if is_plural == False:
        full_titles = [spoken]
        if space != None:
            full_titles.append(str(space).lower() + ' ' + spoken)
        full_titles = [full_title.replace(' ','') for full_title in full_titles]
        exact_matches = [title for title in titles if str(title).lower().replace(' ','') in full_titles]
        if len(exact_matches) > 0:
            return exact_matches
        if match == None:
            return []

    # "close the kitchen curtains" or "close the curtains in the kitchen"
    if space == None:
        space = match.group(1)
    if space != None:
        space = re.sub(r'^the ', '', str(space).lower()).strip()
        space_pattern = r'\b' + r'\s*'.join(re.escape(letter) for letter in space.replace(' ','')) + r'\b' # "living room" is also "livingroom"
        titles = [title for title in titles if re.search(space_pattern, str(title).lower())]

    # "Close the blinds" should not close the curtains
    same_word_pattern = re.compile(r'\b' + match.group(2) + r's?\b')
    titles = [title for title in titles if same_word_pattern.search(str(title).lower())]

    if is_plural == False and len(titles) > 1:
        return [] # it's not clear which one is meant
    return titles


# Returns the property that moves the curtain, and which value to use for each direction
def get_curtain_control(thing):
    choices = []
    positions = []
    switches = []

    for key, details in thing['properties'].items():
        if details.get('readOnly') == True:
            continue

        title = str(details.get('title', key)).lower()
        says_closed = 'close' in title

        if details.get('enum'):
            values = {}
            for option in details['enum']:
                direction = get_curtain_direction(option)
                if direction != None:
                    values[direction] = option
            if 'open' in values and 'closed' in values:
                choices.append((0 if title == 'state' else 1, key, values))

        elif details.get('type') in ['integer','number'] and ('position' in title or 'open' in title or says_closed):
            lowest = details['minimum'] if details.get('minimum') != None else 0
            highest = details['maximum'] if details.get('maximum') != None else 100
            values = {'open':lowest, 'closed':highest} if says_closed else {'open':highest, 'closed':lowest}
            positions.append((0 if title == 'position' else 1, key, values))

        elif details.get('type') == 'boolean' and (details.get('@type') == 'OnOffProperty' or title in SWITCH_TITLES):
            values = {'open':True, 'closed':False} if 'open' in title else {'open':False, 'closed':True}
            switches.append((0 if details.get('@type') == 'OnOffProperty' else 1, key, values))

    for controls in [choices, positions, switches]:
        if len(controls) > 0:
            return min(controls, key=lambda control: control[0])[1:]
    return None, {}


# Some addons ignore a command if they think that the device is already in that state, for example because that's what it was told to do last time.
# The position shows where the curtain really is, so in that case the position is used to move it.
def get_curtain_position_control(thing):
    numbers = {key:details for key, details in thing['properties'].items() if details.get('type') in ['integer','number'] and not details.get('enum')}
    return get_curtain_control({'properties':numbers})


class CurtainsMixin:

    # Returns a list of properties, in the same form as check_things
    def find_curtains(self, slots):
        self.try_updating_things()
        if not self.things:
            return []

        things = {str(thing['title']):thing for thing in self.things if 'title' in thing and 'Light' not in thing.get('@type', [])}
        direction = get_curtain_direction(slots['boolean'])

        result = []
        for title in select_curtain_titles(things.keys(), slots):
            key, values = get_curtain_control(things[title])
            if direction not in values:
                continue
            details = things[title]['properties'][key]

            position_key, position_values = get_curtain_position_control(things[title])
            position_url = None
            if position_key != None:
                position_details = things[title]['properties'][position_key]
                position_url = get_api_url(position_details['forms'] if 'forms' in position_details else position_details['links'])

            result.append({
                    'thing':title.lower(),
                    'property':str(details.get('title', key)).lower(),
                    'confidence':100,
                    'property_confidence':100,
                    'type':details.get('type'),
                    'readOnly':False,
                    '@type':details.get('@type'),
                    'enum':details.get('enum'),
                    'enum_off_opposite':None,
                    'unit':details.get('unit'),
                    'options':None,
                    'property_url':get_api_url(details['forms'] if 'forms' in details else details['links']),
                    'curtain':values,
                    'curtain_position_url':position_url,
                    'curtain_position':position_values
                    })

        if len(result) > 1:
            slots['property'] = 'all' # a timer will then be about all of them
        if self.DEBUG:
            print("find_curtains: " + str(slots['boolean']) + ": " + str([(x['thing'], x['property'], x['curtain']) for x in result]))
        return result


    # Returns the API path and value that will move the curtain. The path is None if the curtain is already there.
    def get_curtain_command(self, found_property, direction, current_value):
        url = str(found_property['property_url'])
        value = found_property['curtain'][direction]
        position_url = found_property['curtain_position_url']
        if value != current_value or position_url == None or direction not in found_property['curtain_position']:
            return url, value

        position = found_property['curtain_position'][direction]
        result = self.api_get(position_url)
        current_position = None if 'error' in result else list(result.values())[0]
        if self.DEBUG:
            print("get_curtain_command: the value is already " + str(value) + ". Current position: " + str(current_position) + ", desired position: " + str(position))
        if current_position == position:
            return None, value
        if type(current_position) not in [int, float]: # unknown
            return url, value
        return position_url, position


    # Moves the curtains at the same time, so that one that doesn't respond can't hold up the others. Returns True as soon as one has responded.
    def move_curtains(self, commands):
        results = []

        def move(url, value):
            succeeded = False
            try:
                succeeded = self.api_put(url, {url.rsplit('/', 1)[-1]:value}, intent='set_state').get('succes') == True
            except Exception as ex:
                print("Error moving curtain: " + str(ex))
            results.append(succeeded)

        for url, value in commands:
            threading.Thread(target=move, args=(url, value), daemon=True).start()

        while len(results) < len(commands) and True not in results:
            time.sleep(0.05)
        return True in results


    # Which other controllers have one of these curtains?
    def find_curtains_on_other_controllers(self, slots):
        return [site_id for site_id, titles in self.persistent_data['satellite_thing_titles'].items() if len(select_curtain_titles(titles, slots)) > 0]


def curtain_voice_message(direction, slots, found_properties, moved, already_there_count=0):
    if len(found_properties) == 1:
        title = str(found_properties[0]['thing'])
    else:
        title = re.sub(r'^(all )?(the )?', '', str(slots['thing']).lower()).strip()
        if slots.get('space') != None and str(slots['space']).lower() not in title:
            title = str(slots['space']).lower() + " " + title

    if moved:
        return ACTION_WORDS[direction] + " the " + title + ". "
    if already_there_count > 0:
        return "The " + title + (" are" if title.endswith('s') else " is") + " already " + direction + ". "
    return "The " + title + " did not respond. "

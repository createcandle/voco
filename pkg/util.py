"""Utility functions."""

import os
import re
import wave
import socket
import random
import string
import secrets
import ipaddress
import chardet
import requests
import subprocess
from time import sleep
from difflib import SequenceMatcher as SM

# Voco normally tries another interpretation of the sentence if a response starts with "Sorry", and stays silent if none of them work out.
# With these responses it is clear what the user wanted, so they are always spoken.
SPOKEN_SORRY = ("Sorry, I can't reach ", "Sorry, I couldn't find a matching device", "Sorry, a countdown can not")

color_dictionary = {
  'black': '#000000',
  'silver': '#c0c0c0',
  'gray': '#808080',
  'white': '#ffffff',
  'maroon': '#800000',
  'red': '#ff0000',
  'purple': '#800080',
  'fuchsia': '#ff00ff',
  'green': '#008000',
  'lime': '#00ff00',
  'olive': '#808000',
  'yellow': '#ffff00',
  'navy': '#000080',
  'blue': '#0000ff',
  'teal': '#008080',
  'aqua': '#00ffff',
  'orange': '#ffa500',
  'alice blue': '#f0f8ff',
  'antique white': '#faebd7',
  'aquamarine': '#7fffd4',
  'azure': '#f0ffff',
  'beige': '#f5f5dc',
  'bisque': '#ffe4c4',
  'blanched almond': '#ffebcd',
  'blue violet': '#8a2be2',
  'brown': '#a52a2a',
  'burlywood': '#deb887',
  'cadet blue': '#5f9ea0',
  'chartreuse': '#7fff00',
  'chocolate': '#d2691e',
  'coral': '#ff7f50',
  'cornflower blue': '#6495ed',
  'corn silk': '#fff8dc',
  'crimson': '#dc143c',
  'cyan': '#00ffff',
  'dark blue': '#00008b',
  'dark cyan': '#008b8b',
  'dark goldenrod': '#b8860b',
  'dark gray': '#a9a9a9',
  'dark green': '#006400',
  'dark grey': '#a9a9a9',
  'dark khaki': '#bdb76b',
  'dark magenta': '#8b008b',
  'dark olive green': '#556b2f',
  'dark orange': '#ff8c00',
  'dark orchid': '#9932cc',
  'dark red': '#8b0000',
  'dark salmon': '#e9967a',
  'dark seagreen': '#8fbc8f',
  'dark slate blue': '#483d8b',
  'dark slate gray': '#2f4f4f',
  'dark slate grey': '#2f4f4f',
  'dark turquoise': '#00ced1',
  'dark violet': '#9400d3',
  'deep pink': '#ff1493',
  'deep sky blue': '#00bfff',
  'dim gray': '#696969',
  'dim grey': '#696969',
  'dodger blue': '#1e90ff',
  'firebrick': '#b22222',
  'floral white': '#fffaf0',
  'forest green': '#228b22',
  'gainsboro': '#dcdcdc',
  'ghost white': '#f8f8ff',
  'gold': '#ffd700',
  'goldenrod': '#daa520',
  'green yellow': '#adff2f',
  'grey': '#808080',
  'honeydew': '#f0fff0',
  'hot pink': '#ff69b4',
  'indian red': '#cd5c5c',
  'indigo': '#4b0082',
  'ivory': '#fffff0',
  'khaki': '#f0e68c',
  'lavender': '#e6e6fa',
  'lavender blush': '#fff0f5',
  'lawn green': '#7cfc00',
  'lemon chiffon': '#fffacd',
  'light blue': '#add8e6',
  'light coral': '#f08080',
  'light cyan': '#e0ffff',
  'light goldenrod yellow': '#fafad2',
  'light gray': '#d3d3d3',
  'light green': '#90ee90',
  'light grey': '#d3d3d3',
  'light pink': '#ffb6c1',
  'light salmon': '#ffa07a',
  'light sea green': '#20b2aa',
  'light sky blue': '#87cefa',
  'light slate gray': '#778899',
  'light slate grey': '#778899',
  'light steel blue': '#b0c4de',
  'light yellow': '#ffffe0',
  'lime green': '#32cd32',
  'linen': '#faf0e6',
  'magenta': '#ff00ff',
  'medium aquamarine': '#66cdaa',
  'medium blue': '#0000cd',
  'medium orchid': '#ba55d3',
  'medium purple': '#9370db',
  'medium sea green': '#3cb371',
  'medium slate blue': '#7b68ee',
  'medium spring green': '#00fa9a',
  'medium turquoise': '#48d1cc',
  'medium violet red': '#c71585',
  'midnight blue': '#191970',
  'mint cream': '#f5fffa',
  'misty rose': '#ffe4e1',
  'moccasin': '#ffe4b5',
  'navajo white': '#ffdead',
  'old lace': '#fdf5e6',
  'olive drab': '#6b8e23',
  'orange red': '#ff4500',
  'orchid': '#da70d6',
  'pale goldenrod': '#eee8aa',
  'pale green': '#98fb98',
  'pale turquoise': '#afeeee',
  'pale violet red': '#db7093',
  'papaya whip': '#ffefd5',
  'peach puff': '#ffdab9',
  'peru': '#cd853f',
  'pink': '#ffc0cb',
  'plum': '#dda0dd',
  'powder blue': '#b0e0e6',
  'rosy brown': '#bc8f8f',
  'royal blue': '#4169e1',
  'saddle brown': '#8b4513',
  'salmon': '#fa8072',
  'sandy brown': '#f4a460',
  'sea green': '#2e8b57',
  'seashell': '#fff5ee',
  'sienna': '#a0522d',
  'sky blue': '#87ceeb',
  'slate blue': '#6a5acd',
  'slate gray': '#708090',
  'slate grey': '#708090',
  'snow': '#fffafa',
  'spring green': '#00ff7f',
  'steel blue': '#4682b4',
  'tan': '#d2b48c',
  'thistle': '#d8bfd8',
  'tomato': '#ff6347',
  'turquoise': '#40e0d0',
  'violet': '#ee82ee',
  'wheat': '#f5deb3',
  'white smoke': '#f5f5f5',
  'yellow green': '#9acd32',
  'rebecca purple': '#663399',
}


def is_a_number(s):
    """ Returns True is string is a number. """
    try:
        float(s)
        return True
    except ValueError:
        return False


def get_int_or_float(v):
    try:
        if is_a_number(v):
            number_as_float = float(v)
            number_as_int = int(number_as_float)

            if number_as_int != number_as_float:
                return int(number_as_float * 100) / 100
            else:
                return number_as_int
        else:
            print('Error: get_int_or_float: input was not a number')

    except Exception as ex:
        print("Error in get_int_or_float: " + str(ex))

    return v


def make_comparable(value):
    if value != None:
        try:
            if is_a_number(value):
                value = get_int_or_float(value)
            value = str(value)
            value = value.lower()
            value = value.replace('-', ' ')
            value = value.replace('_', ' ')
        except Exception as ex:
            print("Error in make_comparable: " + str(ex))
    else:
        print("Error: util: make comparable: value was None")
    return value


def get_api_url(link_list):
    for link in link_list:
        if 'rel' in link:
            if link['rel'] == 'property':
                return link['href']

    return link_list[0]['href']

# turns a value like " -8 degrees celcius" into " minus 8 degrees celcius"
def replace_dash_with_minus(match_obj):
    if match_obj.group(1) is not None:
        return match_obj.group(1).replace('-','minus ') #"minus "


def clean_up_stt_result(sentence):
    sentence = sentence.strip()
    sentence = re.sub(r"[\(\[].*?[\)\]]", "", sentence)
    return sentence.strip()


def clean_up_string_for_speaking(sentence): # Also used in thing scanner!
    if len(sentence):
        sentence = re.sub(r"(\s\-[0-9]+)", replace_dash_with_minus, sentence)
        sentence = sentence.replace('color temp ', 'color temperature ')

        sentence = sentence.replace('/', ' ')
        sentence = sentence.replace('\\', ' ')
        sentence = sentence.replace('+', ' plus ')
        sentence = sentence.replace('#', ' number ')
        sentence = sentence.replace('&', ' and ')
        sentence = sentence.replace('weather (','weather in ')
        sentence = sentence.replace('co2 ','CO 2 ')
        sentence = sentence.replace('  ', ' ')
        sentence = sentence.replace('  ', ' ')
        sentence = sentence.replace('-', ' ')
        sentence = sentence.replace('_', ' ')
        sentence = sentence.replace('[', '')
        sentence = sentence.replace(']', '')
        sentence = sentence.replace('(', ' ')
        sentence = sentence.replace(')', ' ')
        sentence = sentence.replace('  ', ' ')
        sentence = sentence.replace('  ', ' ')
        sentence = sentence.replace(' .', '.')
        sentence = sentence.replace(' ,', ',')

        sentence = sentence.strip()
    return sentence


def clean_up_filename_string(filename):
    filename = filename.replace('  ', ' ')
    filename = filename.replace(' ', '_')
    filename = filename.replace('.', '')
    filename = filename.replace('?', '')
    filename = filename.replace('!', '')
    filename = filename.replace("'", "")
    filename = filename.replace('"', '')
    filename = filename.replace('/', '__')
    return filename


def clean_up_thing_string(sentence):
    if len(sentence):
        sentence = clean_up_string_for_speaking(sentence)
        sentence = sentence.replace(',', ' ')
        sentence = sentence.replace('  ', ' ')

        # remove IP addresses
        ips = re.findall(r'(?:\d{1,3}\.)+(?:\d{1,3})', sentence.rstrip())
        if len(ips) > 0:
            sentence = sentence.replace(ips[0], '')

        sentence = sentence.rstrip()
    return sentence


def clean_up_for_comparison(sentence):
    sentence = clean_up_string_for_speaking(sentence)
    sentence = sentence.lower()
    return sentence


def clean_up_string_for_chatting(sentence):
    # capitalize
    try:
        sentence = sentence.strip()
        sentence = sentence.replace('  ', ' ').replace(' i ', ' I ').replace(' .', '.')

        # If there is only one sentence, remove the trailing period
        period_counter = sentence.count('.')

        # If there are multiple sentences, capitalize all of them
        if len(sentence) > 5 and period_counter > 1: #"." in sentence:
            numLetters = 0
            capitalized_parts = []
            for s in sentence.split('. '):
                tmp = re.sub(r'^(\s*\w+)', lambda x:x.group(1).title(), s)
                capitalized_parts.append(tmp)
                try:
                    if s.lstrip()[0] != tmp.lstrip()[0]:
                        numLetters += 1
                except Exception as ex:
                    print("error in lstrip bonanza: " + str(ex))

            sentence = '. '.join(capitalized_parts)

        else:
            sentence = sentence.capitalize()

        sentence = sentence.replace('  ', ' ').replace(' i ', ' I ').replace(' .', '.')

    except Exception as ex:
        print("Error cleaning up string for chatting: " + str(ex))
    return sentence


def is_color(color_name):
    if color_name in color_dictionary:
        return True
    return False


def color_name_to_hex(color_name):
    """ Returns the original value if it's not a known color name """
    return color_dictionary.get(str(color_name).lower(), color_name)


def hex_to_color_name(target_hx):
    if len(target_hx) == 7 and target_hx.startswith('#'):
        try:
            # if color is found in dict
            try:
                quick_color_name = next(key for key, value in color_dictionary.items() if value == str(target_hx))

                return str(quick_color_name)

            except:
                pass

            target_hx = target_hx.replace("#", "")

            # return the closest available color
            m = 16777215
            k = '000000'
            for current_color_name, current_hx in color_dictionary.items():
                current_hx = current_hx.replace("#", "")

                a = int(target_hx[:2],16)-int(current_hx[:2],16)
                b = int(target_hx[2:4],16)-int(current_hx[2:4],16)
                c = int(target_hx[4:],16)-int(current_hx[4:],16)

                v = a*a+b*b+c*c # simple measure for distance between colors

                if v <= m:
                    m = v
                    k = current_color_name

            return str(k)
        except Exception as ex:
            print("Error while translating hex color to human readable name: " + str(ex))
            return "red"
    else:
        return target_hx


def download_file(url, target_file, timeout_seconds=30):
    """ Downloads a (large) file. The target file only appears once the download has fully succeeded. Returns True on success. """
    partial_file = str(target_file) + '.part'
    try:
        with requests.get(str(url), stream=True, timeout=timeout_seconds) as r:
            r.raise_for_status()
            if 'text/html' in str(r.headers.get('Content-Type','')):
                print("ERROR downloading file: received a webpage instead of a file from: " + str(url))
                return False

            expected_size = int(r.headers.get('Content-Length') or 0)
            received_size = 0
            with open(partial_file, 'wb') as f:
                for chunk in r.iter_content(chunk_size=1024 * 1024):
                    f.write(chunk)
                    received_size += len(chunk)

            if expected_size > 0 and 'Content-Encoding' not in r.headers and received_size != expected_size:
                raise IOError("incomplete download: " + str(received_size) + " of " + str(expected_size) + " bytes")

        os.replace(partial_file, str(target_file))
        return True

    except Exception as ex:
        print("ERROR downloading file: " + str(ex))
        if os.path.exists(partial_file):
            os.remove(partial_file)
        return False


def run_command(cmd, timeout_seconds=20):
    """ Runs a shell command. Always returns a string: the output if the command succeeded, otherwise the error message (which may be empty). """
    try:
        my_env = os.environ.copy()
        my_env.setdefault('DBUS_SESSION_BUS_ADDRESS', 'unix:path=/run/user/1000/bus')
        my_env.setdefault('XDG_RUNTIME_DIR', '/run/user/1000')

        p = subprocess.run(cmd, env=my_env, timeout=timeout_seconds, stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=True, text=True, errors='replace')

        if p.returncode == 0:
            return str(p.stdout)
        return str(p.stderr)

    except Exception as e:
        print("Error running command: "  + str(e) + ", cmd was: " + str(cmd))
        return ''


def run_command_with_lines(command):
    try:
        p = subprocess.Popen(command,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,
                            shell=True)

        # Read stdout from subprocess until the buffer is empty !
        for bline in iter(p.stdout.readline, b''):
            line = bline.decode('utf-8') #decodedLine = lines.decode('ISO-8859-1')
            line = line.rstrip()
            if line: # Don't print blank lines
                yield line

        # This ensures the process has completed, AND sets the 'returncode' attr
        while p.poll() is None:
            sleep(.1) #Don't waste CPU-cycles
        # Empty STDERR buffer
        err = p.stderr.read()
        if p.returncode == 0:
            yield("Command success")
            return True
        else:
            # The run_command() function is responsible for logging STDERR
            if len(err) > 1:
                yield("Command failed with error: " + str(err.decode('utf-8')))
                return False
            yield("Command failed")
            return False
    except Exception as ex:
        print("Error running shell command: " + str(ex))


def get_pipewire_audio_controls(debug=False):
    if debug:
        print("in get_pipewire_audio_controls.")
    result = {'sinks':{},'sources':{},'default_audio_sink_name':None,'default_audio_sink_nice_name':None,'default_audio_sink_id':None,'default_audio_source_name':None,'default_audio_source_nice_name':None,'default_audio_source_id':None}
    node = {}

    #TODO: future version might just get pw-dump, as it returns lots of information in JSON format

    pw_metadata_result = run_command('pw-metadata')
    lines = pw_metadata_result.splitlines()
    for line in lines:
        if debug:
            print("pw-metadata line: " + str(line))
        if "'default.audio.sink'" in line and '"name":"' in line and '"}' in line:
            name = str(line.split('"name":"')[1])
            if '"}' in name:
                result['default_audio_sink_name'] = str(name.split('"}')[0])
        if "'default.audio.source'" in line and '"name":"' in line and '"}' in line:
            name = str(line.split('"name":"')[1])
            if '"}' in name:
                result['default_audio_source_name'] = str(name.split('"}')[0])

    pw_nodes_result = run_command('pw-cli ls Node')
    lines = pw_nodes_result.splitlines()
    lines.append(' id 999999, ')
    for line in lines:
        if debug:
            print("pipewire node line: " + str(line))
        if 'id ' in line and ',' in line:
            if debug:
                print("\nid spotted in line")
            if 'id' in node:
                if debug:
                    print("id spotted in node too, adding it to nodes dict")
                if 'media_class' in node and (node['media_class'] == 'Audio/Sink' or node['media_class'] == 'Audio/Source'):
                    if debug:
                        print("\npipewire node - name_nick?: " + str(node))
                    nice_name = 'Audio output ' + str(node['id'])
                    if 'node_nick' in node:
                        nice_name = str(node['node_nick'])
                    elif 'node_description' in node:
                        nice_name = str(node['node_description'])
                    if len(nice_name) > 25 and ' ' in nice_name:
                        nice_name = nice_name.split(' ')[-1]
                    node['nice_name'] = nice_name

                    try:
                        # the output looks like "Volume: 0.40" or "Volume: 0.40 [MUTED]"
                        volume_output = run_command('wpctl get-volume ' + str(node['id']))
                        node['volume'] = int(100 * float(volume_output.replace('Volume:','').replace('[MUTED]','').strip()))
                        if node['volume'] < 0:
                            node['volume'] = 0
                        if node['volume'] > 100:
                            node['volume'] = 100
                        if debug:
                            print("Volume: " + str(node['volume']))
                    except Exception as ex:
                        print("Error getting pipewire node volume: " + str(ex))

                    if node['media_class'] == 'Audio/Source':
                        result['sources'][node['id']] = node
                        if result['default_audio_source_name'] != None:
                            if 'node_name' in node and node['node_name'] == result['default_audio_source_name']:
                                result['default_audio_source_id'] = node['id']
                                result['default_audio_source_nice_name'] = node['nice_name']

                    if node['media_class'] == 'Audio/Sink':
                        result['sinks'][node['id']] = node
                        if result['default_audio_sink_name'] != None:
                            if 'node_name' in node and node['node_name'] == result['default_audio_sink_name']:
                                result['default_audio_sink_id'] = node['id']
                                result['default_audio_sink_nice_name'] = node['nice_name']

            new_id = line.split('id ')[1]
            new_id = new_id.split(', type')[0]
            node = {'id':new_id.strip()}

        elif '=' in line:
            if debug:
                print(" = spotted")
            parts = line.split('=')
            if len(parts) == 2:
                attr = str(parts[0]).replace('.','_')
                val = str(parts[1]).replace('"','')
                if debug:
                    print("split into: " + str(parts))
                    print("  attr: " + str(attr))
                    print("  val : " + str(val))

                node[attr.strip()] = val.strip()

    return result


def get_audio_controls(debug=False):
    if debug:
        print("in get_audio_controls.")
    audio_controls = []

    aplay_result = run_command('aplay -l')
    lines = aplay_result.splitlines()
    device_id = 0
    previous_card_id = 0
    for line in lines:
        if line.startswith( 'card ' ):
            try:
                if debug:
                    print(" - get_audio_controls: line: " + str(line))
                line_parts = line.split(',')
                if len(line_parts) < 2:
                    if debug:
                        print(" - get_audio_controls: line does not have two parts, skipping it")
                    continue

                line_a = line_parts[0]
                if debug:
                    print(" - get_audio_controls: line_a: " + str(line_a))
                line_b = line_parts[1]
                if debug:
                    print(" - get_audio_controls: line_b: " + str(line_b))
            except Exception as ex:
                if debug:
                    print("ERROR, get_audio_controls: caught error splitting lines: " + str(ex))
                continue

            card_id = int(line_a[5])
            if debug:
                print(" - card id = " + str(card_id))

            if card_id != previous_card_id:
                device_id = 0

            simple_card_name = re.findall(r"\:([^']+)\[", line_a)[0]
            simple_card_name = str(simple_card_name).strip()

            full_card_name   = re.findall(r"\[([^']+)\]", line_a)[0]

            full_device_name = str(full_card_name)
            try:
                full_device_name = re.findall(r"\[([^']+)\]", line_b)[0]
                if debug:
                    print(" - get_audio_controls: full device name = " + str(full_device_name))
            except Exception as ex:
                if debug:
                    print(" - get_audio_controls: error getting full audio device name: " + str(ex))

            # TODO: this used to use the full_device_name:
            human_device_name = str(full_card_name)

            # Raspberry Pi 5
            human_device_name = human_device_name.replace("vc4-hdmi-0","Built-in video")
            human_device_name = human_device_name.replace("vc4-hdmi-1","Built-in video two")

            # Raspberry Pi 4
            human_device_name = human_device_name.replace("bcm2835 Headphones","Built-in headphone jack")
            human_device_name = human_device_name.replace("bcm2835 HDMI 1","Built-in video")
            human_device_name = human_device_name.replace("bcm2835 HDMI 2","Built-in video two")

            human_device_name = human_device_name.replace("bcm2835 ALSA","Built-in headphone jack")
            human_device_name = human_device_name.replace("bcm2835 IEC958/HDMI","Built-in video")
            human_device_name = human_device_name.replace("bcm2835 IEC958/HDMI1","Built-in video two")

            # Raspberry Pi 3
            human_device_name = human_device_name.replace("bcm2835 Headphones","Built-in headphone jack")

            # ReSpeaker dual microphone pi hat
            human_device_name = human_device_name.replace("seeed-2mic-voicecard","ReSpeaker headphone jack")
            human_device_name = human_device_name.replace("seeed-4mic-voicecard","ReSpeaker headphone jack")
            human_device_name = human_device_name.replace("seeed-6mic-voicecard","ReSpeaker headphone jack")
            human_device_name = human_device_name.replace("bcm2835-i2s-wm8960-hifi wm8960-hifi-0","ReSpeaker headphone jack")

            control_name = None
            complex_control_id = None
            complex_max = None
            complex_count = None

            amixer_result = run_command('amixer -c ' + str(card_id) + ' scontrols')
            lines = amixer_result.splitlines()
            if debug:
                print("get_audio_controls: amixer lines: \n" + str(lines))
                print("get_audio_controls: amixer lines array length: " + str(len(lines)))
            if len(lines) > 0:
                for line in lines:
                    if "'" in line:
                        if debug:
                            print(" - get_audio_controls: maxier controls line = " + line)
                        control_name = re.findall(r"'([^']+)'", line)[0]
                        if debug:
                            print(" - get_audio_controls: control name = " + control_name)
                        if control_name != 'mic':
                            if debug:
                                print(" - get_audio_controls: found non-'mic' audio control. ")
                            break
                        else:
                            if debug:
                                print(" - get_audio_controls: ignoring first control called 'mic'")
                            continue # in case the first control is 'mic', ignore it.
                    else:
                        if debug:
                            print(" - get_audio_controls: setting control name to None. ")
                        control_name = None

            # if there is no 'simple control', then a backup method is to get the normal control options.
            else:
                if debug:
                    print("get audio controls: no simple control found, getting complex one instead")
                amixer_result = run_command('amixer -c ' + str(card_id) + ' controls')
                lines = amixer_result.splitlines()
                if len(lines) > 0:
                    for line in lines:
                        line = line.lower()
                        if debug:
                            print(" - get_audio_controls: complex: line.lower = " + line)
                        if "playback" in line:
                            if debug:
                                print(" - get_audio_controls: complex: 'playback' spotted")

                            numid_part = line.split(',')[0]

                            if numid_part.startswith("numid="):
                                numid_part = numid_part[6:]
                                if debug:
                                    print(" - get_audio_controls: complex: numid_part = " + str(numid_part))

                                complex_count = 1 # mono
                                complex_control_id = int(numid_part)
                                if debug:
                                    print(" - get_audio_controls: complex: complex_control_id = " + str(complex_control_id))

                                info_result = run_command('amixer -c ' + str(card_id) + ' cget numid=' + str(numid_part)) #amixer -c 1 cget numid=

                                if 'values=2' in info_result:
                                    complex_count = 2 # stereo

                                info_result_parts = info_result.split(',')
                                for info_part in info_result_parts:
                                    if info_part.startswith('max='):
                                        complex_max = int(info_part[4:])

                            break

                else:
                    if debug:
                        print(" - get_audio_controls: complex: getting audio volume in complex way failed")

            if control_name == 'mic':
                control_name = None

            audio_controls.append({'card_id':card_id,
                                'device_id':device_id,
                                'simple_card_name':simple_card_name,
                                'full_card_name':str(full_card_name),
                                'full_device_name':str(full_device_name),
                                'human_device_name':str(human_device_name),
                                'control_name':control_name,
                                'complex_control_id':complex_control_id,
                                'complex_count':complex_count,
                                'complex_max':complex_max }) # ,'controls':lines

            if card_id == previous_card_id:
                device_id += 1

            previous_card_id = card_id

    return audio_controls


def get_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('10.255.255.255', 1))
        IP = s.getsockname()[0]
    except:
        IP = None
    finally:
        s.close()
    return IP


def valid_ip(ip):
    try:
        return isinstance(ipaddress.ip_address(str(ip).strip()), ipaddress.IPv4Address)
    except ValueError:
        return False


def generate_random_string(length):
    letters = string.ascii_lowercase
    return ''.join(random.choice(letters) for i in range(length))

#
#  A quick scan of the network.
#
def avahi_detect_gateways(list_only=False):
    command = ["avahi-browse","--parsable","--all","--ignore-local","--resolve","--no-fail","--no-db-lookup","--terminate"]
    gateway_list = []
    satellite_targets = {}
    try:
        try:
            avahi_result = subprocess.check_output(command, timeout=15)
        except subprocess.TimeoutExpired as ex:
            # Sometimes the scan never finishes, and Voco would then never start. Use what was found so far.
            print("Warning, avahi-browse took too long")
            avahi_result = ex.output or b''

        if avahi_result == None:
            print("Error, avahi-browse result is None")
        else:
            encoding = chardet.detect(avahi_result)
            if encoding and 'encoding' in encoding:
                result = avahi_result.decode(encoding['encoding'],"ignore")

                for line in str(result).splitlines():
                    if "IPv4;CandleMQTT-" in line:
                        # get name
                        try:
                            before = 'IPv4;CandleMQTT-'
                            after = ';_mqtt._tcp;'
                            name = line[line.find(before)+16 : line.find(after)]
                        except Exception:
                            continue

                        # get IP

                        try:
                            ip_address_list = re.findall(r'(?:\d{1,3}\.)+(?:\d{1,3})', str(line))
                            if len(ip_address_list) > 0:
                                ip_address = str(ip_address_list[0])
                                if not valid_ip(ip_address):
                                    continue

                                if ip_address not in gateway_list:
                                    gateway_list.append(ip_address)
                                    satellite_targets[ip_address] = name

                        except Exception:
                            pass

    except Exception as ex:
        print("Caught error in avahi_detect_gateways: " + str(ex))

    if list_only:
        return gateway_list
    else:
        return satellite_targets

def simpler_fuzz(s1, s2):
    ratio = 0
    try:
        ratio = SM(None, s1, s2).ratio() * 100
    except Exception as ex:
        print("Error doing simpler_fuzz: " + str(ex))
    return ratio


def randomWord(length=8):
    consonants = "bcdfghjklmnpqrstvwxyz"
    vowels = "aeiou"
    return "".join(random.choice((consonants, vowels)[i%2]) for i in range(length))


def generate_matrix_device_id(length=10):
    consonants = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    return "".join(random.choice(consonants) for i in range(length))


def randomPassword(length=12):
    symbols = "!@#$%^&*()"
    characters = symbols + string.ascii_letters + string.digits
    return "".join(secrets.choice(characters) for i in range(length))


def randomHex(random_chars=12, alphabet="0123456789abcdef"):
    r = random.SystemRandom()
    return ''.join([r.choice(alphabet) for i in range(random_chars)])


# For example 'asimddp', which speeds up AI models. The Raspberry Pi 5 has it, the Pi 3 and 4 don't.
def cpu_has_feature(feature):
    try:
        with open('/proc/cpuinfo') as f:
            for line in f:
                if line.lower().startswith('features'):
                    return feature in line.split()
    except Exception as ex:
        print("Error, could not read the features of the processor: " + str(ex))
    return False


# Whisper normally always processes 30 seconds of audio, even if the recording is much shorter.
# This calculates how much it should process: 50 steps per second, and never less than the recording itself,
# as that makes it slow and inaccurate. Less than 15 seconds (768) causes more mistakes. 0 means all 30 seconds.
def whisper_audio_context(wav_path):
    try:
        with wave.open(str(wav_path), 'rb') as wav_file:
            seconds = wav_file.getnframes() / wav_file.getframerate()
        steps = int((seconds + 1) * 50)
        steps = max(768, (steps // 64 + 1) * 64)
        if steps < 1500:
            return steps
    except Exception as ex:
        print("Error, could not get the length of the recording: " + str(ex))
    return 0


def get_env():
    my_env = os.environ.copy()
    if not "DISPLAY" in my_env:
        my_env["DISPLAY"] = ':0'

    if not "XDG_RUNTIME_DIR" in my_env:
        user_index = run_command('id -u')
        if isinstance(user_index,str):
            user_index = str(user_index).strip().rstrip()
            if user_index.isdigit():
                my_env["XDG_RUNTIME_DIR"] = "/run/user/" + str(user_index)

    if os.path.isdir('/home/pi/.dbus/session-bus'):
        dbus_session_lines = run_command('cat /home/pi/.dbus/session-bus/* | grep -v ^# ')
        if isinstance(dbus_session_lines,str):
            for line in dbus_session_lines.splitlines():
                if '=' in line and line.startswith('DBUS_SESSION_BUS'):
                    dbus_value = str(line.split('=', 1)[1]).strip().replace("'","")
                    my_env.setdefault(str(line.split('=', 1)[0]).strip(), dbus_value)

    return my_env


def cannot_reach(thing_title):
    title = str(thing_title)
    if not title.lower().startswith(('the ', 'my ')):
        title = "the " + title
    return "Sorry, I can't reach " + title + " right now. "


def should_try_next_intent(voice_message):
    return voice_message.startswith('Sorry') and not voice_message.startswith(SPOKEN_SORRY)

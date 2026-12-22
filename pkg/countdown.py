"""There can only be one countdown, and it can be spoken at multiple sites.

A countdown item has a list of sites. It starts with the site where the countdown was created. If someone asks about the
countdown at another site, then that site is added, and all controllers are told about it via hermes/voco/countdown_sites.

Every controller has a copy of the countdown item, and speaks it by itself if its own site is on the list. That way the
countdown stays in step with the clock, and continues even if the other controllers can't be reached.
"""


import json


EVERYWHERE = 'everywhere' # can be used in a list of sites to indicate all controllers

SITE_PREFIXES = ('text-','signal-','matrix-','voice-','llm_stt-')


def without_prefix(site_id):
    site_id = str(site_id)
    for prefix in SITE_PREFIXES:
        if site_id.startswith(prefix):
            return site_id[len(prefix):]
    return site_id


def plural(amount, word):
    return str(amount) + " " + word + ("" if amount == 1 else "s")


# What to say when this many seconds are left. Most of the time that's nothing.
def countdown_message(seconds_left):
    if seconds_left > 86400:
        if seconds_left % 86400 == 0:
            return "countdown has " + plural(seconds_left // 86400, "day") + " to go"

    elif seconds_left > 3599:
        if seconds_left % 3600 == 0:
            return "countdown has " + plural(seconds_left // 3600, "hour") + " to go"

    elif seconds_left > 59:
        minutes_left = seconds_left // 60
        # Every five minutes. Once below ten minutes, every minute.
        if seconds_left % 60 == 0 and (minutes_left < 11 or minutes_left % 5 == 0):
            return "countdown has " + plural(minutes_left, "minute") + " to go"

    elif seconds_left == 30:
        return "Counting down 30 seconds"

    elif 0 < seconds_left < 11:
        return str(seconds_left)

    return ""


class CountdownMixin:

    def find_countdown(self):
        for item in list(self.persistent_data['action_times']):
            if str(item['type']) == 'countdown':
                return item
        return None


    def countdown_sites(self, item):
        if 'sites' in item:
            return item['sites']
        return [without_prefix(item['intent_message']['siteId'])] # created by an older version of Voco


    # Called by the clock every second
    def update_countdown(self, item):
        seconds_left = max(0, int(item['moment']) - int(self.current_utc_time))
        self.devices['voco'].properties['countdown'].set_cached_value_and_notify(seconds_left)

        sites = self.countdown_sites(item)
        if self.persistent_data['site_id'] in sites or EVERYWHERE in sites:
            voice_message = countdown_message(seconds_left)
            if voice_message != "":
                # Never sent to the chat, as that would create way too many messages
                self.speak(voice_message,intent={'siteId':self.persistent_data['site_id'],'origin':'voice'})


    # Used when someone asks about the countdown. From then on it is also spoken at the site where that was asked.
    def tell_about_countdown(self, intent_message):
        item = self.find_countdown()
        if item == None:
            return "There is no active countdown."

        seconds_left = max(0, int(item['moment']) - int(self.current_utc_time))
        if seconds_left > 7200:
            time_left = plural(seconds_left // 3600, "hour") + " and " + plural((seconds_left % 3600) // 60, "minute")
        elif seconds_left > 120:
            time_left = plural(seconds_left // 60, "minute") + " and " + plural(seconds_left % 60, "second")
        else:
            time_left = plural(seconds_left, "second")
        voice_message = "The countdown has " + time_left + " to go."

        if intent_message.get('origin', 'voice') == 'voice' and self.add_countdown_site(item, without_prefix(intent_message['siteId'])):
            voice_message += " I will count down here too."

        return voice_message


    # Returns True if the countdown wasn't being spoken at that site yet
    def add_countdown_site(self, item, site_id):
        sites = self.countdown_sites(item)
        if site_id in sites or EVERYWHERE in sites:
            return False

        item['sites'] = sites + [site_id]
        self.save_to_persistent_data = True
        if self.DEBUG:
            print("add_countdown_site: the countdown will now be spoken at: " + str(item['sites']))
        if self.mqtt_client != None:
            self.mqtt_client.publish("hermes/voco/countdown_sites", json.dumps({'moment':item['moment'], 'sites':item['sites']}))
        return True


    # Another controller has added a site. The lists are merged, in case sites were added at two controllers at the same time.
    def on_countdown_sites(self, payload):
        item = self.find_countdown()
        if item != None and int(item['moment']) == int(payload['moment']):
            sites = self.countdown_sites(item)
            item['sites'] = sites + [site_id for site_id in payload['sites'] if site_id not in sites]
            self.save_to_persistent_data = True

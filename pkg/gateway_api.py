"""Talking to the API of the Candle Controller / WebThings Gateway."""


import json
import time

import requests
import urllib3

# The gateway uses a self-signed certificate
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class GatewayApiMixin:
    """Talking to the API of the Candle Controller / WebThings Gateway."""


    def api_get(self, api_path,intent='default'):
        """Returns data from the controller API."""
        if self.DEBUG2:
            print("API_GET: PATH = " + str(api_path))
        if self.token == None:
            print("API GET: Voco does not have permission to access your devices yet. Open the web interface of the controller to give it permission.")
            return []

        try:
            r = requests.get(self.api_server + api_path, headers={
                  'Content-Type': 'application/json',
                  'Accept': 'application/json',
                  'Authorization': 'Bearer ' + str(self.token),
                }, verify=False, timeout=8)
            if self.DEBUG2:
                print("API GET: " + str(r.status_code) + ", " + str(r.reason))

            if r.status_code < 200 or r.status_code > 208:
                if self.DEBUG2:
                    print("API returned a status code that was not 200-208. It was: " + str(r.status_code))
                return {"error": str(r.status_code)}

            else:
                # Newer versions of the gateway only return the value of a property, without its name
                if not '{' in r.text and 'things/' in api_path and '/properties/' in api_path:
                    property_name = api_path.rsplit('/', 1)[-1]
                    if len(r.text) == 0:
                        return {property_name: r.text}
                    return {property_name: json.loads(r.text)}

                return json.loads(r.text)

        except Exception as ex:
            print("caught error doing http request/loading returned json: " + str(ex))

            if self.DEBUG:
                self.send_pairing_prompt("could not connect to API")
            return {"error": 500}


    def api_put(self, api_path, json_dict, intent='default'):
        """Sends data to the WebThings Gateway API."""

        try:
            if self.DEBUG:
                print("PUT > api_path = " + str(api_path))
                print("PUT > json dict = " + str(json_dict))
                print("PUT > self.api_server = " + str(self.api_server))
                print("PUT > intent = " + str(intent))
                print("self.gateway_version: " + str(self.gateway_version))

            simplified = False
            property_was = None
            if self.gateway_version != "1.0.0":
                if 'things/' in api_path and '/properties/' in api_path:
                    if self.DEBUG:
                        print("PUT: properties was in api path: " + str(self.api_server + api_path))
                    for key in json_dict:
                        property_was = key
                        simpler_value = json_dict[key]
                        json_dict = simpler_value
                    if self.DEBUG:
                        print("simpler 1.1.0 value to put: " + str(simpler_value))
                    simplified = True

        except Exception as ex:
            print("Error preparing PUT: " + str(ex))

        headers = {
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            'Authorization': 'Bearer {}'.format(self.token),
        }

        if self.DEBUG:
            print("API_PUT: api path : " + str(self.api_server + api_path))
            print("API_PUT: json_dict: " + str(json_dict))

        try:
            r = requests.put(
                self.api_server + api_path,
                json=json_dict,
                headers=headers,
                verify=False,
                timeout=5
            )
            if self.DEBUG:
                print("API PUT: " + str(r.status_code) + ", reason:" + str(r.reason))
                print("PUT returned: " + str(r.text))

            if r.status_code < 200 or r.status_code > 208:
                if self.DEBUG:
                    print("Error communicating: " + str(r.status_code))
                return {"error": str(r.status_code)}

            else:
                return_value = {}
                try:
                    if len(r.text) != 0:
                        if simplified:
                            if property_was != None:
                                if not '{' in r.text:
                                    return_value[property_was] = r.text
                                else:
                                    return_value[property_was] = json.loads(r.text) # json.loads('{"' + property_was + '":' + r.text + '}')
                        else:
                            return_value = json.loads(r.text)
                except Exception as ex:
                    if self.DEBUG:
                        print("Error reconstructing put response: " + str(ex))

                return_value['succes'] = True
                return return_value

        except Exception as ex:
            if self.DEBUG:
                print("Error doing http request/loading returned json: " + str(ex))
            if self.DEBUG:
                self.speak("Error connecting with api put. ", intent=intent)
            return {"error": 500}


    def try_updating_things(self, force_update=False):
        if self.DEBUG:
            print("in try_updating_things.  force_update: ", force_update)

        updating_things_interval = 60
        if self.got_good_things_list == False:
            updating_things_interval = 10
        if self.last_things_update_time < (time.time() - updating_things_interval) or self.still_busy_booting or force_update:
            self.last_things_update_time = time.time()
            if self.DEBUG:
                print("try_updating_things: trying to get /things")

            try:
                fresh_things = self.api_get("/things")

                if fresh_things == None or 'error' in fresh_things:
                    if self.DEBUG:
                        print("try_update_things: get_api returned an error.")

                    if fresh_things != None and str(fresh_things['error']) == '403' and self.api_server.startswith('http:'):
                        if self.DEBUG:
                            print("Spotted 403 error, will try to switch to https API calls")
                        self.api_server = 'https://127.0.0.1:4443'

                    elif fresh_things != None and str(fresh_things['error']) in ['401','403']:
                        if 'token_refused' not in self.i_will_say_this_only_once:
                            self.i_will_say_this_only_once.append('token_refused')
                            print("Error, the gateway did not accept the authorization token")

                else:
                    if self.DEBUG:
                        print("updating things was succesful")
                    self.things = fresh_things
                    self.got_good_things_list = True
                    return True

            except Exception as ex:
                if self.DEBUG:
                    print("caught error in try_updating_things: " + str(ex))

        else:
            if self.DEBUG:
                print("try_updating_things: aborting, already tried updating less than 10 seconds ago")
            return self.got_good_things_list

        return False

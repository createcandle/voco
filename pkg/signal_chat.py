"""Chatting with Voco through Signal, using signal-cli."""

import os
import re
import time
import threading
import subprocess

from .util import get_env


class SignalMixin:
    """Chatting with Voco through Signal."""

    # Runs a signal-cli command, and returns the output (or the error message if it failed)
    def run_signal_cli(self, arguments, timeout_seconds=30):
        try:
            result = subprocess.run([str(self.signal_cli_path)] + arguments, env=get_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors='replace', timeout=timeout_seconds)
            if result.returncode == 0:
                return str(result.stdout)
            return str(result.stderr)
        except Exception as ex:
            print("Error running signal-cli: " + str(ex))
            return ''


    def signal_init(self):
        if self.DEBUG:
            print("in signal_init")
        signal_accounts = []
        for line in self.run_signal_cli(['listAccounts']).splitlines():
            if line.startswith('Number: +'):
                signal_accounts.append("+XXXXXXX" + line[-4:])
                if self.persistent_data['signal_linked'] == False:
                    self.persistent_data['signal_linked'] = True
                    self.save_to_persistent_data = True

        self.signal_accounts = signal_accounts

        if self.DEBUG:
            print("signal_init:  self.signal_accounts: ", self.signal_accounts)
        if self.signal_accounts:
            # Start listening for messages again after a restart of the addon
            self.signal_started = self.signal_ensure_group()
        else:
            self.persistent_data['signal_linked'] = False



    def link_signal(self, phone_number):
        if self.DEBUG:
            print("in link_signal")
        if os.path.isfile(self.signal_cli_path) and isinstance(phone_number,str):
            validate_phone_number_pattern = "^\\+?[1-9][0-9]{7,14}$"
            valid_phone_number = re.match(validate_phone_number_pattern, str(phone_number))

            if valid_phone_number:
                if not phone_number.startswith('+'):
                    phone_number = '+' + phone_number

                if str(phone_number) != str(self.persistent_data['signal_phone_number']):
                    if self.DEBUG:
                        print("link_signal it seems the linked phone number is being changed? from,to: ", str(self.persistent_data['signal_phone_number']), phone_number)
                    self.persistent_data['signal_linked'] = False

                self.persistent_data['signal_phone_number'] = str(phone_number)
                self.save_to_persistent_data = True

                # signal-cli link -n "YourName"
                self.start_signal_link()

                time.sleep(4)

        if self.DEBUG:
            print("link_signal: after 4 seconds:  self.signal_link_messages: ", self.signal_link_messages)


    def start_signal_link(self):
        if self.DEBUG:
            print("in start_signal_link")
        try:
            if self.signal_link_start_timestamp == 0:
                self.signal_link_messages = []
                self.signal_link_start_timestamp = time.time()

                signal_name = self.hostname
                if not 'candle' in signal_name.lower():
                    signal_name = 'Candle_' + signal_name
                if self.DEBUG:
                    print("start_signal_link: signal_name: ", signal_name)

                link_process = subprocess.Popen([str(self.signal_cli_path),"link","-n",str(signal_name)], env=get_env(), stderr=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True)

                # sudo tcpdump -i any 'udp port 5353 and (host 224.0.0.251 or host ff02::fb)'
                if self.DEBUG:
                    print("signal link process created")

                def read_stdout():
                    while self.running and self.signal_link_start_timestamp + 60 > time.time():
                        new_msg = link_process.stdout.readline()
                        if new_msg == '': # the process has stopped
                            break
                        if len(new_msg) > 2:
                            self.signal_link_messages.append(new_msg)
                    if self.DEBUG:
                        print("link_process read_stdout closed.  final self.signal_link_messages: ", self.signal_link_messages)

                    if link_process.poll() == None:
                        link_process.terminate()
                        time.sleep(0.2)
                        if link_process.poll() == None:
                            link_process.kill()
                    link_process.wait()

                    self.signal_link_start_timestamp = 0
                    if self.DEBUG:
                        print("signal link_process THREAD END")

                threading.Thread(target=read_stdout, daemon=True).start()

                # Stop waiting for the link to be established after a minute
                def stop_link_process():
                    if link_process.poll() == None:
                        link_process.terminate()

                link_timer = threading.Timer(60, stop_link_process)
                link_timer.daemon = True
                link_timer.start()

        except Exception as ex:
            self.signal_link_start_timestamp = 0
            print("caught error in start_signal_link: " + str(ex))


    def after_link_signal(self):
        if self.DEBUG:
            print("in after_link_signal")

        if len(self.signal_link_messages) > 1 and 'Associated with: ' in str(self.signal_link_messages[1]):
            self.persistent_data['signal_linked'] = True
            self.signal_started = True
            self.save_to_persistent_data = True

            self.get_signal_messages()
            self.signal_ensure_group()
            time.sleep(1)
            self.send_signal_message('Hello world')

        return self.signal_started


    def signal_ensure_group(self):
        groups_list = self.run_signal_cli(['listGroups'])
        if self.DEBUG:
            print("signal_ensure_group: groups_list: ", groups_list)
        if 'No local users found' in str(groups_list):
            self.signal_started = False
            self.persistent_data['signal_linked'] = False
            self.save_to_persistent_data = True
            return False

        if not 'Candle' in str(groups_list) and self.persistent_data['signal_phone_number'] != None:
            phone_number = str(self.persistent_data['signal_phone_number'])
            create_group_output = self.run_signal_cli(['-u', phone_number, 'updateGroup', '-n', 'Candle', '-m', phone_number])
            if self.DEBUG:
                print("create_group_output: ", create_group_output)

        return True


    def get_signal_messages(self):
        if self.DEBUG:
            print("in get_signal_messages")
        try:
            if str(self.persistent_data['signal_phone_number']).startswith('+'):
                receive_output = self.run_signal_cli(['-u', str(self.persistent_data['signal_phone_number']), 'receive', '-t', '2', '--max-messages', '10', '--ignore-stories', '--ignore-avatars', '--ignore-stickers'])
                if self.DEBUG:
                    print("get_signal_messages: receive_output: ", receive_output)

                if 'Received a sync message' in receive_output:
                    messages = receive_output.split('Received a sync message')
                    for message in messages:
                        if self.DEBUG:
                            print("get_signal_messages: message: ", message)

                        if 'Name: Candle' in str(message):
                            if self.DEBUG:
                                print("get_signal_messages: It seems a message to the Candle group was received")
                            for line in str(message).splitlines():
                                line = line.strip()
                                if line.startswith('Id: '):
                                    group_id = line.replace('Id: ','').strip()
                                    if self.persistent_data['signal_group_id'] == '' and len(group_id) > 10:
                                        self.persistent_data['signal_group_id'] = group_id
                                        self.save_to_persistent_data = True
                                if line.startswith('Body:'):
                                    received_chat_message = line.replace('Body:','',1).strip()
                                    if self.DEBUG:
                                        print("\n\nreceived_chat_message: \n", received_chat_message, "\n\n")
                                    self.send_signal_message("...")
                                    self.parse_signal_message(received_chat_message)

            else:
                if self.DEBUG:
                    print("get_signal_messages: no valid phone number?")
        except Exception as ex:
            if self.DEBUG:
                print("caught error in get_signal_messages: ", ex)


    def parse_signal_message(self, message):
        if self.DEBUG:
            print("in parse_signal_message.  self.persistent_data['chatting'],message: ", self.persistent_data['chatting'], message)
        if self.persistent_data['chatting']:
            body_check = message.lower()

            if body_check.startswith('speak everywhere:'):
                if self.DEBUG:
                    print("got a speak everywhere request via the chat app")
                self.speak(message[17:],intent={'siteId':'everywhere'})

            elif body_check.startswith('speak:'):
                if self.DEBUG:
                    print("got a speak request via the chat app")
                self.speak(message[6:],intent={'siteId':self.persistent_data['site_id']})

            elif body_check.startswith('popup:'):
                if self.DEBUG:
                    print("got a popup request via the chat app")
                self.send_pairing_prompt( message[6:] )

            else:
                if self.DEBUG:
                    print("normal signal message. Starting parsing.")

                if body_check == 'hello':
                    self.send_signal_message('Hello')
                elif body_check == 'goodbye':
                    self.send_signal_message('Goodbye')
                elif body_check == 'things?' or body_check == 'devices?':
                    self.send_signal_message('Your things:\n' + '\n'.join([str(title) for title in self.persistent_data['local_thing_titles']]))
                else:
                    self.last_text_command = str(message)
                    self.parse_text(site_id=self.persistent_data['site_id'],origin='signal') # return channel is signal

        else:
            if self.DEBUG:
                print("parse_signal_message: ignoring incoming message. chatting: " + str(self.persistent_data['chatting']))


    def send_signal_message(self,message):
        if self.DEBUG:
            print("in send_signal_message.  message: ", message)
        if self.persistent_data['signal_linked'] and str(self.persistent_data['signal_phone_number']).startswith('+') and len(str(self.persistent_data['signal_group_id'])) > 10:
            # TODO: is the phone number at the end needed, since the message is already sent to the group?
            send_message_output = self.run_signal_cli(['send', '-g', str(self.persistent_data['signal_group_id']), '--note-to-self', '-m', str(message), str(self.persistent_data['signal_phone_number'])])
            if self.DEBUG:
                print("send_signal_message: output: ", send_message_output)

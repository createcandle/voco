"""The Voco notifier, which allows rules to speak a message, or send it to a chat app."""

from gateway_addon import Notifier, Outlet

#
# NOTIFIER
#


class VocoNotifier(Notifier):
    """Voco notifier."""

    def __init__(self, adapter, voice_messages_queue, verbose=True):
        """
        Initialize the object.
        adapter -- the Adapter managing this device
        """

        name = 'voco-notifier'
        self.name = name
        Notifier.__init__(self, 'voco-notifier', 'voco', verbose=True)

        self.adapter = adapter

        try:
            self.voice_messages_queue = voice_messages_queue
            self.matrix_messages_queue = self.adapter.matrix_messages_queue
        except Exception as ex:
            if self.adapter.DEBUG:
                print("Notifier: parent failed: " + str(ex))

        self.description = 'Speak commands out loud using Snips'

        speak = VocoOutlet(self,'speak','Speak')
        self.handle_outlet_added(speak)

        signal = VocoOutlet(self,'signal','Signal')
        self.handle_outlet_added(signal)

        matrix = VocoOutlet(self,'matrix','Matrix')
        self.handle_outlet_added(matrix)

#
# OUTLET
#


class VocoOutlet(Outlet):
    """Outlet type."""

    def __init__(self, notifier, _id, name):
        Outlet.__init__(self, notifier, _id)

        self.id = str(_id)
        self.name = name
        self.title = name
        self.notifier = notifier

    def notify(self, title, message, level):
        if self.notifier.adapter.DEBUG:
            print("in notifier of outlet (incoming message from rules)")
        # Now let's send it up to the voco adapter to speak it out loud.
        try:
            if self.id == "speak":
                self.notifier.voice_messages_queue.put({'title':title,'message':message,'voice_message':str(title) + " " + str(message),'level':level}) # TODO do something with the title or alert level?

            elif self.id == "signal":
                if self.notifier.adapter.persistent_data['signal_linked']:
                    # TODO: implement urgency levels somehow
                    self.notifier.adapter.send_signal_message(message)

            elif self.id == "matrix":
                if self.notifier.adapter.matrix_started:
                    self.notifier.matrix_messages_queue.put({'title':title,'message':message,'level':level})
        except Exception as ex:
            if self.notifier.adapter.DEBUG:
                print("notify: adding message to queue failed: " + str(ex))

"""Prepares the Python environment. This must be imported before any of the libraries that come with the add-on."""

import os
import sys


# The libraries that come with the add-on. The gateway normally takes care of this already.
lib_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'lib')
if lib_path not in sys.path:
    sys.path.append(lib_path)

# Avoid mixing the add-on's own libraries with the ones from the operating system
if '/usr/lib/python3/dist-packages' in sys.path:
    sys.path.remove('/usr/lib/python3/dist-packages')

# Allows Pipewire audio to work
os.environ["XDG_RUNTIME_DIR"] = "/run/user/1000"
os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/run/user/1000/bus"

#!/bin/bash
# Used by the Snips TTS service (see customtts in models/*.toml)
DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
export LD_LIBRARY_PATH="$DIR"
echo "$1" | "$DIR/nanotts64" -l "$DIR/../models/lang" --speed 0.9 --pitch 1.2 --volume 1 -w -o /tmp/snips_tts.wav
aplay /tmp/snips_tts.wav

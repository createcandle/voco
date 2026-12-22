"""Generates speech with Phonon. Runs as a separate process, so that its memory is given back when it stops, and a crash cannot take Voco down.

Usage: phonon_worker.py <lib folder> <model folder> <number of threads> <voice name> [<voice name> ...]

Every line on stdin is a JSON object: {"text":"Hello", "voice":"Maeve", "volume":0.8}
The answer on stdout is a number of blocks. Each block starts with its length as a 32 bit integer, followed by mono 16 bit audio.
A block with length 0 means that the sentence is done, and a block with length -1 that it failed.
Once the model has been loaded a single block with length 0 is sent.
The signal SIGUSR1 stops the current sentence.
"""

import os
import sys
import json
import signal
import struct


GAIN = 2.5 # makes the voices about as loud as the basic voice
LOUD = 0.6 # anything louder than this is gradually limited, to avoid distortion


def make_louder(numpy, chunk):
    chunk = chunk * GAIN
    level = numpy.abs(chunk)
    limited = LOUD + (1 - LOUD) * numpy.tanh((level - LOUD) / (1 - LOUD))
    return numpy.where(level > LOUD, numpy.sign(chunk) * limited, chunk)


def main():
    lib_path, model_path, threads = sys.argv[1:4]
    voices = sys.argv[4:]
    sys.path[0] = lib_path # replaces the pkg folder, whose file names could get in the way of other modules

    # Only the audio may go to the real stdout
    output = os.fdopen(os.dup(1), 'wb')
    os.dup2(2, 1)

    def send_block(audio=b'', length=None):
        output.write(struct.pack('<i', len(audio) if length == None else length))
        output.write(audio)
        output.flush()

    stopped = [False]
    def stop_sentence(signum, frame):
        stopped[0] = True
    signal.signal(signal.SIGUSR1, stop_sentence)
    signal.signal(signal.SIGINT, signal.SIG_IGN) # Voco decides when this process stops, by closing stdin

    os.environ['HF_HUB_OFFLINE'] = '1' # all files have already been downloaded

    import numpy
    import ptts

    ptts.set_num_threads(int(threads))
    phonon = ptts.TTS(model_path, lang='en', quant='q8')
    for voice in voices:
        phonon.add_voice(voice, os.path.join(model_path, voice + '.safetensors'))
    phonon.synth('Hello.', voice=voices[0]) # the first time is slower
    send_block()

    while True:
        line = sys.stdin.readline()
        if line == '':
            break # Voco has stopped

        stopped[0] = False
        try:
            request = json.loads(line)
            volume = max(0, min(1, float(request['volume'])))
            with phonon.stream(str(request['text']), voice=str(request['voice'])) as chunks:
                for chunk in chunks:
                    if stopped[0]:
                        break
                    if len(chunk):
                        send_block((make_louder(numpy, chunk) * volume * 32767).astype('<i2').tobytes())
            send_block()

        except BrokenPipeError:
            break

        except Exception as ex:
            print("Error in Phonon: " + str(ex), file=sys.stderr, flush=True)
            send_block(length=-1)


if __name__ == '__main__':
    main()

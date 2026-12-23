"""A real conversation on a Windows machine with a virtual sound card: what Jarvis plays comes straight back
into its microphone, as loud as you are. Real voice, speech recognition and echo canceller; only the
thinking is a stand-in, so the timing says something about the conversation itself."""

import faulthandler
import os
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import sounddevice  # noqa: E402

from jarvis_gate.config import Config  # noqa: E402
from jarvis_gate.pin import Pin  # noqa: E402
from jarvis_gate.store import Store  # noqa: E402
from jarvis_voice.sound import OUT, Upsampler  # noqa: E402
from jarvis_windows import win  # noqa: E402
from jarvis_windows.desktop import Desktop  # noqa: E402

work = Path(tempfile.mkdtemp())
failures, started = [], time.time()
stamp = lambda: f"{time.time() - started:6.1f}"


def check(what, good):
    print(f"{stamp()}   {'ok  ' if good else 'FAIL'} {what}", flush=True)
    if not good:
        failures.append(what)


def until(what, seconds):
    end = time.time() + seconds
    while time.time() < end:
        if value := what():
            return value
        time.sleep(0.02)
    return None


print([(d["name"], d["max_input_channels"], d["max_output_channels"]) for d in sounddevice.query_devices()][:12])
print("Windows uses:", win.default_devices())
cfg = Config(data_dir=work / "gate", workspace=work / "workspace", socket="tcp:127.0.0.1:8764", demo=True, mode="dev")
cfg.data_dir.mkdir()
store = Store(cfg.data_dir / "gate.db")
Pin(store).set("correct horse")
store.set("greeted", "2")
jarvis = Desktop(cfg, store, SimpleNamespace(mode="cloud"))
faulthandler.dump_traceback_later(90)  # shows where it is stuck
jarvis.start()
check("the voice is ready", until(lambda: jarvis.steps[0].ready, 80))
check("speech recognition is ready", until(lambda: jarvis.steps[1].ready, 80))
if failures:
    print(jarvis.steps, flush=True)
    time.sleep(15)
    os._exit(1)
faulthandler.cancel_dump_traceback_later()

LINES = {
    "name": "Hey Jarvis.", "question": "What is the capital of France?", "pause": "Send a message to", "rest": "my brother, please.", "story": "Hey Jarvis, tell me a long story about a dragon.",
    "interrupt": "Wait, stop. Make it about a robot instead.", "yes": "Yes, I approve. Send it.", "bye": "That's all, thanks. Goodbye.", "asleep": "The weather was lovely and we had dinner outside.",
}
sounds = {}
for key, text in LINES.items():
    raise_ = Upsampler()
    sounds[key] = np.concatenate([raise_(piece) for piece in jarvis.voice(text, "michael")])
STORY = ("Once upon a time there was a small dragon who lived on top of a very high mountain. Every morning he looked down at the village and wondered what the people were eating for breakfast. "
         "One day he decided to find out, so he put on his best hat and walked down. The baker was the first to see him, and she was not afraid at all. She gave him a warm loaf of bread, and he sat down on the bench to eat it.")
ANSWERS = {"france": "The capital of France is Paris.", "dragon": STORY, "robot": "Sure, a robot it is.", "brother": "Okay, what should it say?"}
heard, timeline = [], []


def think():
    """Answers sentence by sentence, like the real brain."""
    from jarvis_brain.sentences import Sentences

    while True:
        event = jarvis.gate.next_event(5)
        if event and event["kind"] == "owner_message":
            heard.append(event["text"])
            print(f"{stamp()} you: {event['text']}", flush=True)
            answer = next((a for word, a in ANSWERS.items() if word in event["text"].lower()), "I don't know.")
            time.sleep(0.4)
            cutter = Sentences()
            for sentence in cutter.add(answer) + cutter.rest():
                if not jarvis.gate.part(sentence, event["turn"]):
                    break
            jarvis.gate.say(answer, spoken=True)


def watch():
    last = None
    while True:
        now = jarvis.live()
        if (now["state"], now["say"]) != last:
            last = (now["state"], now["say"])
            timeline.append((time.time(), *last))
            print(f"{stamp()} {now['state']:9} {now['say']}", flush=True)
        time.sleep(0.02)


for job in (think, watch):
    threading.Thread(target=job, daemon=True).start()


PLAYER = """
import sys, numpy, sounddevice
print("ready", flush=True)
for line in sys.stdin:
    sound = numpy.load(line.strip())
    sounddevice.play(sound, 48000, blocking=True)
    print("done", flush=True)
"""
you = subprocess.Popen([sys.executable, "-u", "-c", PLAYER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)  # another program, like a person is
you.stdout.readline()
for key, sound in sounds.items():
    np.save(work / f"{key}.npy", np.repeat(sound[:, None], 2, 1))


def say(key):
    print(f"{stamp()} >>> {LINES[key]}", flush=True)
    you.stdin.write(f"{work / key}.npy\n")
    you.stdin.flush()
    you.stdout.readline()
    return time.time()


state = lambda: jarvis.live()["state"]
try:
    print("== asleep, somebody talks", flush=True)
    say("asleep")
    time.sleep(2)
    check("ignored", not heard and state() == "asleep")

    print("== only its name", flush=True)
    end = say("name")
    check("it answers", until(lambda: state() == "speaking", 4))
    print(f"         {time.time() - end:.2f} s after the name")
    until(lambda: state() == "listening", 5)

    print("== then just talking", flush=True)
    for _ in range(2):
        count = len(heard)
        end = say("question")
        check("understood", until(lambda: len(heard) > count, 6) and "capital of france" in heard[-1].lower())
        print(f"         {time.time() - end:.2f} s until it knew the question", flush=True)
        check("answers", until(lambda: state() == "speaking", 5))
        print(f"         {time.time() - end:.2f} s until it spoke (0.4 of those are the stand-in thinking)", flush=True)
        until(lambda: state() == "listening", 8)
        time.sleep(1)
        check("it didn't answer itself", len(heard) == count + 1)

    print("== a pause in the middle", flush=True)
    count = len(heard)
    say("pause")
    time.sleep(0.7)
    say("rest")
    until(lambda: state() == "speaking", 6)
    check("taken as one sentence", "message" in heard[-1].lower() and "brother" in heard[-1].lower())
    until(lambda: state() == "listening", 8)

    print("== a long story, not interrupted for a while, then interrupted", flush=True)
    count = len(heard)
    say("story")
    until(lambda: state() == "speaking", 6)
    began = time.time()
    time.sleep(9)
    gaps = [(t, s) for t, s, _ in timeline if t > began and s != "speaking"]
    check(f"it isn't interrupted by its own voice {gaps[:4]}", not gaps and len(heard) == count + 1)
    begin = time.time()
    threading.Thread(target=say, args=("interrupt",)).start()
    quiet = until(lambda: jarvis.room.player.paused or not jarvis.mouth.speaking, 5)
    check("it goes quiet when you talk", quiet)
    print(f"         {time.time() - begin:.2f} s after you started (including the sound card's delay)", flush=True)
    check("and does what you said instead", until(lambda: len(heard) > count + 1, 8) and "robot" in heard[-1].lower())
    until(lambda: state() == "listening", 10)

    print("== permission", flush=True)
    result = {}
    threading.Thread(target=lambda: result.update(jarvis.gate.request("telegram.send", {"chat_id": 101, "text": "Coming"}, wait=60)), daemon=True).start()
    pending = until(jarvis.gate.pending, 5)
    until(lambda: state() == "speaking", 5)
    until(lambda: state() != "speaking", 10)
    say("yes")
    time.sleep(3)
    check("a spoken yes doesn't count", jarvis.gate.get(pending[0]["id"])["status"] == "pending")
    jarvis.gate.decide(pending[0]["id"], True, "dashboard", "correct horse")
    check("the PIN does", until(lambda: result.get("status") == "done", 5))
    until(lambda: state() == "listening", 10)

    print("== goodbye", flush=True)
    say("bye")
    check("it goes back to sleep", until(lambda: state() == "asleep", 8))
    count = len(heard)
    say("question")
    time.sleep(2)
    check("and no longer listens", len(heard) == count)
    jarvis.set_listening(False)
    time.sleep(1.5)
    say("name")
    time.sleep(1)
    check("microphone off means off", state() == "off")
    jarvis.set_listening(True)
    time.sleep(2)
    say("name")
    check("and on again", until(lambda: state() == "speaking", 4))
except Exception as err:
    failures.append(repr(err))
    traceback.print_exc()
finally:
    print("FAILED:" if failures else "ALL GOOD", "; ".join(failures))
    sys.stdout.flush()
    you.kill()
    os._exit(len(failures))

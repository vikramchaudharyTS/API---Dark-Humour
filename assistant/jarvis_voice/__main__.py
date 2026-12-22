"""python -m jarvis_voice            wake word: say "Jarvis, ..."
python -m jarvis_voice --push     press Enter, then speak

Speech is recognised on this computer. Approvals are never accepted by voice, because
a video playing in the room could say "approve". They stay in the dashboard or your bot.
"""

from __future__ import annotations

import argparse
import getpass
import queue
import re
import subprocess
import sys
import threading
import time

from .panel import Panel

RATE, BLOCK = 16000, 480  # 30 ms
SPEAKING = threading.Event()


def heard_command(text: str, name: str) -> str | None:
    """The command after the wake word, "" for the bare name, None if we weren't addressed."""
    match = re.match(rf"\W*(?:(?:hey|ok|okay|yo)\W+)?{re.escape(name)}\b\W*(.*)", text.strip(), re.IGNORECASE | re.DOTALL)
    return match.group(1).strip() if match else None


def speak(text: str) -> None:
    SPEAKING.set()
    try:
        if sys.platform == "darwin":
            subprocess.run(["say", "--", text[:1500]])
        else:
            import pyttsx3

            engine = pyttsx3.init()
            engine.say(text[:1500])
            engine.runAndWait()
        time.sleep(0.4)  # let the room go quiet, or we'd hear ourselves
    finally:
        SPEAKING.clear()


def utterances(blocks, threshold_factor: float = 3.0, end_silence: float = 0.9, max_seconds: float = 30):
    """Cut a stream of audio blocks into spoken phrases by loudness."""
    import numpy as np

    noise, phrase, quiet, before = 0.005, [], 0.0, []
    for block in blocks:
        level = float(np.sqrt(np.mean(block**2)))
        loud = level > max(noise * threshold_factor, 0.01)
        if not phrase and not loud:
            noise = 0.95 * noise + 0.05 * level
            before = [*before[-9:], block]  # keep 0.3 s so the first syllable isn't lost
            continue
        phrase = phrase or list(before)
        phrase.append(block)
        quiet = 0.0 if loud else quiet + BLOCK / RATE
        if quiet > end_silence or len(phrase) * BLOCK / RATE > max_seconds:
            if len(phrase) * BLOCK / RATE - quiet > 0.6:
                yield np.concatenate(phrase)
            phrase, quiet, before = [], 0.0, []


def microphone():
    import sounddevice

    blocks: queue.Queue = queue.Queue()

    def store(data, frames, when, status):
        if not SPEAKING.is_set():
            blocks.put(data[:, 0].copy())

    with sounddevice.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=BLOCK, callback=store):
        while True:
            yield blocks.get()


def follow(panel: Panel) -> None:
    announced: set[str] = set()
    while True:
        try:
            messages, pending = panel.news()
        except (OSError, RuntimeError):
            time.sleep(3)
            continue
        for message in messages:
            if message["kind"] in ("reply", "notification"):
                print(f"Jarvis: {message['text']}")
                speak(message["text"])
        for row in pending:
            if row["id"] not in announced:
                announced.add(row["id"])
                print(f"[needs your permission in the dashboard]\n{row['preview']}")
                speak("I need your permission for something. It's in your dashboard.")
        time.sleep(1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--push", action="store_true", help="press Enter to talk instead of using the wake word")
    parser.add_argument("--name", default="Jarvis")
    parser.add_argument("--model", default="small", help="Whisper size: tiny, base, small, medium, large-v3")
    args = parser.parse_args()

    from faster_whisper import WhisperModel

    panel = Panel()
    panel.login(getpass.getpass("PIN: "))
    model = WhisperModel(args.model, device="auto", compute_type="int8")
    threading.Thread(target=follow, args=(panel,), daemon=True).start()
    phrases = utterances(microphone())
    print("Press Enter, then speak." if args.push else f'Listening. Say "{args.name}, ..."')
    addressed = False
    while True:
        if args.push:
            input()
            print("Listening...")
        audio = next(phrases)
        segments, _ = model.transcribe(audio, vad_filter=True, initial_prompt=args.name)
        text = " ".join(s.text.strip() for s in segments).strip()
        command = text if args.push or addressed else heard_command(text, args.name)
        addressed = command == "" and bool(text)
        if addressed:
            speak("Yes?")
        elif command:
            print(f"You: {command}")
            if re.fullmatch(r"(emergency )?stop( everything)?[.!]?", command, re.IGNORECASE):
                panel.stop()
                speak("Stopped.")
            else:
                panel.say(command)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass

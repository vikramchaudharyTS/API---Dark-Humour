"""python -m jarvis_voice            say "Hey Jarvis", then what you want
python -m jarvis_voice --push     press Enter, then speak

For macOS and Linux; the Windows app has this built in. Speech is recognised on this
computer. Approvals are never accepted by voice, because a video playing in the room
could say "approve". They stay in the dashboard or your bot.
"""

from __future__ import annotations

import argparse
import getpass
import re
import threading
import time

from .ears import Ears, Microphone, Whisper
from .panel import Panel
from .system_voice import Mouth


def follow(panel: Panel, mouth: Mouth) -> None:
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
                mouth.say(message["text"])
        for row in pending:
            if row["id"] not in announced:
                announced.add(row["id"])
                print(f"[needs your permission in the dashboard]\n{row['preview']}")
                mouth.say("I need your permission for something. It's in your dashboard.")
        time.sleep(1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--push", action="store_true", help="press Enter to talk instead of using the wake word")
    parser.add_argument("--model", default="small", help="Whisper size: tiny, base, small, medium, large-v3")
    parser.add_argument("--language", default="", help="for example en; detected if you leave it out")
    parser.add_argument("--sensitivity", type=float, default=0.5)
    args = parser.parse_args()

    panel, mouth, now = Panel(), Mouth(), threading.Event()
    panel.login(getpass.getpass("PIN: "))

    def heard(text: str) -> None:
        print(f"You: {text}")
        if re.fullmatch(r"(emergency stop|stop everything)\W*", text, re.IGNORECASE):
            panel.stop()
            mouth.say("Stopped.")
        elif not re.fullmatch(r"(stop|quiet|never ?mind|cancel)\W*", text, re.IGNORECASE):
            panel.say(text)

    def woken() -> None:
        mouth.hush()
        print("Listening...")

    def wait_for_enter() -> None:
        while True:
            input()
            woken()
            now.set()

    ears = Ears(Whisper(args.model, args.language), woken, heard, sensitivity=args.sensitivity)
    microphone = Microphone(lambda problem: problem and print(problem))
    threading.Thread(target=follow, args=(panel, mouth), daemon=True).start()
    if args.push:
        threading.Thread(target=wait_for_enter, daemon=True).start()
    print("Press Enter, then speak." if args.push else 'Say "Hey Jarvis".')
    for block in microphone:
        if now.is_set():
            now.clear()
            ears.listen()
        if ears.recording or not args.push:
            ears.hear(block)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass

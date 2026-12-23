"""Real speech (from a speech synthesiser) through the real wake word and pause detection."""

import shutil
import subprocess
import sys
import wave

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("onnxruntime")

from jarvis_voice.ears import Ears, without_wake_word  # noqa: E402
from jarvis_voice.mouth import for_speaking  # noqa: E402
from jarvis_voice.wake import BLOCK, RATE  # noqa: E402


@pytest.fixture(scope="module")
def say(tmp_path_factory):
    folder = tmp_path_factory.mktemp("speech")

    def go(text, before=1.0, after=2.0):
        path = folder / "out.wav"
        if sys.platform == "win32":
            script = (f"Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; $f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo({RATE}, 'Sixteen', 'Mono');"
                      f"$s.SetOutputToWaveFile('{path}', $f); $s.Speak('{text}'); $s.Dispose()")
            subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True)
        elif shutil.which("espeak-ng"):
            raw = folder / "raw.wav"
            subprocess.run(["espeak-ng", "-v", "en-gb", "-s", "150", "-w", str(raw), text], check=True)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw), "-ar", str(RATE), "-ac", "1", str(path)], check=True)
        else:
            pytest.skip("no speech synthesiser")
        with wave.open(str(path)) as sound:
            speech = np.frombuffer(sound.readframes(10**8), np.int16)
        noise = lambda seconds: np.random.default_rng(1).normal(0, 20, int(seconds * RATE)).astype(np.int16)
        whole = np.concatenate([noise(before), speech, noise(after)])
        return whole[:len(whole) // BLOCK * BLOCK].reshape(-1, BLOCK)
    return go


@pytest.fixture
def ears():
    happened, sounds = [], []

    def transcribe(sound):
        sounds.append(len(sound) / RATE)
        return "Hey Jarvis, what time is it?"
    made = Ears(transcribe, lambda: happened.append("woken"), happened.append, lambda: happened.append("nothing"))
    made.happened, made.sounds = happened, sounds
    return made


def play(ears, blocks):
    for block in blocks:
        ears.hear(block)


def test_hears_its_name_and_records_until_you_stop(ears, say):
    play(ears, say("Hey Jarvis, what time is it in London right now?"))
    assert ears.happened == ["woken", "what time is it?"]
    assert 2 < ears.sounds[0] < 6
    play(ears, say("Hey Jarvis, what time is it in London right now?"))
    assert len(ears.happened) == 4  # and it works again afterwards


def test_ignores_other_talk(ears, say):
    play(ears, say("The harvest was great this year, and nobody asked Harris about the garden party. Please pass the salt."))
    assert ears.happened == [] and not ears.recording


def test_gives_up_when_nobody_says_anything_after_the_name(ears, say):
    play(ears, say("Hey Jarvis!", after=8))
    assert ears.happened == ["woken", "nothing"] and ears.sounds == []


def test_can_listen_without_the_name(ears, say):
    ears.listen()
    play(ears, say("Yes, do it tomorrow morning."))
    assert ears.happened == ["what time is it?"]


@pytest.mark.parametrize("heard,command", [
    ("Hey Jarvis, what's new?", "what's new?"), ("Jarvis. Stop!", "Stop!"), ("Hey, Travis, open Chrome", "open Chrome"),
    ("What's new?", "What's new?"), ("Tell Jarvis fans hello", "Tell Jarvis fans hello"), ("Jarvisville is a town", "Jarvisville is a town"), ("Hey Jarvis.", ""),
])
def test_the_name_is_cut_from_the_text(heard, command):
    assert without_wake_word(heard) == command


def test_links_and_long_answers_are_not_read_out():
    assert for_speaking("See **this**: https://example.com/a?b=c now") == "See  this : a link now"
    assert len(for_speaking("One sentence. " * 200)) < 1000

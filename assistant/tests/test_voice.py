"""Real speech (from a speech synthesiser) through the real wake word and pause detection."""

import shutil
import subprocess
import sys
import time
import wave

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("onnxruntime")

from jarvis_voice.mouth import Mouth, for_speaking  # noqa: E402
from jarvis_voice.sound import OUT, TICK, VOICE, Echo, Player  # noqa: E402
from jarvis_voice.talk import Talk, is_echo, looks_finished, without_wake_word  # noqa: E402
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
        loud = np.flatnonzero(abs(speech.astype(int)) > 150)  # Windows adds a second of silence
        speech = speech[loud[0]:loud[-1]] if len(loud) else speech
        noise = lambda seconds: np.random.default_rng(1).normal(0, 20, int(seconds * RATE)).astype(np.int16)
        whole = np.concatenate([noise(before), speech, noise(after)])
        return whole[:len(whole) // BLOCK * BLOCK].reshape(-1, BLOCK)
    return go


class Voice:
    """Answers instantly with a hum of a tenth of a second per letter."""

    def __call__(self, text):
        yield (np.sin(np.arange(VOICE // 10 * len(text)) / 20) * 0.3).astype(np.float32)


@pytest.fixture
def talk():
    """A conversation in simulated time: hearing a block also plays 80 ms of whatever Jarvis is saying."""
    heard, happened, words = [], [], ["what time is it?"]
    player = Player()

    def transcribe(sound):
        heard.append(len(sound) / RATE)
        return words[0]
    made = Talk(transcribe, Mouth(Voice(), player), lambda text, over: happened.append((text, over)), lambda: happened.append("called"), lambda: happened.append("woken"))

    def play(blocks):
        for block in blocks:
            made.hear(block)
            for _ in range(8):
                player.frame()
            time.sleep(made.pace)
            while not made._jobs.empty() or made.expecting and not happened[-1:] and not made._recording:
                time.sleep(0.001)
        time.sleep(0.05)
    made.pace = 0  # seconds of real time per block, where the understanding has to keep up
    made.play, made.heard, made.happened, made.words = play, heard, happened, words
    return made


def speak(talk, text):
    talk.mouth.say(text)
    while not talk.mouth.player.seconds:
        time.sleep(0.001)


def test_hears_its_name_and_records_until_you_stop(talk, say):
    talk.words[0] = "Hey Jarvis, what time is it?"
    talk.play(say("Hey Jarvis, what time is it in London right now?"))
    assert talk.happened == ["woken", ("what time is it?", False)] and 2 < talk.heard[0] < 6
    assert talk.state == "thinking"
    talk.answered()
    assert talk.state == "listening"


def test_ignores_other_talk_while_asleep(talk, say):
    talk.play(say("The harvest was great this year, and nobody asked Harris about the garden party. Please pass the salt."))
    assert talk.happened == [] and talk.state == "asleep"


def test_answers_to_its_name_alone(talk, say):
    talk.play(say("Hey Jarvis!", after=2))
    assert talk.happened == ["woken", "called"] and talk.awake and talk.heard == []


def test_once_awake_you_just_talk_until_it_gets_quiet(talk, say):
    talk.start()
    for _ in range(2):
        talk.play(say("Do it tomorrow morning, please."))
        talk.answered()
    assert talk.happened == [("what time is it?", False)] * 2
    talk.idle = 5
    talk.play(say("", after=6))
    assert talk.state == "asleep"


def test_you_can_interrupt(talk, say):
    talk.start()
    speak(talk, "This is a very long answer. " * 20)
    talk.play(say("Stop, stop, that is not what I meant at all.", after=1.5))
    assert talk.happened == [("what time is it?", True)] and not talk.mouth.speaking


def test_a_noise_does_not_interrupt_for_good(talk, say):
    talk.start()
    talk.words[0] = ""
    speak(talk, "This is a very long answer. " * 20)
    talk.play(say("Mmmm hmmm, mmmm hmmm, hmmm.", after=1.5))
    assert talk.happened == [] and talk.mouth.speaking and not talk.mouth.player.paused


@pytest.mark.parametrize("said,saying,stops", [
    ("Yeah.", "This is a very long answer. ", False), ("Okay, okay.", "This is a very long answer. ", False), ("Si", "This is a very long answer. ", False), ("And", "This is a very long answer. ", False),
    ("Yeah.", "Shall I open it for you now? ", True), ("Okay, stop.", "This is a very long answer. ", True), ("No.", "This is a very long answer. ", True),
])
def test_yeah_means_go_on(talk, say, said, saying, stops):
    talk.start()
    talk.words[0] = said
    speak(talk, saying * 20)
    talk.play(say("Stop, stop, that is not what I meant at all.", after=1.5))
    assert bool(talk.happened) is stops and talk.mouth.speaking is not stops and not talk.mouth.player.paused


def test_noise_in_another_language_is_not_an_order(talk, say):
    talk.start()
    for words, answered in (("What is the time?", 1), ("Open Chrome for me.", 2), ("E già pensavo io.", 2), ("tři", 2), ("Sim, mas esquina?", 2), ("Play Beyoncé", 3)):
        talk.words[0] = words
        talk.play(say("Do it tomorrow morning, please."))
        assert len(talk.happened) == answered, words
        talk.answered()
        assert talk.state == "listening"


@pytest.mark.parametrize("text,foreign", [
    ("Sí, mas es que ano.", True), ("tři", True), ("Sim, mas esquina", True), ("Netflix", False), ("Shah Rukh Khan", False), ("this nasdaq", False), ("Café", False), ("Muéstrame por favor el gráfico del mercado de hoy", False),
])
def test_looks_foreign(text, foreign):
    from jarvis_voice.talk import looks_foreign
    assert looks_foreign(text) is foreign


def test_it_does_not_answer_itself(talk, say):
    talk.start()
    talk.words[0] = "this is a long answer"
    speak(talk, "This is a very long answer. " * 20)
    talk.play(say("This is a very long answer, this is a very long answer.", after=1.5))
    assert talk.happened == [] and talk.mouth.speaking and not talk.mouth.player.paused


def test_a_pause_in_the_middle_is_not_the_end(talk, say):
    talk._turn = lambda sound: 0.9 if len(sound) > 2.5 * RATE else 0.1
    talk.start()
    talk.play([*say("I would like to,", after=0.5), *say("go to London tomorrow.", before=0.1, after=1)])
    assert len(talk.happened) == 1 and talk.heard[0] > 2


@pytest.mark.parametrize("busy", [False, True])
def test_looking_for_a_word_is_not_the_end(talk, say, busy):
    talk._turn = lambda sound: 0.9  # sure that you're finished, every time
    talk._transcribe = lambda sound: talk.heard.append(len(sound) / RATE) or ("Send a message to" if len(talk.heard) == 1 else "Send a message to my brother.")
    talk.happened.append("start")
    talk.pace = 0.008
    talk.start()
    if busy:
        speak(talk, "This is a very long answer. " * 20)
    talk.play([*say("Please send a message to", after=0.9), *say("my brother in London.", before=0.1, after=1)])
    assert talk.happened == ["start", ("Send a message to my brother.", True)] and talk.heard[1] > talk.heard[0] + 1


def test_a_small_noise_after_a_question_does_not_lose_it(talk, say):
    """The longer version replaces the first one, so it has to arrive even if it hardly has any more words."""
    talk._turn, talk.pace = lambda sound: 0.9, 0.005
    talk._transcribe = lambda sound: time.sleep(0.15) or "That's all."  # still working on it when the noise comes
    talk.start()
    talk.happened.append("start")
    talk.play(say("That is all for today, thank you.", after=0.5))
    talk._recording, talk._again = [talk._last_sound], True  # it starts again ...
    talk._named, talk._over, talk._talked, talk._quiet = False, False, 2, 0
    talk._superseded(talk._number)
    talk.happened[1:] = []
    talk.play(say("", after=2))  # ... but nothing follows
    time.sleep(0.3)
    assert talk.happened == ["start", ("That's all.", True)]


def test_an_unfinished_question_is_answered_in_the_end(talk, say):
    talk.words[0] = "What do you mean by"
    talk.start()
    talk.play(say("What do you mean by", after=3))
    assert talk.happened == [("What do you mean by", False)]


def test_going_on_after_the_end_makes_it_one_question(talk, say):
    talk.start()
    talk.play([*say("What is the weather in London?", after=1.2), *say("and in Paris?", before=0.1, after=1.5)])
    assert talk.happened[-1] == ("what time is it?", True) and talk.heard[-1] > talk.heard[0] + 0.5


@pytest.mark.parametrize("text,finished", [
    ("Turn off the lights.", True), ("What time is it?", True), ("Stop!", True),  # it comes to a stop
    ("What is the weather today", True), ("Can you open Chrome", True),           # a clear question, no "?" needed
    ("Send a message to", False), ("Book a table for eight and", False),          # trailing preposition / joining word
    ("Remind me to call him, um", False), ("I was thinking that", False),         # a filler, a dangling clause
    ("the meeting is at", False), ("I want to go home", None), ("tell him yes", None),  # plain half-sentences: can't tell
])
def test_looks_finished_reads_the_ending(text, finished):
    assert looks_finished(text) is finished


def test_a_pause_on_a_joining_word_does_not_cut_in(talk, say):
    """You end on "and ..." and pause to think: it should wait, not jump in, and in the end
    hear the whole thing as one request even though the model guessed you were done."""
    talk._turn = lambda sound: 0.9  # the model thinks you've stopped; the trailing word says otherwise
    talk._transcribe = lambda sound: talk.heard.append(len(sound) / RATE) or (
        "Book a table for eight and" if len(talk.heard) == 1 else "Book a table for eight and a taxi home.")
    talk.happened.append("start")
    talk.pace = 0.008
    talk.start()
    talk.play(say("Book a table for eight and", after=0.8))
    assert talk.happened == ["start"]  # a short silence after "and" is not the end
    talk.play(say("a taxi home.", before=0.1, after=1))
    assert talk.happened == ["start", ("Book a table for eight and a taxi home.", True)]
    assert talk.heard[1] > talk.heard[0]  # the second time round it heard the whole sentence


def test_a_finished_question_is_answered_promptly(talk, say):
    """A clear question answers itself after a short pause: it does not sit through the long
    "still thinking" wait for a word that is never coming, even with no "?" in the text."""
    talk._transcribe = lambda sound: talk.heard.append(len(sound) / RATE) or "What is the weather today"
    talk.start()
    began = time.monotonic()
    talk.play(say("What is the weather today", after=0.9))
    assert talk.happened == [("What is the weather today", False)]
    assert len(talk.heard) == 1 and time.monotonic() - began < 2  # answered in one go, not after the long wait


def test_the_player_knows_what_was_heard():
    player = Player()
    for name in ("one", "two"):
        player.sentence(name)
        player.put(np.ones(VOICE // 10, np.float32) * 0.5)
    frames = [player.frame() for _ in range(15)]
    assert player.now == "two" and abs(frames[5].mean() - 0.5) < 0.01 and len(frames[0]) == TICK
    player.paused = True
    faded = [np.abs(player.frame()).max() for _ in range(6)]
    assert faded[-1] == 0 and player.seconds > 0 and np.abs(np.diff(np.concatenate(frames[2:]))).max() < 0.05
    assert player.clear() == "one two" and player.seconds == 0


def test_its_own_voice_is_removed_from_what_it_hears():
    pytest.importorskip("livekit")
    echo, noise = Echo(), np.random.default_rng(1)
    sound = np.convolve(noise.normal(0, 1, OUT * 6), np.ones(8) / 8, "same") * (np.sin(np.arange(OUT * 6) / OUT * 9) > -0.3) * 6000
    late = np.concatenate([np.zeros(OUT // 10), sound])[: len(sound)] * 0.4
    left = []
    for at in range(0, len(sound), TICK):
        echo.far(sound[at:at + TICK].astype(np.int16))
        left.append(echo.near(late[at:at + TICK].reshape(-1, 3).mean(1).astype(np.int16)))
    before, after = np.sqrt(np.mean(late[OUT * 4:] ** 2)), np.sqrt(np.mean(np.concatenate(left)[RATE * 4:].astype(float) ** 2))
    assert after < before / 20


@pytest.mark.parametrize("heard,command", [
    ("Hey Jarvis, what's new?", "what's new?"), ("Jarvis. Stop!", "Stop!"), ("Hey, Travis, open Chrome", "open Chrome"),
    ("What's new?", "What's new?"), ("Tell Jarvis fans hello", "Tell Jarvis fans hello"), ("Jarvisville is a town", "Jarvisville is a town"), ("Hey Jarvis.", ""),
])
def test_the_name_is_cut_from_the_text(heard, command):
    assert without_wake_word(heard) == command


@pytest.mark.parametrize("written,spoken", [
    ("See **this**: https://example.com/a?b=c now \U0001F600", "See this : a link now"), ("It's 21°C, 80% humid.", "It's 21 degrees, 80 percent humid."),
    ("$24.99 or $3 million, at 7:00 PM", "24 dollars and 99 cents or 3 million dollars, at 7 PM"), ("1,250,000 people", "1250000 people"),
])
def test_symbols_become_words(written, spoken):
    assert for_speaking(written) == spoken


def test_recognises_its_own_words():
    assert is_echo("I can send that", "Sure, I can send that for you.") and not is_echo("no wait stop", "Sure, I can send that for you.")


def test_recognises_its_own_words_when_half_of_them_were_misheard():
    saying = "The capital of France is Paris."
    assert all(is_echo(heard, saying) for heard in ("It was France.", "The France.", "in Paris", "and this is Paris"))
    assert not any(is_echo(heard, saying) for heard in ("Is it in France?", "Not France.", "It was Germany.", "Stop it.", "What was that?", "It was.", "Wait, France or Spain?", ""))

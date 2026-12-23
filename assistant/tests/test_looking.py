import pytest

from jarvis_windows.looking import wanted


def plain(text):  # as in desktop.plain, which needs the sound libraries
    import re
    return " ".join(re.sub(r"[^\w ]", "", text).casefold().split())


@pytest.mark.parametrize("said,source,alone", [
    ("Watch my screen.", "screen", True), ("Hey Jarvis, can you see my screen?", "screen", True), ("I want you to constantly see my screen live.", "screen", True),
    ("Look at my primary screen", "primary", True), ("It's the primary screen.", "primary", True), ("Watch my main monitor", "primary", True),
    ("Go to the secondary screen", "secondary", True), ("No, the second screen", "secondary", True), ("Switch over to my other monitor please", "secondary", True), ("Hey, it's a secondary screen", "secondary", True),
    ("Keep an eye on my screen while I work", "screen", True), ("The secondary one", "", False),
    ("Turn on my webcam", "camera", True), ("Open the camera", "camera", True), ("Turn my webcam on", "camera", True), ("Look at me", "camera", True), ("Watch me through the webcam live", "camera", True),
    ("Turn off the live view", "off", True), ("Stop the live feed", "off", True), ("Stop watching", "off", True), ("Okay, stop looking at my screen now", "off", True), ("Don't watch my screen", "off", True), ("Turn the webcam off", "off", True), ("Close the camera please", "off", True),
    ("Look at my screen and tell me what this pattern is", "screen", False), ("What do you think of the candles on my second screen?", "secondary", False), ("What's on my screen?", "screen", False),
    ("Can you see what I'm doing right now?", "screen", False), ("What am I doing?", "screen", False), ("How's my outfit?", "camera", False), ("How do I look?", "camera", False), ("What am I holding?", "camera", False), ("Can you see me?", "camera", True),
    # not about his eyes
    ("I can't see my screen", "", False), ("Yesterday I was watching the display of fireworks", "", False), ("What screen should I buy?", "", False), ("I don't see anything on my screen", "", False),
    ("Turn off the screen", "", False), ("Watch the kettle", "", False), ("Send Ali the camera settings", "", False), ("What time is it?", "", False), ("Stop the music", "", False), ("Can you see if it rains tomorrow?", "", False),
])
def test_when_to_look(said, source, alone):
    assert wanted(plain(said)) == (source, alone)


def test_the_other_one_only_means_a_screen_while_watching():
    assert wanted("the second one") == ("", False) and wanted("no the second one", True) == ("secondary", True)

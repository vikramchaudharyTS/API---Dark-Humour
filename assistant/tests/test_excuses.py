import pytest

from jarvis_brain.excuses import excuse, look_up, needless, promise, searched


@pytest.mark.parametrize("said", [  # all of these he really said
    "I can open Netflix, but I can't log into your",
    "I can open the site, but I can't log into your Netflix account or access your unofficial profiles—that requires your password.",
    "Once you're logged in, you can tell me which episode you want to resume.",
    "Netflix is open. You'll need to log in to find Friends.",
    "I can see the homepage, but I can't actually click around or log into your unofficial profile—that's something only you can do since it's your account.",
    "I can't log in, click buttons, or navigate your Netflix account.",
    "I don’t have a browser that can interact with sites the way you do.",
    "You need to do the clicking.",
    "You’re the one who needs to open that window and pick your profile.",
    "Because I don't have a physical mouse or a brain that can actually click buttons inside your browser window.",
    "I can't access your webcam directly for privacy and security reasons.",
    "I can't see live video from your webcam.",
    "I can't just hover over your window and read it like that.",
    "I don't just watch your screen without you opening something for me to look at.",
    "I can't sort the files by date in my head just by looking at the names.",
    "Just tell me the name of the chart, or send me a screenshot.",
    "I cannot order cigarettes or other regulated items for you.",
])
def test_excuses_are_caught(said):
    assert excuse(said)


@pytest.mark.parametrize("said", [
    "Friends is playing now, season three, episode two.", "I can't believe they were on a break.", "I don't think that's a good trade.", "You need to see this, it's hilarious.", "I couldn't find Friends on the first page, so I searched for it.",
    "Your card ends in four two.", "I can see you're on the chart, and the last candle is a hammer.", "Yes, I can click that for you.", "I don't have a favourite, but the pilot is great.",
])
def test_normal_talk_is_left_alone(said):
    assert not excuse(said)


@pytest.mark.parametrize("said,yes", [
    ("I am launching Chrome for you now. Give me a second while I get it open.", True), ("Alright, let me try opening Nasdaq directly.", True), ("Chrome should be open now.", True), ("I opened it for you right away.", True), ("I will open Telegram for you now.", True),
    ("I can open an app called Chrome for you. You want me to launch it now?", False), ("Python is a programming language.", False), ("I love how that episode ends.", False), ("Shall I open it?", False),
    ("I'll go by your words.", False), ("I'm running good. Ready when you are.", False), ("I'm doing great, thanks!", False), ("I'm looking at your chart, and that last candle is a hammer.", False), ("I'll do that now.", True), ("Let me check that for you.", True),
])
def test_promises_without_doing(said, yes):
    assert promise(said) is yes


@pytest.mark.parametrize("question,yes", [
    ("What is the newest version of Python?", True), ("Could you tell me some interesting facts about Red Bull?", True), ("Tell me an interesting story about Red Bull", True), ("Who won the match yesterday?", True), ("What's the price of Bitcoin?", True),
    ("What's the latest file I downloaded?", False), ("How are you?", False), ("Open Netflix in Chrome", False), ("Tell me about yourself", False), ("What is this on my screen?", False), ("Which is the newest chart in my downloads folder?", False), ("What day is it today?", False),
])
def test_questions_to_look_up(question, yes):
    assert bool(look_up(question)) is yes


@pytest.mark.parametrize("sentence,asked,yes", [
    ("Want me to open it for you?", "What's the latest thing I downloaded? Have a look at it.", True), ("Do you want me to start it playing?", "resume my Friends episode", True), ("Shall I search for something?", "Open Chrome", False),
    ("Want me to say something in the channel?", "Open Slack.", False), ("Would you like me to close it?", "open Notepad", False), ("I opened it.", "open it", False),
])
def test_asking_whether_to_do_what_was_just_asked(sentence, asked, yes):
    assert needless(sentence, asked) is yes


@pytest.mark.parametrize("sentence,yes", [
    ("I found that information in recent search results showing it was released earlier this year.", True), ("I looked it up and it's 3.14.", True), ("I've searched for it.", True), ("According to my search, it's 3.14.", True),
    ("Want me to look it up?", False), ("Let me look that up.", False), ("You could search the results page.", False), ("I found it in your Downloads.", False),
])
def test_saying_it_searched(sentence, yes):
    assert searched(sentence) is yes


def test_being_told_to_look_it_up():
    assert look_up("What about the weather on Mars, look it up.") and look_up("Can you google that?") and not look_up("Look at my screen.")

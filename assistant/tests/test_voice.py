import pytest

from jarvis_voice.__main__ import BLOCK, heard_command, utterances

np = pytest.importorskip("numpy")


@pytest.mark.parametrize("heard,command", [
    ("Jarvis, what's new?", "what's new?"), ("Hey Jarvis. Stop!", "Stop!"), ("jarvis", ""), ("Tell jarvis hello", None), ("Jarvison is here", None), ("", None),
])
def test_wake_word(heard, command):
    assert heard_command(heard, "Jarvis") == command


def test_phrases_are_cut_at_silence():
    quiet, loud = np.full(BLOCK, 0.001), np.full(BLOCK, 0.2)
    found = list(utterances([quiet] * 50 + [loud] * 60 + [quiet] * 40 + [loud] * 5 + [quiet] * 40 + [loud] * 60 + [quiet] * 40))
    assert len(found) == 2  # the 0.15 s click is ignored

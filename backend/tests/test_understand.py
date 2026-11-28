import pytest

from coursemate import config
from coursemate.rag.understand import parse


@pytest.mark.parametrize("text, kind, topic, count", [
    # Real messages from the app
    ("can you please generate 5 slides  about AI security?", "topic_set", "AI security", 5),
    ("generate flashcards for the 2 files", "file_set", "", None),
    ("generate flashcards", "file_set", "", None),
    ("History of AI", "question", "History of AI", None),
    ("what is probability?", "question", "what is probability?", None),
    # Counts, in digits and words
    ("make 3 flashcards on A* search", "topic_set", "A* search", 3),
    ("give me ten questions about Markov decision processes", "topic_set", "Markov decision processes", 10),
    ("Create a few cards about heuristics", "topic_set", "heuristics", 3),
    ("I want 4 short study cards covering Bayes' rule", "topic_set", "Bayes' rule", 4),
    # Topic markers that are not 'about'
    ("give me a set of flashcards for the history of AI", "topic_set", "history of AI", None),
    ("make flashcards from lecture 3", "topic_set", "lecture 3", None),
    ("A* search flashcards please", "topic_set", "A* search", None),
    # Whole-file requests
    ("quiz me", "file_set", "", None),
    ("make 6 flashcards from these files", "file_set", "", 6),
    ("turn the attached documents into flashcards", "file_set", "", None),
    ("study these files", "file_set", "", None),
])
def test_parse(text, kind, topic, count):
    request = parse(text)
    assert (request.kind, request.topic, request.count) == (kind, topic, count)


@pytest.mark.parametrize("text", ["What is A* search?", "Are flashcards a good way to study?",
                                  "How many questions are on the exam?", "Explain slide 4"])
def test_ordinary_questions_are_not_card_requests(text):
    assert parse(text).kind == "question"


@pytest.mark.parametrize("text", ["what can you do?", "Hi", "thanks!", "help",
                                  "How does this work?", "who are you"])
def test_help(text):
    assert parse(text).kind == "help"


def test_more_continues_the_previous_request():
    request = parse("give me 3 more")
    assert (request.kind, request.count, request.more) == ("file_set", 3, True)
    continued = parse("5 more flashcards about it")          # main.py reuses the last topic
    assert (continued.kind, continued.count, continued.more) == ("file_set", 5, True)
    assert parse("more please").more
    assert parse("5 more flashcards about heuristics").topic == "heuristics"


def test_counts_are_capped():
    request = parse("generate 40 flashcards about search")
    assert request.count == config.MAX_REQUESTED_CARDS and request.clamped_from == 40

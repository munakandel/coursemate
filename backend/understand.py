"""
Work out what the student is asking for before anything is searched.

    "What is A* search?"                         -> question   topic "What is A* search?"
    "can you please generate 5 slides about AI security?"
                                                 -> topic_set  topic "AI security", count 5
    "make flashcards for the 2 files"            -> file_set   (sample every attached file)
    "give me 3 more"                             -> file_set   more=True (main.py reuses the
                                                                previous topic if there was one)
    "what can you do?"                           -> help

Deterministic (no LLM call), so it is instant and easy to test. Searching for the
whole sentence "can you please generate 5 slides about AI security" would dilute the
topic with instruction words; searching for "AI security" does not.
"""
import re
from dataclasses import dataclass
from typing import Optional

import config

_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                 "eight": 8, "nine": 9, "ten": 10, "a couple of": 2, "a few": 3, "a dozen": 12}
_NOUN = r"(?:flash\s*-?\s*cards?|study\s+cards?|cards?|slides?|questions?|q\s*[&/]\s*as?|quiz(?:zes)?|items?)"
_ADJ = r"(?:(?:more|new|other|different|extra|additional|short|good|quick|simple|hard|easy|study|practice|review)\s+)*"
_COUNT = re.compile(
    r"\b(\d{1,3}|" + "|".join(sorted(_NUMBER_WORDS, key=len, reverse=True)) + r")\s+" + _ADJ + _NOUN + r"\b", re.I)
_SET_NOUN = re.compile(r"\b(?:flash\s*-?\s*cards?|study\s+cards?|cards|slides|quiz(?:zes)?|q\s*[&/]\s*as)\b", re.I)
_CREATE = re.compile(r"\b(?:generate|create|make|build|give|prepare|produce|turn|convert|write|"
                     r"want|need|get|send|show|do)\b", re.I)
_QUIZ_ME = re.compile(r"\b(?:quiz me|test me|drill me|study (?:these|the|this|my) (?:files?|documents?|material))\b", re.I)
_MORE = re.compile(r"\b(?:more|another|again|additional|extra)\b", re.I)
# "about X" is a clear topic marker; "for/from/of/in X" only counts after the card noun
# ("a set OF flashcards FOR the history of AI" -> "the history of AI").
_STRONG_PREP = re.compile(r"\b(?:about|on|regarding|covering|concerning|related to|relating to)\s+(.+)$", re.I)
_WEAK_PREP = re.compile(r"\b(?:for|from|of|in|with)\s+(.+)$", re.I)
_FILE_REFERENCE = re.compile(
    r"^(?:the|these|those|this|my|our|all|both|each|every|whole|entire|attached|uploaded|\d+|two|three|\s)*"
    r"(?:files?|documents?|docs?|pdfs?|slides?|lectures?|decks?|material|materials|content|sources?|"
    r"it|them|everything|all of (?:it|them))\W*$", re.I)
_FILLER = re.compile(          # (?!\*) keeps the "A" of "A*"
    r"\b(?:can|could|would|will|you|u|please|pls|kindly|i|me|us|we|want|need|would like|like|"
    r"to|some|a|an|the|set|of|more|another|new|just|now|also|for|from|into|in|on|about|"
    r"with|quick|few|couple|please)\b(?!\*)", re.I)
# "give me 3 more", "more please", "5 more": continue the previous request.
_MORE_REQUEST = re.compile(r"^\W*(?:(?:can|could) you\s+|please\s+)*(?:give|make|generate|create|"
                           r"show|send|get)?\s*(?:me\s+|us\s+)?(\d{1,3}|a few|some)?\s*more\b", re.I)
_QUESTION_START = re.compile(r"^\W*(?:what|which|who|whom|whose|when|where|why|how|is|are|was|"
                             r"were|do|does|did|can|could|should|would|will|explain|define|describe|tell)\b", re.I)
_HELP = re.compile(
    r"^\W*(?:hi|hello|hey|thanks?(?: you)?|thank you|ok(?:ay)?|help|what can you do|what do you do|"
    r"how (?:do|does) (?:this|it|you) work|who are you|what are you|what is this|how do i use (?:this|you))"
    r"\W*$|\bwhat can you do\b|\bhow (?:do|does) this (?:app )?work\b", re.I)


@dataclass
class Request:
    kind: str                       # "question" | "topic_set" | "file_set" | "help"
    text: str                       # what the student typed
    topic: str = ""                 # what to search for (the question itself for kind=question)
    count: Optional[int] = None     # cards asked for, clamped to MAX_REQUESTED_CARDS
    more: bool = False              # "give me 3 more": continue the previous request
    clamped_from: Optional[int] = None   # the number asked for when it exceeded the cap

    @property
    def is_set(self):
        return self.kind in ("topic_set", "file_set")


def _count(text):
    m = _COUNT.search(text)
    if not m:
        return None
    raw = m.group(1).lower()
    return int(raw) if raw.isdigit() else _NUMBER_WORDS[raw]


def _topic_after_noun(text):
    """The phrase after the first topic preposition that follows the card noun."""
    anchors = [m.end() for m in (_COUNT.search(text), _SET_NOUN.search(text), _QUIZ_ME.search(text)) if m]
    anchor = min(anchors) if anchors else 0
    for pattern, start in ((_STRONG_PREP, anchor), (_WEAK_PREP, anchor), (_STRONG_PREP, 0)):
        m = pattern.search(text, start)
        if m:
            return m.group(1)
    return ""


def _clean_topic(topic):
    topic = re.sub(r"^(?:(?:the|a|an|my|our)\s+)+", "", topic.strip(), flags=re.I)
    topic = re.sub(r"^(?:topic|subject|idea|concept)s?\s+(?:of\s+)?", "", topic, flags=re.I)
    topic = re.sub(r"\s*\b(?:please|pls|thanks?|thank you)\b\s*", " ", topic, flags=re.I)
    return topic.strip(" \t?.!,:;\"'").strip()


def _residual(text):
    """What is left after removing the instruction words: the topic, if any."""
    text = _COUNT.sub(" ", text)
    text = _QUIZ_ME.sub(" ", text)
    for pattern in (_SET_NOUN, _CREATE, _FILLER):
        text = pattern.sub(" ", text)
    text = re.sub(r"\b(?:questions?|items?)\b", " ", text, flags=re.I)
    return " ".join(text.split()).strip(" ?.!,:;")


def parse(text):
    text = " ".join((text or "").split())
    if not text:
        return Request("question", text)
    if _HELP.search(text):
        return Request("help", text)

    count = _count(text)
    more_request = _MORE_REQUEST.match(text)
    if count is None and more_request and more_request.group(1):
        raw = more_request.group(1).lower()
        count = int(raw) if raw.isdigit() else _NUMBER_WORDS.get(raw)
    # A card noun with a verb ("make flashcards"), or a bare noun phrase that is not
    # phrased as a question ("A* search flashcards please").
    noun_request = bool(_SET_NOUN.search(text)) and (
        bool(_CREATE.search(text)) or not (_QUESTION_START.match(text) or "?" in text))
    is_set = bool(_QUIZ_ME.search(text) or count is not None or more_request or noun_request)
    if not is_set:
        return Request("question", text, topic=text)

    clamped_from = None
    if count is not None and count > config.MAX_REQUESTED_CARDS:
        clamped_from, count = count, config.MAX_REQUESTED_CARDS
    if count is not None:
        count = max(1, count)
    more = bool(_MORE.search(text))

    topic = _clean_topic(_topic_after_noun(text))
    names_files = bool(topic) and bool(_FILE_REFERENCE.match(topic))   # "for the 2 files"
    if names_files:
        topic = ""
    elif not topic:
        topic = _clean_topic(_residual(text))       # "A* flashcards please" -> "A*"
        if re.fullmatch(r"\d+|" + "|".join(_NUMBER_WORDS), topic, re.I):
            topic = ""                              # only the count was left: "give me 3 more"
        elif topic and _FILE_REFERENCE.match(topic):
            topic = ""                              # "turn the attached documents into ..."
    if more and topic.lower() in ("it", "this", "that", "them", "these", "those"):
        topic = ""                                  # "5 more about it": continue the last topic
    kind = "topic_set" if topic else "file_set"
    return Request(kind, text, topic=topic, count=count, more=more, clamped_from=clamped_from)

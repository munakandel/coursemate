"""Recognize requests that operate on attached course files as a whole."""
import re


_FLASHCARD_NOUN = re.compile(r"\b(flash\s*cards?|study\s*cards?|question[- ]answer\s*cards?)\b", re.I)
_CREATE_VERB = re.compile(r"\b(generate|create|make|build|give|prepare|produce|turn|convert)\b", re.I)
_DIRECT_PHRASE = re.compile(r"\b(quiz me|make me a quiz|study (?:these|the) files?)\b", re.I)


def is_broad_flashcard_request(text):
    """True for commands to generate a study set, not questions about flashcards."""
    value = (text or "").strip()
    return bool(_DIRECT_PHRASE.search(value) or
                (_FLASHCARD_NOUN.search(value) and _CREATE_VERB.search(value)))


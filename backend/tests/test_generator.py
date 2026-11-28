import pytest

import config
import generator

HITS = [
    {"source": "Lecture.pdf, page 1", "text": "a", "file_id": "f1", "source_url": None},
    {"source": "Lecture.pdf, page 12", "text": "b", "file_id": "f1", "source_url": None},
    {"source": "Notes.pptx, slide 3", "text": "c", "file_id": "f2", "source_url": "https://x.test"},
]


def card(source, front="What is A*?", back="A best-first search using f = g + h."):
    return {"front": front, "back": back, "source": source}


@pytest.mark.parametrize("cited, expected", [
    (2, "Lecture.pdf, page 12"),
    ("[3]", "Notes.pptx, slide 3"),
    ("1", "Lecture.pdf, page 1"),
    ("lecture.pdf,   PAGE 12", "Lecture.pdf, page 12"),       # exact label, case/space-insensitive
])
def test_resolve_source_accepts_numbers_and_exact_labels(cited, expected):
    assert generator.resolve_source(cited, HITS)["source"] == expected


@pytest.mark.parametrize("cited", [0, 4, True, "Lecture.pdf, page 3", "page 1", "", None])
def test_resolve_source_rejects_anything_not_retrieved(cited):
    assert generator.resolve_source(cited, HITS) is None


def test_unretrieved_page_is_not_remapped_by_substring():
    # Regression: "page 12" used to be accepted for a retrieved "page 1" (and vice versa).
    hits = [HITS[0]]
    assert generator.resolve_source("Lecture.pdf, page 12", hits) is None


def test_validate_keeps_good_cards_and_fills_source_from_the_hit():
    result = generator.validate({"answerable": True, "cards": [card(3)]}, HITS)
    assert result["answerable"]
    assert result["cards"] == [{"front": "What is A*?", "back": "A best-first search using f = g + h.",
                                "source": "Notes.pptx, slide 3", "source_url": "https://x.test"}]


def test_validate_drops_invented_sources_duplicates_and_bare_yes_no():
    data = {"answerable": True, "cards": [
        card(9),                                          # invented block
        card(1), card(2, front="what is a*"),             # same question twice
        card(1, front="Is A* optimal?", back="No"),       # teaches nothing
    ]}
    result = generator.validate(data, HITS)
    assert [c["source"] for c in result["cards"]] == ["Lecture.pdf, page 1"]


def test_validate_refusal_and_garbage():
    assert generator.validate({"answerable": False}, HITS) == {"answerable": False}
    assert generator.validate({"answerable": True, "cards": "oops"}, HITS) is None
    assert generator.validate(None, HITS) is None


def test_study_set_must_cover_every_file():
    only_f1 = {"answerable": True, "cards": [card(1), card(2, front="Another?")]}
    assert generator.validate(only_f1, HITS, require_file_coverage=True) is None
    both = {"answerable": True, "cards": [card(1), card(3, front="Another?")]}
    assert generator.validate(both, HITS, require_file_coverage=True)["answerable"]


def test_trim_answer_cuts_at_a_sentence_when_possible():
    text = "First sentence here. " * 10
    trimmed = generator.trim_answer(text, max_words=8)
    assert trimmed == "First sentence here. First sentence here."
    assert generator.trim_answer("word " * 30, max_words=5) == "word word word word word…"
    assert generator.trim_answer("Short answer.", max_words=5) == "Short answer."


def test_parse_json_tolerates_text_around_the_object():
    assert generator.parse_json('Sure! {"answerable": false} Hope it helps') == {"answerable": False}
    assert generator.parse_json("no json here") is None


@pytest.mark.parametrize("question, previous, expected", [
    ("Is it optimal?", ["What is A*?"], True),
    ("What about DFS?", ["What is BFS?"], True),
    ("And BFS?", ["What is DFS?"], True),                       # very short follow-up
    ("What is depth-first search?", ["What is BFS?"], False),   # standalone
    ("Is it optimal?", [], False),                              # nothing to refer back to
])
def test_needs_rewrite(question, previous, expected):
    assert generator.needs_rewrite(question, previous) is expected


def test_standalone_question_falls_back_when_the_model_is_down(monkeypatch):
    def down(*_args, **_kwargs):
        raise generator.GenerationError("refused")
    monkeypatch.setattr(generator, "_chat", down)
    assert generator.standalone_question("Is it optimal?", ["What is A*?"]) == "Is it optimal?"


def test_generate_cards_raises_generation_error_when_ollama_is_unreachable(monkeypatch):
    def refuse(**_kwargs):
        raise ConnectionError("connection refused")
    monkeypatch.setattr(generator.ollama, "chat", refuse)
    with pytest.raises(generator.GenerationError):
        generator.generate_cards("What is A*?", HITS)


def test_prompt_numbers_the_evidence_blocks():
    prompt = generator.build_prompt("What is A*?", HITS, history=["What is BFS?"])
    assert "[1] (from Lecture.pdf, page 1)" in prompt
    assert "[3] (from Notes.pptx, slide 3)" in prompt
    assert "- What is BFS?" in prompt
    assert f"{config.MIN_CARDS} to {config.MAX_CARDS}" in prompt

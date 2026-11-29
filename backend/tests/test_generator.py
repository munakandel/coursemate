import pytest

from coursemate import config
from coursemate.llm import cards, generator

HITS = [
    {"source": "Lecture.pdf, page 1", "text": "a", "file_id": "f1", "source_url": None},
    {"source": "Lecture.pdf, page 12", "text": "b", "file_id": "f1", "source_url": None},
    {"source": "Notes.pptx, slide 3", "text": "c", "file_id": "f2", "source_url": "https://x.test"},
]


def card(source, front="What is A*?", back=None):
    back = back or "It says " + " ".join(reversed(front.rstrip("?").split())) + " clearly."
    return {"front": front, "back": back, "source": source}


@pytest.mark.parametrize("cited, expected", [
    (2, "Lecture.pdf, page 12"),
    ("[3]", "Notes.pptx, slide 3"),
    ("1", "Lecture.pdf, page 1"),
    ("lecture.pdf,   PAGE 12", "Lecture.pdf, page 12"),       # exact label, case/space-insensitive
])
def test_resolve_source_accepts_numbers_and_exact_labels(cited, expected):
    assert cards.resolve_source(cited, HITS)["source"] == expected


@pytest.mark.parametrize("cited", [0, 4, True, "Lecture.pdf, page 3", "page 1", "", None])
def test_resolve_source_rejects_anything_not_retrieved(cited):
    assert cards.resolve_source(cited, HITS) is None


def test_unretrieved_page_is_not_remapped_by_substring():
    # Regression: "page 12" used to be accepted for a retrieved "page 1" (and vice versa).
    hits = [HITS[0]]
    assert cards.resolve_source("Lecture.pdf, page 12", hits) is None


def test_validate_keeps_good_cards_and_fills_source_from_the_hit():
    result = cards.validate({"answerable": True, "cards": [card(3)]}, HITS)
    assert result["answerable"]
    assert result["cards"] == [{"front": "What is A*?", "back": "It says A* is What clearly.",
                                "source": "Notes.pptx, slide 3", "sources": ["Notes.pptx, slide 3"],
                                "source_url": "https://x.test"}]


def test_validate_drops_invented_sources_duplicates_and_bare_yes_no():
    data = {"answerable": True, "cards": [
        card(9),                                          # invented block
        card(1), card(2, front="what is a*"),             # same question twice
        card(1, front="Is A* optimal?", back="No"),       # teaches nothing
    ]}
    result = cards.validate(data, HITS)
    assert [c["source"] for c in result["cards"]] == ["Lecture.pdf, page 1"]


def test_validate_refusal_and_garbage():
    assert cards.validate({"answerable": False}, HITS) == {"answerable": False}
    assert cards.validate({"answerable": True, "cards": "oops"}, HITS) is None
    assert cards.validate(None, HITS) is None


def test_study_set_must_cover_every_file():
    only_f1 = {"answerable": True, "cards": [card(1), card(2, front="Another?")]}
    assert cards.validate(only_f1, HITS, require_file_coverage=True) is None
    both = {"answerable": True, "cards": [card(1), card(3, front="Another?")]}
    assert cards.validate(both, HITS, require_file_coverage=True)["answerable"]


def test_trim_answer_cuts_at_a_sentence_when_possible():
    text = "First sentence here. " * 10
    trimmed = cards.trim_answer(text, max_words=8)
    assert trimmed == "First sentence here. First sentence here."
    assert cards.trim_answer("word " * 30, max_words=5) == "word word word word word…"
    assert cards.trim_answer("Short answer.", max_words=5) == "Short answer."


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


def test_short_but_real_answers_are_kept():
    data = {"answerable": True, "cards": [card(1, front="What field studies this?", back="Security analytics"),
                                          card(2, front="Is it optimal?", back="Yes.")]}
    assert [c["back"] for c in cards.validate(data, HITS)["cards"]] == ["Security analytics"]


def test_a_rephrased_question_with_the_same_answer_is_a_repeat():
    existing = [{"front": "What is the main goal of UEBA?",
                 "back": "To better protect enterprises from complex cybersecurity threats."}]
    data = {"answerable": True, "cards": [
        card(1, front="What role does UEBA play for enterprises?",
             back="to better protect enterprises from today's complex cybersecurity threats."),
        card(2, front="What does predictive analytics find?", back="Where threats are likely to appear next.")]}
    result = cards.validate(data, HITS, avoid=existing)
    assert [c["front"] for c in result["cards"]] == ["What does predictive analytics find?"]


def test_prompt_never_lists_existing_cards():
    prompt = generator.build_prompt("q", HITS, mode="topic_set", count=3, topic="A*")
    assert "Create exactly 3 flashcards." in prompt and "Topic: A*" in prompt
    assert "already" not in prompt.lower()


def test_an_answer_that_repeats_the_question_is_dropped():
    # Seen from llama3.1:8b: the "answer" was the question again.
    q = "What happens to a path p from a start node if cost(p) + h(p) < c?"
    data = {"answerable": True, "cards": [card(1, front=q, back=q),
                                          card(2, front="Is A* optimal?",
                                               back="Yes, when the heuristic is admissible.")]}
    assert [c["front"] for c in cards.validate(data, HITS)["cards"]] == ["Is A* optimal?"]


def test_coverage_survives_cutting_the_set_to_the_requested_size():
    # Regression: [f1, f1, f2] passed the coverage check, then [:2] dropped file f2.
    data = {"answerable": True, "cards": [card(1), card(2, front="Another?"),
                                          card(3, front="Third one?")]}
    result = cards.validate(data, HITS, require_file_coverage=True, limit=2)
    assert [c["source"] for c in result["cards"]] == ["Lecture.pdf, page 1", "Notes.pptx, slide 3"]


def test_coverage_is_not_required_when_fewer_cards_than_files_are_asked_for():
    data = {"answerable": True, "cards": [card(1), card(3, front="Another?")]}
    result = cards.validate(data, HITS, require_file_coverage=True, limit=1)
    assert [c["source"] for c in result["cards"]] == ["Lecture.pdf, page 1"]


def test_a_card_can_cite_every_block_it_combines():
    data = {"answerable": True, "cards": [
        {"front": "How do A and B differ?", "back": "A ranks by cost while B adds an estimate.",
         "sources": [1, 3, 9, 1]},                       # 9 was never retrieved; 1 is repeated
    ]}
    card = cards.validate(data, HITS)["cards"][0]
    assert card["sources"] == ["Lecture.pdf, page 1", "Notes.pptx, slide 3"]
    assert card["source"] == "Lecture.pdf, page 1; Notes.pptx, slide 3"
    assert card["source_url"] == "https://x.test"           # the first cited block with a link


def test_a_card_citing_only_unretrieved_blocks_is_dropped():
    data = {"answerable": True, "cards": [{"front": "What is A*?", "back": "A search method.", "sources": [7, 8]}]}
    assert cards.validate(data, HITS) is None


def test_one_card_citing_both_files_covers_both():
    data = {"answerable": True, "cards": [
        {"front": "How do the two files relate?", "back": "The notes extend the lecture's method.", "sources": [1, 3]},
    ]}
    assert cards.validate(data, HITS, require_file_coverage=True)["answerable"]


def test_prompt_asks_for_every_cited_block():
    prompt = generator.build_prompt("How does A* relate to BFS?", HITS)
    assert '"sources": [1]' in prompt and "[1, 3]" in prompt
    assert generator.CARD_SCHEMA["properties"]["cards"]["items"]["required"] == ["front", "back", "sources"]


def test_render_citations_renumbers_in_order_of_first_use():
    text, sources = generator.render_citations(
        "Lowest-cost-first ranks by cost [3]. A* adds h [1, 3]. Unknown block [7].", HITS)
    assert text == "Lowest-cost-first ranks by cost [1]. A* adds h [1, 2]. Unknown block."
    assert sources == ["Notes.pptx, slide 3", "Lecture.pdf, page 1"]


def test_cards_prompt_carries_the_explanation_only_when_given():
    with_it = generator.build_prompt("Why?", HITS, explanation="Because [1].")
    assert "An explanation of the answer" in with_it and "Because [1]." in with_it
    assert "An explanation of the answer" not in generator.build_prompt("Why?", HITS)


def checked_card(front, *sources):
    return {"front": front, "back": f"{front} answered.", "source": "; ".join(sources),
            "sources": list(sources), "source_url": None}


def test_support_check_drops_unsupported_cards_and_explanation(monkeypatch):
    seen = []

    def judge(prompt, **options):
        seen.append(prompt)
        return '{"verdicts": [{"item": 1, "supported": true}, {"item": 2, "supported": false}, ' \
               '{"item": 3, "supported": false}]}'
    monkeypatch.setattr(generator, "_chat", judge)
    good = checked_card("Good?", "Lecture.pdf, page 1")
    bad = checked_card("Bad?", "Notes.pptx, slide 3")
    kept, explanation = generator.check_support([good, bad], HITS, explanation="It says so [2].", model="m")
    assert kept == [good] and explanation is None
    # Each item is shown with the text of the blocks it cites (explanation: block 2 = "b").
    assert "Item 2\nFlashcard. Question: Bad?" in seen[0] and "(Notes.pptx, slide 3) c" in seen[0]
    assert "Item 3\nExplanation: It says so ." in seen[0] and "(Lecture.pdf, page 12) b" in seen[0]


def test_a_failed_support_check_keeps_everything(monkeypatch):
    monkeypatch.setattr(generator, "_chat", lambda *a, **k: "not json")
    cards_in = [checked_card("Q?", "Lecture.pdf, page 1")]
    assert generator.check_support(cards_in, HITS, explanation="E [1].") == (cards_in, "E [1].")

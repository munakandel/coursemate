import config
import ingest


def test_split_words_keeps_short_text_whole():
    assert ingest.split_words("one two three", size=5, overlap=1) == ["one two three"]


def test_split_words_overlaps_and_covers_everything():
    words = [f"w{i}" for i in range(25)]
    chunks = ingest.split_words(" ".join(words), size=10, overlap=3)
    assert [len(c.split()) for c in chunks] == [10, 10, 10, 4]
    assert chunks[1].split()[:3] == chunks[0].split()[-3:]          # 3 shared words
    assert chunks[-1].split()[-1] == "w24"                          # nothing dropped


def test_clean_text_normalizes_math_lookalikes():
    # PDFs typeset A* with U+2217 and no space: students type "A*".
    assert ingest.clean_text("A∗search finds f′(n)") == "A* search finds f'(n)"


def test_clean_text_rejoins_hyphenated_words_and_blank_lines():
    assert ingest.clean_text("heur-\nistic\n\n\nsearch") == "heuristic\nsearch"


def test_remove_repeated_lines_drops_headers_and_page_numbers():
    topics = ["search", "heuristics", "games", "logic", "probability", "learning"]
    items = [{"text": f"CS 101 Lecture Notes\nPage {i}\nThis page is about {t}\n{i}"}
             for i, t in enumerate(topics)]
    cleaned = ingest.remove_repeated_lines(items)
    assert [it["text"] for it in cleaned] == [f"This page is about {t}" for t in topics]


def test_asks_only_flags_exercise_slides():
    slide = ("Complexity of A* Search\nDoes A* find the path with fewest arcs?\n"
             "Does A* find the least-cost path?\nWhat happens on infinite graphs?")
    assert ingest.asks_only(slide)


def test_asks_only_ignores_slides_that_explain():
    slide = ("A* Search\nA* uses both path cost and heuristic values.\n"
             "f(p) = cost(p) + h(p).\nIs it optimal? Yes, if h is admissible.")
    assert not ingest.asks_only(slide)
    assert not ingest.asks_only("What is search?")                   # title only


def test_chunks_from_items_labels_sources_and_skips_tiny_pages():
    items = [{"text": "Thank you!", "location": "slide 1", "num": 1},
             {"text": "word " * 20, "location": "slide 2", "num": 2}]
    chunks = ingest.chunks_from_items(items, "Lecture.pptx", source_url="https://x.test/l")
    assert len(chunks) == 1
    assert chunks[0]["source"] == "Lecture.pptx, slide 2"
    assert chunks[0]["source_url"] == "https://x.test/l"


def test_long_pages_are_split_to_fit_the_embedding_window():
    items = [{"text": "token " * (config.CHUNK_WORDS * 3), "location": "page 1", "num": 1}]
    chunks = ingest.chunks_from_items(items, "Book.pdf")
    assert len(chunks) > 1
    assert all(len(c["text"].split()) <= config.CHUNK_WORDS for c in chunks)

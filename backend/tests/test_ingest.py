from coursemate import config
from coursemate.rag import ingest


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


VOCAB = {"artificial", "effective", "flying", "first", "field", "official", "offer", "of", "for"}


def test_repair_ligatures_restores_dropped_fi_ff_fl():
    items = [{"text": "Artifcial intelligence is efective.\nFying cars, frst feld, ofcial ofer."}]
    ingest.repair_ligatures(items, vocab=VOCAB)
    assert items[0]["text"] == ("Artificial intelligence is effective.\n"
                                "Flying cars, first field, official offer.")


def test_repair_ligatures_leaves_known_words_and_isolated_oddities_alone():
    items = [{"text": "Hofman wrote of the frst idea for us."}]       # one broken word only
    ingest.repair_ligatures(items, vocab=VOCAB)
    assert items[0]["text"] == "Hofman wrote of the frst idea for us."


def test_table_of_contents_pages_are_low_value():
    toc = ("Table of Contents\nPart 1: Machine vs Human Learning 1\n"
           "Part 2: The Neural Network 4\nPart 3: Security 9")
    assert ingest.is_table_of_contents(toc) and ingest.low_value(toc)
    dotted = "Intro .... 1\nSearch .... 5\nGames .... 12\nLogic .... 20"
    assert ingest.is_table_of_contents(dotted)
    prose = "A* search uses path cost.\nIt was published in 1968\nby Hart et al. in volume 4"
    assert not ingest.is_table_of_contents(prose)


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


def test_asks_only_counts_questions_wrapped_over_two_lines():
    # PDF text wraps long questions; each still counts as one question.
    slide = ("Complexity of Depth-first Search\nDoes depth-first search guarantee to find the path with fewest\n"
             "arcs?\nWhat happens on infinite graphs or on graphs with cycles if there is a\nsolution?")
    assert ingest.asks_only(slide)

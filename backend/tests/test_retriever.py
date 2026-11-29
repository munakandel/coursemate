from collections import Counter

from coursemate.rag import retriever


def hit(text, similarity, source="x"):
    return {"id": source, "text": text, "source": source, "similarity": similarity}


def test_tokenize_keeps_algorithm_names_and_drops_stopwords():
    assert retriever.tokenize("What is A* search in C++ and C#?") == ["a*", "search", "c++", "c#"]


def test_diversify_merges_slide_build_steps_keeping_the_fuller_one():
    step1 = hit("A* search algorithm mixes lowest cost first best first", 0.49, "page 28")
    step2 = hit("A* search algorithm mixes lowest cost first best first frontier priority queue", 0.48, "page 29")
    other = hit("Admissibility heuristic never overestimates remaining cost goal", 0.40, "page 37")
    kept = retriever.diversify([step1, step2, other], k=5)
    assert [h["source"] for h in kept] == ["page 29", "page 37"]   # fuller build, at the best rank
    assert kept[0]["similarity"] == 0.49                          # keeps the better score


def test_diversify_does_not_merge_chunks_with_too_few_words():
    short = hit("A* search", 0.5, "title")
    longer = hit("A* search uses path cost and heuristic values together", 0.4, "body")
    assert len(retriever.diversify([short, longer], k=5)) == 2


def test_diversify_stops_at_k():
    hits = [hit(f"unique topic number {i} alpha beta gamma delta", 0.5, str(i)) for i in range(10)]
    assert len(retriever.diversify(hits, k=3)) == 3


def test_relevance_uses_the_best_similarity_anywhere_in_the_list(monkeypatch):
    monkeypatch.setattr(retriever.config, "RELEVANCE_THRESHOLD", 0.35)
    # After rank fusion the most similar chunk need not be first.
    assert retriever.is_relevant([hit("a", 0.2), hit("b", 0.4)])
    assert not retriever.is_relevant([hit("a", 0.2), hit("b", None)])
    assert not retriever.is_relevant([])


def test_bm25_ranks_the_chunk_with_the_rare_exact_term_first(monkeypatch):
    docs = {
        "c1": "search algorithms explore a graph of states",
        "c2": "Q-learning updates Q values from rewards in reinforcement learning",
        "c3": "learning from data with supervised learning and labels",
    }
    rows = [(cid, doc, {"source": cid}, Counter(retriever.tokenize(doc)), len(retriever.tokenize(doc)))
            for cid, doc in docs.items()]
    monkeypatch.setattr(retriever, "_lexical_rows", lambda file_ids: rows)
    ranked = retriever.bm25_search("How does Q-learning work?", file_ids=["f"])
    assert ranked[0][0] == "c2"
    assert retriever.bm25_search("the and of", file_ids=["f"]) == []    # only stopwords


def test_stemming_matches_word_forms_but_keeps_short_and_symbolic_tokens():
    assert {retriever.stem(w) for w in ("security", "secure", "securing")} == {"secur"}
    assert retriever.stem("networks") == retriever.stem("network")
    assert [retriever.stem(w) for w in ("a*", "c++", "data", "ai")] == ["a*", "c++", "data", "ai"]


def test_focus_drops_pages_that_only_share_the_generic_word():
    hits = [hit("AI security analytics detect threats", 0.63, "p1"),
            hit("AI history began with Turing and Shannon", 0.47, "p8"),
            hit("security teams use behavioral analytics", 0.45, "p11"),
            hit("AI in the 1980s had winters", 0.44, "p8b")]
    assert [h["source"] for h in retriever.focus(hits, "AI security")] == ["p1"]
    # Asked for more evidence: add pages with the most specific word ("security"), not "AI".
    assert [h["source"] for h in retriever.focus(hits, "AI security", want=2)] == ["p1", "p11"]


def slide(file_id, num, words=10):
    return {"id": f"{file_id}_{num}", "file_id": file_id, "num": num, "source": f"{file_id} p{num}",
            "text": " ".join(["w"] * words), "low_value": False, "similarity": None}


def test_whole_files_are_sent_in_slide_order(monkeypatch):
    lectures = {"a": [slide("a", n) for n in (1, 2, 3)], "b": [slide("b", n) for n in (1, 2)]}
    monkeypatch.setattr(retriever, "file_slides", lambda file_id: lectures[file_id])
    hits = [slide("b", 2), slide("a", 3)]                        # b's slide ranked best
    got = retriever.expand_to_files(hits, max_files=3, word_budget=100)
    assert [s["source"] for s in got] == ["b p1", "b p2", "a p1", "a p2", "a p3"]


def test_a_file_too_long_sends_its_matched_slides_and_their_neighbours(monkeypatch):
    lectures = {"long": [slide("long", n) for n in range(1, 21)]}  # 200 words
    monkeypatch.setattr(retriever, "file_slides", lambda file_id: lectures[file_id])
    got = retriever.expand_to_files([slide("long", 10)], word_budget=100, neighbours=1)
    assert [s["num"] for s in got] == [9, 10, 11]


def test_the_budget_holds_and_other_files_fill_what_is_left(monkeypatch):
    lectures = {"a": [slide("a", n, words=30) for n in (1, 2)], "b": [slide("b", 1, words=30)]}
    monkeypatch.setattr(retriever, "file_slides", lambda file_id: lectures[file_id])
    hits = [slide("a", 1), slide("b", 1), slide("c", 7, words=5)]
    got = retriever.expand_to_files(hits, max_files=2, word_budget=70)
    # a (60 words) fits; b (30 more) would not, so its matched slide alone can't be added
    # either; c is past max_files and fills the remaining room as a plain hit.
    assert [s["source"] for s in got] == ["a p1", "a p2", "c p7"]
    assert sum(len(s["text"].split()) for s in got) <= 70

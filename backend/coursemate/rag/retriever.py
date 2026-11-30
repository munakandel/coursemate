"""
Stage 2-3: Embeddings, vector database and hybrid (vector + keyword) search.

Try retrieval from the command line after uploading files:
    python -m coursemate.rag.retriever "What is A* search?"   (from backend/)
"""
import math
import re
import sys
import threading
from collections import Counter

import chromadb
from sentence_transformers import SentenceTransformer

from coursemate import config
from coursemate.rag import ingest

_model = None
_collection = None
_init_lock = threading.Lock()   # two uploads at once must not open the model/DB twice
_lexical_cache = {}   # file_id -> [(chunk_id, doc, meta, Counter(tokens), length)]


def get_model():
    global _model
    with _init_lock:
        if _model is None:
            try:                        # normal case: no network call on every start
                _model = SentenceTransformer(config.EMBED_MODEL, local_files_only=True)
            except Exception:           # first run on this machine: download it once
                print(f"Downloading embedding model {config.EMBED_MODEL} (first run only)...")
                _model = SentenceTransformer(config.EMBED_MODEL)
    return _model


def embed(texts):
    """Embed passages (chunks) for storage."""
    return get_model().encode(texts, normalize_embeddings=True).tolist()


def embed_query(text):
    """Embed a search query. Some models (bge) expect an instruction prefix on queries."""
    return embed([config.EMBED_QUERY_PREFIX + text])[0]


def collection_name():
    """One collection per embedding model. Vectors from different models can have the
    same length (MiniLM and bge-small are both 384), so mixing them would not error;
    search would silently return nonsense. Switching models starts a fresh collection
    that services/reindex.py (or the startup check in main.py) fills."""
    slug = "".join(ch if ch.isalnum() else "_" for ch in config.EMBED_MODEL.split("/")[-1].lower())
    return f"{config.COLLECTION_NAME}__{slug}"


def get_collection():
    global _collection
    with _init_lock:
        if _collection is None:
            client = chromadb.PersistentClient(path=str(config.CHROMA_DIR))
            _collection = client.get_or_create_collection(
                collection_name(), metadata={"hnsw:space": "cosine", "embed_model": config.EMBED_MODEL})
    return _collection


def indexed_file_ids(file_ids):
    """Which of these files already have chunks in the current model's collection."""
    col = get_collection()
    return {fid for fid in file_ids if col.get(where={"file_id": fid}, limit=1, include=[])["ids"]}


def reset_collection():
    """Drop and recreate the chunk collection (used by services/reindex.py)."""
    global _collection
    client = chromadb.PersistentClient(path=str(config.CHROMA_DIR))
    try:
        client.delete_collection(collection_name())
    except Exception:           # collection did not exist yet
        pass
    _collection = None
    _lexical_cache.clear()
    return get_collection()


# ---------------------------------------------------------------- write
def _metadata(file_id, chunk):
    meta = {"file_id": file_id, "filename": chunk["filename"], "location": chunk["location"],
            "num": chunk["num"], "source": chunk["source"],
            "low_value": bool(chunk.get("low_value", False))}
    if chunk.get("source_url"):             # Chroma metadata values cannot be None
        meta["source_url"] = chunk["source_url"]
    return meta


def add_chunks(file_id, chunks):
    if not chunks:
        return 0
    get_collection().add(
        ids=[f"{file_id}_{i}" for i in range(len(chunks))],
        documents=[c["text"] for c in chunks],
        embeddings=embed([c["text"] for c in chunks]),
        metadatas=[_metadata(file_id, c) for c in chunks],
    )
    _lexical_cache.pop(file_id, None)
    return len(chunks)


def delete_file_chunks(file_id):
    get_collection().delete(where={"file_id": file_id})
    _lexical_cache.pop(file_id, None)


def _hit(chunk_id, doc, meta, similarity):
    return {"id": chunk_id, "text": doc, "source": meta["source"],
            "source_url": meta.get("source_url"), "file_id": meta["file_id"], "num": meta.get("num"),
            # Older indexes called the flag "asks_only". Re-checking the text applies
            # detector fixes to chunks indexed before them, without a reindex.
            "low_value": bool(meta.get("low_value", meta.get("asks_only", False)))
                         or ingest.low_value(doc),
            "similarity": similarity}


# ---------------------------------------------------------------- keyword search (BM25)
_TOKEN = re.compile(r"[a-z0-9]+(?:\*|\+\+|#)?")    # keeps "a*", "c++", "c#" intact
_STOPWORDS = set("""a an and are as at be by can do does for from has have how i in is it its
of on or that the their them then there these they this to was what when where which who
why will with you your about into than also more most such each other""".split())


# Longest first. Light stemming so "security", "secure" and "securing" match, and
# "networks" matches "network". Keyword-side only; embeddings handle meaning.
_SUFFIXES = ("izations", "ization", "ational", "fulness", "iveness", "ations", "ation", "ities",
             "ity", "ings", "ing", "ies", "ied", "ers", "er", "ed", "es", "ly", "s", "e")


def stem(token):
    if not token.isalpha() or len(token) <= 4:
        return token                                # "a*", "c++", "q", "data" stay as they are
    for suffix in _SUFFIXES:
        if token.endswith(suffix) and len(token) - len(suffix) >= 4:
            return token[:-len(suffix)]
    return token


def tokenize(text):
    return [stem(t) for t in _TOKEN.findall(text.lower()) if t not in _STOPWORDS]


def _rows(res):
    out = []
    for chunk_id, doc, meta in zip(res["ids"], res["documents"], res["metadatas"]):
        tokens = tokenize(doc)
        out.append((chunk_id, doc, meta, Counter(tokens), len(tokens)))
    return out


def _lexical_rows(file_ids):
    col = get_collection()
    if file_ids is None:                        # whole collection (CLI / threshold tuning)
        return _rows(col.get(include=["documents", "metadatas"]))
    rows = []
    for file_id in file_ids:
        if file_id not in _lexical_cache:       # a file's chunks never change once indexed
            _lexical_cache[file_id] = _rows(
                col.get(where={"file_id": file_id}, include=["documents", "metadatas"]))
        rows.extend(_lexical_cache[file_id])
    return rows


def bm25_search(question, file_ids=None, n=config.HYBRID_CANDIDATES, k1=1.5, b=0.75):
    """Rank chunks by Okapi BM25 keyword score. Returns [(chunk_id, doc, meta, score)]."""
    terms = set(tokenize(question))
    rows = _lexical_rows(file_ids)
    if not terms or not rows:
        return []
    avg_len = (sum(r[4] for r in rows) / len(rows)) or 1
    df = {t: sum(1 for r in rows if t in r[3]) for t in terms}
    idf = {t: math.log(1 + (len(rows) - df[t] + 0.5) / (df[t] + 0.5)) for t in terms}
    scored = []
    for chunk_id, doc, meta, tf, length in rows:
        score = sum(idf[t] * tf[t] * (k1 + 1) / (tf[t] + k1 * (1 - b + b * length / avg_len))
                    for t in terms if tf[t])
        if score > 0:
            scored.append((chunk_id, doc, meta, score))
    scored.sort(key=lambda row: row[3], reverse=True)
    return scored[:n]


# ---------------------------------------------------------------- read
def vector_search(query_embedding, k, file_ids=None):
    """Return the top-k chunks by cosine similarity, best first."""
    col = get_collection()
    count = col.count()
    if count == 0:
        return []
    query = {"query_embeddings": [query_embedding], "n_results": min(k, count)}
    if file_ids is not None:
        query["where"] = {"file_id": {"$in": file_ids}}
    res = col.query(**query)
    return [_hit(i, doc, meta, round(1 - dist, 4))            # cosine distance -> similarity
            for i, doc, meta, dist in zip(res["ids"][0], res["documents"][0],
                                          res["metadatas"][0], res["distances"][0])]


def search(question, k=config.TOP_K, file_ids=None, hybrid=None):
    """Return the top-k chunks, best first, each with its cosine similarity (0-1).

    Hybrid mode fuses the vector ranking with a BM25 keyword ranking using
    Reciprocal Rank Fusion, so exact terms ("A*", "MDP", "Q-learning") can surface a
    chunk the embedding model ranks low. Every hit still carries its cosine
    similarity, which is what is_relevant() compares with the tuned threshold.
    """
    if file_ids is not None and not file_ids:
        return []
    hybrid = config.HYBRID_SEARCH if hybrid is None else hybrid
    query_embedding = embed_query(question)
    vector_hits = vector_search(query_embedding, config.HYBRID_CANDIDATES, file_ids)
    if not hybrid:
        return diversify(vector_hits, k)

    keyword_hits = bm25_search(question, file_ids)
    fused = Counter()
    for rank, hit in enumerate(vector_hits):
        fused[hit["id"]] += 1 / (config.RRF_K + rank + 1)
    for rank, row in enumerate(keyword_hits):
        fused[row[0]] += 1 / (config.RRF_K + rank + 1)

    by_id = {hit["id"]: hit for hit in vector_hits}
    keyword_only = [row for row in keyword_hits if row[0] not in by_id]
    if keyword_only:                            # give keyword-only hits a real cosine score
        res = get_collection().get(ids=[row[0] for row in keyword_only], include=["embeddings"])
        cosine = {i: float(sum(a * b for a, b in zip(e, query_embedding)))
                  for i, e in zip(res["ids"], res["embeddings"])}
        for chunk_id, doc, meta, _score in keyword_only:
            by_id[chunk_id] = _hit(chunk_id, doc, meta, round(cosine.get(chunk_id, 0.0), 4))
    return diversify([by_id[chunk_id] for chunk_id, _ in fused.most_common()], k)


def diversify(hits, k, min_containment=config.DUPLICATE_CONTAINMENT):
    """Keep the best k distinct hits, merging build steps of the same slide.

    Lecture PDFs export each animation step of a slide as its own page: page 29 is
    page 28 plus a few lines. Those would fill every slot with one slide. When most
    of one chunk's words are inside another, they are treated as one slide: the
    fuller text is kept at the better rank, with the higher similarity score.
    """
    kept, kept_tokens = [], []
    for hit in hits:
        tokens = set(tokenize(hit["text"]))
        for i, other in enumerate(kept_tokens):
            smaller = min(len(tokens), len(other))
            if smaller < 5:                         # too few words to call it a copy
                continue
            if len(tokens & other) / smaller >= min_containment:
                if len(tokens) > len(other):        # this build step shows more
                    best = max(kept[i]["similarity"] or 0, hit["similarity"] or 0)
                    kept[i] = {**hit, "similarity": best}
                    kept_tokens[i] = tokens
                break
        else:
            if len(kept) == k:
                break
            kept.append(hit)
            kept_tokens.append(tokens)
    return kept


def focus(hits, topic, want=0, margin=config.TOPIC_MARGIN):
    """For a topic study set, keep only evidence that is really about the topic.

    A chunk stays if it contains ALL of the topic's words (stemmed), or if it is
    nearly as similar as the best chunk. "AI security" otherwise pulls in every page
    that merely says "AI", and the model writes history cards from them. Words found
    in nearly every candidate ("ai" in an AI paper) are not required.

    If that leaves fewer than `want` chunks, chunks containing the topic's most
    specific word (the one in the fewest candidates: "security", not "ai") are added,
    best-ranked first.
    """
    terms = set(tokenize(topic)) - _common_terms(hits)
    best = best_similarity(hits)
    tokens = [set(tokenize(h["text"])) for h in hits]
    keep = [(h["similarity"] or 0) >= best - margin or bool(terms and terms <= t)
            for h, t in zip(hits, tokens)]
    if terms and sum(keep) < want:
        specific = min(terms, key=lambda term: (sum(term in t for t in tokens), -len(term)))
        for i, t in enumerate(tokens):
            if sum(keep) >= want:
                break
            if not keep[i] and specific in t:
                keep[i] = True
    kept = [h for h, k in zip(hits, keep) if k]
    return kept or hits


def _common_terms(hits, share=0.8):
    """Words found in most of the retrieved chunks ("ai" in an AI paper) don't pick a topic."""
    counts = Counter(t for h in hits for t in set(tokenize(h["text"])))
    return {t for t, n in counts.items() if hits and n / len(hits) >= share}


def best_similarity(hits):
    return max((h["similarity"] for h in hits if h["similarity"] is not None), default=0.0)


def is_relevant(hits):
    """Layer 1 of the 'not in content' check: is the closest chunk close enough?"""
    return best_similarity(hits) >= config.RELEVANCE_THRESHOLD


def file_slides(file_id):
    """A file's chunks in reading order, with slide build steps merged into their fullest
    version and exercise slides and contents pages left out."""
    res = get_collection().get(where={"file_id": file_id}, include=["documents", "metadatas"])
    rows = sorted(zip(res["ids"], res["documents"], res["metadatas"]),
                  key=lambda row: (row[2].get("num", 0), int(row[0].rsplit("_", 1)[1])))
    chunks = [_hit(chunk_id, doc, meta, None) for chunk_id, doc, meta in rows]
    return [c for c in diversify(chunks, k=len(chunks)) if not c["low_value"]]


def expand_to_files(hits, max_files=config.CONTEXT_MAX_FILES,
                    word_budget=config.CONTEXT_WORD_BUDGET, neighbours=config.CONTEXT_NEIGHBOURS):
    """Whole lectures instead of snippets: the files behind the best hits, in slide order.

    Five isolated chunks show the model lines without their surroundings; the lecture
    around them shows what a term means, the example, and what the next slide adds.
    Files are taken in the order of their best hit and added whole while they fit in
    `word_budget`. A file too long for what is left contributes its matched slides and
    `neighbours` slides either side. Hits from other files fill any room left.
    """
    files = list(dict.fromkeys(h["file_id"] for h in hits))[:max_files]
    evidence, used = [], 0

    def add(items):
        nonlocal used
        for item in items:
            words = len(item["text"].split())
            if used + words > word_budget:
                continue
            evidence.append(item)
            used += words

    for file_id in files:
        slides = file_slides(file_id)
        if not slides:
            continue
        if used + sum(len(s["text"].split()) for s in slides) <= word_budget:
            add(slides)
            continue
        near = set()
        for hit in hits:
            if hit["file_id"] == file_id and hit.get("num") is not None:
                i = min(range(len(slides)), key=lambda j: abs((slides[j]["num"] or 0) - hit["num"]))
                near.update(range(max(0, i - neighbours), min(len(slides), i + neighbours + 1)))
        add(slides[i] for i in sorted(near))
    add(h for h in hits if h["file_id"] not in files)
    return evidence or hits


def representative_chunks(file_ids, per_file=config.BROAD_CHUNKS_PER_FILE,
                          max_chunks=config.BROAD_MAX_CHUNKS):
    """Return evenly distributed chunks from every file for broad study-set requests.

    A broad instruction such as "generate flashcards" has no topical search terms.
    Sampling across each document gives the model coverage without pretending that
    this instruction is semantically similar to a particular passage.
    """
    if not file_ids:
        return []
    col = get_collection()
    by_file = []
    for file_id in file_ids:
        result = col.get(where={"file_id": file_id}, include=["documents", "metadatas"])
        rows = sorted(zip(result["ids"], result["documents"], result["metadatas"]),
                      key=lambda row: (row[2].get("num", 0), row[2].get("source", "")))
        if not rows:
            continue
        # Exercise slides and contents pages make poor study-set evidence.
        rows = [row for row in rows
                if not row[2].get("low_value", row[2].get("asks_only"))] or rows
        count = min(per_file, len(rows))
        # Midpoints of equal document sections avoid title-only and references-only edges.
        indices = [min(len(rows) - 1, int((i + 0.5) * len(rows) / count))
                   for i in range(count)]
        file_hits = []
        seen_sources = set()
        for index in indices:
            chunk_id, document, meta = rows[index]
            if meta["source"] in seen_sources:
                continue
            seen_sources.add(meta["source"])
            file_hits.append(_hit(chunk_id, document, meta, None))
        by_file.append(file_hits)
    # Interleave files so a small model does not spend its whole card budget on
    # the first document before seeing evidence from the next one.
    hits = [file_hits[i] for i in range(per_file) for file_hits in by_file
            if i < len(file_hits)]
    return hits[:max_chunks]


if __name__ == "__main__":
    q = " ".join(sys.argv[1:]) or "What is A* search?"
    results = search(q)
    print(f"Question: {q}\nThreshold: {config.RELEVANCE_THRESHOLD}  "
          f"Relevant: {is_relevant(results)}  Hybrid: {config.HYBRID_SEARCH}\n")
    for h in results:
        print(f"{h['similarity']:.3f}  [{h['source']}]  {h['text'][:120]!r}")
    print("\nKeyword (BM25) top 5:")
    for _id, doc, meta, score in bm25_search(q, n=5):
        print(f"{score:6.2f}  [{meta['source']}]  {doc[:100]!r}")

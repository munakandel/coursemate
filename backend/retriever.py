"""
Stage 2-3: Embeddings, vector database and search.

Try retrieval from the command line after uploading files:
    python retriever.py "What is A* search?"
"""
import sys

import chromadb
from sentence_transformers import SentenceTransformer

import config

_model = None
_collection = None


def get_model():
    global _model
    if _model is None:
        _model = SentenceTransformer(
            config.EMBED_MODEL, local_files_only=config.EMBED_LOCAL_FILES_ONLY)
    return _model


def embed(texts):
    return get_model().encode(texts, normalize_embeddings=True).tolist()


def get_collection():
    global _collection
    if _collection is None:
        client = chromadb.PersistentClient(path=str(config.CHROMA_DIR))
        _collection = client.get_or_create_collection(
            config.COLLECTION_NAME, metadata={"hnsw:space": "cosine"})
    return _collection


def reset_collection():
    """Drop and recreate the chunk collection (used by reindex.py)."""
    global _collection
    client = chromadb.PersistentClient(path=str(config.CHROMA_DIR))
    try:
        client.delete_collection(config.COLLECTION_NAME)
    except Exception:           # collection did not exist yet
        pass
    _collection = None
    return get_collection()


# ---------------------------------------------------------------- write
def add_chunks(file_id, chunks):
    if not chunks:
        return 0
    col = get_collection()
    col.add(
        ids=[f"{file_id}_{i}" for i in range(len(chunks))],
        documents=[c["text"] for c in chunks],
        embeddings=embed([c["text"] for c in chunks]),
        metadatas=[{"file_id": file_id, "filename": c["filename"], "location": c["location"],
                    "num": c["num"], "source": c["source"]} for c in chunks],
    )
    return len(chunks)


def delete_file_chunks(file_id):
    get_collection().delete(where={"file_id": file_id})


# ---------------------------------------------------------------- read
def search(question, k=config.TOP_K, file_ids=None):
    """Return the top-k chunks, best first, each with a similarity score (0-1)."""
    col = get_collection()
    if col.count() == 0:
        return []
    if file_ids is not None and not file_ids:
        return []
    where = {"file_id": {"$in": file_ids}} if file_ids is not None else None
    query = {"query_embeddings": embed([question]), "n_results": min(k, col.count())}
    if where:
        query["where"] = where
    res = col.query(**query)
    hits = []
    for doc, meta, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0]):
        hits.append({"text": doc, "source": meta["source"], "source_url": None,
                     "file_id": meta["file_id"], "source_type": "course",
                     "similarity": round(1 - dist, 4)})  # cosine distance -> similarity
    return hits


def is_relevant(hits):
    """Layer 1 of the 'not in content' check: is the best match close enough?"""
    return bool(hits) and hits[0]["similarity"] >= config.RELEVANCE_THRESHOLD


def representative_chunks(file_ids, per_file=config.BROAD_CHUNKS_PER_FILE):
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
        rows = sorted(zip(result["documents"], result["metadatas"]),
                      key=lambda row: (row[1].get("num", 0), row[1].get("source", "")))
        if not rows:
            continue
        count = min(per_file, len(rows))
        # Midpoints of equal document sections avoid title-only and references-only edges.
        indices = [min(len(rows) - 1, int((i + 0.5) * len(rows) / count))
                   for i in range(count)]
        file_hits = []
        seen_sources = set()
        for index in indices:
            document, meta = rows[index]
            source = meta["source"]
            if source in seen_sources:
                continue
            seen_sources.add(source)
            file_hits.append({"text": document, "source": source, "source_url": None,
                              "file_id": meta["file_id"], "source_type": "course",
                              "similarity": None})
        by_file.append(file_hits)
    # Interleave files so a small model does not spend its whole card budget on
    # the first document before seeing evidence from the next one.
    hits = [file_hits[i] for i in range(per_file) for file_hits in by_file
            if i < len(file_hits)]
    return hits[:config.BROAD_MAX_CHUNKS]


if __name__ == "__main__":
    q = " ".join(sys.argv[1:]) or "What is A* search?"
    results = search(q)
    print(f"Question: {q}\nThreshold: {config.RELEVANCE_THRESHOLD}  "
          f"Relevant: {is_relevant(results)}\n")
    for h in results:
        print(f"{h['similarity']:.3f}  [{h['source']}]  {h['text'][:120]!r}")

"""
Stage 2-3: Embeddings, vector database and search.

Try retrieval from the command line after uploading files:
    python retriever.py "What is A* search?"
"""
import sys
import threading
import chromadb
from sentence_transformers import SentenceTransformer

import config

_model = None
_collection = None
_init_lock = threading.Lock()   # two uploads at once must not open the model/DB twice


def get_model():
    global _model
    with _init_lock:
        if _model is None:
            _model = SentenceTransformer(config.EMBED_MODEL)  # downloaded once, then offline
    return _model


def embed(texts):
    return get_model().encode(texts, normalize_embeddings=True).tolist()


def get_collection():
    global _collection
    with _init_lock:
        if _collection is None:
            client = chromadb.PersistentClient(path=str(config.CHROMA_DIR))
            _collection = client.get_or_create_collection(
                config.COLLECTION_NAME, metadata={"hnsw:space": "cosine"})
    return _collection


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
def search(question, k=config.TOP_K):
    """Return the top-k chunks, best first, each with a similarity score (0-1)."""
    col = get_collection()
    if col.count() == 0:
        return []
    res = col.query(query_embeddings=embed([question]), n_results=min(k, col.count()))
    hits = []
    for doc, meta, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0]):
        hits.append({"text": doc, "source": meta["source"], "file_id": meta["file_id"],
                     "similarity": round(1 - dist, 4)})  # cosine distance -> similarity
    return hits


def is_relevant(hits):
    """Layer 1 of the 'not in content' check: is the best match close enough?"""
    return bool(hits) and hits[0]["similarity"] >= config.RELEVANCE_THRESHOLD


if __name__ == "__main__":
    q = " ".join(sys.argv[1:]) or "What is A* search?"
    results = search(q)
    print(f"Question: {q}\nThreshold: {config.RELEVANCE_THRESHOLD}  "
          f"Relevant: {is_relevant(results)}\n")
    for h in results:
        print(f"{h['similarity']:.3f}  [{h['source']}]  {h['text'][:120]!r}")

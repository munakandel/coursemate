"""
Stage 2: Document ingestion.
PDF/PPTX  ->  text (with page/slide numbers)  ->  clean  ->  chunks

Try it on its own (no database needed):
    python -m coursemate.rag.ingest ../demo_files/04_Heuristic_Search_Astar.pdf   (from backend/)
"""
import re
import sys
from collections import Counter
from pathlib import Path

from coursemate import config
from coursemate.rag import webpage

try:
    import pymupdf as fitz      # newer PyMuPDF
except ImportError:
    import fitz                 # older PyMuPDF
from pptx import Presentation


# ---------------------------------------------------------------- extraction
def extract_pdf(path):
    """Return one item per page: {"text": ..., "location": "page 3"}."""
    items = []
    with fitz.open(path) as doc:
        for i, page in enumerate(doc, start=1):
            items.append({"text": page.get_text("text"), "location": f"page {i}", "num": i})
    return items


def _shape_text(shape):
    """Get text from a shape, including tables and grouped shapes."""
    parts = []
    if shape.has_text_frame:
        parts.append(shape.text_frame.text)
    if getattr(shape, "has_table", False) and shape.has_table:
        for row in shape.table.rows:
            parts.append(" | ".join(cell.text for cell in row.cells))
    if shape.shape_type == 6:  # group shape
        for sub in shape.shapes:
            parts.append(_shape_text(sub))
    return "\n".join(p for p in parts if p)


def extract_pptx(path):
    """Return one item per slide, including speaker notes."""
    items = []
    prs = Presentation(path)
    for i, slide in enumerate(prs.slides, start=1):
        texts = [_shape_text(s) for s in slide.shapes]
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text
            if notes.strip():
                texts.append("Notes: " + notes)
        items.append({"text": "\n".join(t for t in texts if t), "location": f"slide {i}", "num": i})
    return items


# ---------------------------------------------------------------- cleaning
# PDFs typeset maths with look-alike code points: "A∗search" uses U+2217, not "*".
# Map them to what a student would type so keyword and embedding search both match.
_LOOKALIKES = str.maketrans({
    "∗": "*", "⁎": "*",        # asterisk operator, low asterisk
    "′": "'", "’": "'", "‘": "'",
    "“": '"', "”": '"',
    "−": "-", "‐": "-", "‑": "-",
})


def clean_text(text):
    text = text.translate(_LOOKALIKES)
    text = re.sub(r"(\w\*)(?=[A-Za-z])", r"\1 ", text)   # "A*search" -> "A* search"
    text = text.replace("­", "")                 # soft hyphens
    text = re.sub(r"-\n(\w)", r"\1", text)            # re-join words split across lines
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


def remove_repeated_lines(items, min_share=0.5):
    """Drop lines (headers/footers) that appear on more than half of the pages."""
    if len(items) < 4:
        return items
    key = lambda line: re.sub(r"\d+", "#", line.strip())   # "Page 3" and "Page 4" count as the same line
    counts = Counter()
    for it in items:
        counts.update(set(key(l) for l in it["text"].split("\n") if l.strip()))
    repeated = {k for k, c in counts.items() if c / len(items) > min_share and len(k) < 80}
    for it in items:
        it["text"] = "\n".join(l for l in it["text"].split("\n")
                               if key(l) not in repeated and not l.strip().isdigit())
    return items


# ---------------------------------------------------------------- broken ligatures
# Some PDF fonts map the "fi"/"ff"/"fl" ligature glyphs to a bare "f", so the text
# reads "Artifcial", "efective", "fying". PyMuPDF cannot recover what the file does not
# contain, so each unknown word is checked against a vocabulary: if inserting the lost
# letters after an "f" gives a known word, that word is used.
_F_WORD = re.compile(r"\b[A-Za-z]*[fF][A-Za-z]*\b")     # "Fying" at a sentence start too
_LIGATURE_TAILS = ("i", "f", "l", "fi", "fl")
_vocabulary = None


def vocabulary():
    """English word list: the embedding model's WordPiece vocabulary (~30k words)."""
    global _vocabulary
    if _vocabulary is None:
        try:
            from coursemate.rag import retriever
            _vocabulary = {w for w in retriever.get_model().tokenizer.get_vocab()
                           if w.isalpha() and w.islower()}
        except Exception:                    # no model available: leave text as it is
            _vocabulary = set()
    return _vocabulary


def _ligature_fix(word, vocab):
    low = word.lower()
    if len(low) < 3 or low in vocab:
        return None
    for i, ch in enumerate(low):
        if ch != "f":
            continue
        for tail in _LIGATURE_TAILS:
            if low[:i + 1] + tail + low[i + 1:] in vocab:
                return word[:i + 1] + tail + word[i + 1:]
    return None


def repair_ligatures(items, vocab=None, min_distinct=3):
    """Repair dropped ligatures across one document, in place.

    Only applied when at least `min_distinct` different words need it: one odd word
    is more likely a name or abbreviation than a broken font.
    """
    vocab = vocabulary() if vocab is None else vocab
    if not vocab:
        return items
    fixes = {}
    for it in items:
        for word in set(_F_WORD.findall(it["text"])):
            if word not in fixes:
                fixes[word] = _ligature_fix(word, vocab)
    fixes = {w: f for w, f in fixes.items() if f}
    if len({w.lower() for w in fixes}) < min_distinct:
        return items
    for it in items:
        it["text"] = _F_WORD.sub(lambda m: fixes.get(m.group(0), m.group(0)), it["text"])
    return items


# ---------------------------------------------------------------- low-value chunks
_PAGE_REF = re.compile(r"(?:\.{2,}|\s)\d{1,4}$")      # "Part 2: Neural Networks .... 14"


def is_table_of_contents(text, min_share=0.6):
    """True for contents pages: most lines end in a page number. They match every
    topic a little and teach nothing."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if lines and re.match(r"(table of )?contents\b", lines[0], re.I):
        return True
    return len(lines) >= 4 and sum(bool(_PAGE_REF.search(l)) for l in lines) / len(lines) >= min_share


def low_value(text):
    """Chunks kept for relevance checks but never handed to the model as evidence."""
    return asks_only(text) or is_table_of_contents(text)


def asks_only(text, min_share=0.6):
    """True for exercise slides that pose questions without answering them.

    "Does A* guarantee the least-cost path? What is its complexity?" is answered on
    a later slide (or in the lecture). A small model handed this slide as evidence
    "answers" it from outside knowledge, often wrongly, so these slides are kept
    for relevance checks but not used as answer evidence.
    """
    lines = [line.strip() for line in text.splitlines() if line.strip()][1:]   # skip title
    # Count sentences, not lines: a question wrapped over two lines ("...the path with
    # fewest" / "arcs?") would otherwise count as one question and one statement.
    sentences = [s for s in re.split(r"(?<=[.?!])\s+", " ".join(lines)) if s.strip()]
    return len(sentences) >= 2 and sum(s.endswith("?") for s in sentences) / len(sentences) >= min_share


# ---------------------------------------------------------------- chunking
def split_words(text, size, overlap):
    words = text.split()
    if len(words) <= size:
        return [text]
    chunks, start = [], 0
    while start < len(words):
        chunks.append(" ".join(words[start:start + size]))
        if start + size >= len(words):
            break
        start += size - overlap
    return chunks


def chunks_from_items(items, name, source_url=None, fix_ligatures=False):
    """Clean page/slide/section items and split them into chunk dicts for the vector DB."""
    for it in items:
        it["text"] = clean_text(it["text"])
    if fix_ligatures:
        repair_ligatures(items)
    items = remove_repeated_lines(items)

    chunks = []
    for it in items:
        text = it["text"].strip()
        if len(text.split()) < config.MIN_CHUNK_WORDS:
            continue
        # One page/slide per chunk; long ones are split with overlap so every
        # piece fits inside the embedding model's window.
        for j, piece in enumerate(split_words(text, config.CHUNK_WORDS, config.CHUNK_OVERLAP)):
            chunk = {"text": piece, "filename": name, "location": it["location"],
                     "num": it["num"], "part": j, "source": f"{name}, {it['location']}",
                     "low_value": low_value(piece)}
            if source_url:
                chunk["source_url"] = source_url
            chunks.append(chunk)
    return chunks


def make_chunks(path, display_name=None, source_url=None):
    """Main entry point: file path -> list of chunk dicts ready for the vector DB.

    `source_url` (e.g. a PDF fetched from a pasted link) is attached to every chunk so
    flashcards can link back to it.
    """
    path = Path(path)
    ext = path.suffix.lower()
    if path.name.endswith(webpage.WEBPAGE_SUFFIX):     # a pasted webpage, already extracted
        items, url = webpage.load_items(path)
        return chunks_from_items(items, display_name or path.name, source_url=url)
    if ext == ".pdf":
        items = extract_pdf(path)
    elif ext == ".pptx":
        items = extract_pptx(path)
    else:
        raise ValueError("Only PDF and PPTX files are supported.")
    # Ligature loss is a PDF font problem; PPTX text is stored as real Unicode.
    return chunks_from_items(items, display_name or path.name, source_url=source_url,
                             fix_ligatures=ext == ".pdf")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python ingest.py <file.pdf|file.pptx>")
        sys.exit(1)
    result = make_chunks(sys.argv[1])
    print(f"{len(result)} chunks\n")
    for c in result:
        preview = c["text"][:150].replace("\n", " ")
        print(f"[{c['source']}] ({len(c['text'].split())} words) {preview}...\n")

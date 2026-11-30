"""
Checking the model's cards before they reach the student.

A card survives only if it is well formed, cites at least one context block that was
actually retrieved (a card comparing two passages cites both), is not a repeat (same question, a rephrasing, or the same answer) of a card
in this batch or the chat, does not merely repeat its question, and is more than a
bare "Yes"/"No". Long answers are trimmed at a sentence boundary.
"""
import re

from coursemate import config


def _normalize(label):
    return re.sub(r"\s+", " ", str(label)).strip().lower()


def resolve_source(cited, hits):
    """Map the model's citation to a retrieved hit, or None if it cites nothing we sent.

    The model is asked for a block number. As a fallback an exact (case/space-
    insensitive) source label is accepted. Substring matching is deliberately NOT
    used: "page 1" is a substring of "page 12" and would silently mis-cite.
    """
    if isinstance(cited, bool):
        return None
    if isinstance(cited, (int, float)) and float(cited).is_integer():
        index = int(cited)
    else:
        text = str(cited or "").strip()
        m = re.fullmatch(r"\[?\s*(\d+)\s*\]?", text)
        if m:
            index = int(m.group(1))
        else:
            wanted = _normalize(text)
            return next((h for h in hits if _normalize(h["source"]) == wanted), None)
    return hits[index - 1] if 1 <= index <= len(hits) else None


# A card that combines several blocks shows them as one label: "A.pdf, page 3; B.pdf, page 9".
SOURCE_SEPARATOR = "; "


def resolve_sources(cited, hits):
    """The distinct retrieved hits a card cites, in order. `cited` is one citation or a
    list ("sources": [1, 3]); citations that point at nothing retrieved are dropped."""
    found = []
    for item in cited if isinstance(cited, list) else [cited]:
        hit = resolve_source(item, hits)
        if hit is not None and all(hit is not other for other in found):
            found.append(hit)
    return found


def trim_answer(text, max_words=config.MAX_CARD_WORDS):
    """Shorten to max_words, ending at a sentence boundary when one is close enough."""
    words = str(text).split()
    if len(words) <= max_words:
        return " ".join(words)
    cut = " ".join(words[:max_words])
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "),
              len(cut) - 1 if cut[-1:] in ".!?" else -1)
    if end >= len(cut) * 0.4:                   # keep at least ~40% of the allowed text
        return cut[:end + 1]
    return cut.rstrip(",;:") + "…"


_BARE_ANSWER = re.compile(r"^\W*(?:yes|no|true|false|correct|incorrect|\S+)\W*$", re.I)
_CARD_STOPWORDS = {"what", "is", "a", "an", "the", "of", "in", "to", "and", "does", "do", "how",
                   "which", "why", "are", "for", "on", "by", "with", "it", "its", "be", "can"}


def card_key(front):
    """Content words of a card question, used to spot repeats and rephrasings."""
    return frozenset(w for w in re.findall(r"[a-z0-9*]+", str(front).lower())
                     if w not in _CARD_STOPWORDS)


def is_repeat(text, others, threshold=0.75):
    key = text if isinstance(text, frozenset) else card_key(text)
    for other in others:
        other_key = other if isinstance(other, frozenset) else card_key(other)
        union = key | other_key
        if union and len(key & other_key) / len(union) >= threshold:
            return True
    return False



_FILE_PAGE = re.compile(r"\.(pdf|pptx), (page|slide) (\d+)$", re.I)


def file_link(hit):
    """Link to the stored PDF/PPTX a card came from; PDFs jump to the cited page.
    Relative to the API (the frontend adds its address); None for other sources."""
    match = _FILE_PAGE.search(hit.get("source", ""))
    if not match or not hit.get("file_id"):
        return None
    page = f"#page={match.group(3)}" if match.group(1).lower() == "pdf" else ""
    return f"/files/{hit['file_id']}/content{page}"

def validate(data, hits, require_file_coverage=False, limit=None, avoid=()):
    """Keep only well-formed, new cards whose citation points at a retrieved block."""
    limit = limit or config.MAX_CARDS
    # `avoid`: existing/removed cards, as {"front", "back"} dicts or bare question strings.
    avoid_keys = [card_key(a["front"] if isinstance(a, dict) else a) for a in avoid]
    back_keys = [k for k in (card_key(a.get("back", "")) for a in avoid if isinstance(a, dict))
                 if len(k) >= 4]
    if not isinstance(data, dict):
        return None
    if data.get("answerable") is False:
        return {"answerable": False}
    raw_cards = data.get("cards")
    if not isinstance(raw_cards, list):
        return None
    cards = []
    seen_fronts = set()
    seen_backs = set(back_keys)
    for c in raw_cards:
        if not isinstance(c, dict) or not c.get("front") or not c.get("back"):
            continue
        if _BARE_ANSWER.match(str(c["back"])):       # "No" / "Yes" / one word: teaches nothing
            continue                                 # ("Security analytics" is a fine answer)
        cited = resolve_sources(c.get("sources", c.get("source")), hits)
        if not cited:                                # invented or out-of-range citations only
            continue
        front = str(c["front"]).strip()
        back_key = card_key(c["back"])
        if (is_repeat(front, seen_fronts) or is_repeat(front, avoid_keys)
                or (len(back_key) >= 4 and is_repeat(back_key, seen_backs))):
            continue                       # duplicate, rephrasing (same answer), or removed card
        if back_key and back_key <= card_key(front):
            continue                       # the "answer" only repeats the question
        seen_fronts.add(card_key(front))
        seen_backs.add(back_key)
        cards.append({"front": front, "back": trim_answer(c["back"]),
                      "source": SOURCE_SEPARATOR.join(h["source"] for h in cited),
                      "sources": [h["source"] for h in cited],
                      "source_url": next((h["source_url"] for h in cited if h.get("source_url")),
                                         next(filter(None, map(file_link, cited)), None)),
                      "file_ids": {h.get("file_id") for h in cited}})
    if not cards:
        return None
    required_file_ids = {h.get("file_id") for h in hits if h.get("file_id")}
    if require_file_coverage and len(required_file_ids) <= limit:
        if not required_file_ids.issubset(set().union(*(card["file_ids"] for card in cards))):
            return None
        cards = _keep_every_file(cards, required_file_ids, limit)
    # With fewer cards asked for than there are files, coverage cannot be met; the
    # first `limit` valid cards are kept.
    cards = cards[:limit]
    for card in cards:
        card.pop("file_ids")
    return {"answerable": True, "cards": cards}


def _keep_every_file(cards, file_ids, limit):
    """At most `limit` cards that still include one from each of `file_ids`.

    Each file's first card is kept; the remaining places go to the other cards in the
    model's order. Without this, cutting [A, A, B] to 2 would drop file B entirely.
    """
    keep = {}
    for i, card in enumerate(cards):
        for file_id in card["file_ids"] & file_ids:
            keep.setdefault(file_id, i)
    keep = set(keep.values())
    for i in range(len(cards)):
        if len(keep) >= limit:
            break
        keep.add(i)
    return [card for i, card in enumerate(cards) if i in keep]

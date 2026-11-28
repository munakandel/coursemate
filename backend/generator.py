"""
Stage 4: Turn retrieved chunks into flashcards with the local LLM (Ollama).
"""
import json
import re

import ollama

import config

PROMPT = """You are a teaching assistant creating real question-and-answer flashcards.
{task}

Rules:
- If the context does not contain the answer, return exactly: {{"answerable": false}}
- Otherwise create {min_c} to {max_c} flashcards.
- Each card covers ONE idea. "front" is a standalone study question; "back" is its answer.
- Each answer is at most {max_w} words.
- Each card's "source" is the NUMBER of the context block it came from, e.g. 2 for block [2].
- Do not use outside knowledge. Do not invent sources.
{coverage_rule}

Return JSON only, in this format:
{{"answerable": true, "cards": [{{"front": "...", "back": "...", "source": 1}}]}}

Recent conversation (may clarify pronouns; it is not evidence):
{history}

Context:
{context}

Question: {question}
"""


def build_prompt(question, hits, history=None, mode="question"):
    context = "\n\n".join(f"[{i}] (from {h['source']})\n{h['text']}"
                            for i, h in enumerate(hits, start=1))
    history_text = "\n".join(f"{m['role']}: {m['content']}" for m in (history or [])) or "(none)"
    broad = mode == "study_set"
    task = ("Create a useful study set from the attached-file evidence below. The user's request "
            "is an instruction, so do not reject it for lacking a factual question."
            if broad else "Answer the student's latest question using ONLY the evidence below.")
    coverage_rule = ("- You MUST include at least one card sourced from EACH filename represented "
                     "in the evidence. A response that omits a represented file is invalid."
                     if broad else "")
    return PROMPT.format(min_c=config.MIN_CARDS, max_c=config.MAX_CARDS,
                         max_w=config.MAX_CARD_WORDS, context=context, question=question,
                         history=history_text, task=task, coverage_rule=coverage_rule)


def parse_json(raw):
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        m = re.search(r"\{.*\}", raw or "", re.S)  # model added extra text around the JSON
        try:
            return json.loads(m.group(0)) if m else None
        except json.JSONDecodeError:
            return None


class GenerationError(RuntimeError):
    """The local LLM could not be reached or failed while generating."""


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


def validate(data, hits, require_file_coverage=False):
    """Keep only well-formed cards whose citation points at a retrieved block."""
    if not isinstance(data, dict):
        return None
    if data.get("answerable") is False:
        return {"answerable": False}
    raw_cards = data.get("cards")
    if not isinstance(raw_cards, list):
        return None
    cards = []
    seen_fronts = set()
    for c in raw_cards:
        if not isinstance(c, dict) or not c.get("front") or not c.get("back"):
            continue
        hit = resolve_source(c.get("source"), hits)
        if hit is None:                              # invented or out-of-range citation
            continue
        front = str(c["front"]).strip()
        front_key = re.sub(r"[^a-z0-9]+", " ", front.lower()).strip()
        if front_key in seen_fronts:
            continue
        seen_fronts.add(front_key)
        words = str(c["back"]).split()
        cards.append({"front": front,
                      "back": " ".join(words[:config.MAX_CARD_WORDS]),
                      "source": hit["source"], "source_url": hit.get("source_url"),
                      "file_id": hit.get("file_id")})
    if not cards:
        return None
    required_file_ids = {h.get("file_id") for h in hits if h.get("file_id")}
    covered_file_ids = {card["file_id"] for card in cards}
    if (require_file_coverage and len(required_file_ids) <= config.MAX_CARDS
            and not required_file_ids.issubset(covered_file_ids)):
        return None
    for card in cards:
        card.pop("file_id")
    return {"answerable": True, "cards": cards[:config.MAX_CARDS]}


def generate_cards(question, hits, history=None, mode="question", retries=1):
    """Returns {"answerable": True, "cards": [...]} or {"answerable": False}."""
    prompt = build_prompt(question, hits, history, mode)
    for _ in range(retries + 1):
        try:
            resp = ollama.chat(
                model=config.LLM_MODEL,
                messages=[{"role": "user", "content": prompt}],
                format="json",                      # ask Ollama for valid JSON
                options={"temperature": config.LLM_TEMPERATURE},
            )
        except Exception as exc:                    # connection refused, model missing, ...
            raise GenerationError(
                f"The local model ({config.LLM_MODEL}) is unavailable. Is Ollama running? "
                f"({type(exc).__name__}: {exc})") from exc
        result = validate(parse_json(resp["message"]["content"]), hits,
                          require_file_coverage=(mode == "study_set"))
        if result is not None:
            return result
    return {"answerable": False}                    # still invalid: refuse rather than guess

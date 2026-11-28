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
- Each card's "source" must be copied exactly from the [Source: ...] label of the context it came from.
- Do not use outside knowledge. Do not invent sources.
{coverage_rule}

Return JSON only, in this format:
{{"answerable": true, "cards": [{{"front": "...", "back": "...", "source": "..."}}]}}

Recent conversation (may clarify pronouns; it is not evidence):
{history}

Context:
{context}

Question: {question}
"""


def build_prompt(question, hits, history=None, mode="question"):
    context = "\n\n".join(f"[Source: {h['source']}]\n{h['text']}" for h in hits)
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


def validate(data, hits, require_file_coverage=False):
    """Keep only well-formed cards whose source really was retrieved."""
    if not isinstance(data, dict):
        return None
    if data.get("answerable") is False:
        return {"answerable": False}
    valid_sources = {h["source"] for h in hits}
    source_file_ids = {h["source"]: h.get("file_id") for h in hits}
    cards = []
    seen_fronts = set()
    for c in data.get("cards", []):
        if not isinstance(c, dict) or not c.get("front") or not c.get("back"):
            continue
        src = str(c.get("source", ""))
        if src not in valid_sources:              # fix near-misses, drop invented sources
            match = [s for s in valid_sources
                     if src and (s.lower() in src.lower() or src.lower() in s.lower())]
            if not match:
                continue
            src = match[0]
        words = str(c["back"]).split()
        hit = next(h for h in hits if h["source"] == src)
        front = str(c["front"]).strip()
        front_key = re.sub(r"[^a-z0-9]+", " ", front.lower()).strip()
        if front_key in seen_fronts:
            continue
        seen_fronts.add(front_key)
        cards.append({"front": front,
                      "back": " ".join(words[:config.MAX_CARD_WORDS]),
                      "source": src, "source_url": hit.get("source_url")})
    if not cards:
        return None
    required_file_ids = {h.get("file_id") for h in hits if h.get("file_id")}
    covered_file_ids = {source_file_ids.get(card["source"]) for card in cards}
    if (require_file_coverage and len(required_file_ids) <= config.MAX_CARDS
            and not required_file_ids.issubset(covered_file_ids)):
        return None
    return {"answerable": True, "cards": cards[:config.MAX_CARDS]}


def generate_cards(question, hits, history=None, mode="question", retries=1):
    """Returns {"answerable": True, "cards": [...]} or {"answerable": False}."""
    prompt = build_prompt(question, hits, history, mode)
    for _ in range(retries + 1):
        resp = ollama.chat(
            model=config.LLM_MODEL,
            messages=[{"role": "user", "content": prompt}],
            format="json",                          # ask Ollama for valid JSON
            options={"temperature": config.LLM_TEMPERATURE},
        )
        result = validate(parse_json(resp["message"]["content"]), hits,
                          require_file_coverage=(mode == "study_set"))
        if result is not None:
            return result
    return {"answerable": False}                    # still invalid: refuse rather than guess

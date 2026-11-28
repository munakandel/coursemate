"""
Stage 4: Turn retrieved chunks into flashcards with the local LLM (Ollama).
"""
import json
import re

import ollama

import config

PROMPT = """You are a teaching assistant. Answer the student's question using ONLY the context below.

Rules:
- If the context does not contain the answer, return exactly: {{"answerable": false}}
- Otherwise split the answer into {min_c} to {max_c} flashcards.
- Each card covers ONE idea, has a short title (max 8 words) and content of at most {max_w} words.
- Each card's "source" must be copied exactly from the [Source: ...] label of the context it came from.
- Do not use outside knowledge. Do not invent sources.

Return JSON only, in this format:
{{"answerable": true, "cards": [{{"title": "...", "content": "...", "source": "..."}}]}}

Context:
{context}
{already}
Question: {question}
"""

ALREADY = """
The student already has these flashcards. Do NOT repeat their points; cover different
points from the context. If the context has nothing new, return exactly: {{"answerable": false}}
{cards}
"""


def build_prompt(question, hits, exclude=None):
    context = "\n\n".join(f"[Source: {h['source']}]\n{h['text']}" for h in hits)
    min_c, max_c = config.MIN_CARDS, config.MAX_CARDS
    already = ""
    if exclude:                                    # "more cards": list what the student already has
        min_c, max_c = config.MORE_MIN_CARDS, config.MORE_MAX_CARDS
        already = ALREADY.format(cards="\n".join(f"- {c}" for c in exclude))
    return PROMPT.format(min_c=min_c, max_c=max_c, max_w=config.MAX_CARD_WORDS,
                         context=context, already=already, question=question)


def parse_json(raw):
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        m = re.search(r"\{.*\}", raw or "", re.S)  # model added extra text around the JSON
        try:
            return json.loads(m.group(0)) if m else None
        except json.JSONDecodeError:
            return None


def validate(data, hits):
    """Keep only well-formed cards whose source really was retrieved."""
    if not isinstance(data, dict):
        return None
    if data.get("answerable") is False:
        return {"answerable": False}
    valid_sources = {h["source"] for h in hits}
    cards = []
    for c in data.get("cards", []):
        if not isinstance(c, dict) or not c.get("content"):
            continue
        src = str(c.get("source", ""))
        if src not in valid_sources:              # fix near-misses, drop invented sources
            match = [s for s in valid_sources
                     if src and (s.lower() in src.lower() or src.lower() in s.lower())]
            if not match:
                continue
            src = match[0]
        words = str(c["content"]).split()
        cards.append({"title": str(c.get("title") or "Key point").strip(),
                      "content": " ".join(words[:config.MAX_CARD_WORDS + 15]),
                      "source": src})
    if not cards:
        return None
    return {"answerable": True, "cards": cards[:config.MAX_CARDS]}


def generate_cards(question, hits, retries=1, exclude=None):
    """Returns {"answerable": True, "cards": [...]} or {"answerable": False}.
    exclude: cards the student already has ("title: content"), so new cards don't repeat them."""
    prompt = build_prompt(question, hits, exclude)
    for _ in range(retries + 1):
        resp = ollama.chat(
            model=config.LLM_MODEL,
            messages=[{"role": "user", "content": prompt}],
            format="json",                          # ask Ollama for valid JSON
            options={"temperature": config.LLM_TEMPERATURE},
        )
        result = validate(parse_json(resp["message"]["content"]), hits)
        if result is not None:
            return result
    return {"answerable": False}                    # still invalid: refuse rather than guess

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
- Each card tests ONE fact, and every card tests a DIFFERENT fact. Never repeat a question.
- "front" is a standalone study question ending with "?"; "back" is its answer.
- Each answer is at most {max_w} words and is a complete sentence.
- Each card's "source" is the NUMBER of the context block it came from, e.g. 2 for block [2].
- Only state what the context actually says. Do not use outside knowledge. Do not invent sources.
- Never add numbers, formulas or complexities that are not written in the context.
{coverage_rule}

Return JSON only, in this format:
{{"answerable": true, "cards": [{{"front": "...?", "back": "...", "source": 1}}]}}

Student's earlier questions (may clarify what "it"/"this" refers to; not evidence):
{history}

Context:
{context}

Question: {question}
"""

# Ollama structured output: the server constrains decoding to this shape, so the
# model cannot return prose, a string "source", or a missing field.
CARD_SCHEMA = {
    "type": "object",
    "properties": {
        "answerable": {"type": "boolean"},
        "cards": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "front": {"type": "string"},
                    "back": {"type": "string"},
                    "source": {"type": "integer"},
                },
                "required": ["front", "back", "source"],
            },
        },
    },
    "required": ["answerable"],
}

REWRITE_PROMPT = """Rewrite the student's latest question so it can be understood on its own,
without the earlier questions. Replace words like "it", "this" or "they" with what they
refer to. Keep it short. If it is already standalone, repeat it unchanged.
Return only the rewritten question.

Earlier questions:
{history}

Latest question: {question}
Rewritten question:"""

# Words that usually mean "depends on the previous question".
_FOLLOW_UP = re.compile(
    r"\b(it|its|they|them|their|this|that|these|those|he|she|his|her|the former|"
    r"the latter|same|what about|how about|and what|tell me more|more detail|"
    r"elaborate|explain more|another example|why is that)\b", re.I)


class GenerationError(RuntimeError):
    """The local LLM could not be reached or failed while generating."""


def _chat(prompt, **options):
    try:
        return ollama.chat(
            model=config.LLM_MODEL,
            messages=[{"role": "user", "content": prompt}],
            format=options.pop("format", None),
            options={"temperature": config.LLM_TEMPERATURE,
                     # Ollama's default window can be smaller than a study-set prompt,
                     # and it truncates from the START: the rules would vanish silently.
                     "num_ctx": config.LLM_NUM_CTX, **options},
        )["message"]["content"]
    except Exception as exc:                    # connection refused, model missing, ...
        raise GenerationError(
            f"The local model ({config.LLM_MODEL}) is unavailable. Is Ollama running? "
            f"({type(exc).__name__}: {exc})") from exc


# ---------------------------------------------------------------- follow-up questions
def needs_rewrite(question, previous_questions):
    """Only spend an LLM call when the question probably leans on earlier ones."""
    return bool(previous_questions) and (
        bool(_FOLLOW_UP.search(question)) or len(question.split()) <= 3)


def standalone_question(question, previous_questions):
    """Turn "what about its complexity?" into "What is the complexity of A* search?".

    Retrieval only sees this one string, so a follow-up that says "it" would
    otherwise search for nothing in particular. Falls back to the original on any
    problem; a failed rewrite must never block answering.
    """
    if not needs_rewrite(question, previous_questions):
        return question
    prompt = REWRITE_PROMPT.format(
        history="\n".join(f"- {q}" for q in previous_questions[-3:]), question=question)
    try:
        text = _chat(prompt, temperature=0, num_predict=60).strip()
    except GenerationError:
        return question
    text = text.splitlines()[0].strip().strip('"').strip() if text else ""
    return text if 2 <= len(text.split()) <= 40 else question


# ---------------------------------------------------------------- prompt
def build_prompt(question, hits, history=None, mode="question"):
    context = "\n\n".join(f"[{i}] (from {h['source']})\n{h['text']}"
                          for i, h in enumerate(hits, start=1))
    history_text = "\n".join(f"- {q}" for q in (history or [])) or "(none)"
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


# ---------------------------------------------------------------- validation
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
        if len(str(c["back"]).split()) < config.MIN_ANSWER_WORDS:   # bare "No" / "Yes"
            continue
        hit = resolve_source(c.get("source"), hits)
        if hit is None:                              # invented or out-of-range citation
            continue
        front = str(c["front"]).strip()
        front_key = re.sub(r"[^a-z0-9]+", " ", front.lower()).strip()
        if front_key in seen_fronts:
            continue
        seen_fronts.add(front_key)
        cards.append({"front": front, "back": trim_answer(c["back"]),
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
    """Returns {"answerable": True, "cards": [...]} or {"answerable": False}.

    `history` is a list of the student's earlier questions (strings).
    """
    prompt = build_prompt(question, hits, history, mode)
    for _ in range(retries + 1):
        raw = _chat(prompt, format=CARD_SCHEMA)
        result = validate(parse_json(raw), hits, require_file_coverage=(mode == "study_set"))
        if result is not None:
            return result
    return {"answerable": False}                    # still invalid: refuse rather than guess

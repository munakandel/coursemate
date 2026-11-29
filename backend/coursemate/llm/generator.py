"""
Writing flashcards with the local LLM (Ollama): prompts, follow-up rewriting, the
Ollama call, and topping up when the model returns too few cards. Checking the
cards it returns is in cards.py.
"""
import json
import re

import ollama

from coursemate import config
from coursemate.llm.cards import validate

# Every prompt that reads the evidence STARTS with it, identically (MATERIAL). Ollama
# reuses the work already done on a prompt's opening text, so after the explanation call
# has read the lectures, the cards call only processes its own instructions. With the
# instructions first, each call re-read every lecture: about 3 minutes on a laptop CPU.
MATERIAL = """Course material, as numbered context blocks:

{context}

---
"""

PROMPT = MATERIAL + """You are a teaching assistant creating real question-and-answer flashcards
from the course material above.
{task}

Rules:
- If the context does not contain information for this, return exactly: {{"answerable": false}}
- {count_rule}
- Each card tests ONE fact, and every card tests a DIFFERENT fact. Never repeat a question.
- When the request compares or connects ideas, a card may state how they relate, using the
  blocks for each idea.
- "front" is a standalone study question ending with "?"; "back" is its answer.
- Each answer is at most {max_w} words and is a complete sentence.
- Each card's "sources" lists the NUMBER of every context block it uses, e.g. [2] or [1, 3].
- Only state what the context actually says. Do not use outside knowledge. Do not invent sources.
- Never add numbers, formulas or complexities that are not written in the context.
{coverage_rule}
Return JSON only, in this format:
{{"answerable": true, "cards": [{{"front": "...?", "back": "...", "sources": [1]}}]}}
{history}{explanation}
{request}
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
                    "sources": {"type": "array", "items": {"type": "integer"}, "minItems": 1},
                },
                "required": ["front", "back", "sources"],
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

EXPLAIN_PROMPT = MATERIAL + """You are a teaching assistant helping a student understand their course.
Answer the student's question using ONLY the course material above.

Write a short explanation, at most {max_w} words, for someone studying this course:
- Explain in your own plain sentences; do not just copy lines. Define a term the first
  time you use it.
- Connect ideas that appear in different blocks or lectures, and keep any conditions or
  exceptions the context gives.
- Only state what the context says. You may rephrase and combine it, but do not add
  facts, numbers or formulas it does not contain, and do not use outside knowledge.
- End each sentence with the numbers of the blocks it relies on, like [2] or [1, 4].
If the context does not cover the question, reply exactly: NOT_IN_CONTEXT

Question: {question}
Explanation:"""

CHECK_PROMPT = """You are checking study material against the course text it cites.
For each item below, decide whether it is SUPPORTED by its source text:
- Supported: every claim in it is stated in the source text, or is a faithful rephrasing.
- Not supported: it adds a claim the source text does not make, changes a condition or
  exception, applies a statement to something the source says it about something else,
  or contradicts the source.
Judge only against the source text shown with each item, not your own knowledge.

{items}

Return JSON only: {{"verdicts": [{{"item": 1, "supported": true}}, ...]}} with one verdict per item."""

CHECK_SCHEMA = {
    "type": "object",
    "properties": {"verdicts": {"type": "array", "items": {
        "type": "object",
        "properties": {"item": {"type": "integer"}, "supported": {"type": "boolean"}},
        "required": ["item", "supported"]}}},
    "required": ["verdicts"],
}

NOT_IN_CONTEXT = "NOT_IN_CONTEXT"
_CITATION = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")

# Words that usually mean "depends on the previous question".
_FOLLOW_UP = re.compile(
    r"\b(it|its|they|them|their|this|that|these|those|he|she|his|her|the former|"
    r"the latter|same|what about|how about|and what|tell me more|more detail|"
    r"elaborate|explain more|another example|why is that)\b", re.I)


class GenerationError(RuntimeError):
    """The local LLM could not be reached or failed while generating."""


def _chat(prompt, model=None, **options):
    model = model or config.LLM_MODEL
    extra = {}
    if "deepseek-r1" in model or model.startswith("qwen3"):
        extra["think"] = False                  # reasoning models: answer, don't deliberate
    try:
        return ollama.chat(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            format=options.pop("format", None),
            options={"temperature": config.LLM_TEMPERATURE,
                     # Ollama's default window can be smaller than a study-set prompt,
                     # and it truncates from the START: the rules would vanish silently.
                     "num_ctx": config.LLM_NUM_CTX, **options},
            **extra,
        )["message"]["content"]
    except Exception as exc:                    # connection refused, model missing, ...
        raise GenerationError(
            f"The local model ({model}) is unavailable. Is Ollama running? "
            f"({type(exc).__name__}: {exc})") from exc


# ---------------------------------------------------------------- follow-up questions
def needs_rewrite(question, previous_questions, short_is_follow_up=True):
    """Only spend an LLM call when the question probably leans on earlier ones.

    A very short question ("And BFS?") is usually a follow-up; a short TOPIC
    ("AI security") is not, so callers passing topics set short_is_follow_up=False.
    """
    return bool(previous_questions) and (
        bool(_FOLLOW_UP.search(question))
        or (short_is_follow_up and len(question.split()) <= 3))


def standalone_question(question, previous_questions, short_is_follow_up=True, model=None):
    """Turn "what about its complexity?" into "What is the complexity of A* search?".

    Retrieval only sees this one string, so a follow-up that says "it" would
    otherwise search for nothing in particular. Falls back to the original on any
    problem; a failed rewrite must never block answering.
    """
    if not needs_rewrite(question, previous_questions, short_is_follow_up):
        return question
    prompt = REWRITE_PROMPT.format(
        history="\n".join(f"- {q}" for q in previous_questions[-3:]), question=question)
    try:
        text = _chat(prompt, model=model, temperature=0, num_predict=60).strip()
    except GenerationError:
        return question
    text = text.splitlines()[0].strip().strip('"').strip() if text else ""
    return text if 2 <= len(text.split()) <= 40 else question


# ---------------------------------------------------------------- explanation
def context_blocks(hits):
    """The evidence as numbered blocks; the numbers are what the model cites."""
    return "\n\n".join(f"[{i}] (from {h['source']})\n{h['text']}" for i, h in enumerate(hits, start=1))


def explain(question, hits, model=None):
    """A short explanation of the answer, written from the evidence and citing its blocks
    as [n]. Returns None when the model says the evidence does not cover the question."""
    prompt = EXPLAIN_PROMPT.format(max_w=config.EXPLANATION_WORDS, context=context_blocks(hits),
                                   question=question)
    text = _chat(prompt, model=model, num_predict=2 * config.EXPLANATION_WORDS + 100).strip()
    if not text or NOT_IN_CONTEXT in text[:40].upper().replace(" ", "_"):
        return None
    return text


def render_citations(text, hits):
    """Renumber an explanation's [n] block citations as [1], [2]... in order of first use.

    Returns (text, [source label for each number]). Citations of blocks that don't exist
    are removed, so a student never sees a number that leads nowhere.
    """
    order = []

    def renumber(match):
        nums = set()
        for part in match.group(1).split(","):
            i = int(part)
            if 1 <= i <= len(hits):
                source = hits[i - 1]["source"]
                if source not in order:
                    order.append(source)
                nums.add(order.index(source) + 1)
        return "[" + ", ".join(map(str, sorted(nums))) + "]" if nums else ""

    body = _CITATION.sub(renumber, text)
    body = re.sub(r"[ \t]+([.,;:])", r"\1", body)          # "word [9]." -> "word."
    return body.strip(), order


# ---------------------------------------------------------------- support check
def check_support(cards, hits, explanation=None, model=None):
    """Drop cards (and the explanation) that their cited text does not support.

    One model call sees every card next to the text of the blocks it cites, plus the
    explanation next to the blocks it cites, and returns a verdict per item. Returns
    (kept cards, explanation or None). If the check itself fails, everything is kept:
    a broken check must not silently empty every answer.
    """
    text_of = {}
    for hit in hits:
        text_of.setdefault(hit["source"], []).append(hit["text"])
    items = [(f"Flashcard. Question: {c['front']}\nAnswer: {c['back']}", c["sources"]) for c in cards]
    if explanation:
        cited = {hits[int(n) - 1]["source"] for m in _CITATION.finditer(explanation)
                 for n in m.group(1).split(",") if 1 <= int(n) <= len(hits)}
        if cited:
            items.append((f"Explanation: {_CITATION.sub('', explanation)}", sorted(cited)))
        else:                                # cites nothing: it can't be traced to the course
            explanation = None
    blocks = []
    for i, (claim, sources) in enumerate(items, start=1):
        source_text = "\n".join(f"({s}) " + " ".join(text_of.get(s, [])) for s in sources)
        blocks.append(f"Item {i}\n{claim}\nSource text:\n{source_text}")
    try:
        data = parse_json(_chat(CHECK_PROMPT.format(items="\n\n".join(blocks)), model=model,
                                temperature=0, format=CHECK_SCHEMA))
        verdicts = {v["item"]: v["supported"] for v in data["verdicts"]}
    except (GenerationError, TypeError, KeyError):
        return cards, explanation
    kept = [c for i, c in enumerate(cards, start=1) if verdicts.get(i, True)]
    if explanation and not verdicts.get(len(items), True):
        explanation = None
    return kept, explanation


# ---------------------------------------------------------------- prompt
def build_prompt(question, hits, history=None, mode="question", count=None, topic="",
                 explanation=""):
    """`mode`: "question" (answer it), "topic_set" (cards about `topic`) or "file_set"
    (a study set across the attached files). `count`: exact number of cards wanted.

    Existing cards are deliberately NOT listed here: a 3B model given a "do not repeat
    these" list copies it back as new cards. Repeats are filtered in validate().
    """
    mode = "file_set" if mode == "study_set" else mode
    context = context_blocks(hits)
    if mode == "file_set":
        task = ("Create a useful study set from the attached-file evidence above. The request "
                "is an instruction, so do not reject it for lacking a factual question.")
        request = f"Request: {question}"
    elif mode == "topic_set":
        task = (f'Create a study set about the topic "{topic}" using ONLY the evidence above. '
                "Use only evidence that is about this topic; ignore unrelated blocks.")
        request = f"Topic: {topic}"
    else:
        task = "Answer the student's question using ONLY the evidence above."
        request = f"Question: {question}"
    count_rule = (f"Create exactly {count} flashcard{'s' if count != 1 else ''}." if count
                  else f"Create {config.MIN_CARDS} to {config.MAX_CARDS} flashcards.")
    coverage_rule = ("- You MUST include at least one card sourced from EACH filename represented "
                     "in the evidence. A response that omits a represented file is invalid.\n"
                     if mode == "file_set" else "")
    history_text = ('\nEarlier questions in this chat (only to understand words like "it"; '
                    "not evidence):\n" + "\n".join(f"- {q}" for q in history) + "\n") if history else ""
    explanation_text = ("\nAn explanation of the answer, written from the context. Base the cards "
                        "on it, but cite the context blocks:\n" + explanation + "\n") if explanation else ""
    return PROMPT.format(task=task, count_rule=count_rule, max_w=config.MAX_CARD_WORDS,
                         coverage_rule=coverage_rule, history=history_text,
                         explanation=explanation_text, context=context, request=request)


def parse_json(raw):
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        m = re.search(r"\{.*\}", raw or "", re.S)  # model added extra text around the JSON
        try:
            return json.loads(m.group(0)) if m else None
        except json.JSONDecodeError:
            return None


def generate_cards(question, hits, history=None, mode="question", count=None, avoid=(),
                   topic="", retries=1, model=None, explanation=""):
    """Returns {"answerable": True, "cards": [...]} or {"answerable": False}.

    `avoid` holds questions the chat already has or the student removed; cards that
    repeat or rephrase them are dropped. When `count` is given and fewer valid cards
    come back (a 3B model often stops at 2), the model is asked for the missing ones
    preferring evidence blocks no kept card cites yet, so it has new facts to work
    from instead of the ones it already used. Up to config.TOP_UP_ROUNDS extra calls.
    """
    mode = "file_set" if mode == "study_set" else mode
    limit = count or config.MAX_CARDS
    avoid = list(avoid)

    def attempt(n, evidence, exclude, coverage):
        # Top-up rounds see only the blocks no card cites yet; the explanation's
        # numbers refer to the full list, so it goes with the first attempt only.
        prompt = build_prompt(question, evidence, history, mode, count=n, topic=topic,
                              explanation=explanation if evidence is hits else "")
        return validate(parse_json(_chat(prompt, model=model, format=CARD_SCHEMA)), evidence,
                        require_file_coverage=coverage, limit=n or limit, avoid=exclude)

    result = None
    for _ in range(retries + 1):
        result = attempt(count, hits, avoid, mode == "file_set")
        if result is not None:
            break
    if not result or not result["answerable"]:
        return {"answerable": False}               # still invalid: refuse rather than guess

    cards = result["cards"]
    for _ in range(config.TOP_UP_ROUNDS if count else 0):
        missing = count - len(cards)
        if missing <= 0:
            break
        cited = {source for c in cards for source in c["sources"]}
        # Prefer blocks no card cites yet; one dense slide can still hold more facts.
        fresh = [h for h in hits if h["source"] not in cited] or hits
        extra = attempt(missing, fresh, avoid + cards, False)
        if not extra or not extra["answerable"] or not extra["cards"]:
            break                                   # the evidence has nothing more to give
        cards += extra["cards"]
    return {"answerable": True, "cards": cards[:limit]}

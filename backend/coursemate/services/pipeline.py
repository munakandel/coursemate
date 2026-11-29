"""
The "ask" flow: one student message in, flashcards (or a helpful reply) out.

    1. understand  what is asked: a question, a topic set, a whole-file set, or help
    2. follow-ups  "Is it optimal?" -> "Is A* search optimal?" (LLM, only when needed)
    3. retrieve    evidence from the chat's sources, sized to the number of cards asked
    4. generate    cards, avoiding ones the chat has or the student removed
    5. save        the reply and the cards as one labelled set
"""
from coursemate import config
from coursemate.errors import UserError
from coursemate.llm import catalog, generator
from coursemate.rag import retriever, understand
from coursemate.storage import database as db

EMPTY_PROMPT = "Type a question or a request such as “make 5 flashcards about X”."


def ask(conversation, question):
    """Answer one message in `conversation`. Returns the API response dict.

    Raises UserError(503) if the local model is unreachable (the error is also saved
    to the chat so the conversation shows what happened).
    """
    conversation_id = conversation["id"]
    question = question.strip()
    if not question:
        return {"answerable": False, "kind": "help", "question": question,
                "message": EMPTY_PROMPT, "conversation_id": conversation_id}

    def reply(text, kind, **extra):
        db.add_message(conversation_id, "assistant", text, kind)
        return {"answerable": False, "kind": kind, "question": question, "message": text,
                "conversation_id": conversation_id, **extra}

    history = _earlier_questions(conversation_id)
    db.add_message(conversation_id, "user", question)
    if conversation["title"] == "New conversation":
        db.update_conversation(conversation_id, title=question[:60])
    file_ids = db.conversation_file_ids(conversation_id)
    file_names = [f["filename"] for f in db.list_files() if f["file_id"] in set(file_ids)]

    # 1. What is being asked? (no LLM: instant)
    request = _understand(question, history)
    if request.kind == "help":
        return reply(help_message(file_names), "help")

    # 2. Follow-ups. History is used ONLY for real follow-ups: handing the model
    #    "History of AI" while it answers "AI security" made it drift back.
    model = catalog.current()
    follow_up = request.kind != "file_set" and generator.needs_rewrite(
        request.topic, history, short_is_follow_up=request.kind == "question")
    search_query = (generator.standalone_question(
        request.topic, history, short_is_follow_up=request.kind == "question", model=model)
        if follow_up else request.topic)

    # 3. Evidence
    hits = retrieve(request, search_query, file_ids)
    if not hits:
        return reply(not_found_message(search_query, file_names), "refusal", search_query=search_query)

    # 4. Cards. The chat's cards and the ones the student removed must not come back.
    existing = [{"front": c["front"], "back": c["back"]}
                for c in db.list_cards(conversation_id, include_removed=True)]
    try:
        result = write(request, question, search_query, hits, model,
                       history=history if follow_up else None, avoid=existing)
    except generator.GenerationError as exc:
        print("Generation failed:", exc)
        message = (f"The local model ({model}) is not responding. Start Ollama "
                   f"(`ollama serve`), check `ollama list` shows {model}, and try again.")
        db.add_message(conversation_id, "assistant", message, "error")
        raise UserError(message, status=503) from exc
    if not result["answerable"]:
        return reply(not_found_message(search_query, file_names), "refusal", search_query=search_query)

    # 5. Save as one set, named after the topic, the question, or "All attached files".
    label = {"topic_set": search_query, "file_set": "All attached files"}.get(request.kind, question)
    text = success_message(request, label, result["cards"])
    body, sources = generator.render_citations(result.get("explanation") or "", hits)
    if sources:            # questions: the explanation, traced to its pages, is the chat reply
        listed = "\n".join(f"[{i}] {source}" for i, source in enumerate(sources, start=1))
        text = (f"{body}\n\n{listed}\n\n"
                + success_message(request, label, result["cards"], with_sources=False))
    _, cards = db.add_reply_with_cards(conversation_id, text, result["cards"], label=label)
    return {"answerable": True, "kind": "success", "question": question,
            "search_query": search_query, "request": request.kind, "requested": request.count,
            "label": label, "cards": cards, "message": text, "conversation_id": conversation_id,
            "model": model}


def write(request, question, search_query, hits, model, history=None, avoid=()):
    """Cards from the evidence. A question first gets a short explanation, and its cards
    are written with it. Returns generate_cards()'s result, plus "explanation" (blocks
    cited as [n]) for questions, or {"answerable": False}."""
    explanation = None
    if request.kind == "question" and config.EXPLAIN_FIRST:
        explanation = generator.explain(search_query, hits, model=model)
        if explanation is None:                      # the model says the evidence doesn't cover it
            return {"answerable": False}
    result = generator.generate_cards(
        search_query if request.kind == "question" else question, hits, history=history,
        mode=request.kind, count=request.count, avoid=avoid,
        topic=search_query if request.kind == "topic_set" else "", model=model,
        explanation=explanation or "")
    if not result["answerable"]:
        return result
    if config.CHECK_SUPPORT:                 # drop cards their cited pages don't support
        result["cards"], explanation = generator.check_support(
            result["cards"], hits, explanation=explanation, model=model)
        if not result["cards"]:
            return {"answerable": False}
    if explanation:
        result["explanation"] = explanation
    return result


def retrieve(request, search_query, file_ids):
    """Evidence for the request, enough for the number of cards asked for."""
    count = request.count or 0
    if request.kind == "file_set":
        per_file = max(config.BROAD_CHUNKS_PER_FILE, -(-count // max(len(file_ids), 1)) + 1)
        hits = retriever.representative_chunks(
            file_ids, per_file=per_file, max_chunks=max(config.BROAD_MAX_CHUNKS, count + 4))
        return [h for h in hits if not h["low_value"]] or hits

    k = max(config.TOP_K, count + 3)
    # Topic sets search a wider pool, then focus() keeps what is really on-topic.
    pool = retriever.search(search_query, k=2 * k if request.kind == "topic_set" else k,
                            file_ids=file_ids)
    if not retriever.is_relevant(pool):
        return []
    # Relevance is judged on everything, but exercise slides and contents pages are
    # not handed to the model as evidence.
    hits = [h for h in pool if not h["low_value"]]
    if request.kind == "topic_set":
        hits = retriever.focus(hits, search_query, want=k)[:k]   # drop pages that only say "AI"
    elif config.WHOLE_FILE_CONTEXT:
        # Relevance was judged on the best chunks; the model reads the lectures around them.
        hits = retriever.expand_to_files(hits)
    return hits


def _earlier_questions(conversation_id):
    """The student's own recent questions. Assistant lines ("Created 3 flashcards from
    ...") carry nothing the model can use."""
    return [m["content"] for m in db.recent_messages(conversation_id, limit=20)
            if m["role"] == "user"][-config.HISTORY_QUESTIONS:]


def _understand(question, history):
    request = understand.parse(question)
    if request.more and request.kind == "file_set":
        topic = previous_topic(history)            # "give me 3 more" after "...about AI security"
        if topic:
            request = understand.Request("topic_set", question, topic=topic, count=request.count,
                                         more=True, clamped_from=request.clamped_from)
    return request


def previous_topic(history):
    """The topic of the latest earlier request that had one."""
    for text in reversed(history):
        earlier = understand.parse(text)
        if earlier.kind in ("question", "topic_set") and earlier.topic:
            return earlier.topic
    return ""


# ---------------------------------------------------------------- replies
def _quote(text, limit=80):
    text = " ".join(text.split())
    return f"“{text[:limit]}{'…' if len(text) > limit else ''}”"


def help_message(file_names):
    sources = (f"Sources in this chat: {', '.join(file_names)}." if file_names else
               "This chat has no sources yet: upload a PDF or PPTX, or paste a webpage link, "
               "in the Library.")
    return ("I turn your sources into flashcards. Try:\n"
            "• a question: “What is A* search?”\n"
            "• a topic and a number: “Make 5 flashcards about heuristics”\n"
            "• everything attached: “Generate flashcards for these files”\n"
            "• a follow-up: “Is it optimal?” or “Give me 3 more”\n"
            + sources)


def not_found_message(search_query, file_names):
    if not file_names:
        return ("This chat has no sources yet. Upload a PDF or PPTX, or paste a webpage link, "
                "in the Library, then ask again.")
    return (f"I couldn't find anything about {_quote(search_query)} in "
            f"{', '.join(file_names)}. Try other words, or add a source that covers it.")


def success_message(request, label, cards, with_sources=True):
    made = len(cards)
    text = f"Created {made} flashcard{'s' if made != 1 else ''}"
    if request.kind == "topic_set":
        text += f" about {_quote(label)}"
    elif request.kind == "file_set":
        text += " from the attached files"
    if request.count and made < request.count:
        text += f" (you asked for {request.count}; the sources only supported {made} distinct ones)"
    if request.clamped_from:
        text += f" (I make at most {config.MAX_REQUESTED_CARDS} at a time)"
    if not with_sources:                    # the explanation above already lists them
        return text + "."
    return text + ". Sources: " + "; ".join(sorted({source for card in cards for source in card["sources"]}))

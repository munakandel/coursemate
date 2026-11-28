"""
Which local LLM writes the flashcards.

Teammates have different models installed, so the app lists a catalog of models
that work with CourseMate, marks which ones this machine's Ollama actually has, and
lets the student pick one. The choice is saved per machine (app_settings).

Guidance comes from a benchmark: every model ran the same two tasks on a laptop CPU
(5 cards about "AI security" from a position paper; "Is A* search optimal?" from a
lecture). Re-run it on new hardware or new models and update CATALOG.
"""
from coursemate import config
from coursemate.errors import UserError
from coursemate.storage import database as db

SETTING = "llm_model"

# Ordered by recommendation. Times are measured on a laptop CPU without a graphics card
# (benchmark: 5 cards about a topic, plus one factual question); a GPU is ~10x faster.
CATALOG = [
    {"name": "qwen2.5:7b", "label": "Qwen 2.5 7B", "tier": "Default, best quality for the wait", "speed": "slow",
     "ram_gb": 8, "recommended": True, "time": "~5 min for 5 cards",
     "best_for": "All cards on-topic, full-sentence answers, correct citations; answered the "
                 "A* optimality question correctly. The best choice if you can wait."},
    {"name": "llama3.2:3b", "label": "Llama 3.2 3B", "tier": "Faster, weaker", "speed": "medium",
     "ram_gb": 4, "time": "~2 min for 5 cards",
     "best_for": "Twice as fast as the 7B models and fine for simple definitions, but some "
                 "answers are fragments and it refuses yes/no questions it could answer."},
    {"name": "phi4", "label": "Phi-4 14B", "tier": "Highest quality, very slow", "speed": "very slow",
     "ram_gb": 16, "time": "~8 min for 5 cards",
     "best_for": "The most accurate, complete answers in our test. Needs 16 GB RAM; worth it "
                 "for a final study set or on a machine with a graphics card."},
    {"name": "llama3.1:8b", "label": "Llama 3.1 8B", "tier": "Good, terse", "speed": "slow",
     "ram_gb": 8, "time": "~4 min for 5 cards",
     "best_for": "Correct facts but short, fragment-like answers. Qwen 2.5 7B writes better "
                 "cards in about the same time."},
    {"name": "deepseek-r1:7b", "label": "DeepSeek-R1 7B", "tier": "Reasoning model", "speed": "slow",
     "ram_gb": 8, "time": "~5 min for 5 cards",
     "best_for": "Built for step-by-step maths and logic. For flashcards its answers were "
                 "vague; prefer Qwen 2.5 7B."},
    {"name": "gemma2:2b", "label": "Gemma 2 2B", "tier": "Fastest, weakest", "speed": "fast",
     "ram_gb": 3, "time": "~1 min for 5 cards (expected)",
     "best_for": "Only for old or low-memory laptops. Expect weaker cards and missed counts."},
]

_SPEED_BY_SIZE = [(3, "fast"), (5, "medium"), (10, "slow"), (999, "very slow")]


def _base(name):
    return name[:-len(":latest")] if name.endswith(":latest") else name


def installed():
    """{name: details} of chat models Ollama lists, or None if Ollama isn't running.

    Tags that point at the same weights (llama3.1:latest = llama3.1:8b) are merged;
    "broken" marks models whose files are gone (listed, but they can't run).
    """
    try:
        import ollama
        listing = ollama.list().models
    except Exception:
        return None
    by_digest = {}
    for m in listing:
        family = (m.details.family or "").lower() if m.details else ""
        if "bert" in family or "embed" in m.model:          # embedding models can't chat
            continue
        info = by_digest.setdefault(m.digest, {
            "names": [], "size_gb": round((m.size or 0) / 1e9, 1),
            "params": m.details.parameter_size if m.details else None})
        info["names"].append(_base(m.model))
    out = {}
    for info in by_digest.values():
        # Prefer the explicit tag ("llama3.1:8b") over a bare alias ("llama3.1").
        names = sorted(set(info["names"]), key=lambda n: (":" not in n, n))
        # `ollama list` can show a model whose files are gone; it can't run.
        out[names[0]] = {**info, "aliases": names[1:], "broken": not _loadable(ollama, names[0])}
    return out


def _loadable(ollama, name):
    try:
        ollama.show(name)
        return True
    except Exception:
        return False


def _params_billion(params):
    try:
        return float(str(params).upper().rstrip("B"))
    except (TypeError, ValueError):
        return None


def _match(entry_name, have):
    """The installed tag for a catalog entry, if any ("phi4" matches "phi4:latest")."""
    for name, info in have.items():
        if entry_name in [name] + info["aliases"]:
            return name
    return None


def usable(have):
    """Installed models that can actually run (None stays None: Ollama is down)."""
    return None if have is None else {n: i for n, i in have.items() if not i["broken"]}


def list_models():
    have = installed()
    running = have is not None
    have = have or {}
    models, matched = [], set()
    for entry in CATALOG:
        name = _match(entry["name"], have)
        matched.add(name)
        info = have.get(name, {})
        ok = bool(name) and not info["broken"]
        models.append({**entry, "name": name or entry["name"], "installed": ok,
                       "broken": bool(info.get("broken")), "size_gb": info.get("size_gb"),
                       "aliases": info.get("aliases", []),
                       "pull": None if ok else f"ollama pull {name or entry['name']}"})
    for name, info in have.items():                         # installed, not in the catalog
        if name in matched:
            continue
        size = _params_billion(info["params"])
        speed = next(s for limit, s in _SPEED_BY_SIZE if size is None or size <= limit)
        models.append({"name": name, "label": name, "tier": "Not tested with CourseMate",
                       "speed": speed if size else "unknown", "ram_gb": None,
                       "best_for": f"{info['params'] or 'Unknown'} parameters. Try it on a short "
                                   "question first.",
                       "installed": not info["broken"], "broken": info["broken"],
                       "size_gb": info["size_gb"], "aliases": info["aliases"],
                       "pull": f"ollama pull {name}" if info["broken"] else None})
    return {"ollama_running": running, "selected": current(usable(have) if running else None),
            "default": config.LLM_MODEL, "models": models}


def current(have=None):
    """The model to use: the saved choice if still installed, else the config default,
    else the most recommended installed model."""
    have = usable(installed()) if have is None else have
    saved = db.get_setting(SETTING)
    if not have:                                  # Ollama down: keep the choice, fail later
        return saved or config.LLM_MODEL
    names = {n for name, info in have.items() for n in [name] + info["aliases"]}
    for candidate in (saved, config.LLM_MODEL):
        if candidate and candidate in names:
            return candidate
    for entry in CATALOG:
        name = _match(entry["name"], have)
        if name:
            return name
    return next(iter(have))


def select(name):
    """Save the choice. Raises UserError if this machine can't run the model."""
    have = usable(installed())
    if have is None:
        raise UserError("Ollama is not running, so models can't be checked. Start it with `ollama serve`.")
    names = {n for key, info in have.items() for n in [key] + info["aliases"]}
    if name not in names:
        raise UserError(f"{name} isn't installed on this machine. Run: ollama pull {name}")
    db.set_setting(SETTING, name)
    return name

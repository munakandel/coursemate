"""
Which local LLM writes the flashcards.

Teammates have different models installed, so the app lists a catalog of models
that work with CourseMate, marks which ones this machine's Ollama actually has, and
lets the student pick one. The choice is saved per machine (app_settings).

Guidance comes from benchmark_models.py: every model ran the same two tasks on a
laptop CPU (5 cards about a topic; one factual question). Re-run it on new hardware
or new models and update CATALOG.
"""
import config
import database as db

SETTING = "llm_model"

# Ordered by recommendation. "speed" is per answer on a laptop CPU (no GPU).
CATALOG = [
    {"name": "qwen2.5:7b", "label": "Qwen 2.5 7B", "tier": "Best quality", "speed": "slow",
     "ram_gb": 8, "recommended": True,
     "best_for": "Most reliable cards: follows the requested count and cites correctly. "
                 "Use it when quality matters more than waiting."},
    {"name": "llama3.2:3b", "label": "Llama 3.2 3B", "tier": "Balanced", "speed": "medium",
     "ram_gb": 4,
     "best_for": "Good everyday default on a laptop. Short, clear cards; sometimes "
                 "makes fewer cards than asked."},
    {"name": "llama3.1:8b", "label": "Llama 3.1 8B", "tier": "High quality", "speed": "slow",
     "ram_gb": 8,
     "best_for": "Fuller answers than the 3B models; slower than Llama 3.2."},
    {"name": "gemma2:2b", "label": "Gemma 2 2B", "tier": "Fastest", "speed": "fast",
     "ram_gb": 3,
     "best_for": "Quick checks on an older laptop. Weakest at exact counts and citations."},
    {"name": "phi4", "label": "Phi-4 14B", "tier": "Highest quality, very slow", "speed": "very slow",
     "ram_gb": 16,
     "best_for": "Careful answers to hard questions if you can wait several minutes; "
                 "needs 16 GB RAM. Better on a GPU."},
    {"name": "deepseek-r1:7b", "label": "DeepSeek-R1 7B", "tier": "Reasoning model", "speed": "slow",
     "ram_gb": 8,
     "best_for": "Built for step-by-step reasoning (maths, proofs). Not a good fit for "
                 "short flashcards."},
]

_SPEED_BY_SIZE = [(3, "fast"), (5, "medium"), (10, "slow"), (999, "very slow")]


def _base(name):
    return name[:-len(":latest")] if name.endswith(":latest") else name


def installed():
    """{name: details} of chat models Ollama has, or None if Ollama isn't running.

    Tags that point at the same weights (llama3.1:latest = llama3.1:8b) are merged.
    """
    try:
        import ollama
        listing = ollama.list().models
    except Exception:
        return None
    broken.clear()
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
        if not _loadable(ollama, names[0]):
            broken[names[0]] = info
            continue
        out[names[0]] = {**info, "aliases": names[1:]}
    return out


broken = {}     # listed by Ollama but unusable (files missing): shown with a re-pull hint


def _loadable(ollama, name):
    """`ollama list` can show a model whose files are gone; `show` then fails."""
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


def list_models():
    have = installed()
    running = have is not None
    have = have or {}
    models, matched = [], set()
    for entry in CATALOG:
        name = _match(entry["name"], have)
        if name:
            matched.add(name)
        damaged = next((b for b in broken if entry["name"] in (b, _base(b), b.split(":")[0])), None)
        models.append({**entry, "name": name or entry["name"], "installed": bool(name),
                       "size_gb": have.get(name, {}).get("size_gb"),
                       "aliases": have.get(name, {}).get("aliases", []),
                       "broken": bool(damaged) and not name,
                       "pull": None if name else f"ollama pull {damaged or entry['name']}"})
    for name, info in have.items():                         # installed, not in the catalog
        if name in matched:
            continue
        size = _params_billion(info["params"])
        speed = next(s for limit, s in _SPEED_BY_SIZE if size is None or size <= limit)
        models.append({"name": name, "label": name, "tier": "Not tested with CourseMate",
                       "speed": speed if size else "unknown", "ram_gb": None,
                       "best_for": f"{info['params'] or 'Unknown'} parameters. Try it on a short "
                                   "question first.",
                       "installed": True, "size_gb": info["size_gb"],
                       "aliases": info["aliases"], "pull": None})
    return {"ollama_running": running, "selected": current(have if running else None),
            "default": config.LLM_MODEL, "models": models}


def current(have=None):
    """The model to use: the saved choice if still installed, else the config default,
    else the most recommended installed model."""
    have = installed() if have is None else have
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
    """Save the choice. Raises ValueError if this machine doesn't have the model."""
    have = installed()
    if have is None:
        raise ValueError("Ollama is not running, so models can't be checked. Start it with `ollama serve`.")
    names = {n for key, info in have.items() for n in [key] + info["aliases"]}
    if name not in names:
        raise ValueError(f"{name} isn't installed on this machine. Run: ollama pull {name}")
    db.set_setting(SETTING, name)
    return name

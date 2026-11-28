from types import SimpleNamespace

import ollama
import pytest

from coursemate.errors import UserError

from coursemate import config
from coursemate.storage import database as db
from coursemate.llm import catalog


def fake_model(name, digest, params="3.2B", family="llama", size=2_000_000_000):
    return SimpleNamespace(model=name, digest=digest, size=size,
                           details=SimpleNamespace(family=family, parameter_size=params))


@pytest.fixture
def machine(monkeypatch, client):
    """This 'computer' has llama3.2:3b, llama3.1 under two tags, an untested model and an
    embedding model; it lacks qwen2.5:7b and the others."""
    listing = [fake_model("llama3.2:3b", "aaa"),
               fake_model("llama3.1:latest", "bbb", "8.0B"), fake_model("llama3.1:8b", "bbb", "8.0B"),
               fake_model("mistral:7b", "ccc", "7.2B"),
               fake_model("nomic-embed-text:latest", "ddd", "137M", family="nomic-bert")]
    listing.append(fake_model("gemma2:2b", "eee", "2.6B", family="gemma2"))   # files missing
    monkeypatch.setattr(ollama, "list", lambda: SimpleNamespace(models=listing))

    def show(name):
        if name.startswith("gemma2"):
            raise ollama.ResponseError("model 'gemma2:2b' not found")
        return {}
    monkeypatch.setattr(ollama, "show", show)
    db.delete_setting(catalog.SETTING)
    yield
    db.delete_setting(catalog.SETTING)


def by_name(result):
    return {m["name"]: m for m in result["models"]}


def test_installed_models_are_marked_and_missing_ones_say_how_to_get_them(machine):
    result = catalog.list_models()
    found = by_name(result)
    assert result["ollama_running"]
    assert found["llama3.2:3b"]["installed"] and found["llama3.2:3b"]["pull"] is None
    assert found["qwen2.5:7b"]["installed"] is False
    assert found["qwen2.5:7b"]["pull"] == "ollama pull qwen2.5:7b"
    assert found["llama3.1:8b"]["aliases"] == ["llama3.1"]          # two tags, one entry
    assert found["mistral:7b"]["tier"] == "Not tested with CourseMate"
    assert not any("embed" in name for name in found)              # can't write cards
    # Listed by Ollama but unusable: shown as not installed, with the command to fix it.
    assert found["gemma2:2b"]["installed"] is False and found["gemma2:2b"]["broken"]
    assert found["gemma2:2b"]["pull"] == "ollama pull gemma2:2b"


def test_current_model_falls_back_sensibly(machine, monkeypatch):
    # The default (qwen2.5:7b) isn't installed here: the first installed catalog model is used.
    assert config.LLM_MODEL == "qwen2.5:7b" and catalog.current() == "llama3.2:3b"
    catalog.select("llama3.1")                                       # an alias is fine
    assert catalog.current() == "llama3.1"
    db.set_setting(catalog.SETTING, "qwen2.5:7b")                   # saved, but since uninstalled
    assert catalog.current() == "llama3.2:3b"


def test_selecting_a_missing_model_is_refused(machine):
    with pytest.raises(UserError, match="ollama pull qwen2.5:7b"):
        catalog.select("qwen2.5:7b")


def test_model_api(machine, client):
    assert client.get("/models").json()["selected"] == "llama3.2:3b"
    assert client.put("/models/selected", json={"name": "mistral:7b"}).json() == {"selected": "mistral:7b"}
    assert client.get("/models").json()["selected"] == "mistral:7b"
    assert client.put("/models/selected", json={"name": "phi4"}).status_code == 400


def test_ollama_not_running(monkeypatch, client):
    def down():
        raise ConnectionError("refused")
    monkeypatch.setattr(ollama, "list", down)
    result = catalog.list_models()
    assert result["ollama_running"] is False
    assert all(not m["installed"] for m in result["models"])
    with pytest.raises(UserError, match="not running"):
        catalog.select("llama3.2:3b")


def test_ask_uses_the_selected_model(machine, client, conversation, lecture, monkeypatch):
    from coursemate.llm import generator
    used = []

    def fake_chat(prompt, model=None, **options):
        used.append(model)
        return '{"answerable": true, "cards": [{"front": "What does A* use?", ' \
               '"back": "Path cost plus a heuristic estimate.", "source": 1}]}'
    monkeypatch.setattr(generator, "_chat", fake_chat)
    catalog.select("mistral:7b")
    data = client.post("/ask", json={"question": "What does A* search use?",
                                     "conversation_id": conversation}).json()
    assert data["model"] == "mistral:7b" and set(used) == {"mistral:7b"}

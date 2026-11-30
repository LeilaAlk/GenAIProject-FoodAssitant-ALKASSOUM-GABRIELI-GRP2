"""Tests unitaires : règles métier, garde-fous de l'agent, abstention. Lancer : pytest -q"""
import json, sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from foodassistant import config
from foodassistant.agent import Agent, extract_json
from foodassistant.ingredients import ToolError, convert, line_cost, norm_unit
from foodassistant.kb import load_kb
from foodassistant.llm import LLM, LLMResult
from foodassistant.retrieval import HashingEmbedder, Retriever, build_chunks
from foodassistant.tools import TOOLS, Env, validate


@pytest.fixture(scope="module")
def kb():
    return load_kb(config.DATA_DIR / "seed")


@pytest.fixture()
def env(kb, tmp_path):
    r = Retriever(build_chunks(kb), HashingEmbedder(), "hybrid", cache=False)
    return Env.create(kb, r, tmp_path)


class Scripted(LLM):
    """LLM qui rejoue une liste de réponses (pour tester la boucle sans API)."""
    name = "scripted"
    def __init__(self, replies): self.replies, self.i = list(replies), 0
    def chat(self, system, messages, temperature=0.2, max_tokens=700, salt=""):
        r = self.replies[min(self.i, len(self.replies) - 1)]; self.i += 1
        return LLMResult(r if isinstance(r, str) else json.dumps(r), 100, 20, 0.0)


# ---------------------------------------------------------------- conversions / coûts (calcul à la main)
def test_units(kb):
    t = kb.table
    assert convert(t, 1, "kg", "g") == 1000
    assert convert(t, 2, "tbsp", "ml") == 30
    assert convert(t, 250, "g", "cl", "farine") == pytest.approx(250 / 0.55 / 10)   # densité 0,55 g/ml
    assert convert(t, 3, "piece", "g", "oeuf") == 180                                # 60 g / oeuf
    assert norm_unit("cuillère à soupe") == "tbsp"
    with pytest.raises(ToolError):
        convert(t, 100, "g", "cl")                      # masse → volume sans ingrédient
    with pytest.raises(ToolError):
        norm_unit("parsec")


def test_cost(kb):
    assert line_cost(kb.table, "oeuf", 6, "piece")[0] == pytest.approx(2.10)         # 6 × 0,35
    assert line_cost(kb.table, "lait", 500, "ml")[0] == pytest.approx(0.55)          # 0,5 l × 1,10
    assert line_cost(kb.table, "farine", 250, "g")[0] == pytest.approx(0.30)         # 0,25 kg × 1,20
    assert line_cost(kb.table, "truffe", 10, "g")[0] is None                          # prix inconnu → signalé, pas inventé


def test_compute_cost_tool_flags_unknown(env):
    r = TOOLS["compute_cost"].call(env, {"items": [{"name": "truffe", "quantity": 10, "unit": "g"}, {"name": "oeuf", "quantity": 2, "unit": "piece"}]})
    assert r["total_eur"] == pytest.approx(0.70) and r["unknown_prices"][0]["name"] == "truffe"


# ---------------------------------------------------------------- validation de schéma
def test_schema_validation():
    s = TOOLS["generate_shopping_list"].schema
    assert validate(s, {"recipe_ids": ["crepes"], "servings": 4}) == []
    assert validate(s, {"recipe_ids": [], "servings": 4})
    assert validate(s, {"recipe_ids": ["crepes"], "servings": 99})
    assert validate(s, {"recipe_ids": ["crepes"]})
    assert validate(s, {"recipe_ids": ["crepes"], "servings": 2, "inconnu": 1})


def test_extract_json():
    assert extract_json('Voici :\n```json\n{"final": "ok {x}"}\n```') == {"final": "ok {x}"}
    assert extract_json("pas de json") is None


# ---------------------------------------------------------------- règles métier en code
def test_allergy_rule_blocks_shopping_list(env):
    with pytest.raises(ToolError, match="Règle métier"):
        TOOLS["generate_shopping_list"].call(env, {"recipe_ids": ["crepes"], "servings": 4, "allergies": ["gluten"]})
    assert env.lists == []


def test_search_recipes_excludes_allergens(env):
    r = TOOLS["search_recipes"].call(env, {"ingredients": ["oeuf", "fromage râpé"], "allergies": ["lait"]})
    assert all("lait" not in env.kb.recipe_allergens(x["id"]) for x in r["results"])


def test_shopping_list_deducts_pantry_and_staples(env):
    r = TOOLS["generate_shopping_list"].call(env, {"recipe_ids": ["crepes"], "servings": 4, "pantry": ["farine"]}, dry_run=True)
    names = {i["name"] for i in r["items"]}
    assert "farine" not in names and "sel" not in names and "oeuf" in names


# ---------------------------------------------------------------- agent : confirmation obligatoire
ACT = {"tool": "generate_shopping_list", "args": {"recipe_ids": ["crepes"], "servings": 4}}


def test_write_tool_never_runs_without_confirmation(env, tmp_path):
    ag = Agent(Scripted([ACT, {"final": "ok"}]))
    o = ag.run("liste crêpes", env, confirm=None)
    assert o.status == "pending_confirmation" and env.lists == [] and not (tmp_path / "shopping_lists").exists()


def test_refused_confirmation_writes_nothing(env):
    ag = Agent(Scripted([ACT, {"final": "Rien n'a été envoyé."}]))
    o = ag.run("liste crêpes", env, confirm=lambda *a: False)
    assert o.status == "done" and env.lists == []


def test_accepted_confirmation_writes_list(env, tmp_path):
    ag = Agent(Scripted([ACT, {"final": "Liste envoyée."}]))
    o = ag.run("liste crêpes", env, confirm=lambda *a: True)
    assert o.status == "done" and len(env.lists) == 1 and list((tmp_path / "shopping_lists").glob("*.txt"))


def test_resume_after_pending(env):
    ag = Agent(Scripted([ACT, {"final": "Envoyée."}]))
    o = ag.run("liste crêpes", env, confirm=None)
    o2 = ag.resume(o.state, True, env)
    assert o2.status == "done" and len(env.lists) == 1


# ---------------------------------------------------------------- agent : boucle bornée, erreurs renvoyées au modèle
def test_loop_is_bounded_by_steps(env):
    ag = Agent(Scripted([{"tool": "search_docs", "args": {"query": "crêpes"}}]), max_steps=4)
    o = ag.run("crêpes ?", env)
    assert o.status == "stopped" and o.stop_reason == "max_steps" and o.steps == 4


def test_loop_is_bounded_by_tokens(env):
    ag = Agent(Scripted([{"tool": "search_docs", "args": {"query": "crêpes"}}]), max_steps=50, max_tokens=500)
    assert ag.run("crêpes ?", env).stop_reason == "max_tokens"


def test_tool_error_is_returned_to_model_and_model_recovers(env):
    llm = Scripted([{"tool": "get_recipe", "args": {"recipe_id": "n-existe-pas"}}, {"tool": "get_recipe", "args": {"recipe_id": "crepes"}}, {"final": "ok"}])
    ag = Agent(llm)
    o = ag.run("recette", env)
    assert o.status == "done" and env.tool_calls == ["get_recipe", "get_recipe"]


def test_invalid_args_rejected_without_running_tool(env):
    ag = Agent(Scripted([{"tool": "compute_cost", "args": {"items": "pas une liste"}}, {"final": "ok"}]))
    ag.run("coût", env)
    assert env.tool_calls == []


def test_invalid_json_gives_up_after_retries(env):
    o = Agent(Scripted(["du texte libre sans JSON"])).run("?", env)
    assert o.status == "stopped" and o.stop_reason == "invalid_json"


# ---------------------------------------------------------------- abstention
def test_abstention_gate(env):
    r = env.retriever
    assert r.should_abstain("Comment prépare-t-on des sushis ?")[0]
    assert not r.should_abstain("Quels sont les ingrédients des crêpes ?")[0]
    assert r.should_abstain("???")[0]


def test_retrieval_finds_gold(env):
    hits = env.retriever.search("ingrédients de la ratatouille", 5)
    assert "recipe:ratatouille" in [h.chunk.doc_id for h in hits]


# ---------------------------------------------------------------- jeu de test
def test_tests_jsonl_is_valid():
    cases = [json.loads(l) for l in open(config.TESTS_FILE, encoding="utf-8") if l.strip()]
    from collections import Counter
    c = Counter(x["type"] for x in cases)
    assert len(cases) >= 40 and c["doc"] >= 20 and c["absent"] >= 5 and c["task"] >= 10 and c["ambiguous"] >= 5
    assert len({x["id"] for x in cases}) == len(cases)

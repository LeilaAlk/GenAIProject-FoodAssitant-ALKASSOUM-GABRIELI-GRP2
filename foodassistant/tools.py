"""Outils de l'agent : schémas JSON, validation maison, règles métier en code, action avec confirmation.

Classement par effet :
  read    : lit des données, sans effet de bord
  compute : calcul pur
  write   : action à effet de bord → confirmation de l'utilisateur obligatoire avant exécution
"""
from __future__ import annotations
import json, time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .ingredients import ToolError, convert, line_cost, norm_allergen, norm_unit, dim, to_base, UNIT_LABELS
from .kb import KB
from .retrieval import Retriever
from .textutil import content_tokens, norm


# ------------------------------------------------------------------ validateur de schéma JSON (sans dépendance)
def validate(schema: dict, value, path: str = "args") -> list[str]:
    errs: list[str] = []
    t = schema.get("type")
    pytypes = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict}
    if t and not isinstance(value, pytypes[t]) or (t in ("integer", "number") and isinstance(value, bool)):
        return [f"{path} doit être de type {t}"]
    if "enum" in schema and value not in schema["enum"]:
        errs.append(f"{path} doit être parmi {schema['enum']}")
    if t in ("integer", "number"):
        if "minimum" in schema and value < schema["minimum"]:
            errs.append(f"{path} doit être ≥ {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errs.append(f"{path} doit être ≤ {schema['maximum']}")
    if t == "string" and "minLength" in schema and len(value) < schema["minLength"]:
        errs.append(f"{path} est trop court")
    if t == "array":
        if "minItems" in schema and len(value) < schema["minItems"]:
            errs.append(f"{path} doit contenir au moins {schema['minItems']} élément(s)")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errs.append(f"{path} doit contenir au plus {schema['maxItems']} élément(s)")
        for i, v in enumerate(value):
            errs += validate(schema.get("items", {}), v, f"{path}[{i}]")
    if t == "object":
        for r in schema.get("required", []):
            if r not in value:
                errs.append(f"{path}.{r} est obligatoire")
        props = schema.get("properties", {})
        for k, v in value.items():
            if k not in props:
                errs.append(f"{path}.{k} n'existe pas (champs autorisés : {sorted(props)})")
            else:
                errs += validate(props[k], v, f"{path}.{k}")
    return errs


# ------------------------------------------------------------------ environnement d'une session / d'un cas de test
@dataclass
class Env:
    kb: KB
    retriever: Retriever
    out_dir: Path
    pantry: set[str] = field(default_factory=set)        # noms canoniques déjà possédés
    allergies: set[str] = field(default_factory=set)
    tool_calls: list[str] = field(default_factory=list)  # pour vérifier l'état final
    costs: list[float] = field(default_factory=list)
    lists: list[dict] = field(default_factory=list)      # listes de courses réellement écrites

    @classmethod
    def create(cls, kb, retriever, out_dir, pantry=(), allergies=()):
        e = cls(kb, retriever, Path(out_dir))
        e.pantry = {kb.table.canon(p) for p in pantry}
        e.allergies = {norm_allergen(a) for a in allergies}
        return e


@dataclass
class Tool:
    name: str
    effect: str                 # read | compute | write
    description: str
    schema: dict
    fn: Callable
    def call(self, env: Env, args: dict, dry_run: bool = False):
        return self.fn(env, dry_run=dry_run, **args) if self.effect == "write" else self.fn(env, **args)


def _scale(kb: KB, rid: str, servings: int | None):
    r = kb.recipes[rid]
    f = (servings or r["servings"]) / r["servings"]
    out = []
    for i in r["ingredients"]:
        q = i.get("qty")
        out.append({"name": i["name"], "quantity": round(q * f, 2) if q is not None else None, "unit": i.get("unit") or "piece"})
    return out


def _qty_str(q):
    return f"{q:g}"


# ------------------------------------------------------------------ outils
def search_docs(env: Env, query: str, k: int = 5):
    abstain, diag = env.retriever.should_abstain(query)
    if abstain:
        return {"results": [], "note": "Aucun document pertinent : le corpus ne contient pas cette information. Réponds [[ABSTENTION]]."}
    hits = env.retriever.search(query, k)
    return {"results": [{"doc_id": h.chunk.doc_id, "title": h.chunk.title, "section": h.chunk.section,
                         "extract": h.chunk.text[:420], "score": round(h.score, 3)} for h in hits]}


def search_recipes(env: Env, ingredients: list[str], max_results: int = 5, allergies: list[str] | None = None):
    kb = env.kb
    have = {kb.table.canon(i) for i in ingredients} | env.pantry
    wanted = {kb.table.canon(i) for i in ingredients}
    allerg = env.allergies | {norm_allergen(a) for a in (allergies or [])}
    cand: dict[str, int] = {}                                  # recipe_id -> meilleur rang retriever
    for h in env.retriever.search("recette avec " + ", ".join(ingredients), 10):
        if h.chunk.doc_type == "recipe":
            cand.setdefault(h.chunk.doc_id.split(":", 1)[1], h.rank)
    for rid in kb.recipes:                                     # + filtre structuré (jamais manquer une recette qui contient l'ingrédient)
        if wanted & set(kb.recipe_canon_ingredients(rid)):
            cand.setdefault(rid, 99)
    out = []
    for rid, rank in cand.items():
        if kb.recipe_allergens(rid) & allerg:
            continue
        r = kb.recipes[rid]
        ings = [kb.table.canon(i["name"]) for i in r["ingredients"]]
        row = kb.table
        non_staple = [c for c in ings if not (row.rows.get(c) and row.rows[c].staple)]
        matched = sorted({c for c in non_staple if c in wanted})
        missing = sorted({c for c in non_staple if c not in have})
        if not matched:
            continue
        out.append({"id": rid, "title": r["title"], "servings": r["servings"], "matched": matched, "missing": missing, "_k": (-len(matched), len(missing), rank)})
    out.sort(key=lambda x: x["_k"])
    for o in out:
        o.pop("_k")
    note = "Aucune recette compatible (ingrédients/allergies)." if not out else None
    res = {"results": out[:max_results]}
    if note:
        res["note"] = note
    return res


def get_recipe(env: Env, recipe_id: str, servings: int | None = None):
    rid = recipe_id.replace("recipe:", "")
    if rid not in env.kb.recipes:
        raise ToolError(f"Recette inconnue : '{recipe_id}'. Utilise un id renvoyé par search_recipes / search_docs.")
    r = env.kb.recipes[rid]
    return {"id": rid, "title": r["title"], "servings": servings or r["servings"], "ingredients": _scale(env.kb, rid, servings),
            "steps": r["steps"], "allergens": sorted(env.kb.recipe_allergens(rid)), "source": r.get("source"), "doc_id": f"recipe:{rid}"}


def convert_units(env: Env, value: float, from_unit: str, to_unit: str, ingredient: str | None = None):
    res = convert(env.kb.table, value, from_unit, to_unit, ingredient)
    return {"value": round(res, 3), "unit": norm_unit(to_unit), "from": f"{value:g} {norm_unit(from_unit)}", "ingredient": ingredient}


def compute_cost(env: Env, items: list[dict]):
    lines, total, unknown = [], 0.0, []
    for it in items:
        if it["quantity"] <= 0:
            raise ToolError(f"Quantité invalide pour '{it['name']}' : {it['quantity']}")
        c, why = line_cost(env.kb.table, it["name"], it["quantity"], it["unit"])
        if c is None:
            unknown.append({"name": it["name"], "reason": why})
        else:
            total += c
            lines.append({"name": it["name"], "quantity": it["quantity"], "unit": it["unit"], "cost_eur": round(c, 2)})
    env.costs.append(round(total, 2))
    return {"total_eur": round(total, 2), "lines": lines, "unknown_prices": unknown,
            "note": "Prix indicatifs issus de data/ingredients.csv (Open Food Facts n'a pas de prix fiables)."}


def generate_shopping_list(env: Env, recipe_ids: list[str], servings: int, pantry: list[str] | None = None,
                           allergies: list[str] | None = None, dry_run: bool = False):
    kb = env.kb
    allerg = env.allergies | {norm_allergen(a) for a in (allergies or [])}
    have = set(env.pantry) | {kb.table.canon(p) for p in (pantry or [])}
    agg: dict[tuple[str, str], float] = {}
    titles, skipped = [], set()
    for rid in recipe_ids:
        rid = rid.replace("recipe:", "")
        if rid not in kb.recipes:
            raise ToolError(f"Recette inconnue : '{rid}'.")
        bad = kb.recipe_allergens(rid) & allerg
        if bad:   # RÈGLE MÉTIER vérifiée par du code, pas par le LLM
            raise ToolError(f"Règle métier : la recette '{kb.recipes[rid]['title']}' contient {sorted(bad)} (allergie déclarée). Choisis une autre recette.")
        titles.append(kb.recipes[rid]["title"])
        for it in _scale(kb, rid, servings):
            if it["quantity"] is None:
                continue
            canon = kb.table.canon(it["name"])
            row = kb.table.rows.get(canon)
            if row and row.staple:
                continue
            if canon in have:
                skipped.add(canon)
                continue
            tgt = {"kg": "g", "l": "ml", "piece": "piece"}[row.per] if row else None
            try:       # on ramène chaque ligne à l'unité de prix de l'ingrédient (g, ml ou pièce)
                base, d = convert(kb.table, it["quantity"], it["unit"], tgt, canon), tgt
            except (ToolError, TypeError):
                base, d = to_base(kb.table, it["quantity"], it["unit"])
            agg[(canon, d)] = agg.get((canon, d), 0.0) + base
    items, total, unknown = [], 0.0, []
    for (canon, d), q in sorted(agg.items()):
        unit = {"g": "g", "ml": "ml", "piece": "piece"}[d]
        c, _ = line_cost(kb.table, canon, q, unit)
        if c is None:
            unknown.append(canon)
        else:
            total += c
        items.append({"name": canon, "quantity": round(q, 1), "unit": unit, "est_cost_eur": None if c is None else round(c, 2)})
    result = {"recipes": titles, "servings": servings, "items": items, "total_estimate_eur": round(total, 2),
              "already_have_skipped": sorted(skipped), "unknown_prices": unknown}
    if dry_run:
        return {**result, "preview": True}
    d = env.out_dir / "shopping_lists"
    d.mkdir(parents=True, exist_ok=True)
    stamp = f"{int(time.time()*1000)}"
    (d / f"liste_{stamp}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (d / f"liste_{stamp}.txt").write_text("Liste de courses — " + ", ".join(titles) + "\n" +
        "\n".join(f"- {i['name']} : {_qty_str(i['quantity'])} {i['unit']}" for i in items), encoding="utf-8")
    with open(env.out_dir / "outbox.log", "a", encoding="utf-8") as f:   # « envoi » simulé
        f.write(f"[{time.strftime('%F %T')}] liste envoyée : {', '.join(titles)} ({len(items)} lignes)\n")
    env.lists.append(result)
    return {**result, "status": "envoyée", "file": f"shopping_lists/liste_{stamp}.txt"}


_ING_ITEM = {"type": "object", "required": ["name", "quantity", "unit"], "properties": {
    "name": {"type": "string", "minLength": 1}, "quantity": {"type": "number"}, "unit": {"type": "string"}}}

TOOLS: dict[str, Tool] = {t.name: t for t in [
    Tool("search_docs", "read", "Recherche dans le corpus (recettes Wikibooks et fiches produits Open Food Facts). À utiliser pour toute question de connaissance ; cite doc_id dans la réponse.",
         {"type": "object", "required": ["query"], "properties": {"query": {"type": "string", "minLength": 2}, "k": {"type": "integer", "minimum": 1, "maximum": 10}}}, search_docs),
    Tool("search_recipes", "read", "Trouve des recettes à partir d'ingrédients disponibles (anti-gaspi). Renvoie id, ingrédients couverts et manquants. Exclut les recettes contenant un allergène déclaré.",
         {"type": "object", "required": ["ingredients"], "properties": {"ingredients": {"type": "array", "minItems": 1, "items": {"type": "string"}},
          "max_results": {"type": "integer", "minimum": 1, "maximum": 10}, "allergies": {"type": "array", "items": {"type": "string"}}}}, search_recipes),
    Tool("get_recipe", "read", "Renvoie une recette complète (ingrédients adaptés au nombre de personnes, étapes, allergènes).",
         {"type": "object", "required": ["recipe_id"], "properties": {"recipe_id": {"type": "string"}, "servings": {"type": "integer", "minimum": 1, "maximum": 12}}}, get_recipe),
    Tool("convert_units", "compute", f"Convertit une quantité. Unités : {', '.join(UNIT_LABELS)}. 'ingredient' est requis pour passer de masse à volume ou à pièces.",
         {"type": "object", "required": ["value", "from_unit", "to_unit"], "properties": {"value": {"type": "number"}, "from_unit": {"type": "string"}, "to_unit": {"type": "string"}, "ingredient": {"type": "string"}}}, convert_units),
    Tool("compute_cost", "compute", "Calcule le coût (€) d'une liste d'ingrédients avec quantités, à partir de la table de prix. Signale les prix inconnus.",
         {"type": "object", "required": ["items"], "properties": {"items": {"type": "array", "minItems": 1, "items": _ING_ITEM}}}, compute_cost),
    Tool("generate_shopping_list", "write", "ACTION : génère et ENVOIE la liste de courses de recettes (déduit les ingrédients déjà possédés, ignore sel/poivre/eau). Une confirmation de l'utilisateur est demandée automatiquement avant exécution. Renseigne 'pantry' et 'allergies' si l'utilisateur les mentionne.",
         {"type": "object", "required": ["recipe_ids", "servings"], "properties": {"recipe_ids": {"type": "array", "minItems": 1, "maxItems": 7, "items": {"type": "string"}},
          "servings": {"type": "integer", "minimum": 1, "maximum": 12}, "pantry": {"type": "array", "items": {"type": "string"}}, "allergies": {"type": "array", "items": {"type": "string"}}}}, generate_shopping_list),
]}


def tools_prompt() -> str:
    lines = []
    for t in TOOLS.values():
        lines.append(f"- {t.name} [{t.effect}] : {t.description}\n  schéma : {json.dumps(t.schema, ensure_ascii=False)}")
    return "\n".join(lines)

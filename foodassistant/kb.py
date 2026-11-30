"""Base de connaissances : recettes, fiches produits, table d'ingrédients."""
from __future__ import annotations
import json
from dataclasses import dataclass, field
from pathlib import Path

from . import config
from .ingredients import IngredientTable


@dataclass
class KB:
    recipes: dict[str, dict]
    foods: dict[str, dict]
    table: IngredientTable
    corpus_dir: Path

    def recipe_allergens(self, rid: str) -> set[str]:
        out: set[str] = set()
        for ing in self.recipes[rid]["ingredients"]:
            row = self.table.resolve(ing["name"])
            if row:
                out |= row.allergens
        return out

    def recipe_canon_ingredients(self, rid: str) -> list[str]:
        return [self.table.canon(i["name"]) for i in self.recipes[rid]["ingredients"]]


def _read_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    with open(p, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def load_kb(corpus_dir: Path | None = None) -> KB:
    cd = Path(corpus_dir or config.CORPUS_DIR)
    recipes = {r["id"]: r for r in _read_jsonl(cd / "recipes.jsonl")}
    foods = {r["id"]: r for r in _read_jsonl(cd / "foods.jsonl")}
    if not recipes:
        raise FileNotFoundError(f"Aucune recette dans {cd}. Lancez scripts/make_seed_data.py ou scripts/build_corpus.py.")
    return KB(recipes, foods, IngredientTable(config.DATA_DIR / "ingredients.csv"), cd)

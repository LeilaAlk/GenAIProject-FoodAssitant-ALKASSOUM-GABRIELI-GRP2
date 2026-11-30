"""Table d'ingrédients (prix, densités, allergènes) et conversion d'unités.

Tout ce module est du code déterministe : c'est lui qui porte les règles métier
(conversion, coût, allergènes), pas le LLM.
"""
from __future__ import annotations
import csv
from dataclasses import dataclass, field
from pathlib import Path

from .textutil import norm, stem


class ToolError(Exception):
    """Erreur d'outil renvoyée au modèle (il peut se corriger)."""


# ---------------------------------------------------------------- unités
_UNIT_ALIASES = {
    "g": "g", "gr": "g", "gramme": "g", "grammes": "g",
    "kg": "kg", "kilo": "kg", "kilos": "kg", "kilogramme": "kg", "kilogrammes": "kg",
    "mg": "mg",
    "ml": "ml", "millilitre": "ml", "millilitres": "ml",
    "cl": "cl", "centilitre": "cl", "centilitres": "cl",
    "dl": "dl", "decilitre": "dl", "décilitre": "dl", "decilitres": "dl",
    "l": "l", "litre": "l", "litres": "l",
    "tsp": "tsp", "cuillère à café": "tsp", "cuillere a cafe": "tsp", "c. à café": "tsp", "càc": "tsp", "cac": "tsp", "cc": "tsp",
    "cuillères à café": "tsp", "teaspoon": "tsp",
    "tbsp": "tbsp", "cuillère à soupe": "tbsp", "cuillere a soupe": "tbsp", "c. à soupe": "tbsp", "càs": "tbsp", "cas": "tbsp", "cs": "tbsp",
    "cuillères à soupe": "tbsp", "tablespoon": "tbsp",
    "cup": "cup", "tasse": "cup", "tasses": "cup",
    "piece": "piece", "pièce": "piece", "pièces": "piece", "pieces": "piece", "pcs": "piece", "unité": "piece", "unite": "piece", "u": "piece",
    "gousse": "piece", "gousses": "piece", "tranche": "piece", "tranches": "piece", "pot": "piece", "boîte": "piece", "boite": "piece",
    "botte": "piece", "bouquet": "piece", "pincée": "piece", "pincee": "piece", "sachet": "piece", "": "piece",
}
MASS_G = {"mg": 0.001, "g": 1.0, "kg": 1000.0}
VOL_ML = {"ml": 1.0, "cl": 10.0, "dl": 100.0, "l": 1000.0, "tsp": 5.0, "tbsp": 15.0, "cup": 240.0}
UNIT_LABELS = ["g", "kg", "mg", "ml", "cl", "dl", "l", "tsp", "tbsp", "cup", "piece"]


def norm_unit(u: str | None) -> str:
    key = (u or "").strip().lower()
    if key in _UNIT_ALIASES:
        return _UNIT_ALIASES[key]
    key2 = norm(key)
    for k, v in _UNIT_ALIASES.items():
        if norm(k) == key2:
            return v
    raise ToolError(f"Unité inconnue : '{u}'. Unités acceptées : {', '.join(UNIT_LABELS)}.")


def dim(unit: str) -> str:
    if unit in MASS_G:
        return "mass"
    if unit in VOL_ML:
        return "vol"
    return "piece"


# ---------------------------------------------------------------- table
@dataclass
class Ingredient:
    name: str
    aliases: list[str]
    price_eur: float
    per: str                      # kg | l | piece
    density: float | None
    piece_g: float | None
    allergens: set[str] = field(default_factory=set)
    staple: bool = False


ALLERGEN_SYNONYMS = {
    "lactose": "lait", "laitage": "lait", "produits laitiers": "lait", "laitiers": "lait",
    "oeuf": "oeufs", "oeufs": "oeufs", "œuf": "oeufs", "œufs": "oeufs",
    "blé": "gluten", "ble": "gluten", "gluten": "gluten",
    "arachide": "arachides", "noix": "fruits à coque", "fruits à coque": "fruits à coque", "fruits a coque": "fruits à coque",
    "poissons": "poisson", "poisson": "poisson", "moutarde": "moutarde", "lait": "lait",
}


def norm_allergen(a: str) -> str:
    a = (a or "").strip().lower()
    return ALLERGEN_SYNONYMS.get(a, ALLERGEN_SYNONYMS.get(norm(a), a))


def _f(x):
    return float(x) if str(x).strip() not in ("", "None") else None


class IngredientTable:
    def __init__(self, path: Path):
        self.rows: dict[str, Ingredient] = {}
        self._alias: dict[str, str] = {}
        with open(path, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                ing = Ingredient(
                    name=r["name"], aliases=[a for a in r["aliases"].split(";") if a],
                    price_eur=float(r["price_eur"]), per=r["per"], density=_f(r["density_g_ml"]), piece_g=_f(r["piece_g"]),
                    allergens={norm_allergen(a) for a in r["allergens"].split(";") if a}, staple=r["staple"] == "1")
                self.rows[ing.name] = ing
                for a in [ing.name] + ing.aliases:
                    self._alias[self._key(a)] = ing.name

    @staticmethod
    def _key(s: str) -> str:
        return " ".join(stem(t) for t in norm(s).replace("'", " ").split())

    def resolve(self, name: str) -> Ingredient | None:
        k = self._key(name)
        if k in self._alias:
            return self.rows[self._alias[k]]
        # inclusion : "farine de blé t55" ~ "farine" ; on garde le plus long alias inclus
        best, best_len = None, 0
        for a, canon in self._alias.items():
            if len(a) >= 3 and (f" {a} " in f" {k} ") and len(a) > best_len:
                best, best_len = canon, len(a)
        return self.rows[best] if best else None

    def canon(self, name: str) -> str:
        r = self.resolve(name)
        return r.name if r else norm(name).strip()


# ---------------------------------------------------------------- conversion
def to_base(table: IngredientTable, qty: float, unit: str, ingredient: str | None = None) -> tuple[float, str]:
    """Ramène (qty, unit) à une unité de base : g, ml ou piece."""
    u = norm_unit(unit)
    if u in MASS_G:
        return qty * MASS_G[u], "g"
    if u in VOL_ML:
        return qty * VOL_ML[u], "ml"
    return qty, "piece"


def convert(table: IngredientTable, value: float, from_unit: str, to_unit: str, ingredient: str | None = None) -> float:
    fu, tu = norm_unit(from_unit), norm_unit(to_unit)
    amount, base = to_base(table, value, fu)
    ing = table.resolve(ingredient) if ingredient else None
    if ingredient and ing is None:
        raise ToolError(f"Ingrédient inconnu : '{ingredient}' (nécessaire pour convertir entre masse, volume et pièces).")
    target_dim = dim(tu)
    # 1) passer à la dimension cible
    if base == "g" and target_dim == "vol":
        if not ing or not ing.density:
            raise ToolError("Conversion masse → volume impossible sans ingrédient connu avec une densité.")
        amount, base = amount / ing.density, "ml"
    elif base == "ml" and target_dim == "mass":
        if not ing or not ing.density:
            raise ToolError("Conversion volume → masse impossible sans ingrédient connu avec une densité.")
        amount, base = amount * ing.density, "g"
    elif base == "piece" and target_dim == "mass":
        if not ing or not ing.piece_g:
            raise ToolError("Conversion pièces → masse impossible : poids d'une pièce inconnu pour cet ingrédient.")
        amount, base = amount * ing.piece_g, "g"
    elif base == "g" and target_dim == "piece":
        if not ing or not ing.piece_g:
            raise ToolError("Conversion masse → pièces impossible : poids d'une pièce inconnu pour cet ingrédient.")
        amount, base = amount / ing.piece_g, "piece"
    elif base == "piece" and target_dim == "vol":
        if not ing or not ing.piece_g or not ing.density:
            raise ToolError("Conversion pièces → volume impossible pour cet ingrédient.")
        amount, base = amount * ing.piece_g / ing.density, "ml"
    elif base == "ml" and target_dim == "piece":
        if not ing or not ing.piece_g or not ing.density:
            raise ToolError("Conversion volume → pièces impossible pour cet ingrédient.")
        amount, base = amount * ing.density / ing.piece_g, "piece"
    # 2) de l'unité de base vers l'unité cible
    if target_dim == "mass":
        return amount / MASS_G[tu]
    if target_dim == "vol":
        return amount / VOL_ML[tu]
    return amount


def line_cost(table: IngredientTable, name: str, qty: float, unit: str) -> tuple[float | None, str | None]:
    """Coût d'une ligne (€). Retourne (None, raison) si le prix ne peut pas être calculé."""
    ing = table.resolve(name)
    if ing is None:
        return None, "ingrédient absent de la table de prix"
    target = {"kg": "kg", "l": "l", "piece": "piece"}[ing.per]
    try:
        q = convert(table, qty, unit, target, ing.name)
    except ToolError as e:
        return None, str(e)
    return round(q * ing.price_eur, 4), None

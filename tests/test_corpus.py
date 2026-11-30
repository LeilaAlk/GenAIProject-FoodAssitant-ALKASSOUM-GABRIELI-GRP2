import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from build_corpus import parse_ingredient, parse_wikitext

WT = """{{Recette}}
== Ingrédients ==
* 250 g de [[farine]]
* 3 œufs
* 1/2 litre de lait
* 2 cuillères à soupe de sucre (en poudre)
* une pincée de sel
== Préparation ==
# Mélanger la [[farine]] et les œufs.
# Ajouter le lait peu à peu.
# Cuire dans une poêle.
Pour 4 personnes.
"""

def test_parse_ingredient():
    assert parse_ingredient("250 g de [[farine]]") == {"name": "farine", "qty": 250.0, "unit": "g"}
    assert parse_ingredient("3 œufs") == {"name": "œufs", "qty": 3.0, "unit": "piece"}
    assert parse_ingredient("1/2 litre de lait") == {"name": "lait", "qty": 0.5, "unit": "l"}
    assert parse_ingredient("2 cuillères à soupe de sucre (en poudre)") == {"name": "sucre", "qty": 2.0, "unit": "tbsp"}

def test_parse_wikitext():
    r = parse_wikitext("Livre de cuisine/Crêpes", WT)
    assert r["title"] == "Crêpes" and len(r["ingredients"]) == 5 and len(r["steps"]) == 3


def test_parse_spoon_abbreviations():
    assert parse_ingredient("1 c.à.c levure")["unit"] == "tsp"
    assert parse_ingredient("2 c.à.s. de pastis") == {"name": "pastis", "qty": 2.0, "unit": "tbsp"}
    assert parse_ingredient("1 c. à soupe de farine") == {"name": "farine", "qty": 1.0, "unit": "tbsp"}
    assert parse_ingredient("2 cuillérées à café d'anis en poudre")["name"] == "anis en poudre"


def test_parse_wikitext_title_above_ingredients_and_subheadings():
    cake = "== Recette du cake ==\n=== Ingrédients ===\n* 125 g de sucre\n* 3 œufs\n* 200 g de farine\n=== Préparation ===\n# Mélanger.\n# Cuire.\n"
    assert parse_wikitext("Livre de cuisine/Cake", cake)["steps"] == ["Mélanger.", "Cuire."]
    trinchat = "== Ingrédients ==\n== Pour 6 personnes ==\n* 1 chou\n* 600 g de pomme de terre\n* 12 tranches de ventrèche\n== Préparation ==\nLaver le chou.\n"
    r = parse_wikitext("Livre de cuisine/Trinchat", trinchat)
    assert len(r["ingredients"]) == 3 and r["servings"] == 6


def test_wikibooks_ingredient_templates_are_kept():
    assert parse_ingredient("125 g de {{i|sucre}}") == {"name": "sucre", "qty": 125.0, "unit": "g"}
    assert parse_ingredient("4 {{i|'=oui|œuf}}s (230 g),")["name"] == "œufs"
    assert parse_ingredient("200 g de {{i|fruit sec|fruits secs}} (raisin)")["name"] == "fruits secs"


def test_parse_long_units_and_imperial():
    assert parse_ingredient("500 grammes de {{i|farine}}") == {"name": "farine", "qty": 500.0, "unit": "g"}
    assert parse_ingredient("2 lbs de steak de bison") == {"name": "steak de bison", "qty": 907, "unit": "g"}
    assert parse_ingredient("1 cuillers à café de gruau d'avoine") == {"name": "gruau d'avoine", "qty": 1.0, "unit": "tsp"}

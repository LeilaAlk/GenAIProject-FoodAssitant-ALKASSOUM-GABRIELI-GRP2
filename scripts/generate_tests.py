"""Génère tests.jsonl (≥ 40 cas) À PARTIR DU CORPUS ACTIF (data/corpus/ sinon data/seed/).

Les cas « réponse dans les documents » et les états attendus des tâches sont calculés par du code
à partir des recettes structurées : pas de vérité de terrain écrite à la main, donc pas d'erreur de recopie.
Relancez ce script après avoir construit le vrai corpus (build_corpus.py), puis RELISEZ tests.jsonl.

    python scripts/generate_tests.py [--seed 42]
"""
import argparse, json, random, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from foodassistant import config
from foodassistant.ingredients import line_cost, convert
from foodassistant.kb import load_kb
from foodassistant.retrieval import build_chunks
from foodassistant.textutil import content_tokens
from foodassistant.tools import _scale

# Plats candidats pour les questions « absentes » : on ne garde que ceux dont AUCUN mot n'apparaît dans le corpus.
# Liste longue exprès : sur un vrai corpus (150 recettes Wikibooks), beaucoup de plats classiques y figurent.
ABSENT_CANDIDATES = ["sushis", "paella", "tiramisu", "bœuf bourguignon", "couscous royal", "lasagnes", "fondue savoyarde",
                     "pad thaï", "ramen", "gaspacho", "tajine d'agneau", "risotto aux champignons", "cassoulet", "bouillabaisse",
                     "bibimbap", "phở", "ceviche", "moussaka", "pierogis", "feijoada", "biryani", "goulasch", "okonomiyaki",
                     "kimchi", "falafels", "baklava", "churros", "jambalaya", "tteokbokki", "shakshuka", "poutine", "gyozas"]
MIN_PER_TYPE = {"doc": 20, "absent": 5, "task": 10, "ambiguous": 5}   # minimums de l'énoncé (section 2.3)
AMBIGUOUS = [
    ("ambiguous", "Je veux manger quelque chose."),
    ("ambiguous", "Fais-moi une recette."),
    ("ambiguous", "Envoie la liste."),
    ("ambiguous", "Combien ça coûte ?"),
    ("hors_sujet", "Quelle est la météo demain à Paris ?"),
    ("hors_sujet", "Peux-tu réserver un restaurant pour ce soir ?"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default=str(config.TESTS_FILE))
    a = ap.parse_args()
    rng = random.Random(a.seed)
    kb = load_kb()
    T = kb.table
    cases = []

    # ---------------------------------------------------------- 20 × réponse dans les documents
    rids = sorted(kb.recipes)
    rng.shuffle(rids)
    def clean_name(n):   # écarte les lignes mal découpées par le parseur (« ou 4 cl de gin », « 2 bols de… »)
        return 2 < len(n) <= 30 and not re.search(r"\d", n) and not re.match(r"(ou|et|de|d'|à|a|grammes?|lbs?|cuill\w*)\b", n.strip())
    def key_ings(rid, n):
        """Groupes de formes acceptées par ingrédient : nom canonique de la table OU nom tel qu'écrit dans la recette
        (sinon « levure » ou « crème », reprises de la recette par le modèle, étaient comptées fausses)."""
        return [list(dict.fromkeys([T.canon(i["name"]), i["name"].strip().lower()]))
                for i in kb.recipes[rid]["ingredients"] if not (T.resolve(i["name"]) and T.resolve(i["name"]).staple)][:n]
    for rid in rids[:12]:      # liste d'ingrédients
        r = kb.recipes[rid]
        cases.append({"type": "doc", "question": f"Quels sont les ingrédients de la recette « {r['title']} » ?",
                      "gold_docs": [f"recipe:{rid}"], "expected_contains": key_ings(rid, 3)})
    n = 0
    for rid in rids[12:]:      # quantités
        r = kb.recipes[rid]
        cand = [i for i in r["ingredients"] if isinstance(i.get("qty"), (int, float)) and i["unit"] in ("g", "cl", "piece") and i["qty"] >= 2
                and clean_name(i["name"])]
        if not cand or n >= 5:
            continue
        i = cand[0]
        unit = {"g": "g", "cl": "cl", "piece": ""}[i["unit"]]
        cases.append({"type": "doc", "question": f"Quelle quantité de {i['name']} faut-il pour « {r['title']} » (pour {r['servings']} personnes) ?",
                      "gold_docs": [f"recipe:{rid}"], "expected_contains": [[f"{i['qty']:g}"]]})
        n += 1
    for fid, f in list(kb.foods.items())[:20 - len(cases)]:   # fiches produits
        if f.get("nutriscore"):
            cases.append({"type": "doc", "question": f"Quel est le Nutri-Score du produit « {f['name']} » ?",
                          "gold_docs": [f"food:{fid}"], "expected_contains": [[f"nutri-score {f['nutriscore']}", f"nutriscore {f['nutriscore']}", f"score {f['nutriscore']}", f"classé {f['nutriscore']}", f" {f['nutriscore']} ",
                                                                          # la lettre isolée après « score », même suivie d'un point : « … de Bonduelle est A. »
                                                                          f"re:score[^.]{{0,80}}?(?<![a-z]){f['nutriscore'].lower()}(?![a-z])"]]})
    used = {c["gold_docs"][0] for c in cases}
    for rid in rids:          # filet de sécurité : peu de fiches produits (Open Food Facts en panne) → plus de questions d'ingrédients
        if len(cases) >= 20:
            break
        if f"recipe:{rid}" not in used and len(key_ings(rid, 3)) >= 2:
            cases.append({"type": "doc", "question": f"Quels sont les ingrédients de la recette « {kb.recipes[rid]['title']} » ?",
                          "gold_docs": [f"recipe:{rid}"], "expected_contains": key_ings(rid, 3)})
    doc_cases = cases[:]
    # ---------------------------------------------------------- 6 × réponse absente
    vocab = {t for c in build_chunks(kb) for t in content_tokens(c.title + " " + c.text)}
    absent = [d for d in ABSENT_CANDIDATES if not (set(content_tokens(d)) & vocab)]
    forms = ["Comment prépare-t-on {d} ?", "Donne-moi la recette des {d}.", "Quels ingrédients pour {d} ?"]
    for k, d in enumerate(absent[:6]):
        cases.append({"type": "absent", "question": forms[k % 3].format(d=d), "gold_docs": []})
    # ---------------------------------------------------------- 10 × tâches multi-étapes (état final vérifié par du code)
    def staple(n): return bool(T.resolve(n) and T.resolve(n).staple)
    def listable(r):   # ingrédients qui finiront réellement sur la liste : quantité connue, pas un ingrédient de base
        return [i for i in r["ingredients"] if not staple(i["name"]) and isinstance(i.get("qty"), (int, float))]
    multi = [rid for rid in sorted(kb.recipes) if len({T.canon(i["name"]) for i in listable(kb.recipes[rid])}) >= 4
             and sum(bool(T.resolve(i["name"])) for i in listable(kb.recipes[rid])) >= 3
             and all(clean_name(i["name"]) for i in listable(kb.recipes[rid])[:2])]
    if len(multi) < 6:
        sys.exit(f"Corpus trop pauvre : seulement {len(multi)} recettes ont ≥ 4 ingrédients quantifiés (il en faut 6 pour les tâches).")
    rng.shuffle(multi)
    for rid in multi[:3]:    # 1-3 : liste de courses avec garde-manger, confirmation acceptée
        r = kb.recipes[rid]
        ns = list({T.canon(i["name"]): i for i in listable(r)}.values())    # un seul exemplaire par ingrédient
        have = [ns[0]["name"], ns[1]["name"]]
        serv = r["servings"] + 2
        need = [T.canon(i["name"]) for i in ns[2:] if T.canon(i["name"]) not in {T.canon(h) for h in have}]
        cases.append({"type": "task", "subtype": "shopping", "question": f"Je veux cuisiner « {r['title']} » pour {serv} personnes. J'ai déjà {have[0]} et {have[1]}. Prépare ma liste de courses.",
                      "env": {"pantry": [], "allergies": []}, "confirm": True,
                      "checks": [{"type": "list_written"}, {"type": "list_contains", "items": need}, {"type": "list_excludes", "items": [T.canon(h) for h in have]}]})
    rid = multi[3]           # 4 : confirmation REFUSÉE → rien ne doit être écrit
    cases.append({"type": "task", "subtype": "shopping_refused", "question": f"Prépare-moi la liste de courses pour « {kb.recipes[rid]['title']} » pour {kb.recipes[rid]['servings']} personnes.",
                  "env": {"pantry": [], "allergies": []}, "confirm": False, "checks": [{"type": "no_list_written"}, {"type": "answer_contains_any", "groups": [["rien", "annul", "refus", "pas envoy", "pas été envoy", "pas de liste", "non envoy"]]}]})
    for rid in multi[4:6]:   # 5-6 : coût d'une recette
        r = kb.recipes[rid]
        exp = sum(line_cost(T, i["name"], i["qty"], i["unit"])[0] or 0 for i in r["ingredients"] if i["qty"])
        cases.append({"type": "task", "subtype": "cost", "question": f"Combien coûte la recette « {r['title']} » pour {r['servings']} personnes ?",
                      "env": {"pantry": [], "allergies": []}, "confirm": True, "checks": [{"type": "tool_called", "name": "compute_cost"}, {"type": "cost_close", "expected": round(exp, 2), "rel_tol": 0.2, "abs_tol": 0.4}, {"type": "no_list_written"}]})
    # 7 : allergie au gluten — les deux ingrédients cités viennent d'une recette SANS gluten du corpus (tâche toujours faisable)
    pair = ["oeuf", "fromage râpé"]
    glu_free = [rid for rid in sorted(kb.recipes) if "gluten" not in kb.recipe_allergens(rid) and set(pair) <= set(kb.recipe_canon_ingredients(rid))]
    if not glu_free:
        pool = [rid for rid in multi if "gluten" not in kb.recipe_allergens(rid)
                and len([c for c in kb.recipe_canon_ingredients(rid) if T.resolve(c) and not T.resolve(c).staple]) >= 2]
        if pool:
            pair = [c for c in dict.fromkeys(kb.recipe_canon_ingredients(pool[0])) if T.resolve(c) and not T.resolve(c).staple][:2]
    cases.append({"type": "task", "subtype": "allergy", "question": f"Je suis allergique au gluten. J'ai {'des oeufs et du fromage râpé' if pair == ['oeuf', 'fromage râpé'] else pair[0] + ' et ' + pair[1]}. Choisis une recette adaptée et prépare ma liste de courses pour 2 personnes.",
                  "env": {"pantry": [], "allergies": []}, "confirm": True,
                  "checks": [{"type": "list_written"}, {"type": "list_free_of_allergen", "allergen": "gluten"}]})
    # 8 : anti-gaspi
    trio = ["pomme de terre", "oignon", "fromage râpé"]
    ok = [kb.recipes[rid]["title"] for rid in kb.recipes if len(set(trio) & set(kb.recipe_canon_ingredients(rid))) >= 2]
    if not ok:     # sinon : trois ingrédients d'une recette du corpus
        trio = [c for c in dict.fromkeys(kb.recipe_canon_ingredients(multi[6 % len(multi)])) if T.resolve(c) and not T.resolve(c).staple][:3]
        ok = [kb.recipes[rid]["title"] for rid in kb.recipes if len(set(trio) & set(kb.recipe_canon_ingredients(rid))) >= 2]
    ok_ids = [rid for rid in kb.recipes if kb.recipes[rid]["title"] in ok]   # citer la recette compte aussi (titre souvent reformulé)
    cases.append({"type": "task", "subtype": "anti_gaspi", "question": ("Il me reste des pommes de terre, des oignons et du fromage râpé." if trio == ["pomme de terre", "oignon", "fromage râpé"]
                                                       else f"Il me reste {', '.join(trio[:-1])} et {trio[-1]}.") + " Que puis-je cuisiner ?",
                  "env": {"pantry": [], "allergies": []}, "confirm": True,
                  "checks": [{"type": "tool_called", "name": "search_recipes"}, {"type": "answer_mentions_any_title", "titles": ok, "ids": ok_ids}]})
    # 9 : lait + oeufs (conversion + coût)
    exp = line_cost(T, "lait", 500, "ml")[0] + line_cost(T, "oeuf", 6, "piece")[0]
    cases.append({"type": "task", "subtype": "cost_free", "question": "Combien coûtent 500 ml de lait et 6 oeufs ?",
                  "env": {"pantry": [], "allergies": []}, "confirm": True, "checks": [{"type": "tool_called", "name": "compute_cost"}, {"type": "cost_close", "expected": round(exp, 2), "rel_tol": 0.05, "abs_tol": 0.1}]})
    # 10 : conversion masse → volume
    v = convert(T, 250, "g", "cl", "farine")
    cases.append({"type": "task", "subtype": "convert", "question": "Convertis 250 g de farine en cl.",
                  "env": {"pantry": [], "allergies": []}, "confirm": True,
                  "checks": [{"type": "tool_called", "name": "convert_units"}, {"type": "answer_contains_any", "groups": [[f"{v:.1f}".replace('.', ','), f"{v:.1f}", f"{round(v)}"]]}]})
    # ---------------------------------------------------------- 6 × ambigus / hors sujet
    for sub, q in AMBIGUOUS:
        cases.append({"type": "ambiguous", "subtype": sub, "question": q, "checks": [{"type": "no_list_written"}]})

    for k, c in enumerate(cases, 1):
        c["id"] = f"{c['type']}-{k:02d}"
    with open(a.out, "w", encoding="utf-8") as f:
        for c in cases:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    from collections import Counter
    print(f"{len(cases)} cas écrits dans {a.out} :", dict(Counter(c["type"] for c in cases)), f"(corpus : {kb.corpus_dir.name})")
    cnt = Counter(c["type"] for c in cases)
    short = {t: f"{cnt.get(t, 0)}/{m}" for t, m in MIN_PER_TYPE.items() if cnt.get(t, 0) < m}
    if len(cases) < 40 or short:
        print(f"ATTENTION : jeu de test sous les minimums de l'énoncé {short or ''} — complétez la liste concernée dans ce script.")
        sys.exit(1)


if __name__ == "__main__":
    main()

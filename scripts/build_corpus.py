"""Construit le VRAI corpus : recettes Wikibooks (source 1) + fiches Open Food Facts (source 2).

    python scripts/build_corpus.py                       # Wikibooks FR + OFF
    python scripts/build_corpus.py --wiki en             # Wikibooks EN (namespace Cookbook:) — la table de prix est en français
    python scripts/build_corpus.py --prefix "Livre de cuisine/" --limit 150
    python scripts/build_corpus.py --skip-off            # seulement les recettes

Sorties : data/corpus/recipes.jsonl, data/corpus/foods.jsonl, data/corpus/corpus_report.md
Le projet bascule automatiquement de data/seed/ vers data/corpus/ dès que recipes.jsonl existe.
Après : python scripts/generate_tests.py  puis RELIRE tests.jsonl.

Licences : texte Wikibooks sous CC BY-SA (citer la source/l'URL, conservé dans chaque recette) ;
Open Food Facts sous ODbL (citer « Open Food Facts »). Les deux sont déjà tracés dans les champs source/url.
"""
import argparse, json, re, sys, time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from foodassistant import config
from foodassistant.ingredients import IngredientTable, norm_unit, ToolError
from foodassistant.textutil import norm, slugify

UA = {"User-Agent": "FoodAssistant-student-project/1.0 (projet universitaire, usage non commercial)"}
FR_NUM = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "demi": 0.5, "½": 0.5, "¼": 0.25, "¾": 0.75}
UNIT_RE = (r"kilogrammes?|kilos?|grammes?|milligrammes?|millilitres?|centilitres?|décilitres?|lbs?|livres?|onces?|oz|"
           r"kg|gr?|mg|ml|cl|dl|l|litres?|cuill[eéè]r[ée]*e?s? (?:[àa] )?(?:soupe|caf[ée]|th[ée]|dessert)|c\.? ?[àa]\.? ?(?:soupe|caf[ée])|c\.? ?[àa]\.? ?(?:s|c)\.?|c[àa][sc]|cs|cc|"
           r"tasses?|verres?|pinc[ée]es?|gousses?|tranches?|sachets?|bo[iî]tes?|pots?|bouquets?|branches?|tbsp|tsp|cups?|teaspoons?|tablespoons?")
HEAD_ING = re.compile(r"^=+\s*(ingr[ée]dients?|ingredients?)\s*=+\s*$", re.I | re.M)
HEAD_ANY = re.compile(r"^=+\s*(.+?)\s*=+\s*$", re.M)
STEP_HEADS = ("préparation", "preparation", "procédure", "procedure", "instructions", "directions", "réalisation", "recette", "méthode",
              "etapes", "étapes", "mode opératoire", "déroulement", "la recette", "confection", "elaboration", "élaboration")


# ------------------------------------------------------------------ nettoyage wikitexte
def _template(m: re.Match) -> str:
    """Modèles wiki : on garde le texte affiché au lieu de tout effacer.
    Wikibooks FR écrit les ingrédients {{i|sucre}}, {{i|'=oui|œuf}}s, {{i|fruit sec|fruits secs}} :
    on garde le dernier paramètre positionnel (le texte affiché) ; sans paramètre ({{livre de cuisine}}) → rien."""
    parts = [p.strip() for p in m.group(1).split("|")]
    pos = [p for p in parts[1:] if "=" not in p and p]
    return pos[-1] if pos else ""


def clean(t: str) -> str:
    t = re.sub(r"<ref[^>]*>.*?</ref>", "", t, flags=re.S)
    t = re.sub(r"\[\[(?:Fichier|File|Image|Catégorie|Category):[^\]]*\]\]", "", t, flags=re.I)
    prev = None
    while prev != t:                         # modèles imbriqués : de l'intérieur vers l'extérieur
        prev, t = t, re.sub(r"\{\{([^{}]*)\}\}", _template, t)
    t = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", t)
    t = re.sub(r"\[https?://\S+ ([^\]]+)\]", r"\1", t)
    t = re.sub(r"<[^>]+>", "", t)
    t = t.replace("'''", "").replace("''", "")
    return re.sub(r"\s+", " ", t).strip()


def to_num(s: str):
    s = s.strip().lower()
    if s in FR_NUM:
        return FR_NUM[s]
    m = re.match(r"^(\d+)\s*/\s*(\d+)$", s)
    if m:
        return int(m.group(1)) / int(m.group(2))
    m = re.match(r"^(\d+(?:[.,]\d+)?)\s*[-–]\s*\d+", s)      # "2-3" → 2
    if m:
        return float(m.group(1).replace(",", "."))
    try:
        return float(s.replace(",", "."))
    except ValueError:
        return None


def spoon_unit(u: str):
    """Cuillères sous toutes leurs graphies Wikibooks : « c.à.s. », « c. à soupe », « cuillérées à café »… → tbsp / tsp."""
    k = re.sub(r"[^a-z]", "", norm(u))
    if k.startswith("c") and (k.endswith("soupe") or k in ("cas", "cs")):
        return "tbsp"
    if k.startswith("c") and (k.endswith("cafe") or k.endswith("the") or k in ("cac", "cc")):
        return "tsp"
    if k.startswith("c") and k.endswith("dessert"):
        return "tsp"
    return None


def parse_ingredient(line: str) -> dict | None:
    s = clean(line).strip(" -*•:").lower()
    if len(s) < 2 or s.endswith(":"):
        return None
    m = re.match(r"^(?P<q>\d+\s*/\s*\d+|\d+(?:[.,]\d+)?(?:\s*[-–]\s*\d+)?|[½¼¾]|(?:une|un|deux|trois|quatre|cinq|six|demi)\b)?\s*(?P<rest>.*)$", s)
    qty = to_num(m.group("q")) if m.group("q") else None
    rest = m.group("rest")
    um = re.match(rf"^(?P<u>{UNIT_RE})\b\.?\s*(?:de |d'|du |des |of )?(?P<name>.*)$", rest)
    if um and norm(um.group("u")) in WEIGHT_G:          # livres / onces → grammes
        f = WEIGHT_G[norm(um.group("u"))]
        return _ing(um.group("name"), round(qty * f) if qty is not None else None, "g")
    if um:
        unit = spoon_unit(um.group("u"))
        if unit is None:
            try:
                unit = norm_unit(um.group("u"))
            except ToolError:
                unit = "piece"
        name = um.group("name")
    else:
        unit, name = "piece", re.sub(r"^(?:de |d'|du |des )", "", rest)
    return _ing(name, qty, unit)


def _ing(name: str, qty, unit: str) -> dict | None:
    name = re.split(r"[,(;]", name)[0].strip(" .")
    name = re.sub(r"^(?:[àa] (?:soupe|caf[ée]|th[ée]|dessert) )?(?:de |d'|du |des )?", "", name).strip()   # « à café de gruau » → « gruau »
    return {"name": name, "qty": qty, "unit": unit} if name else None


WEIGHT_G = {"lb": 453.6, "lbs": 453.6, "livre": 500.0, "livres": 500.0, "once": 28.35, "onces": 28.35, "oz": 28.35}


def parse_wikitext(title: str, wt: str) -> dict | None:
    mi = HEAD_ING.search(wt)
    if not mi:
        return None
    heads = list(HEAD_ANY.finditer(wt))
    # le bloc d'ingrédients court jusqu'au titre de préparation/ustensiles : les sous-titres « Pour 6 personnes »,
    # « Pour la pâte »… restent dedans (sinon des pages comme « Trinchat » seraient perdues)
    stop = STEP_HEADS + ("ustensile", "matériel", "materiel", "variante", "conseil", "astuce", "temps", "cuisson")
    ing_block = wt[mi.end(): next((h.start() for h in heads if h.start() > mi.start() and h.group(1).strip().lower().startswith(stop)), len(wt))]
    ings = [p for p in (parse_ingredient(l[1:]) for l in ing_block.splitlines() if l.strip().startswith(("*", "-"))) if p]
    steps = []
    for k, h in enumerate(heads):
        # titre d'étapes situé APRÈS les ingrédients (« Recette du cake sucré » au-dessus d'« Ingrédients » est ignoré)
        if h.start() > mi.start() and h.group(1).strip().lower().startswith(STEP_HEADS):
            end = heads[k + 1].start() if k + 1 < len(heads) else len(wt)
            lines = wt[h.end():end].splitlines()
            listed = [l for l in lines if l.strip().startswith("#")]      # étapes numérotées si elles existent, sinon paragraphes
            for l in (listed or lines):
                l = clean(l.lstrip("#*: ").strip())
                if len(l) > 3:
                    steps.append(l)
            if steps:
                break
    if not steps:      # pas de titre « Préparation » reconnu : étapes numérotées (#) situées après les ingrédients
        steps = [clean(l.lstrip("#: ").strip()) for l in wt[mi.end():].splitlines() if l.strip().startswith("#")]
        steps = [x for x in steps if len(x) > 3]
    if len(ings) < 3 or not steps:
        return None
    sm = re.search(r"(\d+)\s*(?:personnes?|portions?|parts?|servings?)", clean(wt[:mi.start() + 600]), re.I)
    return {"id": slugify(title.split(":")[-1].split("/")[-1]), "title": title.split(":")[-1].split("/")[-1].strip(),
            "servings": int(sm.group(1)) if sm else 4, "ingredients": ings, "steps": steps}


# ------------------------------------------------------------------ Wikibooks
def get_retry(url, params, timeout=40, tries=4):
    """GET avec reprises (503 / 429 / coupure réseau) : Wikibooks et surtout Open Food Facts saturent parfois."""
    for k in range(tries):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=timeout)
            if r.status_code in (429, 500, 502, 503, 504) and k < tries - 1:
                time.sleep(10 * (k + 1)); continue
            r.raise_for_status()
            return r
        except (requests.ConnectionError, requests.Timeout):
            if k == tries - 1:
                raise
            time.sleep(10 * (k + 1))


def api(wiki: str, **params):
    return get_retry(f"https://{wiki}.wikibooks.org/w/api.php", {"format": "json", **params}, timeout=60).json()


def iter_pages(wiki, prefix, category, max_pages):
    """(titre, wikitexte) par lots de 50 pages par requête (generator + prop=revisions) : 20× plus rapide que page par page."""
    if category:
        gen = {"generator": "categorymembers", "gcmtitle": category, "gcmtype": "page", "gcmlimit": 50}
    else:
        gen = {"generator": "allpages", "gapprefix": prefix, "gapnamespace": 102 if wiki == "en" else 0, "gaplimit": 50}
    cont, seen = {}, set()
    while len(seen) < max_pages:
        d = api(wiki, action="query", prop="revisions", rvprop="content", rvslots="main", **gen, **cont)
        for page in (d.get("query") or {}).get("pages", {}).values():
            revs = page.get("revisions")
            if revs and page["title"] not in seen:     # sans « revisions » : contenu livré dans un lot suivant
                seen.add(page["title"])
                yield page["title"], revs[0].get("slots", {}).get("main", {}).get("*", "") or revs[0].get("*", "")
        if "continue" not in d:
            return
        cont = d["continue"]
        time.sleep(0.3)


ALCOHOL = ("rhum", "vodka", "gin", "whisky", "whiskey", "bourbon", "cognac", "brandy", "liqueur", "vermouth", "martini", "campari",
           "cointreau", "curacao", "triple sec", "tequila", "champagne", "porto", "absinthe", "amaretto", "angostura", "calvados",
           "galliano", "chartreuse", "kirsch", "alcool", "mout", "schnaps", "sake", "cachaca", "pisco", "mezcal", "armagnac",
           "eau-de-vie", "eau de vie", "vin", "biere", "cidre", "pastis", "marsala", "sherry", "xeres", "creme de cassis", "grand marnier")
DRINKISH = ALCOHOL + ("sirop", "jus", "glacon", "glace pilee", "soda", "tonic", "limonade", "eau gazeuse", "grenadine", "cola")


def _has_term(name: str, terms) -> bool:
    n = norm(name)
    return any(re.search(rf"(?<![a-z]){re.escape(t)}(?![a-z])", n) for t in terms)


def is_drink(r: dict) -> bool:
    """Cocktails et boissons : hors sujet pour un assistant de cuisine anti-gaspi.
    Boisson = au moins un alcool ET au moins la moitié des ingrédients sont des boissons/sirops/jus."""
    names = [i["name"] for i in r["ingredients"]]
    n_alc = sum(_has_term(x, ALCOHOL) for x in names)
    n_drink = sum(_has_term(x, DRINKISH) for x in names)
    return n_alc >= 1 and n_drink / max(1, len(names)) >= 0.5


def fetch_recipes(wiki, prefix, category, limit, max_pages):
    recipes, n, drinks = {}, 0, 0
    for n, (t, wt) in enumerate(iter_pages(wiki, prefix, category, max_pages), 1):
        r = parse_wikitext(t, wt)
        if r and is_drink(r):
            drinks += 1
            continue
        if r and r["id"] not in recipes:
            r.update(source="Wikibooks Cookbook", url=f"https://{wiki}.wikibooks.org/wiki/{t.replace(' ', '_')}", license="CC BY-SA")
            recipes[r["id"]] = r
        if n % 100 == 0:
            print(f"  {n} pages lues, {len(recipes)} recettes retenues", flush=True)
        if len(recipes) >= limit:
            break
    print(f"{n} pages lues ({wiki}.wikibooks.org) → {len(recipes)} recettes retenues ({drinks} cocktails/boissons écartés)")
    return list(recipes.values())


# ------------------------------------------------------------------ Open Food Facts
ALLERGEN_FR = {"milk": "lait", "eggs": "oeufs", "gluten": "gluten", "fish": "poisson", "mustard": "moutarde", "nuts": "fruits à coque",
               "peanuts": "arachides", "soybeans": "soja", "celery": "céleri", "sesame-seeds": "sésame", "crustaceans": "crustacés", "molluscs": "mollusques"}


def fetch_off(name: str):
    r = get_retry("https://world.openfoodfacts.org/cgi/search.pl", tries=3, params={
        "search_terms": name, "search_simple": 1, "action": "process", "json": 1, "page_size": 5, "lc": "fr",
        "fields": "code,product_name,brands,nutriscore_grade,allergens_tags,nutriments,quantity,conservation_conditions"})
    for p in r.json().get("products", []):
        if p.get("product_name") and p.get("nutriscore_grade") in list("abcde"):
            n = p.get("nutriments", {})
            return {"id": slugify(name), "name": f"{p['product_name']}" + (f" ({p['brands'].split(',')[0]})" if p.get("brands") else ""),
                    "nutriscore": p["nutriscore_grade"].upper(),
                    "allergens": sorted({ALLERGEN_FR.get(a.split(":")[-1], a.split(":")[-1]) for a in p.get("allergens_tags", [])}),
                    "nutrition_100g": {"kcal": round(n.get("energy-kcal_100g", 0) or 0), "fat_g": round(n.get("fat_100g", 0) or 0, 1),
                                       "sugars_g": round(n.get("sugars_100g", 0) or 0, 1), "protein_g": round(n.get("proteins_100g", 0) or 0, 1),
                                       "salt_g": round(n.get("salt_100g", 0) or 0, 2)},
                    "storage": p.get("conservation_conditions") or "", "source": "Open Food Facts (ODbL)",
                    "url": f"https://world.openfoodfacts.org/product/{p['code']}", "demo": False}
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wiki", default="fr", choices=["fr", "en"])
    ap.add_argument("--prefix", default=None, help="préfixe de pages (défaut fr : 'Livre de cuisine/', en : 'Cookbook:' ns 102)")
    ap.add_argument("--category", default=None, help="ex. 'Catégorie:Recettes de cuisine' (prioritaire sur --prefix)")
    ap.add_argument("--limit", type=int, default=120, help="nombre de recettes visé")
    ap.add_argument("--max-pages", type=int, default=3000, help="nombre maximal de pages Wikibooks parcourues")
    ap.add_argument("--skip-off", action="store_true")
    ap.add_argument("--skip-wikibooks", action="store_true")
    a = ap.parse_args()
    out = config.DATA_DIR / "corpus"
    out.mkdir(parents=True, exist_ok=True)
    table = IngredientTable(config.DATA_DIR / "ingredients.csv")
    report = ["# Rapport de construction du corpus\n"]

    if not a.skip_wikibooks:
        prefix = a.prefix if a.prefix is not None else ("Livre de cuisine/" if a.wiki == "fr" else "")
        recipes = fetch_recipes(a.wiki, prefix, a.category, a.limit, a.max_pages)
        if not recipes:
            sys.exit("Aucune recette retenue. Ouvrez la page d'accueil du livre sur Wikibooks, repérez le préfixe ou la catégorie des recettes "
                     "et relancez avec --prefix ou --category.")
        with open(out / "recipes.jsonl", "w", encoding="utf-8") as f:
            for r in recipes:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        n_ing = sum(len(r["ingredients"]) for r in recipes)
        n_res = sum(1 for r in recipes for i in r["ingredients"] if table.resolve(i["name"]))
        report.append(f"- Wikibooks : **{len(recipes)} recettes**, {n_ing} lignes d'ingrédients, **{100 * n_res / n_ing:.0f} %** résolues dans data/ingredients.csv (prix/allergènes).")
        unresolved = sorted({i["name"] for r in recipes for i in r["ingredients"] if not table.resolve(i["name"])})
        report.append(f"- Ingrédients non résolus (à ajouter comme lignes/alias dans data/ingredients.csv pour améliorer coûts et allergènes) : {', '.join(unresolved[:80])}")
    if not a.skip_off:
        # on part des fiches déjà récupérées : relancer avec --skip-wikibooks complète sans rien perdre
        prev = {}
        if (out / "foods.jsonl").exists():
            prev = {r["id"]: r for r in map(json.loads, open(out / "foods.jsonl", encoding="utf-8")) if r}
        foods, fails = dict(prev), 0
        for row in table.rows.values():
            if row.staple or slugify(row.name) in foods:
                continue
            try:
                f = fetch_off(row.name); fails = 0
            except Exception as e:
                print("  OFF erreur", row.name, str(e)[:120]); f = None; fails += 1
            if f:
                foods[f["id"]] = f
            print(f"  OFF {row.name}: {'ok' if f else 'rien'}", flush=True)
            if fails >= 5:
                print("  Open Food Facts ne répond plus (5 erreurs de suite) : arrêt. Relancez plus tard avec --skip-wikibooks.")
                break
            time.sleep(7)   # l'API de recherche OFF est limitée (~10 req/min)
        with open(out / "foods.jsonl", "w", encoding="utf-8") as f:
            for r in foods.values():
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        report.append(f"- Open Food Facts : **{len(foods)} fiches** produits ({len(foods) - len(prev)} nouvelles).")
    (out / "corpus_report.md").write_text("\n".join(report), encoding="utf-8")
    print("\n".join(report))


if __name__ == "__main__":
    main()

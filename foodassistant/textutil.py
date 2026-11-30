"""Normalisation de texte (accents, pluriels simples, mots vides) partagée par toute l'application."""
import re
import unicodedata

_STOP_RAW = """le la les l un une des de du d et ou a à au aux en dans pour par sur avec sans que qui quoi quel quels
quelle quelles est sont faut il elle on je j tu nous vous ils ce cet cette ces se sa son ses mon ma mes ton ta tes
ne pas plus comment combien faire fait peut puis pouvoir recette recettes ingredient ingredients ingrédient ingrédients
quantite quantité preparer préparer prepare prepares donne donner dis dire moi me y c qu s t m n si ai as avons
veux voudrais voudrait peux pourrais est-ce ce-que cela ca ça cuisiner cuisine cuisinier plat repas fois
tres très bien aussi alors donc mais ou où quand quoi quels liste courses suis etre être avoir mettre met"""


def norm(s: str) -> str:
    s = (s or "").lower().replace("œ", "oe").replace("’", "'")
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c))


STOP = {norm(w) for w in _STOP_RAW.split()}


def tokens(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", norm(s))


def stem(t: str) -> str:
    """Stemming minimaliste : retire le pluriel (s/x) final."""
    if len(t) > 3 and t.endswith(("s", "x")):
        return t[:-1]
    return t


def content_tokens(s: str) -> list[str]:
    return [stem(t) for t in tokens(s) if t not in STOP and len(t) > 1 and not t.isdigit()]


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", norm(s)).strip("-")

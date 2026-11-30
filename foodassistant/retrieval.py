"""Découpage, embeddings, BM25, recherche dense / hybride (RRF) et porte d'abstention."""
from __future__ import annotations
import hashlib, logging, math, re, zlib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import config
from .textutil import content_tokens, tokens, norm

log = logging.getLogger("foodassistant.retrieval")


# ------------------------------------------------------------------ chunks
@dataclass
class Chunk:
    id: str
    doc_id: str          # ex. "recipe:ratatouille" ou "food:pates-spaghetti"
    doc_type: str        # recipe | food
    title: str
    text: str
    source: str
    section: str = ""


def _ing_line(i: dict) -> str:
    q = f"{i['qty']:g} " if isinstance(i.get("qty"), (int, float)) and i["qty"] is not None else ""
    u = f"{i['unit']} " if i.get("unit") and i["unit"] != "piece" else ""
    return f"{q}{u}{i['name']}".strip()


def recipe_texts(r: dict) -> tuple[str, str]:
    head = f"Recette : {r['title']} (pour {r['servings']} personnes)."
    ing = head + " Ingrédients : " + ", ".join(_ing_line(i) for i in r["ingredients"]) + "."
    steps = head + " Préparation : " + " ".join(f"{k}. {s}" for k, s in enumerate(r["steps"], 1))
    return ing, steps


def food_text(f: dict) -> str:
    n = f.get("nutrition_100g", {})
    al = ", ".join(f["allergens"]) if f.get("allergens") else "aucun allergène majeur déclaré"
    return (f"Fiche produit : {f['name']}. Nutri-Score {f.get('nutriscore') or 'non renseigné'}. Allergènes : {al}. "
            f"Pour 100 g : {n.get('kcal', '?')} kcal, {n.get('fat_g', '?')} g de graisses, {n.get('sugars_g', '?')} g de sucres, "
            f"{n.get('protein_g', '?')} g de protéines, {n.get('salt_g', '?')} g de sel. Conservation : {f.get('storage') or 'non renseignée'}")


def _windows(text: str, size: int, overlap: int) -> list[str]:
    w = text.split()
    if len(w) <= size:
        return [text]
    out, i = [], 0
    while i < len(w):
        out.append(" ".join(w[i:i + size]))
        if i + size >= len(w):
            break
        i += size - overlap
    return out


def build_chunks(kb, strategy: str = "section", window: int = 120, overlap: int = 30) -> list[Chunk]:
    """strategy : 'whole' (1 chunk/document), 'section' (ingrédients / préparation), 'window' (fenêtres glissantes)."""
    chunks: list[Chunk] = []
    for rid, r in kb.recipes.items():
        ing, steps = recipe_texts(r)
        did, src = f"recipe:{rid}", r.get("source", "")
        if strategy == "whole":
            parts = [("complet", ing + " Préparation : " + " ".join(f"{k}. {x}" for k, x in enumerate(r["steps"], 1)))]
        elif strategy == "window":
            parts = [(f"fenêtre{k}", t) for k, t in enumerate(_windows(ing + " " + steps, window, overlap))]
        else:
            parts = [("ingrédients", ing)] + [(f"préparation{k}" if k else "préparation", t)
                                              for k, t in enumerate(_windows(steps, 180, 30))]
        for k, (sec, t) in enumerate(parts):
            chunks.append(Chunk(f"{did}#{k}", did, "recipe", r["title"], t, src, sec))
    for fid, f in kb.foods.items():
        chunks.append(Chunk(f"food:{fid}#0", f"food:{fid}", "food", f["name"], food_text(f), f.get("source", ""), "fiche"))
    return chunks


# ------------------------------------------------------------------ embeddings
class HashingEmbedder:
    """Repli sans dépendance : n-grammes de caractères hachés (robuste aux fautes / pluriels). Sert aux tests et au mode hors-ligne."""
    name = "hashing-char-ngrams"
    dim = 2048

    def encode(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for r, t in enumerate(texts):
            for w in content_tokens(t):
                w = f"<{w}>"
                for n in (3, 4, 5):
                    for i in range(len(w) - n + 1):
                        h = zlib.crc32(w[i:i + n].encode())
                        out[r, h % self.dim] += 1.0 if (h >> 16) & 1 else -1.0
            out[r] = np.sign(out[r]) * np.sqrt(np.abs(out[r]))
        n = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.maximum(n, 1e-9)


class STEmbedder:
    def __init__(self, model: str):
        from sentence_transformers import SentenceTransformer
        self.model_name = model
        self.m = SentenceTransformer(model)
        self.name = f"st-{model}"

    def encode(self, texts: list[str]) -> np.ndarray:
        return np.asarray(self.m.encode(texts, normalize_embeddings=True, show_progress_bar=False), dtype=np.float32)


def get_embedder(backend: str = "auto", model: str | None = None):
    model = model or config.Settings().embed_model
    if backend in ("auto", "st"):
        try:
            return STEmbedder(model)
        except Exception as e:  # paquet absent ou modèle non téléchargeable
            if backend == "st":
                raise
            log.warning("sentence-transformers indisponible (%s) : repli sur HashingEmbedder.", e)
    return HashingEmbedder()


# ------------------------------------------------------------------ BM25
class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.tf = [Counter(d) for d in docs]
        self.len = np.array([len(d) for d in docs], dtype=np.float32)
        self.avg = float(self.len.mean()) if len(docs) else 1.0
        df = Counter(t for d in docs for t in set(d))
        n = len(docs)
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}

    def scores(self, q: list[str]) -> np.ndarray:
        s = np.zeros(len(self.tf), dtype=np.float32)
        for t in set(q):
            idf = self.idf.get(t)
            if idf is None:
                continue
            for i, tf in enumerate(self.tf):
                f = tf.get(t, 0)
                if f:
                    s[i] += idf * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.len[i] / self.avg))
        return s


# ------------------------------------------------------------------ retriever
@dataclass
class Hit:
    chunk: Chunk
    score: float
    rank: int
    dense: float


class Retriever:
    def __init__(self, chunks: list[Chunk], embedder, mode: str = "dense", dense_min: float | None = None, cache: bool = True):
        assert mode in ("dense", "bm25", "hybrid")
        self.chunks, self.embedder, self.mode = chunks, embedder, mode
        self.E = self._embed(chunks, cache)
        self.bm25 = BM25([content_tokens(c.title + " " + c.text) for c in chunks])
        self.vocab = {t for d in self.bm25.tf for t in d}
        # seuil de cosinus : dépend de l'embedder (les n-grammes hachés donnent des cosinus plus bas)
        self.dense_min = dense_min if dense_min is not None else (0.30 if isinstance(embedder, STEmbedder) else 0.12)

    def with_mode(self, mode: str) -> "Retriever":
        r = object.__new__(Retriever)
        r.__dict__.update(self.__dict__)
        r.mode = mode
        return r

    def _embed(self, chunks, cache):
        key = hashlib.sha1((self.embedder.name + "|".join(c.id + c.text for c in chunks)).encode()).hexdigest()[:16]
        path = config.CACHE_DIR / f"emb_{key}.npy"
        if cache and path.exists():
            return np.load(path)
        E = self.embedder.encode([c.title + ". " + c.text for c in chunks])
        if cache:
            path.parent.mkdir(parents=True, exist_ok=True)
            np.save(path, E)
        return E

    # --- scores bruts
    def dense_scores(self, query: str) -> np.ndarray:
        return self.E @ self.embedder.encode([query])[0]

    def bm25_scores(self, query: str) -> np.ndarray:
        return self.bm25.scores(content_tokens(query))

    def search(self, query: str, k: int = 5) -> list[Hit]:
        d = self.dense_scores(query)
        if self.mode == "dense":
            order = np.argsort(-d)[:k]
            return [Hit(self.chunks[i], float(d[i]), r, float(d[i])) for r, i in enumerate(order, 1)]
        b = self.bm25_scores(query)
        if self.mode == "bm25":
            order = [i for i in np.argsort(-b)[:k] if b[i] > 0]
            return [Hit(self.chunks[i], float(b[i]), r, float(d[i])) for r, i in enumerate(order, 1)]
        # hybrid : Reciprocal Rank Fusion (k=60) entre classement dense et classement BM25
        rrf: dict[int, float] = {}
        for ranking in (np.argsort(-d)[:50], [i for i in np.argsort(-b)[:50] if b[i] > 0]):
            for r, i in enumerate(ranking, 1):
                rrf[int(i)] = rrf.get(int(i), 0.0) + 1.0 / (60 + r)
        order = sorted(rrf, key=rrf.get, reverse=True)[:k]
        return [Hit(self.chunks[i], rrf[i], r, float(d[i])) for r, i in enumerate(order, 1)]

    # --- abstention
    def diagnostics(self, query: str) -> dict:
        q = content_tokens(query)
        d = self.dense_scores(query)
        unknown = [t for t in q if t not in self.vocab]
        return {"n_terms": len(q), "dense_top": float(d.max()) if len(d) else 0.0,
                "unknown_ratio": (len(unknown) / len(q)) if q else 1.0, "unknown_terms": unknown}

    def should_abstain(self, query: str) -> tuple[bool, dict]:
        """Porte d'abstention déterministe, avant tout appel au LLM.
        On s'abstient si : aucun terme utile ; ou cosinus max trop faible ; ou
        la majorité des termes utiles est inconnue du corpus ET le cosinus max reste modeste."""
        g = self.diagnostics(query)
        if g["n_terms"] == 0:
            return True, g
        if g["dense_top"] < self.dense_min:
            return True, g
        if g["unknown_ratio"] >= 0.5 and g["dense_top"] < self.dense_min * 2:
            return True, g
        return False, g


# ------------------------------------------------------------------ métriques de retrieval
def doc_rank(hits: list[Hit], gold: set[str]) -> int | None:
    seen: list[str] = []
    for h in hits:
        if h.chunk.doc_id not in seen:
            seen.append(h.chunk.doc_id)
    for i, d in enumerate(seen, 1):
        if d in gold:
            return i
    return None

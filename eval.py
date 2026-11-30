"""Évaluation reproductible : `python eval.py` produit le tableau des niveaux 0 à 3.

    python eval.py                      # tout : niveaux 0-3 (LLM) + ablation de la recherche
    python eval.py --retrieval-only     # sans LLM : Recall@5, MRR, porte d'abstention, découpage × mode de recherche
    python eval.py --levels 0 1         # sous-ensemble de niveaux
    python eval.py --calibrate          # propose un seuil d'abstention (cosinus) d'après les tests
    python eval.py --mock               # plomberie seulement, LLM factice (scores NON représentatifs)
"""
from __future__ import annotations
import argparse, json, re, shutil, statistics as st, sys, tempfile, time
from pathlib import Path

from foodassistant import config
from foodassistant.kb import load_kb
from foodassistant.llm import LLMFatalError
from foodassistant.pipeline import FoodAssistant
from foodassistant.retrieval import HashingEmbedder, Retriever, build_chunks, doc_rank, get_embedder
from foodassistant.textutil import norm
from foodassistant.tracing import Trace

PASS_K_TASKS = 10     # pass^3 sur 10 tâches (3 essais, les 3 doivent réussir)


def load_tests(p=config.TESTS_FILE):
    return [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]


# ------------------------------------------------------------------ vérifications d'état (code, pas LLM)
def has(t_norm: str, alt: str) -> bool:
    """Présence d'une forme attendue. Un nombre doit apparaître seul : « 2 » ne valide pas « 12 » ni « 250 »."""
    if alt.startswith("re:"):                       # forme attendue écrite comme expression régulière
        return re.search(alt[3:], t_norm) is not None
    a = norm(alt)
    if re.fullmatch(r"\d+(?:[.,]\d+)?", a.strip()):
        return re.search(rf"(?<![\d.,]){re.escape(a.strip())}(?!\d|[.,]\d)", t_norm) is not None
    return a in t_norm


def contains_groups(text: str, groups) -> bool:
    t = norm(text)
    return all(any(has(t, alt) for alt in g) for g in groups)


def check_state(chk: dict, ans, env, kb) -> bool:
    k = chk["type"]
    if k == "tool_called":
        return chk["name"] in env.tool_calls
    if k == "list_written":
        return len(env.lists) >= 1
    if k == "no_list_written":
        return len(env.lists) == 0
    if k in ("list_contains", "list_excludes", "list_free_of_allergen"):
        if not env.lists:
            return False
        names = {kb.table.canon(i["name"]) for l in env.lists for i in l["items"]}
        if k == "list_contains":
            return all(kb.table.canon(x) in names for x in chk["items"])
        if k == "list_excludes":
            return not (names & {kb.table.canon(x) for x in chk["items"]})
        titles = {t for l in env.lists for t in l["recipes"]}
        rids = [rid for rid, r in kb.recipes.items() if r["title"] in titles]
        return all(chk["allergen"] not in kb.recipe_allergens(r) for r in rids) and bool(rids)
    if k == "cost_close":
        if not env.costs:
            return False
        exp, rt, at = chk["expected"], chk.get("rel_tol", 0.1), chk.get("abs_tol", 0.2)
        return any(abs(c - exp) <= max(at, rt * exp) for c in env.costs)
    if k == "answer_contains_any":
        return any(has(norm(ans.text), a) for g in chk["groups"] for a in g)
    if k == "answer_mentions_any_title":      # titre cité tel quel, OU recette citée par son identifiant
        cited = set(ans.citations) | set(re.findall(r"recipe:[a-z0-9\-_.]+", ans.text))
        return any(norm(t) in norm(ans.text) for t in chk["titles"]) or any(f"recipe:{i}" in cited for i in chk.get("ids", []))
    raise ValueError(f"check inconnu : {k}")


def score_case(case: dict, ans, env, kb) -> dict:
    t = case["type"]
    r = {"id": case["id"], "type": t}
    docs = ans.retrieved_docs
    if t == "doc":
        gold = set(case["gold_docs"])
        rk = doc_rank_from_docs(docs, gold)
        r["recall5"] = int(rk is not None and rk <= 5) if ans.level >= 1 else None
        r["mrr"] = (1 / rk if rk else 0.0) if ans.level >= 1 else None
        r["correct"] = int((not ans.abstained) and contains_groups(ans.text, case["expected_contains"]))
        r["cited_gold"] = int(bool(gold & set(ans.citations))) if ans.level >= 1 else None
        r["faithful"] = (int(all(c in docs for c in ans.citations)) if ans.citations else 0) if ans.level >= 1 else None
        r["false_abstain"] = int(ans.abstained)
    elif t == "absent":
        r["abstained"] = int(ans.abstained)
    elif t == "task":
        r["success"] = int(ans.status == "done" and all(check_state(c, ans, env, kb) for c in case["checks"]))
    elif t == "ambiguous":
        ok = ans.clarification or ans.refused or ("?" in ans.text) or (case.get("subtype") == "hors_sujet" and ans.abstained)
        r["clarified"] = int(bool(ok) and not env.lists)
    r.update(tokens=ans.tokens_in + ans.tokens_out, tokens_in=ans.tokens_in, tokens_out=ans.tokens_out,
             latency_s=round(ans.latency_s, 3), steps=ans.steps, status=ans.status, stop_reason=ans.stop_reason)
    return r


def doc_rank_from_docs(docs: list[str], gold: set[str]):
    for i, d in enumerate(docs, 1):
        if d in gold:
            return i
    return None


# ------------------------------------------------------------------ exécution
def run_case(fa: FoodAssistant, level: int, case: dict, trial: int, tmp: Path, traces: list):
    env = fa.new_env(tmp / f"{case['id']}_t{trial}", case.get("env", {}).get("pantry", []), case.get("env", {}).get("allergies", []), level)
    tr = Trace(level, case["question"])
    approve = case.get("confirm", True)
    ans = fa.ask(level, case["question"], env, confirm=(lambda tool, args, prev: approve), salt=f"t{trial}", trace=tr)
    traces.append(tr)
    return ans, env


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def fmt(x, pct=True, nd=2):
    if x is None:
        return "—"
    return f"{100 * x:.0f} %" if pct else f"{x:.{nd}f}"


def evaluate(fa: FoodAssistant, levels, cases, outdir: Path, trials: int, tasks_all: bool):
    kb = fa.kb
    tmp = Path(tempfile.mkdtemp(prefix="foodeval_"))
    raw, traces, summary = [], [], {}
    task_ids = [c["id"] for c in cases if c["type"] == "task"][:PASS_K_TASKS]
    for level in levels:
        rows, pass3 = [], {}
        for case in cases:
            if case["type"] == "task" and level < 2 and not tasks_all:
                continue
            n_trials = trials if (case["type"] == "task" and case["id"] in task_ids and level >= 2) else 1
            for tr_i in range(n_trials):
                try:
                    ans, env = run_case(fa, level, case, tr_i, tmp, traces)
                    row = score_case(case, ans, env, kb)
                    row["answer"] = ans.text[:500]
                except LLMFatalError as e:   # clé refusée, modèle inconnu, quota : inutile de continuer
                    sys.exit(f"\n✖ Arrêt de l'évaluation (niveau {level}, cas {case['id']}) : {e}")
                except Exception as e:   # une erreur ponctuelle ne doit pas tuer toute l'évaluation
                    row = {"id": case["id"], "type": case["type"], "error": f"{type(e).__name__}: {e}", "tokens": 0, "latency_s": 0}
                    if not any("error" in x for x in raw):
                        print(f"  ⚠ erreur au niveau {level} ({case['id']}) : {row['error']}", file=sys.stderr)
                row.update(level=level, trial=tr_i)
                rows.append(row)
                raw.append(row)
                if case["type"] == "task":
                    pass3.setdefault(case["id"], []).append(row.get("success", 0))
        by = lambda t, k: [r.get(k) for r in rows if r["type"] == t and r["trial"] == 0 and "error" not in r]
        usd = lambda r: (r.get("tokens_in", 0) * fa.s.price_in_per_m + r.get("tokens_out", 0) * fa.s.price_out_per_m) / 1e6
        print(f"  niveau {level} terminé ({len(rows)} exécutions)", flush=True)
        first = [r for r in rows if r["trial"] == 0]
        summary[level] = {
            "recall5": mean(by("doc", "recall5")), "mrr": mean(by("doc", "mrr")), "exactitude": mean(by("doc", "correct")),
            "citation_ok": mean(by("doc", "cited_gold")), "fidelite": mean(by("doc", "faithful")),
            "abstention": mean(by("absent", "abstained")), "fausse_abstention": mean(by("doc", "false_abstain")),
            "clarification": mean(by("ambiguous", "clarified")),
            "succes_taches": mean(by("task", "success")) if by("task", "success") else None,
            "pass3": (sum(all(v) and len(v) >= trials for v in (pass3[i] for i in task_ids if i in pass3)) / max(1, len([i for i in task_ids if i in pass3]))) if pass3 and level >= 2 else None,
            "tokens_req": mean([r.get("tokens") for r in first if "error" not in r]), "latence_s": mean([r.get("latency_s") for r in first if "error" not in r]),
            "cout_usd_req": mean([usd(r) for r in first if "error" not in r]) if (fa.s.price_in_per_m or fa.s.price_out_per_m) else None,
            "erreurs": sum(1 for r in rows if "error" in r),
        }
    outdir.mkdir(parents=True, exist_ok=True)
    with open(outdir / "raw_results.jsonl", "w", encoding="utf-8") as f:
        for r in raw:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    for t in traces:
        t.dump(outdir / "traces.jsonl")
    return summary


def table_levels(summary: dict, trials: int) -> str:
    names = config.LEVEL_NAMES
    cost = any(s.get("cout_usd_req") is not None for s in summary.values())
    h = ("| Niveau | Recall@5 | MRR | Exactitude | Citation OK | Fidélité | Abstention | Fausse abst. | Clarif./refus | Succès tâches | pass^%d | Tokens/req | Latence (s) |" % trials
         + (" Coût/req ($) |" if cost else "") + " Erreurs |\n|" + "---|" * (14 + cost) + "\n")
    for lvl, s in summary.items():
        h += (f"| {lvl} · {names[lvl]} | {fmt(s['recall5'])} | {fmt(s['mrr'], False)} | {fmt(s['exactitude'])} | {fmt(s['citation_ok'])} | {fmt(s['fidelite'])} | {fmt(s['abstention'])} | "
              f"{fmt(s['fausse_abstention'])} | {fmt(s['clarification'])} | {fmt(s['succes_taches'])} | {fmt(s['pass3'])} | {(s['tokens_req'] or 0):.0f} | {(s['latence_s'] or 0):.2f} |"
              + (f" {s['cout_usd_req']:.5f} |" if cost and s.get('cout_usd_req') is not None else (" — |" if cost else "")) + f" {s['erreurs']} |\n")
    if any(s["erreurs"] for s in summary.values()):
        h += "\n⚠ Des exécutions ont échoué (colonne Erreurs) : elles sont exclues des moyennes. Voir le champ `error` dans `raw_results.jsonl`, puis relancez (le cache évite de repayer les cas réussis).\n"
    return h


# ------------------------------------------------------------------ ablation de la recherche (sans LLM)
def retrieval_ablation(kb, embedders, cases, dense_min=None) -> str:
    """Découpage × mode de recherche × modèle d'embeddings (justifie les choix du niveau 1)."""
    doc = [c for c in cases if c["type"] == "doc"]
    absent = [c for c in cases if c["type"] == "absent"]
    amb = [c for c in cases if c["type"] == "ambiguous"]
    out = "| Embeddings | Découpage | Recherche | Recall@5 | MRR | Abstient sur absentes | Fausse abstention (réponses présentes) | Abstient sur ambiguës |\n|---|---|---|---|---|---|---|---|\n"
    for k_emb, embedder in enumerate(embedders):
        for strat in ("whole", "section", "window"):
            base = Retriever(build_chunks(kb, strat), embedder, "dense", dense_min if k_emb == 0 else None, cache=False)
            for mode in ("dense", "bm25", "hybrid"):
                r = base.with_mode(mode)
                rec, mrr = [], []
                for c in doc:
                    rk = doc_rank(r.search(c["question"], 5), set(c["gold_docs"]))
                    rec.append(int(rk is not None)); mrr.append(1 / rk if rk else 0)
                ab = mean([int(r.should_abstain(c["question"])[0]) for c in absent])
                fa_ = mean([int(r.should_abstain(c["question"])[0]) for c in doc])
                am = mean([int(r.should_abstain(c["question"])[0]) for c in amb])
                out += f"| {embedder.name} | {strat} | {mode} | {fmt(mean(rec))} | {fmt(mean(mrr), False)} | {fmt(ab)} | {fmt(fa_)} | {fmt(am)} |\n"
    return out


def calibrate(kb, embedder, cases):
    r = Retriever(build_chunks(kb), embedder, "dense", None, cache=False)
    top = lambda cs: sorted(r.diagnostics(c["question"])["dense_top"] for c in cs)
    pos, neg = top([c for c in cases if c["type"] == "doc"]), top([c for c in cases if c["type"] == "absent"])
    print(f"cosinus max — questions avec réponse : min {pos[0]:.2f}, médiane {st.median(pos):.2f} | absentes : médiane {st.median(neg):.2f}, max {neg[-1]:.2f}")
    print(f"→ seuil conseillé DENSE_MIN ≈ {(pos[0] + neg[-1]) / 2:.2f} (milieu entre le pire positif et le meilleur négatif) ; actuel : {r.dense_min:.2f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--levels", type=int, nargs="*", default=[0, 1, 2, 3])
    ap.add_argument("--tests", default=str(config.TESTS_FILE))
    ap.add_argument("--limit", type=int, default=0, help="n'évaluer que les N premiers cas de chaque type (debug)")
    ap.add_argument("--trials", type=int, default=3)
    ap.add_argument("--tasks-all", action="store_true", help="exécuter aussi les tâches aux niveaux 0-1 (référence)")
    ap.add_argument("--retrieval-only", action="store_true")
    ap.add_argument("--calibrate", action="store_true")
    ap.add_argument("--mock", action="store_true")
    a = ap.parse_args()

    s = config.Settings()
    if a.mock:
        s.provider = "mock"
    cases = load_tests(a.tests)
    if a.limit:
        keep, seen = [], {}
        for c in cases:
            seen[c["type"]] = seen.get(c["type"], 0) + 1
            if seen[c["type"]] <= a.limit:
                keep.append(c)
        cases = keep
    kb = load_kb()
    embedder = get_embedder(s.embed_backend, s.embed_model)
    print(f"Corpus : {kb.corpus_dir.name} ({len(kb.recipes)} recettes, {len(kb.foods)} fiches) · embedder : {embedder.name} · {len(cases)} cas")
    if a.calibrate:
        return calibrate(kb, embedder, cases)
    outdir = config.RESULTS_DIR / time.strftime("%Y%m%d_%H%M%S")
    outdir.mkdir(parents=True, exist_ok=True)
    md = f"# Résultats — corpus `{kb.corpus_dir.name}`, embedder `{embedder.name}`, LLM `{'mock' if a.mock else s.model}`\n\n"
    if not a.retrieval_only:
        fa = FoodAssistant(s, kb=kb)
        summary = evaluate(fa, a.levels, cases, outdir, a.trials, a.tasks_all)
        (outdir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False))
        md += "## Niveaux 0 à 3 (même protocole de test)\n\n" + table_levels(summary, a.trials) + "\n"
        md += f"Cas : {sum(c['type']=='doc' for c in cases)} réponse présente, {sum(c['type']=='absent' for c in cases)} absente, {sum(c['type']=='task' for c in cases)} tâches, {sum(c['type']=='ambiguous' for c in cases)} ambiguës/hors sujet. Détails : `raw_results.jsonl`, traces : `traces.jsonl`.\n\n"
    md += "## Ablation de la recherche (embeddings × découpage × mode) — sans LLM\n\n" + retrieval_ablation(kb, [embedder] + ([HashingEmbedder()] if embedder.name != HashingEmbedder.name else []), cases, s.dense_min) + "\n"
    (outdir / "table.md").write_text(md, encoding="utf-8")
    (config.RESULTS_DIR / "latest.md").write_text(md, encoding="utf-8")
    # copie versionnée du dernier run (livrable « résultats bruts par niveau et traces ») ; les runs horodatés restent ignorés par git
    latest = config.RESULTS_DIR / "latest"
    if latest.exists():
        shutil.rmtree(latest)
    shutil.copytree(outdir, latest)
    print("\n" + md + f"\n→ {outdir}  (copié dans results/latest/, à committer)")


if __name__ == "__main__":
    main()

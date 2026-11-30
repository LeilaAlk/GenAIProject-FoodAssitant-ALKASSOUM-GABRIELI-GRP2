"""Liste les échecs du dernier run pour l'analyse des 5 échecs du rapport.
    python scripts/list_failures.py [dossier_de_résultats] [--level 2]
"""
import argparse, json
from pathlib import Path

root = Path(__file__).resolve().parent.parent / "results"
ap = argparse.ArgumentParser()
ap.add_argument("dir", nargs="?", default=None, help="dossier d'un run (défaut : results/latest)")
ap.add_argument("--level", type=int, default=None)
a = ap.parse_args()
if a.dir:
    d = Path(a.dir)
elif (root / "latest" / "raw_results.jsonl").exists():
    d = root / "latest"
else:
    d = sorted(p for p in root.iterdir() if p.is_dir() and (p / "raw_results.jsonl").exists())[-1]

bad = []
for l in open(d / "raw_results.jsonl", encoding="utf-8"):
    r = json.loads(l)
    if a.level is not None and r.get("level") != a.level:
        continue
    ok = r.get("correct", r.get("abstained", r.get("success", r.get("clarified", 0)))) if "error" not in r else 0
    if not ok:
        bad.append(r)
print(f"{len(bad)} échecs dans {d.name}\n")
for r in bad:
    print(f"[niveau {r.get('level')}] {r['id']} (essai {r.get('trial', 0)}) — {r.get('error') or r.get('stop_reason', '')}\n   réponse : {(r.get('answer') or '')[:200]!r}\n")
print(f"Pour la trace complète d'un cas : grep \"<question>\" {d}/traces.jsonl  (le champ run_id regroupe les étapes).")

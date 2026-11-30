"""Traces d'exécution : chaque étape (appel LLM, outil, confirmation, final) est enregistrée en JSONL."""
from __future__ import annotations
import json, time, uuid
from pathlib import Path


class Trace:
    def __init__(self, level: int, question: str, run_id: str | None = None):
        self.run_id = run_id or uuid.uuid4().hex[:8]
        self.level, self.question, self.events = level, question, []

    def add(self, type_: str, **kw):
        self.events.append({"run_id": self.run_id, "level": self.level, "t": round(time.time(), 3), "type": type_, **kw})

    def dump(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            for e in self.events:
                f.write(json.dumps(e, ensure_ascii=False, default=str) + "\n")

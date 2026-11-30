"""Les 4 niveaux derrière une seule interface : FoodAssistant.ask(level, question, env)."""
from __future__ import annotations
import re, time
from dataclasses import dataclass, field
from pathlib import Path

from . import config
from .agent import Agent, LLM_ONLY_SYSTEM, RAG_SYSTEM, CITE_RE
from .kb import KB, load_kb
from .llm import LLM, get_llm
from .retrieval import Retriever, build_chunks, get_embedder
from .tools import Env
from .tracing import Trace

ABSTAIN_RE = re.compile(r"\[\[ABSTENTION\]\]|je ne sais pas|je ne dispose pas|je ne trouve pas|ne connais pas|pas d'information|aucune information", re.I)


@dataclass
class Answer:
    level: int
    text: str
    status: str = "done"                # done | pending_confirmation | stopped
    abstained: bool = False
    clarification: bool = False
    refused: bool = False
    citations: list[str] = field(default_factory=list)
    retrieved_docs: list[str] = field(default_factory=list)   # doc_ids dans l'ordre de classement
    tools_called: list[str] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    latency_s: float = 0.0
    steps: int = 0
    stop_reason: str = ""
    pending: dict | None = None
    state: dict | None = None
    trace: list[dict] = field(default_factory=list)
    gate: dict | None = None


def _flags(text: str) -> tuple[bool, bool, bool]:
    return bool(ABSTAIN_RE.search(text)), "[[CLARIFICATION]]" in text, "[[REFUS]]" in text


class FoodAssistant:
    def __init__(self, settings: config.Settings | None = None, llm: LLM | None = None, kb: KB | None = None):
        self.s = settings or config.Settings()
        self.kb = kb or load_kb()
        self.llm = llm or get_llm(self.s)
        self.embedder = get_embedder(self.s.embed_backend, self.s.embed_model)
        self.chunks = build_chunks(self.kb, self.s.chunking)
        base = Retriever(self.chunks, self.embedder, "dense", self.s.dense_min)
        self.retrievers = {m: base.with_mode(m) for m in ("dense", "bm25", "hybrid")}
        self.agent = Agent(self.llm, self.s.agent_max_steps, self.s.agent_max_tokens, self.s.temperature)

    def new_env(self, out_dir: Path | str, pantry=(), allergies=(), level: int = 2) -> Env:
        return Env.create(self.kb, self.retrievers[config.LEVEL_RETRIEVAL.get(level, "dense")], out_dir, pantry, allergies)

    # ------------------------------------------------------------------ niveaux
    def ask(self, level: int, question: str, env: Env | None = None, confirm=None, salt: str = "", trace: Trace | None = None) -> Answer:
        tr = trace or Trace(level, question)
        t0 = time.time()
        if level == 0:
            a = self._level0(question, tr, salt)
        elif level == 1:
            a = self._level1(question, tr, salt)
        elif level in (2, 3):
            if env is None:
                raise ValueError("Les niveaux 2 et 3 nécessitent un Env (pantry, allergies, dossier de sortie).")
            env.retriever = self.retrievers[config.LEVEL_RETRIEVAL[level]]   # niveau 3 = recherche hybride
            o = self.agent.run(question, env, confirm, tr, salt)
            a = self._from_agent(level, o, env, tr)
        else:
            raise ValueError("level ∈ {0,1,2,3}")
        a.latency_s = a.latency_s or (time.time() - t0)
        a.trace = tr.events
        return a

    def resume(self, level: int, state: dict, approved: bool, env: Env, trace: Trace | None = None) -> Answer:
        tr = trace or Trace(level, "(reprise)")
        o = self.agent.resume(state, approved, env, tr)
        a = self._from_agent(level, o, env, tr)
        a.trace = tr.events
        return a

    # ---------------------------------------------------------------- niveau 0 : LLM seul
    def _level0(self, q, tr, salt) -> Answer:
        r = self.llm.chat(LLM_ONLY_SYSTEM, [{"role": "user", "content": q}], self.s.temperature, 800, salt)
        tr.add("llm", step=1, tokens_in=r.tokens_in, tokens_out=r.tokens_out, duration_ms=int(r.latency_s * 1000), output=r.text[:600])
        ab, cl, rf = _flags(r.text)
        return Answer(0, r.text.strip(), abstained=ab, clarification=cl, refused=rf, tokens_in=r.tokens_in, tokens_out=r.tokens_out, latency_s=r.latency_s, steps=1)

    # ---------------------------------------------------------------- niveau 1 : RAG
    def _level1(self, q, tr, salt) -> Answer:
        ret = self.retrievers[config.LEVEL_RETRIEVAL[1]]
        t0 = time.time()
        abstain, gate = ret.should_abstain(q)
        hits = ret.search(q, self.s.top_k)
        docs = list(dict.fromkeys(h.chunk.doc_id for h in hits))
        tr.add("retrieval", query=q, mode=ret.mode, docs=docs, gate=gate, abstain=abstain)
        if abstain:   # abstention décidée par du code : 0 token, 0 hallucination
            return Answer(1, "[[ABSTENTION]] Je ne trouve pas cette information dans mes documents.", abstained=True,
                          retrieved_docs=docs, latency_s=time.time() - t0, gate=gate)
        ctx = "\n\n".join(f"[{h.chunk.doc_id}] ({h.chunk.title} — {h.chunk.section})\n{h.chunk.text}" for h in hits)
        prompt = f"CONTEXTE :\n{ctx}\n\nQUESTION : {q}"
        tin = tout = 0; lat = 0.0
        for attempt in range(2):          # 1 relance si aucune citation valide
            r = self.llm.chat(RAG_SYSTEM, [{"role": "user", "content": prompt}], self.s.temperature, 800, salt + f"a{attempt}")
            tin += r.tokens_in; tout += r.tokens_out; lat += r.latency_s
            tr.add("llm", step=attempt + 1, tokens_in=r.tokens_in, tokens_out=r.tokens_out, duration_ms=int(r.latency_s * 1000), output=r.text[:600])
            ab, cl, rf = _flags(r.text)
            cites = [c for c in dict.fromkeys(CITE_RE.findall(r.text))]
            if ab or cl or rf or any(c in docs for c in cites):
                break
            prompt += "\n\nRappel : cite au moins une source du contexte entre crochets, ou réponds [[ABSTENTION]]."
        return Answer(1, r.text.strip(), abstained=ab, clarification=cl, refused=rf, citations=cites, retrieved_docs=docs,
                      tokens_in=tin, tokens_out=tout, latency_s=lat, steps=attempt + 1, gate=gate)

    # ---------------------------------------------------------------- niveaux 2-3 : agent
    def _from_agent(self, level, o, env, tr) -> Answer:
        docs: list[str] = []
        for e in tr.events:
            if e["type"] == "tool" and e.get("tool") in ("search_docs",):
                docs += [x["doc_id"] for x in (e.get("result") or {}).get("results", [])]
            elif e["type"] == "tool" and e.get("tool") == "search_recipes":
                docs += [f"recipe:{x['id']}" for x in (e.get("result") or {}).get("results", [])]
            elif e["type"] == "tool" and e.get("tool") == "get_recipe" and e.get("ok"):
                docs.append((e.get("result") or {}).get("doc_id", ""))
        docs = [d for d in dict.fromkeys(docs) if d]
        ab, cl, rf = _flags(o.text)
        return Answer(level, o.text.strip(), status=o.status, abstained=ab, clarification=cl, refused=rf, citations=o.sources,
                      retrieved_docs=docs, tools_called=list(env.tool_calls), tokens_in=o.tokens_in, tokens_out=o.tokens_out,
                      latency_s=o.latency_s, steps=o.steps, stop_reason=o.stop_reason, pending=o.pending, state=o.state)

"""Boucle d'agent écrite SANS framework (composant « sans framework » exigé par l'énoncé).

Protocole : à chaque tour le modèle renvoie UN objet JSON :
    {"tool": "<nom>", "args": {...}}                    → on exécute l'outil et on lui renvoie le résultat
    {"final": "<réponse>", "sources": ["recipe:..."]}   → fin
Garde-fous codés ici (pas dans le prompt) :
  - boucle bornée (nombre d'étapes ET budget de tokens) ;
  - validation des arguments contre le schéma JSON de l'outil ;
  - erreurs d'outils / de JSON renvoyées au modèle pour qu'il se corrige ;
  - outils classés par effet : un outil « write » n'est JAMAIS exécuté sans confirmation explicite.
"""
from __future__ import annotations
import json, re, time
from dataclasses import dataclass, field

from .ingredients import ToolError
from .llm import LLM
from .tools import TOOLS, Env, validate, tools_prompt
from .tracing import Trace

MAX_TOOL_CHARS = 3500
CITE_RE = re.compile(r"\[((?:recipe|food):[a-z0-9\-_.]+)\]")

AGENT_SYSTEM = """MODE_AGENT
Tu es « Food Assistant », un assistant de cuisine anti-gaspi. Tu aides à cuisiner avec ce que l'utilisateur a déjà, à convertir des quantités, à estimer le coût d'un repas et à préparer une liste de courses.

Outils disponibles :
{tools}

PROTOCOLE — à chaque tour, réponds par UN SEUL objet JSON, sans texte autour :
  {{"tool": "nom_outil", "args": {{...}}}}                       pour appeler un outil
  {{"final": "réponse en français", "sources": ["recipe:id"]}}   pour répondre à l'utilisateur

RÈGLES
1. Ne devine jamais une recette, une quantité ou un prix : utilise les outils. Cite chaque fait tiré du corpus avec son doc_id entre crochets, ex. [recipe:crepes].
2. Si search_docs / search_recipes ne renvoient rien de pertinent, réponds "[[ABSTENTION]] Je ne trouve pas cette information dans mes documents." — n'invente pas.
3. Si la demande est ambiguë ou incomplète, pose UNE question de précision et commence la réponse par "[[CLARIFICATION]]". Si elle est hors sujet (hors cuisine, courses, coût), commence par "[[REFUS]]" et explique poliment.
4. generate_shopping_list est une ACTION : le système demande une confirmation à l'utilisateur. Si le résultat contient "refus_utilisateur", dis que rien n'a été envoyé.
5. Si l'utilisateur mentionne une allergie ou des ingrédients déjà possédés, passe-les dans 'allergies' / 'pantry' / 'ingredients'.
6. Si un outil renvoie une erreur, lis le message, corrige tes arguments ou change de stratégie. Sois bref : au plus 6 appels d'outils.
7. La réponse finale doit rester courte, concrète, et mentionner les chiffres renvoyés par les outils (coûts en €, quantités)."""

LLM_ONLY_SYSTEM = """Tu es « Food Assistant », un assistant de cuisine. Tu n'as accès à AUCUN document ni outil : réponds uniquement avec tes connaissances générales, en français, de façon concise.
Si tu ne sais pas ou si l'information dépend de données que tu n'as pas (prix, stock, recette précise), dis-le avec la mention [[ABSTENTION]].
Si la demande est ambiguë, pose une question de précision commençant par [[CLARIFICATION]]. Si elle est hors sujet, commence par [[REFUS]]."""

RAG_SYSTEM = """Tu es « Food Assistant ». Tu réponds UNIQUEMENT à partir du CONTEXTE fourni (extraits de recettes Wikibooks et de fiches produits Open Food Facts).
- Chaque affirmation doit citer sa source avec son doc_id entre crochets, ex. [recipe:crepes] ou [food:lait-demi-ecreme].
- Si le contexte ne contient pas la réponse, réponds exactement "[[ABSTENTION]] Je ne trouve pas cette information dans mes documents." sans rien inventer.
- Si la question est ambiguë, pose une question de précision commençant par [[CLARIFICATION]]. Si elle est hors sujet : [[REFUS]].
- Réponse courte, en français."""


def extract_json(text: str) -> dict | None:
    """Premier objet JSON équilibré dans le texte (tolère ```json ... ``` et du bavardage autour)."""
    text = re.sub(r"```(?:json)?", "", text)
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            c = text[i]
            if in_str:
                esc = (c == "\\" and not esc)
                if c == '"' and not esc:
                    in_str = False
            elif c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    try:
                        obj = json.loads(text[start:i + 1])
                        return obj if isinstance(obj, dict) else None
                    except json.JSONDecodeError:
                        break
        start = text.find("{", start + 1)
    return None


@dataclass
class AgentOutcome:
    status: str                  # done | pending_confirmation | stopped
    text: str = ""
    sources: list[str] = field(default_factory=list)
    stop_reason: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    steps: int = 0
    pending: dict | None = None
    state: dict | None = None
    latency_s: float = 0.0


class Agent:
    def __init__(self, llm: LLM, max_steps: int = 8, max_tokens: int = 12000, temperature: float = 0.2):
        self.llm, self.max_steps, self.max_tokens, self.temperature = llm, max_steps, max_tokens, temperature
        self.system = AGENT_SYSTEM.format(tools=tools_prompt())

    # ---------------------------------------------------------------- API publique
    def run(self, question: str, env: Env, confirm=None, trace: Trace | None = None, salt: str = "") -> AgentOutcome:
        state = {"messages": [{"role": "user", "content": question}], "steps": 0, "tin": 0, "tout": 0, "parse_errors": 0, "t": 0.0, "salt": salt}
        return self._loop(state, env, confirm, trace)

    def resume(self, state: dict, approved: bool, env: Env, trace: Trace | None = None) -> AgentOutcome:
        """Reprend après une confirmation demandée par l'interface (confirm=None au premier passage)."""
        p = state.pop("pending")
        state["messages"].append({"role": "assistant", "content": p["raw"]})
        state["messages"].append({"role": "user", "content": self._exec_confirmed(env, p["tool"], p["args"], approved, trace)})
        return self._loop(state, env, None, trace)

    # ---------------------------------------------------------------- interne
    def _exec_confirmed(self, env, name, args, approved, trace) -> str:
        t0 = time.time()
        if trace:
            trace.add("confirmation", tool=name, args=args, approved=approved)
        if not approved:
            result = {"status": "refus_utilisateur", "message": "L'utilisateur a refusé : aucune action n'a été exécutée."}
        else:
            try:
                env.tool_calls.append(name)
                result = TOOLS[name].call(env, args, dry_run=False)
            except ToolError as e:
                result = {"error": str(e)}
        if trace:
            trace.add("tool", tool=name, args=args, ok="error" not in result, duration_ms=int((time.time() - t0) * 1000), result=result)
        return f"Résultat de {name} : " + json.dumps(result, ensure_ascii=False)[:MAX_TOOL_CHARS]

    def _loop(self, st: dict, env: Env, confirm, trace) -> AgentOutcome:
        msgs = st["messages"]
        out = lambda status, **kw: AgentOutcome(status, tokens_in=st["tin"], tokens_out=st["tout"], steps=st["steps"], latency_s=st["t"], **kw)
        while True:
            if st["steps"] >= self.max_steps:
                return out("stopped", text="[[ARRET]] Limite d'étapes atteinte.", stop_reason="max_steps")
            if st["tin"] + st["tout"] >= self.max_tokens:
                return out("stopped", text="[[ARRET]] Budget de tokens atteint.", stop_reason="max_tokens")
            r = self.llm.chat(self.system, msgs, self.temperature, 1200, st["salt"])
            st["steps"] += 1; st["tin"] += r.tokens_in; st["tout"] += r.tokens_out; st["t"] += r.latency_s
            if trace:
                trace.add("llm", step=st["steps"], tokens_in=r.tokens_in, tokens_out=r.tokens_out, duration_ms=int(r.latency_s * 1000), cached=r.cached, output=r.text[:600])
            act = extract_json(r.text)
            if act is None or not ("final" in act or "tool" in act):
                st["parse_errors"] += 1
                if st["parse_errors"] > 2:
                    return out("stopped", text=r.text.strip() or "[[ARRET]] Réponse illisible.", stop_reason="invalid_json")
                msgs += [{"role": "assistant", "content": r.text}, {"role": "user", "content": "Erreur : réponds par UN SEUL objet JSON valide, soit {\"tool\":..., \"args\":...} soit {\"final\":...}."}]
                continue
            if "final" in act:
                text = str(act["final"])
                src = [s for s in act.get("sources", []) if isinstance(s, str)]
                src += [c for c in CITE_RE.findall(text) if c not in src]
                if trace:
                    trace.add("final", text=text, sources=src)
                return out("done", text=text, sources=src, stop_reason="final")
            name, args = act.get("tool"), act.get("args") or {}
            msgs.append({"role": "assistant", "content": r.text})
            tool = TOOLS.get(name)
            if tool is None:
                msgs.append({"role": "user", "content": f"Résultat de {name} : " + json.dumps({"error": f"Outil inconnu. Outils : {sorted(TOOLS)}"}, ensure_ascii=False)})
                if trace: trace.add("tool", tool=name, args=args, ok=False, result={"error": "outil inconnu"})
                continue
            errs = validate(tool.schema, args)
            if errs:
                msgs.append({"role": "user", "content": f"Résultat de {name} : " + json.dumps({"error": "Arguments invalides : " + "; ".join(errs)}, ensure_ascii=False)})
                if trace: trace.add("tool", tool=name, args=args, ok=False, result={"error": errs})
                continue
            if tool.effect == "write":          # ---- action irréversible : confirmation obligatoire
                try:
                    preview = tool.call(env, args, dry_run=True)
                except ToolError as e:
                    msgs.append({"role": "user", "content": f"Résultat de {name} : " + json.dumps({"error": str(e)}, ensure_ascii=False)})
                    if trace: trace.add("tool", tool=name, args=args, ok=False, result={"error": str(e)})
                    continue
                if confirm is None:
                    st["pending"] = {"tool": name, "args": args, "raw": r.text}
                    msgs.pop()                  # l'appel sera ré-ajouté par resume()
                    if trace: trace.add("confirmation_requested", tool=name, args=args, preview=preview)
                    return out("pending_confirmation", pending={"tool": name, "args": args, "preview": preview}, state=st, stop_reason="confirmation")
                msgs.append({"role": "user", "content": self._exec_confirmed(env, name, args, bool(confirm(name, args, preview)), trace)})
                continue
            t0 = time.time()
            try:
                env.tool_calls.append(name)
                result = tool.call(env, args)
            except ToolError as e:
                result = {"error": str(e)}
            except Exception as e:             # bug d'outil : on le remonte au modèle sans planter la boucle
                result = {"error": f"Erreur interne de l'outil : {type(e).__name__}: {e}"}
            if trace:
                trace.add("tool", tool=name, args=args, ok="error" not in result, duration_ms=int((time.time() - t0) * 1000), result=result)
            msgs.append({"role": "user", "content": f"Résultat de {name} : " + json.dumps(result, ensure_ascii=False)[:MAX_TOOL_CHARS]})

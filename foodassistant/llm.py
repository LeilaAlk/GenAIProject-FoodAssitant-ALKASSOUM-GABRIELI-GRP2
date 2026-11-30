"""Clients LLM (OpenAI-compatible / Anthropic / Mock) avec comptage de tokens et cache disque reproductible."""
from __future__ import annotations
import hashlib, json, re, time
from dataclasses import dataclass

import requests

from . import config


@dataclass
class LLMResult:
    text: str
    tokens_in: int = 0
    tokens_out: int = 0
    latency_s: float = 0.0
    cached: bool = False


class LLM:
    name = "base"

    def chat(self, system: str, messages: list[dict], temperature: float = 0.2, max_tokens: int = 700, salt: str = "") -> LLMResult:
        raise NotImplementedError


class LLMFatalError(RuntimeError):
    """Erreur qui ne se corrigera pas en réessayant (clé refusée, modèle inconnu, quota épuisé) : on arrête tout."""


class OpenAICompatLLM(LLM):
    """API OpenAI (ou compatible), via /chat/completions.

    Adaptations automatiques, MÉMORISÉES pour les appels suivants (sinon chaque appel paierait 1-2 requêtes refusées
    et la latence mesurée serait faussée) :
      - `max_tokens` refusé → `max_completion_tokens` (modèles à raisonnement) ;
      - `temperature` refusée → paramètre retiré (température par défaut du modèle) ;
      - `reasoning_effort` refusé → paramètre retiré.
    Reprises : 429 / 5xx / coupure réseau, attente exponentielle (respecte Retry-After).
    Réponse vide car le budget a été consommé par le raisonnement → on relance avec un budget doublé.
    """
    MAX_ATTEMPTS = 8

    def __init__(self, s: config.Settings):
        self.s, self.name = s, f"{s.provider}:{s.model}" + (f"@{s.reasoning_effort}" if s.reasoning_effort else "")
        self.use_mct = False                       # max_completion_tokens au lieu de max_tokens
        self.send_temperature = True
        self.send_reasoning = bool(s.reasoning_effort)

    def _body(self, system, messages, temperature, budget):
        body = {"model": self.s.model, "messages": [{"role": "system", "content": system}] + messages}
        body["max_completion_tokens" if self.use_mct else "max_tokens"] = budget
        if self.send_temperature:
            body["temperature"] = temperature
        if self.send_reasoning:
            body["reasoning_effort"] = self.s.reasoning_effort
        return body

    def chat(self, system, messages, temperature=0.2, max_tokens=700, salt=""):
        if not self.s.api_key or self.s.api_key.startswith("<") or self.s.api_key == "COLLER_LA_CLE_ICI":
            raise LLMFatalError("Clé API absente : renseignez LLM_API_KEY dans le fichier .env (voir .env.example).")
        budget = max(max_tokens, self.s.min_output_tokens)
        url = self.s.base_url.rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {self.s.api_key}"}
        wait, last_err, spent_in, spent_out = 2.0, "", 0, 0   # tokens des réponses vides jetées : comptés quand même
        for _ in range(self.MAX_ATTEMPTS):
            t0 = time.time()
            try:
                r = requests.post(url, headers=headers, json=self._body(system, messages, temperature, budget), timeout=300)
            except (requests.ConnectionError, requests.Timeout) as e:
                last_err = f"réseau : {e}"
                time.sleep(wait); wait = min(wait * 2, 60)
                continue
            if r.status_code == 400:
                err = r.text.lower()
                if "max_tokens" in err and not self.use_mct:
                    self.use_mct = True
                    continue
                if "temperature" in err and self.send_temperature:
                    self.send_temperature = False
                    continue
                if "reasoning" in err and self.send_reasoning:
                    self.send_reasoning = False
                    continue
                raise LLMFatalError(f"Requête refusée (400) par {self.s.model} : {r.text[:400]}")
            if r.status_code in (401, 403, 404):
                raise LLMFatalError(f"Erreur {r.status_code} (clé refusée ou modèle '{self.s.model}' inaccessible) : {r.text[:400]}")
            if r.status_code == 429 and "insufficient_quota" in r.text:
                raise LLMFatalError(f"Quota de la clé épuisé (429 insufficient_quota) : {r.text[:300]}")
            if r.status_code == 429 or r.status_code >= 500:
                last_err = f"HTTP {r.status_code} : {r.text[:200]}"
                ra = r.headers.get("retry-after")
                time.sleep(float(ra) if ra and ra.replace(".", "", 1).isdigit() else wait)
                wait = min(wait * 2, 60)
                continue
            r.raise_for_status()
            d = r.json()
            ch = (d.get("choices") or [{}])[0]
            text = (ch.get("message") or {}).get("content") or ""
            u = d.get("usage") or {}
            if not text.strip() and ch.get("finish_reason") == "length" and budget < 16000:
                budget *= 2                         # tout le budget est parti en raisonnement : on relance plus large
                spent_in += u.get("prompt_tokens", 0); spent_out += u.get("completion_tokens", 0)
                last_err = "réponse vide (finish_reason=length)"
                continue
            return LLMResult(text, spent_in + u.get("prompt_tokens", 0), spent_out + u.get("completion_tokens", 0), time.time() - t0)
        raise RuntimeError(f"Appel LLM abandonné après {self.MAX_ATTEMPTS} essais ({last_err}).")


class AnthropicLLM(LLM):
    def __init__(self, s: config.Settings):
        self.s, self.name = s, f"anthropic:{s.model}"

    def chat(self, system, messages, temperature=0.2, max_tokens=700, salt=""):
        t0 = time.time()
        r = requests.post("https://api.anthropic.com/v1/messages",
                          headers={"x-api-key": self.s.api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                          json={"model": self.s.model, "system": system, "messages": messages,
                                "max_tokens": max_tokens, "temperature": temperature}, timeout=300)
        r.raise_for_status()
        d = r.json()
        text = "".join(b.get("text", "") for b in d["content"] if b.get("type") == "text")
        u = d.get("usage") or {}
        return LLMResult(text, u.get("input_tokens", 0), u.get("output_tokens", 0), time.time() - t0)


class CachedLLM(LLM):
    """Cache disque : un `python eval.py` rejoué ne rappelle pas l'API. `salt` distingue les essais (pass^3)."""
    def __init__(self, inner: LLM):
        self.inner, self.name = inner, inner.name

    def chat(self, system, messages, temperature=0.2, max_tokens=700, salt=""):
        key = hashlib.sha256(json.dumps([self.inner.name, system, messages, temperature, max_tokens, salt], ensure_ascii=False).encode()).hexdigest()
        p = config.CACHE_DIR / "llm" / f"{key}.json"
        if p.exists():
            d = json.loads(p.read_text())
            return LLMResult(d["text"], d["tokens_in"], d["tokens_out"], d["latency_s"], cached=True)
        r = self.inner.chat(system, messages, temperature, max_tokens, salt)
        if not r.text.strip():          # une réponse vide n'est pas mise en cache (sinon elle serait rejouée à chaque fois)
            return r
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"text": r.text, "tokens_in": r.tokens_in, "tokens_out": r.tokens_out, "latency_s": r.latency_s}, ensure_ascii=False))
        return r


# ------------------------------------------------------------------ Mock (tests de plomberie uniquement)
class MockLLM(LLM):
    """LLM factice déterministe : sert à tester la boucle, les outils et eval.py sans API.
    Ses scores ne veulent RIEN dire sur la qualité d'un vrai modèle."""
    name = "mock"

    def chat(self, system, messages, temperature=0.2, max_tokens=700, salt=""):
        last = messages[-1]["content"]
        if "MODE_AGENT" in system:
            text = self._agent(messages)
        elif "CONTEXTE" in last:
            m = re.search(r"\[(recipe:[^\]]+|food:[^\]]+)\]", last)
            text = f"D'après le contexte : {last.split('QUESTION')[0][-200:].strip()} [{m.group(1)}]" if m else "[[ABSTENTION]]"
        else:
            text = "En général c'est possible, mais je n'ai pas de source précise."
        tin = sum(len(m["content"]) for m in messages) // 4 + len(system) // 4
        return LLMResult(text, tin, len(text) // 4, 0.001)

    @staticmethod
    def _tool_results(messages):
        out = []
        for m in messages:
            if m["role"] == "user" and m["content"].startswith("Résultat de "):
                name, js = m["content"][len("Résultat de "):].split(" : ", 1)
                try:
                    out.append((name, json.loads(js)))
                except Exception:
                    out.append((name, {}))
        return out

    def _agent(self, messages):
        q = messages[0]["content"]
        res = self._tool_results(messages)
        ql = q.lower()
        if len(q.split()) < 4 or "météo" in ql or "blague" in ql:
            return json.dumps({"final": "[[CLARIFICATION]] Pouvez-vous préciser votre demande ?"})
        if not res:
            return json.dumps({"tool": "search_docs", "args": {"query": q}})
        name, data = res[-1]
        if name == "search_docs":
            hits = data.get("results", [])
            if not hits:
                return json.dumps({"final": "[[ABSTENTION]] Je ne trouve pas cette information dans mes documents."})
            rid = next((h["doc_id"].split(":", 1)[1] for h in hits if h["doc_id"].startswith("recipe:")), None)
            if rid and ("liste de courses" in ql or "coût" in ql or "coute" in ql or "combien" in ql):
                return json.dumps({"tool": "get_recipe", "args": {"recipe_id": rid}})
            return json.dumps({"final": f"{hits[0]['title']} : {hits[0]['extract']} [{hits[0]['doc_id']}]", "sources": [hits[0]["doc_id"]]})
        if name == "get_recipe":
            if "liste de courses" in ql:
                n = re.search(r"pour (\d+)", ql)
                return json.dumps({"tool": "generate_shopping_list", "args": {"recipe_ids": [data["id"]], "servings": int(n.group(1)) if n else data["servings"]}})
            return json.dumps({"tool": "compute_cost", "args": {"items": [{"name": i["name"], "quantity": i["quantity"], "unit": i["unit"]} for i in data["ingredients"]]}})
        if name == "compute_cost":
            return json.dumps({"final": f"Coût estimé : {data.get('total_eur')} €."})
        return json.dumps({"final": "Terminé."})


def get_llm(settings: config.Settings | None = None, provider: str | None = None) -> LLM:
    s = settings or config.Settings()
    p = provider or s.provider
    if p == "mock":
        return MockLLM()
    llm: LLM = AnthropicLLM(s) if p == "anthropic" else OpenAICompatLLM(s)
    return CachedLLM(llm) if s.cache_llm else llm

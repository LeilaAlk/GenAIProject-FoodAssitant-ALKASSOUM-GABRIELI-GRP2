"""Client OpenAI : adaptations aux modèles à raisonnement (testées sans réseau, requests.post simulé)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from foodassistant import config, llm as L


class Resp:
    def __init__(self, code, js, headers=None):
        self.status_code, self._js, self.headers = code, js, headers or {}
        self.text = str(js)
    def json(self):
        return self._js
    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


def make(monkeypatch, handler):
    sent = []
    def post(url, headers=None, json=None, timeout=None):
        sent.append(dict(json))
        return handler(json, len(sent))
    monkeypatch.setattr(L.requests, "post", post)
    monkeypatch.setattr(L.time, "sleep", lambda s: None)
    s = config.Settings(); s.api_key = "sk-test"; s.reasoning_effort = "low"
    return L.OpenAICompatLLM(s), sent


def ok(text="bonjour", finish="stop"):
    return Resp(200, {"choices": [{"message": {"content": text}, "finish_reason": finish}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}})


def test_adapts_to_reasoning_model_and_remembers(monkeypatch):
    def h(body, n):
        if "max_tokens" in body:
            return Resp(400, "Unsupported parameter: 'max_tokens' ... use 'max_completion_tokens'")
        if "temperature" in body:
            return Resp(400, "Unsupported value: 'temperature' does not support 0.2")
        if n == 3:
            return Resp(429, "rate limit", {"retry-after": "1"})
        return ok()
    llm, sent = make(monkeypatch, h)
    assert llm.chat("s", [{"role": "user", "content": "q"}]).text == "bonjour"
    n_first = len(sent)
    llm.chat("s", [{"role": "user", "content": "q2"}])
    assert len(sent) == n_first + 1                       # 2e appel : directement les bons paramètres
    assert "temperature" not in sent[-1] and "max_completion_tokens" in sent[-1] and sent[-1]["reasoning_effort"] == "low"


def test_empty_answer_after_reasoning_retries_with_bigger_budget(monkeypatch):
    llm, sent = make(monkeypatch, lambda b, n: ok("", "length") if n == 1 else ok("ok"))
    r = llm.chat("s", [{"role": "user", "content": "q"}])
    assert r.text == "ok" and r.tokens_out == 10          # les tokens de l'essai vide sont comptés
    assert sent[1]["max_tokens"] == 2 * sent[0]["max_tokens"]


@pytest.mark.parametrize("code,body", [(401, "Incorrect API key"), (404, "model not found"), (429, "insufficient_quota")])
def test_fatal_errors_stop_immediately(monkeypatch, code, body):
    llm, sent = make(monkeypatch, lambda b, n: Resp(code, body))
    with pytest.raises(L.LLMFatalError):
        llm.chat("s", [{"role": "user", "content": "q"}])
    assert len(sent) == 1


def test_numeric_expected_values_need_word_boundaries():
    from eval import has
    from foodassistant.textutil import norm
    assert has(norm("Il faut 2 oeufs"), "2") and not has(norm("250 g de farine"), "2") and not has(norm("12 oeufs"), "2")


def test_metric_accepts_nutriscore_letter_with_punctuation_and_regex():
    from eval import has
    from foodassistant.textutil import norm
    pat = "re:score[^.]{0,80}?(?<![a-z])a(?![a-z])"
    assert has(norm("Le Nutri-Score de « Carottes râpées 320 g » de Bonduelle est A."), pat)
    assert not has(norm("Le Nutri-Score est B."), pat)

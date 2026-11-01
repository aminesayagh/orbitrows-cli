"""Local decision backends beside Jev (2026-11-01, plan: vault 02_projects/pilotstore/
orbitrows_local_decision_backends_plan.md), selected with MODEL=d3_mini or MODEL=gliner_decide. Each answers the same
questions as Jev (client.choice() / yes_no(): types "choice" and "noul") in the same form: {key: (option, {option:
probability})} for a choice, {key: P(yes)} for a yes/no. The probabilities are the model's own outputs, uncalibrated:
thresholds tuned on Jev (SURE) are not claimed to mean the same here. Nothing is invented: a field a backend can't
produce, a malformed reply, an input it can't take whole are errors, never defaults; never a fallback to Jev.

    D3Mini         vLLM d3-mini behind llama.cpp's System One endpoint (an external, already running server):
                   D3_URL (default http://127.0.0.1:8080/v1/systemone), D3_MODEL (sent when set), D3_TIMEOUT (s, 120)
    GlinerDecide   fastino/GLiNER2.5-Decide through gliner2, in process (GLINER_DECIDE_MODEL to pin another), one
                   classification per question; the full softmax over its labels is read (multi_label with
                   class_act="softmax" and cls_threshold=0 returns every label with its softmax probability, gliner2
                   2.0.0's runtime.py), checked to sum to 1; GLINER_DECIDE_MAX_CHARS (4000): a longer input is refused,
                   never truncated
"""
import asyncio
import json
import os
import urllib.error
import urllib.request

from .client import Model

TYPES = ("choice", "noul")                                   # what the pipeline asks (client.choice, client.yes_no)
SUM = 0.02                                                    # a choice's probabilities sum to 1 within this


class DecisionError(Exception):
    """A backend that can't answer as asked; `retry`: whether trying again may help."""
    retry = False


class UnsupportedCapability(DecisionError):
    pass


class BackendProtocolError(DecisionError):
    pass


class ModelUnavailable(DecisionError):
    retry = True


class InputTooLong(DecisionError):
    pass


def text_of(value) -> str:
    """A state or instructions as the text a model reads: a string unchanged, else compact JSON, keys sorted (stable
    from run to run), no NaN."""
    return value if isinstance(value, str) else json.dumps(value, sort_keys=True, ensure_ascii=False,
                                                           separators=(",", ":"), allow_nan=False)


def unsupported(questions) -> None:
    for k, q in questions.items():
        if q.get("type") not in TYPES:
            raise UnsupportedCapability(f"question {k}: type {q.get('type')!r} (this backend answers {TYPES})")


def checked(questions, out: dict) -> dict:
    """The answers, validated against the questions: every key answered once, a choice among its own options with
    probabilities in [0, 1] summing to 1, a yes/no's P(yes) in [0, 1]."""
    if set(out) != set(questions):
        raise BackendProtocolError(f"answers {sorted(out)} for questions {sorted(questions)}")
    for k, q in questions.items():
        v = out[k]
        if q["type"] == "noul":
            if not isinstance(v, (int, float)) or not 0 <= v <= 1:
                raise BackendProtocolError(f"{k}: P(yes) {v!r}")
            continue
        options, (pick, probs) = set(q["criteria"]), v
        if pick not in options or not set(probs) <= options or \
                any(not isinstance(p, (int, float)) or not 0 <= p <= 1 for p in probs.values()):
            raise BackendProtocolError(f"{k}: {pick!r} {probs!r} for options {sorted(options)}")
        if abs(sum(probs.values()) - 1) > SUM:
            raise BackendProtocolError(f"{k}: probabilities sum to {sum(probs.values()):.3f}, not 1")
    return out


class D3Mini(Model):
    """d3-mini on a local llama.cpp server, Jev's request shape: {"state", "questions"}, each question's instructions
    as text. The server is run by the user (`llama serve -hf ggml-org/vllm-d3-mini-GGUF:Q4_K_M`): never started or
    stopped here."""
    name = "d3_mini"

    def __init__(self):
        self.url = os.environ.get("D3_URL") or "http://127.0.0.1:8080/v1/systemone"
        self.model, self.timeout = os.environ.get("D3_MODEL"), float(os.environ.get("D3_TIMEOUT") or 120)

    def body(self, state, questions) -> dict:
        qs = {k: {"type": q["type"], "instructions": text_of(q["instructions"])}
              | ({"criteria": q["criteria"]} if q["type"] == "choice" else {}) for k, q in questions.items()}
        return {"state": state, "questions": qs} | ({"model": self.model} if self.model else {})

    def post(self, body: dict) -> dict:
        request = urllib.request.Request(self.url, data=json.dumps(body).encode(), method="POST",
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:                   # the server answered: its own error, said as is
            raise BackendProtocolError(f"{self.url}: HTTP {e.code}: {e.read()[:300]!r}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise ModelUnavailable(f"{self.url}: {e}. Is the llama.cpp server running?") from None
        except ValueError as e:
            raise BackendProtocolError(f"{self.url}: not JSON: {e}") from None

    async def answer(self, state, questions):
        unsupported(questions)
        data = await asyncio.to_thread(self.post, self.body(state, questions))
        out = {}
        for k, v in (data.get("choices") or {}).items():      # {key: {"choice", "probabilities"}}
            if not isinstance(v, dict) or "choice" not in v or not isinstance(v.get("probabilities"), dict):
                raise BackendProtocolError(f"{k}: choice reply {v!r}")
            out[k] = (v["choice"], dict(v["probabilities"]))
        for k, v in (data.get("nouls") or {}).items():        # {key: P(yes)} or {key: {"noul": P(yes)}}
            out[k] = v.get("noul") if isinstance(v, dict) else v
        usage = data.get("usage") or {}
        return checked(questions, out), (usage.get("input_tokens") or usage.get("prompt_tokens"),
                                         usage.get("output_tokens") or usage.get("completion_tokens"))


_GLINER = {}


class GlinerDecide(Model):
    """GLiNER2.5-Decide, loaded once per process. A yes/no is a two-label classification ("yes", "no", with the
    question as each label's meaning): P(yes) is the softmax probability of "yes", whichever label wins."""
    name = "gliner_decide"

    def __init__(self, extractor=None):
        self.checkpoint = os.environ.get("GLINER_DECIDE_MODEL") or "fastino/GLiNER2.5-Decide"
        self.max_chars = int(os.environ.get("GLINER_DECIDE_MAX_CHARS") or 4000)
        self.extractor = extractor                            # a test's stand-in; else loaded on first use

    def load(self):
        if self.extractor is None:
            if self.checkpoint not in _GLINER:
                try:
                    from gliner2 import AutoExtractor
                    _GLINER[self.checkpoint] = AutoExtractor.from_pretrained(self.checkpoint)
                except Exception as e:                        # a missing download, an incompatible gliner2
                    raise ModelUnavailable(f"{self.checkpoint}: {type(e).__name__}: {e}") from None
            self.extractor = _GLINER[self.checkpoint]
        return self.extractor

    def task(self, q) -> dict:
        labels = q["criteria"] if q["type"] == "choice" else {"yes": "Yes: the answer to the question is yes.",
                                                              "no": "No: the answer to the question is no."}
        return {"decision": {"labels": {k: str(v or k) for k, v in labels.items()}, "prompt": text_of(q["instructions"]),
                             "multi_label": True, "cls_threshold": 0.0, "class_act": "softmax"}}

    def classify(self, text: str, q) -> dict:
        got = self.load().classify_text(text, self.task(q), include_confidence=True)
        rows = (got or {}).get("decision")
        probs = {}
        for row in rows if isinstance(rows, list) else []:    # [(label, p)] or [{"label", "confidence"}]
            label, p = (row["label"], row["confidence"]) if isinstance(row, dict) else row
            probs[label] = float(p)
        if not probs:
            raise BackendProtocolError(f"no label probabilities in {got!r}")
        return probs

    async def answer(self, state, questions):
        unsupported(questions)
        text = text_of(state)
        out = {}
        for k, q in questions.items():                        # one classification per question: its own prompt
            whole = text + text_of(q["instructions"]) + text_of(q.get("criteria") or "")
            if len(whole) > self.max_chars:
                raise InputTooLong(f"question {k}: {len(whole)} characters of state, instructions and options "
                                   f"(GLINER_DECIDE_MAX_CHARS {self.max_chars}): refused, never truncated")
            probs = await asyncio.to_thread(self.classify, text, q)
            if q["type"] == "noul":
                if abs(sum(probs.values()) - 1) > SUM or "yes" not in probs:
                    raise BackendProtocolError(f"{k}: yes/no probabilities {probs!r} are not a softmax")
                out[k] = probs["yes"]
            else:
                out[k] = (max(probs, key=probs.get), probs)
        return checked(questions, out), (None, None)

"""The local decision backends' contract (services/model/local.py), without a server or a model: d3-mini's HTTP reply
and GLiNER's classifier replaced by fixed ones. What the pipeline relies on: Jev's answer form, every question answered,
real probabilities or an error, never a default."""
import asyncio

import pytest

from orbitrows.services.model import client, local
from orbitrows.services.model.client import choice, yes_no

QUESTIONS = {"op": choice("ctx", "Which statement?", {"select": "Reads", "update": "Changes values"}),
             "two": yes_no("ctx", "Does it hold two actions?")}


def answer(model, questions=QUESTIONS, state="Raise the price of the black variants by 10%"):
    return asyncio.run(model.answer(state, questions))[0]


def test_the_backends_are_chosen_by_name():
    assert isinstance(client.connect("d3_mini"), local.D3Mini)
    assert isinstance(client.connect("gliner_decide"), local.GlinerDecide)
    assert isinstance(client.connect("jev"), client.Jev)


def test_d3_mini_sends_jev_s_shape_and_checks_what_comes_back(monkeypatch):
    sent = []
    reply = {"choices": {"op": {"choice": "update", "probabilities": {"select": 0.1, "update": 0.9}}},
             "nouls": {"two": {"noul": 0.2}}, "usage": {"prompt_tokens": 40, "completion_tokens": 0}}
    d3 = local.D3Mini()
    monkeypatch.setattr(d3, "post", lambda body: sent.append(body) or reply)
    assert answer(d3) == {"op": ("update", {"select": 0.1, "update": 0.9}), "two": 0.2}
    body = sent[0]
    assert set(body["questions"]) == {"op", "two"} and body["questions"]["op"]["criteria"] == {
        "select": "Reads", "update": "Changes values"} and isinstance(body["questions"]["two"]["instructions"], str)
    for bad in ({"choices": reply["choices"]},                                          # a question unanswered
                reply | {"choices": {"op": {"choice": "delete", "probabilities": {"delete": 1.0}}}},   # not offered
                reply | {"choices": {"op": {"choice": "update", "probabilities": {"update": 0.5}}}},   # sums to 0.5
                reply | {"nouls": {"two": 1.4}}):                                       # not a probability
        monkeypatch.setattr(d3, "post", lambda body, bad=bad: bad)
        with pytest.raises(local.BackendProtocolError):
            answer(d3)


def test_d3_mini_says_when_its_server_is_down(monkeypatch):
    monkeypatch.setenv("D3_URL", "http://127.0.0.1:9/v1/systemone")                     # nothing listens there
    monkeypatch.setenv("D3_TIMEOUT", "2")
    with pytest.raises(local.ModelUnavailable):
        answer(local.D3Mini())


class Softmax:
    """GLiNER's classify_text, fixed: every label with its softmax probability, as multi_label + softmax returns."""

    def __init__(self, probs):
        self.probs, self.tasks = probs, []

    def classify_text(self, text, tasks, include_confidence=False):
        self.tasks.append(tasks)
        labels = tasks["decision"]["labels"]
        return {"decision": [{"label": k, "confidence": self.probs[k]} for k in labels]}


def test_gliner_reads_the_full_softmax_and_p_yes_whichever_label_wins():
    fake = Softmax({"select": 0.3, "update": 0.7, "yes": 0.35, "no": 0.65})
    got = answer(local.GlinerDecide(fake))
    assert got == {"op": ("update", {"select": 0.3, "update": 0.7}), "two": 0.35}   # P(yes), though "no" won
    task = fake.tasks[0]["decision"]
    assert task["multi_label"] and task["cls_threshold"] == 0.0 and task["class_act"] == "softmax"
    assert task["labels"] == {"select": "Reads", "update": "Changes values"} and "Which statement?" in task["prompt"]


def test_gliner_refuses_what_it_cannot_answer_truly(monkeypatch):
    with pytest.raises(local.BackendProtocolError):                                     # one label back: no softmax
        answer(local.GlinerDecide(Softmax({"yes": 0.9, "no": 0.9, "select": 0.9, "update": 0.9})))
    with pytest.raises(local.UnsupportedCapability):                                    # a type the pipeline never asks
        answer(local.GlinerDecide(Softmax({})), {"s": {"type": "score", "instructions": "How clear?",
                                                        "criteria": ["no", "yes"]}})
    monkeypatch.setenv("GLINER_DECIDE_MAX_CHARS", "20")
    with pytest.raises(local.InputTooLong):                                             # refused, never truncated
        answer(local.GlinerDecide(Softmax({"select": 0.5, "update": 0.5, "yes": 0.5, "no": 0.5})))

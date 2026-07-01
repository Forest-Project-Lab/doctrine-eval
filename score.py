#!/usr/bin/env python3
"""Deterministic auto-scorer for the repo-QA evaluation.

The answering agent (Phase 1) is instructed to end its reply with a machine-readable
block:

    <ANSWER>
    {"items": ["src/a.py", "src/b.py"]}
    </ANSWER>

This module parses that block and scores it against the frozen gold using the
per-question `scoring.method`. It is import-friendly (call `score_item`) and also
runnable stand-alone over a results JSONL file.

Stdlib only. No LLM. `keypoint_recall` uses fuzzy string matching (difflib), which is
the only slightly-soft method here; everything else is exact set / regex arithmetic.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from difflib import SequenceMatcher
from pathlib import Path

ANSWER_RE = re.compile(r"<ANSWER>\s*(\{.*?\}|\[.*?\])\s*</ANSWER>", re.DOTALL | re.IGNORECASE)


# --------------------------------------------------------------------------- parsing
def parse_answer(answer_text: str) -> dict | None:
    """Extract and json-parse the LAST <ANSWER>...</ANSWER> block. None if absent/broken."""
    matches = ANSWER_RE.findall(answer_text or "")
    if not matches:
        return None
    raw = matches[-1]
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else {"items": obj}


# ----------------------------------------------------------------------- normalizers
def norm_path(p: str, mode: str = "strict") -> str:
    p = (p or "").strip().strip("`").replace("\\", "/")
    if p.startswith("./"):
        p = p[2:]
    p = p.lstrip("/")
    if mode == "basename":
        p = p.rsplit("/", 1)[-1]
    return p


def norm_token(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower().strip("`\"'.,;:()[]"))


def as_items(obj: dict) -> list[str]:
    if obj is None:
        return []
    if "items" in obj and isinstance(obj["items"], list):
        return [str(x) for x in obj["items"]]
    # tolerate a few common shapes the agent might emit
    for k in ("files", "ids", "symbols", "answers"):
        if k in obj and isinstance(obj[k], list):
            return [str(x) for x in obj[k]]
    return []


# -------------------------------------------------------------------------- prf
def prf(pred: set[str], gold: set[str]) -> dict:
    if not gold:
        return {"precision": 0.0, "recall": 0.0, "f1": 0.0, "exact": 0}
    tp = len(pred & gold)
    precision = tp / len(pred) if pred else 0.0
    recall = tp / len(gold)
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    return {
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "exact": int(pred == gold),
    }


# --------------------------------------------------------------------- scoring methods
def score_set_f1(ans: dict, gold: dict, params: dict) -> dict:
    mode = params.get("path_match", "strict")
    pred = {norm_path(x, mode) for x in as_items(ans)}
    gset = {norm_path(x, mode) for x in gold.get("items", [])}
    r = prf(pred, gset)
    r["score"] = r["f1"]
    return r


def score_id_set(ans: dict, gold: dict, params: dict) -> dict:
    rx = re.compile(params.get("id_regex", r"\b[A-Z]+-\d+\b"))
    # extract from structured items if present, else from the whole answer blob
    blob = " ".join(as_items(ans)) or json.dumps(ans)
    pred = {m.upper() for m in rx.findall(blob)}
    gset = {m.upper() for m in gold.get("items", [])}
    r = prf(pred, gset)
    r["score"] = r["f1"]
    return r


def score_value_match(ans: dict, gold: dict, params: dict) -> dict:
    w = float(params.get("term_weight", 0.5))
    term_ok = int(norm_token(ans.get("value", "")) == norm_token(gold.get("value", "")))
    gfile = norm_path(gold.get("defined_in", ""))
    pfile = norm_path(ans.get("defined_in", ""))
    file_ok = int(bool(gfile) and pfile == gfile)
    score = w * term_ok + (1 - w) * file_ok
    return {"term_ok": term_ok, "file_ok": file_ok, "score": round(score, 4), "exact": int(score == 1.0)}


def score_keypoint_recall(ans: dict, gold: dict, params: dict) -> dict:
    thresh = float(params.get("fuzzy_threshold", 0.6))
    preds = [norm_token(x) for x in as_items(ans)]
    golds = [norm_token(x) for x in gold.get("items", [])]
    if not golds:
        return {"recall": 0.0, "precision": 0.0, "f1": 0.0, "score": 0.0, "exact": 0}

    def hit(g: str) -> bool:
        for p in preds:
            if not p:
                continue
            if g in p or p in g:
                return True
            if SequenceMatcher(None, g, p).ratio() >= thresh:
                return True
        return False

    matched = sum(1 for g in golds if hit(g))
    recall = matched / len(golds)
    precision = matched / len(preds) if preds else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    return {
        "recall": round(recall, 4),
        "precision": round(precision, 4),
        "f1": round(f1, 4),
        "score": round(recall, 4),  # recall is the headline for "did it name the non-goals/points"
        "exact": int(recall == 1.0),
    }


METHODS = {
    "set_f1": score_set_f1,
    "id_set": score_id_set,
    "value_match": score_value_match,
    "keypoint_recall": score_keypoint_recall,
}


# --------------------------------------------------------------------------- public
def score_item(question: dict, answer_text: str) -> dict:
    """Return {score, parsed(bool), method, ...metric fields...}. score in [0,1]."""
    method = question["scoring"]["method"]
    params = {k: v for k, v in question["scoring"].items() if k != "method"}
    ans = parse_answer(answer_text)
    if ans is None:
        return {"score": 0.0, "parsed": False, "method": method, "reason": "no_answer_block"}
    fn = METHODS.get(method)
    if fn is None:
        return {"score": 0.0, "parsed": True, "method": method, "reason": "unknown_method"}
    out = fn(ans, question.get("gold", {}), params)
    out.update({"parsed": True, "method": method})
    return out


# ------------------------------------------------------------------------- stand-alone
def _load_questions(path: str) -> dict:
    return {q["qid"]: q for q in json.loads(Path(path).read_text(encoding="utf-8"))["questions"]}


def main() -> int:
    ap = argparse.ArgumentParser(description="Score a Phase-1 results JSONL against a frozen question set.")
    ap.add_argument("--questions", required=True, help="frozen questions.json")
    ap.add_argument("--results", required=True, help="results.jsonl from run_measure.py (one row per qid×condition×trial)")
    ap.add_argument("--out", required=True, help="scored CSV output")
    args = ap.parse_args()

    qmap = _load_questions(args.questions)
    rows = []
    with open(args.results, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            q = qmap.get(rec["qid"])
            if q is None:
                continue
            s = score_item(q, rec.get("answer", ""))
            rows.append({
                "repo": rec.get("repo"),
                "qid": rec["qid"],
                "category": q["category"],
                "condition": rec.get("condition"),
                "trial": rec.get("trial"),
                "score": s["score"],
                "parsed": s.get("parsed"),
                "input_tokens": rec.get("input_tokens"),
                "output_tokens": rec.get("output_tokens"),
                "cache_read_tokens": rec.get("cache_read_tokens"),
                "cache_creation_tokens": rec.get("cache_creation_tokens"),
                "turns": rec.get("turns"),
                "latency_s": rec.get("latency_s"),
                "cost_usd": rec.get("cost_usd"),
            })

    if not rows:
        print("no rows scored", file=sys.stderr)
        return 1
    with open(args.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {len(rows)} scored rows -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

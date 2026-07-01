#!/usr/bin/env python3
"""Pre-freeze validator for a Phase-0 question set.

Catches the mistakes that make a well-designed question UN-scorable by score.py,
BEFORE you freeze and spend API budget measuring. It does NOT check whether the gold
is factually correct against the repo (only a human can) — it checks that the gold's
SHAPE matches its scoring.method so a correct agent answer can actually reach score 1.0.

  python validate_goldset.py questions.json

Exit 1 if any ERROR-level finding (would systematically mis-score). Stdlib only.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

# words/marks that mean a value_match `value` carries prose, not a bare answer token
VALUE_PROSE_MARKS = ["(", "（", ";", "；", "。", " defined", " in ", " is ", " states",
                     " declares", " assigns", "正本", "authoritative", "authoritatively"]


def has_japanese(s: str) -> bool:
    return any("぀" <= c <= "ヿ" or "一" <= c <= "鿿" for c in s)


def looks_like_prose(s: str) -> bool:
    return has_japanese(s) or "。" in s or "（" in s or len(s.split()) >= 5


def validate(doc: dict) -> list[tuple[str, str, str]]:
    w: list[tuple[str, str, str]] = []  # (LEVEL, qid, message)
    qs = doc.get("questions", [])
    cats = {q.get("category") for q in qs}

    if "localization" not in cats:
        w.append(("INFO", "-", "category 'localization'(cat6) が無い → gen_category6.py で追加推奨"
                               "（最も客観・効率差が出やすい）"))
    if not doc.get("frozen"):
        w.append(("INFO", "-", "frozen:false（Phase1は動かない＝正常。全gold確認後に true へ）"))
    unver = [q["qid"] for q in qs if not q.get("verified")]
    if unver:
        w.append(("INFO", "-", f"{len(unver)}/{len(qs)} 問が verified:false → 凍結前に gold を実地照合"))

    seen_gold: dict[str, list[str]] = {}
    for q in qs:
        qid = q.get("qid", "?")
        sc = q.get("scoring", {})
        m = sc.get("method")
        gold = q.get("gold", {})

        if m == "value_match":
            v, di = str(gold.get("value", "")), str(gold.get("defined_in", ""))
            if not v:
                w.append(("ERROR", qid, "value_match だが gold.value が空"))
            else:
                bad = []
                if "/" in v:
                    bad.append("パス混入")
                if any(t in v for t in VALUE_PROSE_MARKS):
                    bad.append("説明文混入")
                if len(v) > 40:
                    bad.append(f"長すぎ({len(v)}字)")
                if di and di in v:
                    bad.append("defined_inと重複")
                if bad:
                    w.append(("ERROR", qid, f"value='{v[:48]}…' に [{'/'.join(bad)}] → "
                                            "裸回答と完全一致せず必ず減点。value は答えの語だけに"))
            if not di:
                w.append(("WARN", qid, "value_match だが defined_in が空"))

        elif m in ("set_f1", "id_set"):
            items = [str(x) for x in gold.get("items", [])]
            if not items:
                w.append(("ERROR", qid, f"{m} だが gold.items が空"))
            for it in items:
                if "::" in it:
                    w.append(("WARN", qid, f"item '{it[:36]}…' が path::symbol → 完全一致が脆い。"
                                           "可能ならファイル単位に"))
                if looks_like_prose(it):
                    w.append(("ERROR", qid, f"item '{it[:36]}…' が説明文的 → set_f1(完全一致)では0点化。"
                                            "keypoint_recall にするか、裸の識別子/パスに"))
            if m == "id_set" and "id_regex" not in sc:
                w.append(("WARN", qid, "id_set だが id_regex 未指定（既定 [A-Z]+-\\d+ を使用）"))

        elif m == "keypoint_recall":
            items = [str(x) for x in gold.get("items", [])]
            if not items:
                w.append(("ERROR", qid, "keypoint_recall だが gold.items が空"))
            for it in items:
                if len(it) > 60:
                    w.append(("WARN", qid, f"keypoint '{it[:36]}…' が長文({len(it)}字) → "
                                           "fuzzy一致が不安定。短い正準句に割る"))

        else:
            w.append(("ERROR", qid, f"未知の scoring.method: {m!r}"))

        key = json.dumps(gold, ensure_ascii=False, sort_keys=True)
        seen_gold.setdefault(key, []).append(qid)

    for ids in seen_gold.values():
        if len(ids) > 1:
            w.append(("WARN", ",".join(ids), "gold が完全一致（回答重複）→ 質問の独立性を確認"))

    return w


def main() -> int:
    if len(sys.argv) != 2:
        sys.exit("usage: python validate_goldset.py questions.json")
    doc = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    findings = validate(doc)

    order = {"ERROR": 0, "WARN": 1, "INFO": 2}
    findings.sort(key=lambda x: (order.get(x[0], 9), x[1]))
    icons = {"ERROR": "🔴", "WARN": "🟡", "INFO": "ℹ️ "}
    for level, qid, msg in findings:
        print(f"{icons.get(level, '')} [{level:5}] {qid:9} {msg}")

    errs = sum(1 for f in findings if f[0] == "ERROR")
    warns = sum(1 for f in findings if f[0] == "WARN")
    print(f"\nsummary: {errs} ERROR, {warns} WARN over {len(doc.get('questions', []))} questions")
    print("ERROR=正答でも誤採点する構造不整合（凍結前に必修正）。" if errs else "構造上の致命的問題なし。")
    return 1 if errs else 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Phase 1 — measurement harness (Claude Agent SDK, Python).

For each verified question x N trials, spins up a COMPLETELY FRESH agent session
(no memory carryover, prompt caching disabled, no auto-loaded CLAUDE.md), asks the
question against the target repo, and records: raw answer, input/output/cache tokens,
turns, tool calls, latency, cost — then auto-scores against the frozen gold.

One row per (qid, condition, trial) appended to a JSONL. Re-runs resume (already-done
rows are skipped), so it is crash-safe.

  # OFF condition (baseline, raw repo — the agent explores on its own):
  python run_measure.py --questions questions.json --out results.jsonl \
      --condition off --trials 3 --model claude-opus-4-8

  # ON condition (doctrine context injected per question via a command that prints it):
  python run_measure.py --questions questions.json --out results.jsonl \
      --condition on --trials 3 --model claude-opus-4-8 \
      --context-cmd 'python {repo}/plugin/scripts/collect-context.py --docs-root {repo}/docs --task {question} --format md'

Requires: pip install "claude-agent-sdk>=0.1"   (Python 3.10+), and the `claude` CLI
available (the SDK drives it). ANTHROPIC_API_KEY (or your usual auth) must be set.

Scoring is delegated to score.py (same folder).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

try:
    from claude_agent_sdk import query, ClaudeAgentOptions
except ImportError:  # pragma: no cover
    sys.exit("Install the SDK first:  pip install claude-agent-sdk   (Python 3.10+)")

from score import score_item  # local module

# The only instruction shared by BOTH conditions. Keep it minimal and identical so the
# treatment (doctrine context, injected only in the ON condition) is the sole difference.
BASE_SYSTEM = (
    "You are a precise repository assistant. Answer ONLY from evidence in this repository. "
    "Do not guess; if the repo gives no basis, say so. Cite the files/ids you relied on. "
    "Stop as soon as the answer is determined — do not keep exploring."
)


# --------------------------------------------------------------- prompt construction
def answer_instruction(q: dict) -> str:
    m = q["scoring"]["method"]
    if m == "value_match":
        shape = '{"value": "<正式名称>", "defined_in": "<repo相対パス>"}'
    elif m == "id_set":
        shape = '{"items": ["REQ-001", "SPEC-002", ...]}   // 該当するidを全て'
    elif m == "keypoint_recall":
        shape = '{"items": ["<要点1>", "<要点2>", ...]}'
    else:  # set_f1
        shape = '{"items": ["<repo相対パス or シンボル>", ...]}'
    return (
        "回答の最後に、必ず次の形式の機械可読ブロックを1つだけ出力してください"
        "(このブロックが採点対象です):\n"
        f"<ANSWER>\n{shape}\n</ANSWER>"
    )


def build_prompt(q: dict) -> str:
    return f"{q['question']}\n\n{answer_instruction(q)}"


def build_context(q: dict, repo: str, context_cmd: str | None) -> str | None:
    """ON condition only: run the command that prints the doctrine context for this question."""
    if not context_cmd:
        return None
    cmd = context_cmd.format(repo=repo, question=shlex.quote(q["question"]), qid=q["qid"])
    try:
        out = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=120)
        return out.stdout.strip() or None
    except subprocess.SubprocessError as e:
        print(f"  ! context-cmd failed for {q['qid']}: {e}", file=sys.stderr)
        return None


# --------------------------------------------------------------- message extraction
def _cls(obj) -> str:
    return type(obj).__name__


def extract(messages: list) -> dict:
    """Pull final text, usage, turns, tool-calls out of the streamed messages (defensively)."""
    result_text, usage, cost, num_turns_field = "", {}, None, None
    seen_ids: set[str] = set()
    tool_calls = 0

    for msg in messages:
        name = _cls(msg)
        if name == "AssistantMessage":
            mid = getattr(msg, "message_id", None) or getattr(msg, "id", None)
            if mid:
                seen_ids.add(mid)
            for block in (getattr(msg, "content", None) or []):
                btype = getattr(block, "type", None) or _cls(block)
                if btype == "tool_use" or "ToolUse" in _cls(block):
                    tool_calls += 1
        elif name == "ResultMessage":
            result_text = getattr(msg, "result", None) or result_text
            usage = getattr(msg, "usage", None) or usage
            cost = getattr(msg, "total_cost_usd", None)
            num_turns_field = getattr(msg, "num_turns", None)

    turns = num_turns_field if isinstance(num_turns_field, int) else (len(seen_ids) or None)
    u = usage if isinstance(usage, dict) else {}
    return {
        "answer": result_text or "",
        "input_tokens": u.get("input_tokens"),
        "output_tokens": u.get("output_tokens"),
        "cache_read_tokens": u.get("cache_read_input_tokens"),
        "cache_creation_tokens": u.get("cache_creation_input_tokens"),
        "turns": turns,
        "tool_calls": tool_calls,
        "cost_usd": cost,
    }


# --------------------------------------------------------------- one measurement
async def run_one(q: dict, trial: int, repo: str, model: str, max_turns: int,
                  context_cmd: str | None) -> dict:
    context = build_context(q, repo, context_cmd)
    system_prompt = BASE_SYSTEM
    if context:
        system_prompt += "\n\n# 参考文脈(この repo の統治文書から抽出)\n" + context

    options = ClaudeAgentOptions(
        model=model,
        cwd=repo,
        allowed_tools=["Read", "Grep", "Glob", "Bash"],
        permission_mode="bypassPermissions",
        max_turns=max_turns,
        system_prompt=system_prompt,
        setting_sources=[],  # do NOT auto-load the target repo's CLAUDE.md / skills / settings
        env={
            "DISABLE_PROMPT_CACHING": "1",          # fair token accounting
            "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",  # no cross-run memory leak
        },
    )

    t0 = time.perf_counter()
    messages = []
    async for message in query(prompt=build_prompt(q), options=options):
        messages.append(message)
    latency = round(time.perf_counter() - t0, 3)

    rec = extract(messages)
    rec.update({
        "repo": q.get("_repo"),
        "qid": q["qid"],
        "category": q["category"],
        "condition": "on" if context_cmd else "off",
        "trial": trial,
        "latency_s": latency,
        "context_chars": len(context) if context else 0,
        "context_est_tokens": math.ceil(len(context) / 4) if context else 0,
    })
    sc = score_item(q, rec["answer"])
    rec["score"] = sc["score"]
    rec["parsed"] = sc.get("parsed")
    return rec


# --------------------------------------------------------------- driver
def load_frozen(path: str) -> tuple[dict, list[dict]]:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if not doc.get("frozen"):
        sys.exit(f"REFUSING: {path} is not frozen. Verify all gold and set \"frozen\": true first.")
    qs = [q for q in doc["questions"] if q.get("verified")]
    for q in qs:
        q["_repo"] = doc.get("repo")
    skipped = len(doc["questions"]) - len(qs)
    if skipped:
        print(f"note: skipping {skipped} unverified question(s)")
    return doc, qs


def done_keys(out_path: Path) -> set[tuple]:
    keys = set()
    if out_path.exists():
        for line in out_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
                keys.add((r["qid"], r["condition"], r["trial"]))
            except (json.JSONDecodeError, KeyError):
                pass
    return keys


async def main_async(args) -> int:
    doc, qs = load_frozen(args.questions)
    repo = args.repo or doc["repo_path"]
    if not Path(repo).is_dir():
        sys.exit(f"repo path not found: {repo}")
    condition = "on" if args.context_cmd else "off"
    if args.condition and args.condition != condition:
        print(f"note: --condition={args.condition} but context-cmd "
              f"{'present' if args.context_cmd else 'absent'} -> recording as '{condition}'")

    out_path = Path(args.out)
    already = done_keys(out_path)
    todo = [(q, t) for q in qs for t in range(1, args.trials + 1)
            if (q["qid"], condition, t) not in already]
    print(f"repo={doc['repo']} condition={condition} questions={len(qs)} "
          f"trials={args.trials} -> {len(todo)} runs (skipping {len(already)} done)")

    with out_path.open("a", encoding="utf-8") as f:
        for i, (q, trial) in enumerate(todo, 1):
            try:
                rec = await run_one(q, trial, repo, args.model, args.max_turns, args.context_cmd)
            except Exception as e:  # keep going; a single failed run shouldn't kill the sweep
                rec = {"repo": doc["repo"], "qid": q["qid"], "category": q["category"],
                       "condition": condition, "trial": trial, "error": repr(e), "score": 0.0}
                print(f"  [{i}/{len(todo)}] {q['qid']} t{trial} ERROR: {e}", file=sys.stderr)
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            sc = rec.get("score")
            it = rec.get("input_tokens")
            print(f"  [{i}/{len(todo)}] {q['qid']} t{trial} score={sc} "
                  f"in={it} turns={rec.get('turns')} {rec.get('latency_s')}s")
            if args.sleep:
                await asyncio.sleep(args.sleep)
    print(f"done -> {out_path}   (then: python score.py --questions {args.questions} "
          f"--results {args.out} --out scored.csv)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Phase 1 repo-QA measurement harness (Claude Agent SDK).")
    ap.add_argument("--questions", required=True, help="frozen questions.json")
    ap.add_argument("--out", required=True, help="results JSONL (appended; resumable)")
    ap.add_argument("--condition", choices=["off", "on"], help="label check; actual is inferred from --context-cmd")
    ap.add_argument("--trials", type=int, default=3)
    ap.add_argument("--model", default="claude-opus-4-8",
                    help="PIN an exact model id for reproducibility (e.g. claude-opus-4-8, "
                         "claude-sonnet-4-6). Aliases like 'opus'/'sonnet' also resolve but move over time.")
    ap.add_argument("--max-turns", type=int, default=20)
    ap.add_argument("--repo", default=None, help="override target repo path (else questions.json repo_path)")
    ap.add_argument("--context-cmd", default=None,
                    help="ON condition: shell template printing the doctrine context. "
                         "Placeholders: {repo} {question} {qid}. Absent => OFF (raw repo).")
    ap.add_argument("--sleep", type=float, default=0.0, help="seconds between runs (rate-limit cushion)")
    args = ap.parse_args()
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())

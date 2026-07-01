#!/usr/bin/env python3
"""Phase 0 — Category 6 (localization) question generator. Deterministic, git-based, no LLM.

For each selected commit it emits:
  question: "To implement the following change, which files must be edited? <subject/body>"
  gold:     {"items": [<source files changed in that commit>]}   <- the ground-truth diff
  scoring:  set_f1

The commit message describes WHAT changed, never WHICH files, so the agent must localize.
Gold is objective (the diff), so no human verification is needed for this category
(verified is set true automatically). Runs against the raw/OFF repo.

Usage:
  python gen_category6.py --repo /path/to/repo --n 10 --out questions.json --repo-name myrepo
  # merges into an existing questions.json if present (keeps other categories)

Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

DEFAULT_EXCLUDE = [
    r"(^|/)tests?/", r"(^|/)test_[^/]*$", r"_test\.[a-z]+$", r"\.spec\.[a-z]+$",
    r"\.lock$", r"(^|/)(package-lock\.json|poetry\.lock|yarn\.lock|Cargo\.lock|go\.sum)$",
    r"\.min\.(js|css)$", r"(^|/)(dist|build|vendor|node_modules|\.venv|target)/",
    r"\.(png|jpe?g|gif|svg|ico|pdf|lock|snap|map)$",
    r"(^|/)CHANGELOG", r"(^|/)\.github/", r"(^|/)\.gitignore$",
]
# commit subjects that are not "implement a change" (dependency bumps, releases, merges, formatting)
SKIP_SUBJECT = re.compile(
    r"^(merge|bump|release|v?\d+\.\d+|chore\(deps\)|update dependenc|format|lint|typo|"
    r"revert|wip|fixup|rename)\b",
    re.IGNORECASE,
)


def git(repo: str, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", repo, *args],
        check=True, capture_output=True, text=True,
    ).stdout


def excluded(path: str, patterns: list[re.Pattern]) -> bool:
    return any(p.search(path) for p in patterns)


def commit_files(repo: str, sha: str, patterns: list[re.Pattern]) -> list[str]:
    out = git(repo, "show", "--pretty=format:", "--name-only", "--no-renames", sha)
    files = [f for f in (line.strip() for line in out.splitlines()) if f]
    return sorted({f for f in files if not excluded(f, patterns)})


def collect(repo: str, n: int, min_files: int, max_files: int, scan: int,
            patterns: list[re.Pattern]) -> list[dict]:
    log = git(repo, "log", "--no-merges", f"-n{scan}", "--pretty=format:%H%x1f%s%x1f%b%x1e")
    questions: list[dict] = []
    idx = 0
    for raw in log.split("\x1e"):
        raw = raw.strip()
        if not raw:
            continue
        parts = raw.split("\x1f")
        sha, subject = parts[0].strip(), (parts[1].strip() if len(parts) > 1 else "")
        body = (parts[2].strip() if len(parts) > 2 else "")
        if not subject or SKIP_SUBJECT.match(subject):
            continue
        files = commit_files(repo, sha, patterns)
        if not (min_files <= len(files) <= max_files):
            continue
        idx += 1
        desc = subject if not body else f"{subject}\n\n{body[:400]}"
        questions.append({
            "qid": f"cat6-{idx:03d}",
            "category": "localization",
            "question": (
                "この repo に対して次の変更を実装します。**編集が必要なファイルのパスを全て**挙げてください"
                "(実際の編集はしないでください)。\n\n"
                f"変更内容:\n{desc}"
            ),
            "gold": {"items": files},
            "scoring": {"method": "set_f1", "path_match": "strict"},
            "answer_format": '{"items": ["<repo-relative path>", ...]}',
            "source": f"git:sha={sha}",
            "verified": True,  # objective: gold is the actual diff
            "notes": f"subject={subject!r}; {len(files)} files",
        })
        if len(questions) >= n:
            break
    return questions


def merge_into(out_path: Path, repo: str, repo_name: str, new_qs: list[dict]) -> dict:
    head = git(repo, "rev-parse", "HEAD").strip()
    if out_path.exists():
        doc = json.loads(out_path.read_text(encoding="utf-8"))
    else:
        doc = {
            "repo": repo_name, "repo_path": str(Path(repo).resolve()),
            "frozen": False, "doctrine_applied": False, "git_head": head, "questions": [],
        }
    # drop any existing cat6 so re-runs are idempotent
    doc["questions"] = [q for q in doc["questions"] if q.get("category") != "localization"]
    doc["questions"].extend(new_qs)
    doc["git_head"] = head
    return doc


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, help="path to target git repo (raw/OFF state)")
    ap.add_argument("--repo-name", default=None, help="short label (defaults to dir name)")
    ap.add_argument("--out", required=True, help="questions.json to create/merge into")
    ap.add_argument("--n", type=int, default=10, help="number of localization questions")
    ap.add_argument("--min-files", type=int, default=2)
    ap.add_argument("--max-files", type=int, default=6)
    ap.add_argument("--scan", type=int, default=500, help="how many recent commits to scan")
    args = ap.parse_args()

    patterns = [re.compile(p) for p in DEFAULT_EXCLUDE]
    repo_name = args.repo_name or Path(args.repo).resolve().name
    qs = collect(args.repo, args.n, args.min_files, args.max_files, args.scan, patterns)
    if len(qs) < args.n:
        print(f"WARNING: only found {len(qs)}/{args.n} suitable commits "
              f"(try raising --scan or --max-files)")
    doc = merge_into(Path(args.out), args.repo, repo_name, qs)
    Path(args.out).write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {len(qs)} localization questions -> {args.out} (total {len(doc['questions'])})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

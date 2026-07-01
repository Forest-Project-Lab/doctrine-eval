# doctrine 効果測定ハーネス（Phase 0 + Phase 1）

同一 repo の **doctrine 導入前(OFF)/後(ON)** で、リポジトリQ&Aの
**効率(消費トークン・ターン)× 品質(正答率)** を対応比較するための最小一式。
「トークンが減った」ではなく「**品質を落とさず効率が上がった**」を示すのが目的。

この一式は本 repo の `eval/` に置いてある。`eval/` から実行し、`--repo`/`repo_path` で
**測定したい対象 repo**（本 repo 自身でも、別の個人 repo でもよい）を指す。
計測は対象 repo に何も書き込まない。ON 条件は doctrine 適用後の対象 repo を指すだけ。

> 別 repo を測るときは、その repo に doctrine（`plugin/`）を導入したうえで `--repo /path/other-repo`
> と `--context-cmd`（下記）の `{repo}` がそのパスに解決されるようにする。

## 中身

| ファイル | 役割 | LLM |
|---|---|---|
| `PROMPT_phase0_generate.md` | Phase 0: カテゴリ1〜5の質問+gold下書きを作る**プロンプト文** | 使う(下書き) |
| `gen_category6.py` | Phase 0: カテゴリ6(ローカライゼーション)を **git から決定論生成** | 不要 |
| `questions.schema.json` | 凍結する質問セットのスキーマ | — |
| `validate_goldset.py` | Phase 0: 凍結前に **gold と採点法の適合性を機械チェック**(stdlib) | 不要 |
| `run_measure.py` | Phase 1: **記憶リセット・キャッシュ無効**で1問ずつ計測(SDK) | 使う(被験) |
| `score.py` | gold に対する**自動採点**(stdlib) | 不要 |

## セットアップ

```bash
pip install -r requirements.txt          # claude-agent-sdk (Python 3.10+)
# `claude` CLI を認証済みにしておく (ANTHROPIC_API_KEY 等)
```

## 手順（repo ごと）

### Phase 0 — 質問セットを作って凍結（doctrine 適用「前」に）

1. 対象 repo のルートで `PROMPT_phase0_generate.md` の本文を Claude Code / SDK / ワークフローに渡す
   → カテゴリ1〜5(計40問)の `questions.json` を得る。
2. カテゴリ6を追加（git 差分から自動、正解は客観なので確認不要）:
   ```bash
   python gen_category6.py --repo /path/to/repo --out questions.json --n 10
   ```
3. `python validate_goldset.py questions.json` で**採点適合性を機械チェック**。ERROR は「正答でも誤採点する構造不整合」なので必ず直す（value_match の value に説明文/パスが混入、set_f1 の item が説明文、など）。
4. **各 `gold` を repo と照合**し、正しければ `"verified": true`（cat6 は自動で true）。
5. 全確認後、最上位を `"frozen": true` に。→ Phase 1 が動くようになる。

### Phase 1 — OFF（生 repo・ベースライン）

```bash
python run_measure.py --questions questions.json --out results.jsonl \
    --condition off --trials 3 --model claude-opus-4-8
```
各 (質問 × 3反復) を**新規セッション**で実行し、`results.jsonl` に追記（中断しても再開可能）。

### 介入 — 対象 repo を doctrine 形式に整える

doctrine を導入し、既存 docs を統治文書（glossary/REQ/ICD/最小被覆…）へ。**これが介入＝手間の本体**。
（任意で「全文書を無選別で渡すだけ」の dump 条件も用意すると、"情報が増えただけ" と "統治で効いた" を分離できる。）

### Phase 1 — ON（doctrine 文脈を注入・同じ凍結質問）

質問ごとに doctrine の最小被覆パックを生成して前置きする:
```bash
python run_measure.py --questions questions.json --out results.jsonl \
    --condition on --trials 3 --model claude-opus-4-8 \
    --context-cmd 'python {repo}/plugin/scripts/collect-context.py --docs-root {repo}/docs --task {question} --format md'
```
`{repo}`(対象repoの絶対パス)・`{question}`・`{qid}` が実行時に置換される（`{repo}` はハーネスが
`--repo`/`repo_path` から埋める）。パック生成のトークンも ON 側の `context_est_tokens` に記録。

### 採点

```bash
python score.py --questions questions.json --results results.jsonl --out scored.csv
```
`scored.csv`（列: repo, qid, category, condition, trial, score, input_tokens, output_tokens,
cache_*_tokens, turns, latency_s, cost_usd）→ これを R/Python で
`混合モデル(score/tokens ~ condition + (1|qid)、repo=固定)` と**パレート図**にかける（Phase 4）。

## 公平性のためにハーネスが固定していること

- **記憶リセット**: 1問ごとに新規 `query()`。`setting_sources=[]` で対象 repo の CLAUDE.md/skills を自動ロードしない。`CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`。
- **キャッシュ無効**: `DISABLE_PROMPT_CACHING=1`。cache_read/creation は 0 になる想定（記録もする）。
- **唯一の差**: ON/OFF で `system_prompt` の土台は同一。ON だけ doctrine 文脈を足す。**これが介入**。
- **答えの機械可読化**: 被験エージェントは末尾に `<ANSWER>{...}</ANSWER>` を出す。`score.py` がそれを解析（LLM 採点を使わず決定論採点）。

## 注意・既知の限界

- **model は必ず固定 id をピン**（例 `claude-opus-4-8`）。`opus`/`sonnet` エイリアスは時期で中身が動く。
- **非決定性**: `--trials` は最低 3。分散(SD/CI)は Phase 4 で必ず報告。
- **SDK フィールド差**: `ResultMessage.num_turns` が無い版では、`AssistantMessage.message_id` の異なり数でターンを数える（`run_measure.py` が両対応）。`usage` のキー名が変わっていたら `extract()` を調整。
- **`keypoint_recall`（non_goals）だけは soft**（difflib の曖昧一致）。他は完全に決定論。査読で厳密さが要るなら non_goals を減らすか、要点を短い正準句にそろえる。
- **質問選定バイアス**: 質問は必ず doctrine 適用**前**に凍結。得意分野に偏らせない（中立な cat2/4/5/6 を過半に）。
- **`--repo` を跨ぐ**: repo ごとに `questions.json` と `results.jsonl` を分ける（例 `runs/<repo>/`）。

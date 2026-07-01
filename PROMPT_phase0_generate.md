# Phase 0 生成プロンプト（カテゴリ1〜5）

このプロンプトを **対象 repo のルートで**、Claude Code か Agent SDK（あるいは ultracode ワークフロー）に渡して実行します。
**doctrine を適用する「前」の生 repo** に対して実行してください（質問選定バイアスを避けるため）。
カテゴリ6（ローカライゼーション）は LLM ではなく `gen_category6.py` が git から決定論生成するので、ここでは**カテゴリ1〜5**を作ります。

出力(JSON)を得たら、**あなた自身が各 `gold` を repo と照合して確認**し、正しければ `"verified": true` に、質問セット全体を確定したら最上位 `"frozen": true` にしてください。採点はこの `gold` に対して機械的に行われるため、`gold` の正しさが全ての土台です。

---

## プロンプト（ここから下をそのまま渡す）

あなたはこの repository を対象に、LLMコーディングエージェントの「リポジトリ理解」を測る**評価質問セット**を作る。目的は、doctrine（型付き文書統治）導入の前後で効率と品質を対応比較すること。したがって質問は、**単一ファイルの自明な一行では答えられず、クロスファイル/多段依存/単一正本の理解を要する**ものを優先する。

### 作る質問（カテゴリ1〜5、各8問＝計40問）

| カテゴリ | 何を問うか | gold（正解）の形 | scoring.method |
|---|---|---|---|
| `single_source` | ある概念の**正式名称**と**定義場所** | `{"value":"正式名称","defined_in":"repo相対パス"}` | `value_match` |
| `impact_set` | ある関数/モジュール/設定を変えると**影響を受ける箇所**(依存元)を全て | `{"items":["path or symbol", ...]}` | `set_f1` |
| `traceability` | ある機能/実装が**なぜ存在するか**、対応する仕様/要求/テスト/決定は | `{"items":["path or id", ...]}` | `set_f1`（idが体系化されているなら `id_set`） |
| `non_goals` | この system/module が**意図的にやらないこと**、他との**公開境界(IF)** | `{"items":["要点", ...]}` | `keypoint_recall` |
| `currency` | 現在有効な方針/APIはどれか、**廃止・置換されたもの**はどれか（「廃止されたものを全て挙げよ」の形にする） | `{"items":["path or id or 名称", ...]}` | `set_f1` |

### 厳守事項

1. **gold は客観的に検証可能**であること。repo の実ファイル・実コードから一意に決まる答えだけにする。主観・程度問題・「良い設計か」等は作らない。
2. **難易度を較正**する。README の1行で即答できる質問は作らない（天井効果）。逆に repo に根拠が無い質問も作らない（答えられない）。狙いは「探せば分かるが、探索にコスト/文脈がかかる」帯。
3. `impact_set` と `traceability` は必ず**複数ファイルにまたがる**ものにする。
4. 質問文（`question`）は**それ自体が答えを漏らさない**ように書く（例: ファイル名を質問文に書かない）。
5. パスは**repo 相対**で書く。id はソース中の表記のまま。
6. 各質問に、その gold を導いた**根拠**を `notes` に短く書く（例: "grep で foo() の呼び出し元は bar.py, baz.py"）。人間の確認を助ける。
7. すべて `"verified": false`、`"source": "llm_draft"` で出力する（人間が確認して true にする）。

### 出力形式（厳密な JSON。他の文章は出力しない）

```json
{
  "repo": "<repo名>",
  "repo_path": "<このrepoの絶対パス>",
  "frozen": false,
  "doctrine_applied": false,
  "questions": [
    {
      "qid": "cat1-001",
      "category": "single_source",
      "question": "…",
      "gold": {"value": "…", "defined_in": "…"},
      "scoring": {"method": "value_match", "term_weight": 0.5},
      "answer_format": "{\"value\": \"…\", \"defined_in\": \"…\"}",
      "source": "llm_draft",
      "verified": false,
      "notes": "根拠: …"
    }
  ]
}
```

qid 採番: `single_source`→`cat1-00x` / `impact_set`→`cat2-00x` / `traceability`→`cat3-00x` / `non_goals`→`cat4-00x` / `currency`→`cat5-00x`。
`id_set` を使う場合は `scoring` に `"id_regex"` を付ける（例: `"\\b[A-Z]+-\\d+\\b"`）。

---

## 実行後の手順

1. 出力 JSON を `questions.json` として保存（対象 repo ごとに1つ）。
2. `python gen_category6.py --repo <repo> --out questions.json --n 10` を実行 → カテゴリ6(計50問)が同じファイルに**マージ**される。
3. **各 `gold` を repo と照合**して正しければ `verified: true`。誤りは直すか削除。
4. 全部確認できたら最上位を `"frozen": true` に。→ これで Phase 1 が実行可能になる。

> ⚠ 3 を飛ばさないこと。LLM 下書きの gold は誤りうる。`gen_category6.py` の gold（git 差分）だけは客観なので確認不要（自動で `verified: true`）。

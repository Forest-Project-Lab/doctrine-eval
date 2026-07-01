# doctrine 効果測定 — 全体設計（v2 / 敵対的レビュー反映済み）

対象: doctrine（型付き文書統治プラグイン）を導入すると、LLMコーディングエージェントの
**効率と品質がどれだけ変わるか**を、再現可能・最小構成で測る。

> v2 改訂: 4観点の敵対的レビュー（統計/計測/採点/脅威）で判明した**5つの load-bearing 問題**を反映。
> 特に「gold の循環（doctrine成果物から正解を作ると ON が自分の入力で採点される）」と
> 「人手キュレーション交絡（ON勝利が"人が良いパックを書いた"かもしれない）」を構造的に潰した。

---

## ⚠ v2 で直した5つの急所（レビュー要約）

| # | 問題 | 誰が(重大度) | 直し方（本文に反映） |
|---|---|---|---|
| 1 | **gold循環**: 構造goldをdoctrineのregistry/dep-graphから機械生成すると、ON文脈と同じ出所で採点＝ONの自作自演 | 採点・脅威(High) | **gold provenance-neutrality 不変条件**（§3）。全goldは生repo/git/一次仕様＋人手確認、条件目隠し。doctrine成果物からは作らない |
| 2 | **人手キュレーション交絡**: ON=注入＋"整える手間"。勝因が人か plugin か切り分け不能 | 脅威(High) | **4条件**（§5）: OFF / ON / dump / **等トークン非構造**。doctrineの主張は「ONが dump と非構造の両方に勝つ」で初めて成立 |
| 3 | **構成概念妥当性**: 品質がdoctrine得意のQ&A正答率のみ＝有利な代理指標 | 脅威(High) | **doctrine非依存の主品質＝タスク成功**（テスト通過/課題解決, §1.2）を追加。Q&Aはmechanism。**中立カテゴリ**も追加(§2) |
| 4 | **統計の誤特定と過大主張**: `~条件+(1|質問)`は擬似反復。repo=3固定で"一般化"は語れない。n=3反復では正答率分散を推定不能。検定力未実施 | 統計(High×4) | §7を全面修正: 完全な混合構造 / 確証(repo内)と記述(repo間)の分離 / 正答率は反復≥5〜10 or ベータ二項 / **シミュレーション検定力**(G*Power廃) / 結合(フロンティア)支配検定 |
| 5 | **トークン過少計上**: 最終ResultMessageのusageだけ→ターン毎の履歴再送を合算せず、OFFで特に過少 | 計測(High) | §6: **全ターンのusageを累積**。SDKで累積/単発かを1問で実測確認。指標A/密度は「累積入力トークンのON/OFF同型比較」に再定義 |

---

## 0. 主張（一枚）

> **効率-品質フロンティア**：消費トークン(横) × 品質(縦) を、同一リポジトリの
> **doctrine ON / OFF / dump / 非構造** で対応比較する。

- **確証する主張は「repo内」の条件差**（これら repo に条件づけた効果）。**repo間の一般化は n=3固定では語らない**（記述のみ）。
- 品質は2層: **主＝タスク成功（doctrine非依存）**、**副＝リポジトリQ&A正答率（mechanism）**。
- 「トークンが減った」でなく「**品質を落とさず効率が上がった**」を1枚のパレート図で。
- 文献先行: HAL / syftr（フロンティア）, RepoQA / SWE-QA / StackRepoQA / SWD-Bench（Q&A・統計）。

---

## 1. 測る量（指標）

### 1.1 効率軸（横）
- **主**: 1問を解き切るまでの**累積入力トークン**＝**全ターンの usage を合算**（最終メッセージ1点ではない）。SDK `usage` 実測。キャッシュ無効を主指標。
- 補助: ターン数 / ツール呼び出し数 / レイテンシ / $コスト。
- doctrine の pack は system_prompt に載り毎ターン再送されるため、**pack寄与は累積トークンに自動計上**（§6で二重計上を回避）。pack生成自体の計算コスト（collect-context の実行）も別途記録。

### 1.2 品質軸（縦）— 2層
- **主(headline)＝タスク成功（doctrine非依存）**: エージェントの編集提案 or 実装が**repo自身のテストを通す/既知課題を解決**するか（held-out な実コミット/PRで）。doctrineが正解の作者ではない指標。
- **副(mechanism)＝リポジトリQ&A正答率**: 閉じた形→決定論採点、散文→gold基準ペアワイズjudge勝率。**doctrineがなぜ効く/効かないかの説明**として使い、headlineにはしない。

### 1.3 「削減」指標（副次・mechanism）
- **A. タスクあたり配布/消費トークン**: **ON/OFFとも「累積入力トークン」で同型比較**（“実際に読んだ量”という測れない量は使わない）。削減率で示す。
- **B. corpus 静的**（決定論・LLM不要）: 重複 / 用語不統一 / 最小性監査の過剰・不足 / 単一正本違反。導入前後で。
  - ⚠ 生の総文章量は headline にしない（統治メタデータで増えうる）。

### 1.4 密度
- **累積1kトークンあたりのタスク成功率/正答率**（分母は§1.1の累積入力トークンで ON/OFF 同一定義）。

---

## 2. 評価タスク：リポジトリQ&A（＋タスク成功）

doctrine得意領域だけに偏らせない。**中立カテゴリを明示的に含め、各カテゴリの期待方向を事前登録**する。

| # | カテゴリ | 期待 | 採点 |
|---|---|---|---|
| 1 | single_source | doctrine有利 | value_match（**soft**: 別名許容・§4.1） |
| 2 | impact_set | doctrine有利 | set_f1（ファイル単位） |
| 3 | traceability | doctrine有利 | set_f1 / id_set |
| 4 | non_goals | doctrine有利 | **判定はペアワイズjudge（§4.2）に一本化**（keypoint_recallは廃止） |
| 5 | currency | doctrine有利 | set_f1（識別子集合） |
| 6 | localization | 中立寄り | set_f1（gold=git差分・§3） |
| 7 | **local_comprehension（新）** | **中立** | set_f1 / value_match（単一ファイルで完結する理解） |
| 8 | **behavior/algorithm（新）** | **中立/不利** | set_f1（コード挙動・doctrine文書が効きにくい） |

- 質問文はON/OFFで一字一句同じ・答えを漏らさない。難易度較正（0/1に張り付かない帯）。

---

## 3. 正解(gold) — provenance-neutrality（最重要不変条件）

**不変条件: どの gold フィールドも、ON文脈に現れる成果物（registry/dep-graph/glossary/投影）から作ってはならない。**
- 全 gold は**生repo・git・一次仕様から**導き、**owner が生repoで実地確認**。source は `git:sha=…` / `raw-repo-verified` のみ。**`dep_graph`/`registry` を採点goldの出所にしない**（使うなら別建ての sanity cross-check で、採点には使わない）。
- **独立性**: 質問作成・ONパック整形・gold確定を**同一人物が兼ねない**（allegiance bias）。可能なら質問は非著者 or 機械生成。gold は**2人目（doctrine目隠し）が生repoから再現**し、IAA（一致率）を報告。
- カテゴリ6: gold=実コミット差分（客観だが**OFF基準**であって bias-free ではない）。**介入後に gold パスが同一位置に存在するか検証**し、doctrineが移動したファイルを含む問いは除外。選定ノブ（`SKIP_SUBJECT`/`DEFAULT_EXCLUDE`/`--scan/--min/--max-files`）と**除外件数を事前登録・報告**。
- 全gold確定後に `frozen:true`。凍結前に `validate_goldset.py`（採点適合性）。**doctrine適用前の生repoで凍結**。

---

## 4. 採点（ハイブリッド）

**原則: 決定論で測れるものは決定論。ずれる散文だけ judge。ただし「決定論＝妥当」ではない（下記の人手監査を付す）。**

### 4.1 閉じた形 → 決定論（`score.py`）
- set_f1 / id_set / value_match。末尾 `<ANSWER>{...}</ANSWER>` のみ採点。
- **value_match は soft 扱い**: term は gold の**別名集合へのメンバシップ**（大小/JP-EN/語順の揺れを許容）、defined_in はパス一致。**canonicalな正解語を ON パックに載せない**（載せると理解でなく“エコー”を測る）。
- **id_set は items フィールド必須**（散文からの正規表現収穫は禁止＝冗長性ゲーム化を防ぐ）。precision も併記。
- parse不能（`<ANSWER>`欠落）は score=0 だが**条件別の parse失敗率を分離報告**し、1回だけ再プロンプトする（書式不備を品質と混同しない）。
- **決定論路も人手校正**: value_match/id_set/set_f1 から20〜30件を人手監査し一致率を報告（judgeだけκを取るのは不十分）。

### 4.2 散文 → gold基準ペアワイズjudge（`judge_pairwise.py`）
- judge に `{質問, gold, 回答A, 回答B(順序ランダム・目隠し)}`→「goldに忠実なのは？／引分」。
- 公平性の管理（知能はLLM、公平性はラッパ）:
  - **A/B スワップ**（AB＋BA）で位置バイアス相殺・測定。**AB/BA不一致は引分**とし、不一致率を位置バイアス指標として報告。
  - **目隠し＋surface正規化**（引用書式・識別子を両回答で正準化。**judge がどちらが ON か当てられるかの manipulation check** を報告＝当てられたら blind 失敗）。
  - **冗長性バイアスを測って制御**: 両回答の長さを記録し、長さで層別 or 上限そろえ or 共変量に。
  - **judge は被験と別モデル系統**（自己びいき回避）。可能なら2 judge＋judge間κ。
  - **人手20〜30件と κ**、**受理閾値を事前登録（例 κ≥0.6）**、κのCIも報告。
- 品質(副)は **ON勝率＝(勝ち＋0.5×引分)/N**。判定は Phase 1 後の別パス。

---

## 5. 比較条件（4アーム・paired within-repo）

同一質問を同一repoで、**毎回セッションをリフレッシュ（記憶なし・キャッシュ無効）**。

- **A (OFF)**: 生repo。自力で grep/read/探索。
- **B (ON)**: SessionStart注入＋タスクパック（最小被覆）を前置き。
- **C (dump)**: 全文書を無選別で全部前置き（＝「情報が増えただけ」を分離）。
- **D (非構造・等トークン)**: doctrine形式でない**人手の同トークン予算のメモ/README塊**を前置き（＝「人が良いパックを書いた」効果を分離）。
- **doctrineの因果主張は「ON が C と D の両方に勝つ」で初めて成立**（人手キュレーション交絡の除去）。
- 対応(paired)は 質問 q × リポジトリ r 単位。

---

## 6. 手順・計測メカニクス

```
Phase 0（doctrine適用"前"に・凍結）
  1. 質問生成（非著者/機械寄り）: cat1-5,7,8 の質問+gold下書き
  2. gen_category6.py で cat6（git差分）
  3. validate_goldset.py（採点適合性）
  4. 生repoで各gold実地確認 + 2人目がgold再現しIAA報告 → verified:true
  5. frozen:true
Phase 1（測定）★Claude Agent SDK
  各アーム(A/B/C/D) × 質問 × 反復:
    新規セッション / setting_sources=[] / DISABLE_PROMPT_CACHING=1 / CLAUDE_CODE_DISABLE_AUTO_MEMORY=1
  → results.jsonl（累積トークン・ターン・ツール数・レイテンシ・コスト・served-model・cache=0検証）
採点: score.py（閉形）＋ judge_pairwise.py（散文, Phase1後）＋ タスク成功（テスト実行）
Phase 4: 混合モデル＋パレート図＋効果量
```

**計測の必須事項（レビュー反映）**
- **usage を全ターン累積**（最終メッセージ1点でない）。導入前に1問で「ResultMessage.usage は累積か単発か」を実測確認。
- **指標A/密度は ON/OFF とも累積入力トークン**で同型比較（“読んだ量”は使わない）。
- pack は**実トークナイザで計数**（`ceil(len/4)` は使わない）。system_prompt再送のため累積に含まれる＝別途足して**二重計上しない**。one-time扱いにするなら注入方式を「先頭ユーザーメッセージ1回」に変え、ターン数も併記。
- **SDKのフィールド名/型を実バージョンで検証**してから本測定。`input_tokens` が None のランは**ハードエラー**にして scored に混入させない。`requirements.txt` は**厳密ピン**。
- **served-model id を毎行記録**し pin と一致を assert。**cache_*==0 を毎ラン assert**（非0は fair 破れとして大きく警告）。
- **max_turns 到達**（既定20）は「answered」と区別するフラグを立てる（打ち切りは token/正答率を過少化）。
- 失敗/外れ値トークン（ループ/timeout）の**トリミング/winsorize 規則**を事前定義。

---

## 7. 統計（v2・確証と記述を分離）

- **確証する estimand は「repo内の条件差」のみ**（これら repo に条件づけ、repo=固定）。**repo間の一般化は n=3固定では推定しない**（forest plot は3点の**記述**で、プールを一般化推定として扱わない）。
- **主モデル（擬似反復を排除）**: 反復はセルに集約（per-cell rate/mean）して
  `結果 ~ 条件 + repo + 条件:repo + (1+条件 | 質問)`。正答率はセル率のベータ二項 or 反復レベルの OLRE、トークンは log/ガンマ GLMM（幾何平均比）。
- **結合（フロンティア）支配検定**: 効率と品質を別々の周辺モデルで見て「両方勝った」と言わない。**質問ごとに「正答率で劣らず＆トークンで勝つ」支配指標**を作り対応検定、or 2変量モデル（2アウトカムの相関乱塊）。パレートのCI楕円の相関も明示。
- 効果量は estimator に固定: トークン＝**幾何平均比＋CI**（“中央値”と混同しない）、正答率＝**条件付きOR と 周辺リスク差（g-computation）を両方**・どちらを図示か明記、対応データには**対応版効果量**（ONを支持するペア割合等。Cliff's δは周辺記述として注記）。
- **非決定性**: 正答率に効くセルは**反復≥5（できれば≥10）**、or ベータ二項でセル内ノイズ吸収（n=3では 0/.33/.67/1 しか出ず 0.5と0.7を区別不能）。トークン軸はセル内分散が小さく少反復可。
- **検定力は事前シミュレーション**（simr/Monte Carlo。**G*Power は crossed GLMM を扱えないので使わない**）。ICC_質問・条件×質問SD・反復ノイズ・条件×repo異質性を振り、**正答率軸(弱い方)の MDES を別途報告**。N は事前登録で凍結。**「3repoで十分」は結果を見ずに断定しない**。
- 多重比較: **確証族を事前宣言**（例: 主2軸の pooled-within-repo 対比＝α補正なし）、カテゴリ/repo/model/アーム別は**探索としてBH（依存に頑健なBY）**。族サイズを列挙。ヘッドラインのパレート主張は単一事前指定比較に。
- 対応の分散低減は **ρ依存**として実測ρを報告（“約1/3”とは断定しない）。
- GLMM収束: 分離/特異解に備え penalized/Bayes（blme/brms）を fallback に。

---

## 8. 妥当性への脅威と対策（v2・追加分を明示）

| 脅威 | 対策 |
|---|---|
| **構成概念妥当性（新）**: Q&A正答率は"agentのコード品質"の代理として弱い | **doctrine非依存のタスク成功を headline**に（§1.2）。Q&Aは mechanism。中立カテゴリ7/8を追加 |
| **人手キュレーション交絡（新）**: ON勝因が人 or plugin か | **アームC(dump)・D(等トークン非構造)を必須**（§5）。ONが両方に勝って初めて doctrine の効果 |
| **gold循環（新）**: doctrine成果物由来のgoldでON自作自演 | **provenance-neutrality不変条件**（§3） |
| **allegiance/実験者バイアス（新）**: 著者が問い・パック・goldを兼ねる | 非著者/機械の質問生成、2人目のgold再現＋IAA、質問はパック作成前に事前登録 |
| **公開repo記憶（新）**: 公開repo（dogfoodは公開）を記憶して読まずに正答→OFFを過大化 | **≥1の新規/非公開repo**、public/novel別に報告、**closed-book（repo非アクセス）プローブ**で記憶量を測る |
| データ汚染/選定バイアス | 構造質問中心＋中立カテゴリ、事前登録、doctrineに不利な問いも |
| 天井/床 | cross-file/multi-hop中心、0/1回避の帯 |
| 単一モデル依存 | ≥2被験モデル（別系統）。**modelは固定因子として条件×model交互作用をモデルに入れるか、別replicationとして記述**（2水準を乱塊にしない） |
| judgeバイアス | §4.2（スワップ・目隠し＋manipulation check・別系統judge・冗長性制御・κ閾値） |
| キャッシュ歪み / 非決定性 / 前処理コスト / gold網羅性 | §6・§7 各対策 |

---

## 9. 実装物（`eval/`）

| ファイル | 役割 | 状態 |
|---|---|---|
| PROMPT_phase0_generate.md | 質問+gold下書き（要: 中立カテゴリ7/8追加・非著者化） | 要改訂 |
| gen_category6.py | cat6をgitから決定論生成（要: 介入後パス存在検証・選定ノブ記録） | 要改訂 |
| validate_goldset.py | 凍結前チェック（要: id_set items必須・value別名・provenance検査） | 要拡張 |
| questions.schema.json | 凍結形（要: source enumから registry/dep_graph除外・alias集合） | 要改訂 |
| run_measure.py | 計測（要: **全ターン累積**・served-model記録・cache=0 assert・アームD/C対応・SDKピン） | 要改訂 |
| score.py | 閉形採点（要: id_set items必須・value soft・precision併記） | 要改訂 |
| judge_pairwise.py | 散文judge（未実装。§4.2） | 未 |
| task_success.py | タスク成功（テスト実行/差分適用）（未実装。§1.2） | 未 |
| analyze.py | 混合モデル＋パレート図＋検定力sim（未実装） | 未 |

---

## 10. 未決事項（要決定）

1. **到達目標のティア**: 「最小コア（内部評価）」か「査読強化（国際紙）」か。後者は §5 の C/D アーム・§1.2 タスク成功・新規repo・検定力simが必須（複雑さ↑）。
2. タスク成功の実装: repo自身のテスト実行か、既知PR差分の localization/適用か。
3. プロンプトキャッシュ: 完全無効を主指標で確定か、pack を one-time 注入に変えるか。
4. 2モデル目（別系統）と judge モデルの選定。
5. 新規/非公開 repo をどれにするか（記憶交絡の遮断）。

---

## 11. 「国際紙級」チェックリスト（v2）

- [ ] **主品質は doctrine非依存**（タスク成功）。Q&Aは mechanism と明示
- [ ] **gold は provenance-neutral**（ON文脈由来を禁止）＋2人目IAA
- [ ] **4アーム（OFF/ON/dump/非構造）**で人手交絡を分離、ONが両対照に勝つ
- [ ] 確証＝repo内条件差、**repo間一般化は範囲外と明記**（or ≥5repoで乱塊化）
- [ ] **シミュレーション検定力**でN固定・MDES報告（G*Power不使用）
- [ ] トークンは**全ターン累積**・cache=0検証・served-model記録
- [ ] judge は別系統＋スワップ＋manipulation check＋κ閾値、決定論路も人手監査
- [ ] 主結果は**パレート図1枚＋結合支配検定**、効果量は estimator に固定
- [ ] 事前登録（確証族・質問・選定ノブ・N）＋スクリプト/生ログ公開

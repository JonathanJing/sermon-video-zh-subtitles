# Layer 1 经文识别与按节对齐：英文保留转写，各译文用各自的标准经文

状态：**设计稿（2026-11-29），已实现并接入周六流程（离线测试），真实周次未跑。** 本页把用户 2026-11-29 的口径写成可实现的契约与流水线。已实现并有离线测试的是识别与按节对齐（`experiments/sentence-first-agent/l1_scripture.py`）和中文 CUV 逐节替换（`l2_scripture.py`），见[实现状态](#十一实现状态)；没有固定新版本，没有改变任何已发布内容。现有引文裁定路径（[经文审核路径](../scripture-adjudication-path.zh.md)）仍然只覆盖 Layer 2、只接受 CUV，本设计不修改它，而是把「识别与对齐」提前到 Layer 1。

## 一、口径（用户决定）

1. **英文不替换**：英文表仍然是讲员的转写（含 `peer → Pew` 这类人工修正）。标准经文不进入英文正文。
2. **Layer 1 先识别、再对齐**：找出「直接读经」的片段，把片段里的词级时间对到书卷/章/节边界，产出「单元 → 节范围 → 起止时间」。英文表审核页显示标记，由人确认或改节范围。
3. **各目标语言用各自的标准经文并按节断句**：整节引用用该语言固定版本的逐节原文；没念完整的节只替换对得上整节的句子，其余按讲员原话（2026-11-30），不塞整节。
4. **没有固定版本的语言不替换**：宁可按正常翻译并记录原因，也不伪造标准经文（沿用现有裁定制「不确定就阻断」的原则）。

## 二、现状与证据

### 2.1 本周（2026021129）确实是直接读经

| 单元 | 时间 | 英文（转写） | 对应经文 |
|---|---|---|---|
| u0086–u0087 | 487.0 / 493.6 s | "then one of the seven angels…" + "Come, I will show you the bride…" | 启 21:9（被 ASR 拆成两句） |
| u0088 | 498.2 s | "He then carried me away in the spirit…" | 启 21:10 |
| u0089 | 508.2 s | "Her radiance was like a precious jewel…" | 启 21:11 |
| u0223 | 1283.1 s | "…river of the water of life clear as crystal…" | 启 22:1 |
| u0224–u0225 | 1295.6–1309.6 s | tree of life / leaves for healing / no longer any curse | 启 22:2–3 |
| u0257–u0259 | 1428.5–1440.4 s | adds / takes away / "I am coming soon" | 启 22:18–20 |
| u0027 | 157.6 s | Ecclesiastes 3:11（引用与转述混合） | 传 3:11 |

现状问题（两点都必须由本设计解决）：

- **断句与节边界无关**：ASR 按停顿切句，21:9 被拆成 u0086/u0087；下游译文与字幕因此无法按节稳定对齐。
- **下游版本状态不一**：中文可以核对 CUV。韩语/西语在 `scripts/scripture_editions.py` 已登记 NKRV-1998（개역개정）和 RVR60-1960，按哈希固定，正文不进 Git（放 `artifacts/scripture-downloads/`），但状态仍是 `third_party_claim_pending_publisher_comparison`，政策表的 `citationUseStatus` 也是 `pending`；现有裁定制因此不收录这两种语言的整节。

### 2.2 现有资产

| 资产 | 内容 | 许可 | 用途 |
|---|---|---|---|
| `data/scripture/cmn-cu89s.json` + provenance | CUV（新标点和合本）**逐节全文**，含来源与哈希 | Public Domain | 中文整节替换（可发布） |
| `data/scripture/eng-web.coverage.json` + provenance | WEB **逐节正文**（31,098 节，载入时校验内容哈希），用途标为 `quotation_boundary_coverage_only` | Public Domain | 只用于判断引文是否整节、节边界在哪里；不显示、不配音、不翻译 |
| `docs/scripture-adjudication-path.zh.md` + `review/scripture*.py` | Layer 2 引文裁定：候选队列、机器裁定、付费前门、收据格式 | — | 可直接复用的原则与校验器 |
| 英文表审核页（`apps/review-web/english.html`） | 逐句改字、两遍差异、标记过滤 | — | 增补「读经」标记与节范围确认 |

### 2.3 缺什么

1. ~~英文边界参考正文~~：已有。上面的 WEB 文件带逐节正文，2026-10-08 起就只用于边界判断、不发布；对齐直接用它，不另引入新版本。
2. 韩语/西语的版本**已登记、未核验**（见 §2.1）：缺的是出版方比对和引用授权的结论，不是版本本身。
3. 识别与对齐的实现、契约、审核页面与测试。

## 三、契约

### 3.1 `sermon-scripture-alignment-v1`（Layer 1 产物）

写入 `layer1/scripture.json`，并纳入 Layer 1 身份（英文表 gate 的 bindings 增加它的哈希）。

```
{
  "schemaVersion": "sermon-scripture-alignment-v1",
  "implementation": {"script": "experiments/sentence-first-agent/l1_scripture.py", "version": "…", "sha256": "…"},
  "anchorManifestJsonSha256": "<anchor-manifest.json 规范哈希>",
  "sourceMediaSha256": "<media sha256>",
  "editions": {"eng-web": {"role": "boundary_reference_only", "contentSha256": "<WEB 内容哈希>", "license": "Public Domain"}},
  "declaredPassages": [{"book": "REV", "chapter": 21, "verseStart": 9, "verseEnd": 21, "declared": "Revelation 21:9-21"}],
  "mentions": [{"sourceUnitId": "u0002", "book": "REV", "chapter": 21, "text": "Revelation chapter 21"}],
  "humanApproval": false,
  "spans": [
    {"spanId": "s01", "kind": "direct_quote",                   // direct_quote | partial_quote（机器只判这两类）
     "reference": {"book": "REV", "chapter": 21, "verseStart": 9, "verseEnd": 11}, "canonicalRef": "REV 21:9-11",
     "sourceUnitIds": ["u0086", "u0087", "u0088", "u0089"],
     "startSeconds": 487.0, "endSeconds": 516.4,
     "verses": [{"verse": 9, "sourceUnitIds": ["u0086", "u0087"], "startSeconds": 487.0, "endSeconds": 498.0,
                 "startsInsideUnit": false, "endsInsideUnit": false,
                 "verseCoverage": 0.87, "lengthRatio": 1.0, "wholeVerse": true, …}, …],
     "evidence": {"method": "content_word_alignment", "matched": 41, "contentWords": 52, "unitPrecision": […], "thresholds": {…}},
     "decision": {"status": "pending", "by": "machine", "humanApproval": false, "reasons": ["verse_across_units"]}}
  ]
}
```

规则：

- **英文文字不改**；`unitIds` 只做标记与节绑定，句子内容来自转写。
- `kind` 沿用现有裁定制：整节 `direct_quote`；只念片段 `partial_quote`（按原话翻译）；明显转述 `paraphrase`；只提出处 `reference_only`。
- **识别**：候选章来自讲道里明说的「书卷 + 章」（如 "Revelation chapter 21"、"Ecclesiastes 3:11"）和开工时声明的经文（`--passage`，见 §3.5），明说的章同时带上下一章（读经常跨章）。一个单元的实词有 ≥60%（且至少 3 个）落在某章连续 3 节以内，就算读经单元；连续的读经单元组成一个 span。讲员念的不是 WEB（例：讲员 "Come, I will show you the bride"，WEB "Come here. I will show you the wife, the Lamb's bride"），所以不用逐词相等，沿用 `english_scripture_coverage` 的实词覆盖度：每节实词覆盖 ≥0.4、长度比 0.7–1.5、否定词一致才算整节。
- **对齐**：span 内每个词用单调对齐（节号只增不减）标到一节；相邻两节的分界只看各自独有的词（两节共有的词，如 21:10 末尾和 21:11 开头的 God，不会把分界拉进句子中间），优先落在单元起点，其次落在标点之后。节的起止时间取该节首个词/末个词的词级时间。
- **机器结论**：`decision.by = machine`、`humanApproval = false`；没有问题时 `status = proposed`，有原因时 `status = pending` 并写 `reasons`（`verse_not_read_whole`、`verse_skipped_inside_span`、`verse_across_units`、`verse_boundary_inside_unit`、`negation_mismatch`）。`confirmed` 只出现在英文审核的收据里，不写回 `scripture.json`。**不阻塞整轮**：没有确认的 span 按原话翻译。

### 3.2 英文表审核（Layer 1 门）

- 英文表页新增标记 **「直接读经 · 启 21:9–11」**，可展开显示：转写原句、节范围、匹配证据（命中词数/总数）、对齐到的起止时间。
- 审核人可以：确认、改节范围（例如 21:9 起）、或改判为转述；每个 span 的决定写入收据 `sermon-scripture-span-review-v1`（绑定 `scripture.json` 规范哈希；每条 `decision` 为 `confirmed` 或 `as_spoken`，可带改判后的 `kind` 与 `reference`）。改了节范围的 span 要用新范围重跑 `l1.scripture`，Layer 2 遇到范围与对齐不一致会拒绝（`skipped_reference_changed`），不会按改后的范围猜单元。
- `pending` 的 span 在页面上排在最前；批准英文表时若仍有 `pending`，页面明确列出并要求逐条处理（或明确选择「按原话处理」）。
- 机器识别与对齐是**机器证据**（`humanApproval=false`），人工确认后才进入下游替换；没有人工确认时按原话翻译，并在运行报告里记原因。

### 3.4 按节重切（用户 2026-11-29 决定：放在英文表）

- `l1_scripture.py` 给每个 span 一份 `recut`：在节的起点切开单元（`splitBefore`，切出的后段叫 `<单元>.2`），一节跨几句就把后面几句并入前一句（`mergeWithPrevious`）。只重组词，英文字和词时间都不变。
- `l1_anchor.py revise` 支持 `splitBefore`；单元文字与词数对不上（人工改过字）时拒绝切分，不猜。
- 英文表页每段读经一块：书卷章节、每节对应哪些句子、要看的原因，以及「确认是读经」「按原话处理」两个按钮。`pending` 的段没有结论时不能批准。
- 批准时，只要有已确认、且需要重切的直接读经（或审核人同时并句/删句，单元会重新编号），驱动就把重切和审核人的修改一起应用、重跑 `l1.scripture`，并按经文出处（不是段号）带上一轮的结论（`layer1/scripture-carry.json`），再开一版英文表请人批准。这一次不开始翻译。
- 不需要重切时，驱动写 `layer1/scripture.json` 和收据 `layer1/scripture-review.json`（`sermon-scripture-span-review-v1`，绑定 `scripture.json` 哈希；没选的段记为 `as_spoken`），然后照常生成英文来源包。英文审核的 bindings 也包含 `scriptureJsonSha256`，标记变了就按过期处理。

### 3.5 本期经文段从哪里来

- **默认取标题表。** 周六流程打开开工确认时，从[标题表](../series-sermon-titles.zh.md)这一周的「经文」一栏读出本期经文段（例如 `启 19:11–21:8`），记在生产记录的 `scripture.passages`，`l1.scripture` 直接用它，不等人确认。它只让这几章成为候选章，讲员没有说出处也能认出读经；认出的仍是机器证据，要在英文表页确认。
- **开工确认页可以改。** 页面有「本期经文」一栏，预填标题表的写法，可改、可加（多段用分号隔开）、可清空。页面按与本机相同的写法规则当场说明认出了哪几章；有认不出的段就不能提交。
- **写法。** `Revelation 21:9-21`、`REV 22`（整章）、`启 21:9–21`、`启 4–5`（几章）、`启 19:11–21:8` 和 `启 6–8:1`（跨章）、`启示录 21 章 9 至 21 节`。跨章的段在 `declaredPassages` 里每章一条：整章的两个节号都是 `null`，只有 `verseEnd` 是 `null` 表示读到本章末。一段超过 30 章按写错处理。本机解析在 `l1_scripture.py parse_passage`，页面在 `apps/review-web/passages.mjs`，两边用同一张例表测试（`tests/fixtures/scripture-passages.json`）。
- **改了以后。** 开工决定里的经文段和读经标记用的不一样时，驱动马上按新的经文段重做读经标记；`scripture.json` 变了，英文表的绑定哈希也跟着变，所以在旧标记上提交的英文表决定按过期处理，再出一版请人批准。英文表已经批准时不重做：标记已经是批准内容的一部分，开工记录写明 `not_applied_english_already_approved` 和标记实际用的经文段。读经识别关掉时只记录。
- **认不出的段不让开工失败。** 页面会先拦住；万一本机仍认不出，开工照常生效，开工记录的 `passages.unparsed` 和「下一步」写明哪一段没有用。

### 3.3 `sermon-scripture-locale-application-v1`（Layer 2 产物，按语言）

对每个 locale 在翻译之后、口播稿之前生成：

```
{"schemaVersion": "sermon-scripture-locale-application-v1",
 "locale": "zh-Hans", "edition": {"id": "cmn-cu89s", "sha256": "<哈希>", "license": "Public Domain"},
 "spans": [{"spanId": "s01", "reference": {"book": "REV", "chapter": 21, "verseStart": 9, "verseEnd": 11},
            "units": [{"unitId": "u0086", "verse": 9, "text": "<CUV 该节原文>", "sourceUnitIds": ["u0086","u0087"]}, ...]}],
 "status": "applied"      // 整体：applied | skipped_no_edition | skipped_edition_not_verified | skipped_edition_unavailable | nothing_to_apply | skipped
}
// 每个 span 的 status：applied | skipped_no_edition | skipped_edition_not_verified | skipped_edition_unavailable | skipped_unconfirmed | skipped_partial |
//   skipped_reference_changed | skipped_verse_across_units | skipped_unit_not_in_run | skipped_edition_missing_verse
// 每个 span 还可以有 kept：[{sourceUnitId, reason}]，列出保留讲员原话的句子及原因
```

规则：

- 只对 `decision.status = confirmed` 的 `direct_quote` / `partial_quote` span 按句替换；`paraphrase`/`reference_only` 不替换。
- **没念完整的节按句替换（用户 2026-11-30 决定）**：只替换整节完全落在其中的句子；这一节没念完、又没有这样的句子时，保留讲员原话，不补整节。一个能替换的句子都没有时该 span 为 `skipped_partial`；部分替换时 `units` 写替换的句子、`kept` 写保留的句子和原因。
- 替换文本必须与固定版本**逐字相等**（沿用现有裁定器的精确匹配校验）；找不到或不等就拒绝该 span（`skipped_*`），不改写、不拼凑。
- **按节断句**：一句只替换它完整含有的整节（一句可含连续几节）；整节横跨两句时那一节不替换、保留原话（`skipped_verse_across_units`），不在 Layer 2 拼接或拆分。ASR 把一整节拆成两句（21:9 → u0086/u0087）时，仍在英文表确认读经后按节重切（用户 2026-11-29 决定，见 §3.4），重切后是一句一单元。
- **之后的改写不碰经文**：同步口语化、精简（`opus_tasks.py rewrite`）、落后回环（`lag_loop.py`）都跳过已替换的句子；整轨返修（`opus_tasks.py repair`）要求改写已替换的句子时拒绝，要改只能回英文表改结论。周六流程重建 `spokenForms` 时保留经文补字括号的读法。
- **写入方式**：`l2_scripture.py --review-out` 把替换文本写成 `review.json` 的 `revisions`（备注 `scripture: cmn-cu89s REV 21:10`，原有修订记为 `replaces: …`），由 `build_speech.py` 同时写进 `translations.jsonl` 和 `speech.jsonl`，所以字幕、正文、口播同源。CUV 的补字括号（`[圣]灵`）字幕保留，口播用 `spokenForms` 读作「圣灵」。
- 韩语/西语用仓库已登记的 NKRV-1998、RVR60-1960（与引文裁定路径同一个登记表、同一套哈希校验，正文在 `artifacts/scripture-downloads/`，不进 Git）。**用户 2026-11-29 决定现在启用**：授权记在 `config/scripture-edition-use.json`，只对逐句线的整节替换生效；登记表的状态不改（仍是 `third_party_claim_pending_publisher_comparison`，因为没有做过出版方比对），每份替换记录同时写状态和授权。既没核验也没授权时 `skipped_edition_not_verified`；文件缺失或哈希不符 `skipped_edition_unavailable`；版本缺节或节号有歧义 `skipped_edition_missing_verse`。没有登记版本的语言 `skipped_no_edition`。现有 Layer 2 引文裁定门禁不读这份授权，行为不变。
- 收据绑定：`scripture.json` 哈希、span 决定哈希、edition 哈希、替换后文本哈希；任一变化使该语言的下游审核作废（Layer 2/3 失效规则不变）。

## 四、流水线位置

```
L1：… l1.whisperx（词级时间）→ l1.anchor（拆句）→ 【新增 l1.scripture（识别 + 按节对齐）】→ l1.rows → 英文表审核
L2：翻译 → 独立审计 → 【新增 l2.scripture（按语言替换整节）】→ 口播稿/预检
L3：配音/合轨/对齐/整轨听审（替换后的批次重配）
```

- `l1.scripture` 要引用单元编号，所以在 `l1.anchor` 之后、`l1.rows` 之前；它只写 `scripture.json` 与英文表标记，不改英文、不改时间轴；重跑字节一致（测试覆盖）。
- `l2.scripture` 在周六流程里放在 `l2.audit` 之后、`l2.speech` 之前（审计的修订先落进 `review.json`，再由经文替换覆盖对应句）。
- `l2.scripture` 在翻译之后运行（此时译文已存在；只覆盖能对上整节的句子，其余用译文）；之后的 `speech` 按新单元重建，受影响的 TTS 批次重配。
- 字幕与正文使用替换后的文本；音频与文本同源，避免「字幕是 CUV、音频是意译」的分叉。

## 五、诚实标注与边界

- 机器识别、机器对齐、机器替换都不是人工批准；收据分别记 `humanApproval=false`，人工确认只在英文表页或语言审核里产生。
- 发布内容如含标准经文：中文用和合本（公有领域）；韩语、西语用已登记的 NKRV-1998、RVR60-1960（有版权的译本，用户 2026-11-29 授权启用）。**用户 2026-11-29 决定页面不加版权声明**；这是所有者的决定，本流程不生成、不要求声明。**不得把整本有版权文本入库或再分发**这一条不变：正文只在生产机的 `artifacts/scripture-downloads/`，发布的只有被读到的那几节。
- 英文内部边界参考（WEB）不入发布内容，只在本机与运行产物中；运行报告记录 edition id 与哈希，不贴正文。
- 本设计不改变四层身份规则：`scripture.json` 与替换后的文本进入对应层哈希；L1 变则所有语言失效，L2 变只影响该语言。

## 六、本周补做（若批准）

- 命中 span：启 21:9–11、启 22:1–3、启 22:18–20、传 3:11（约 12–14 个单元）。
- 中文：按 CUV 逐节替换这三个启示录 span（传 3:11 为部分引用，按原话）；重配受影响批次、重开中文整轨审核。
- 韩语/西语：已授权启用（见 §3.3）；生产机上有版本文件时替换，没有时按原话翻译并记 `skipped_edition_unavailable`。
- 与 `u0020 peer → Pew` 的 Layer 1 修正合并成一次修订（同一次英文表 revision），避免两次重配与两次发布。

## 七、需要决定

1. ~~英文边界参考固定 WEB 正文~~：仓库已有，直接沿用（见 §2.3）。
2. ~~韩语/西语是否启用已登记版本~~：用户 2026-11-29 决定现在启用 NKRV-1998 / RVR60-1960，页面不加版权声明。仍未做的：出版方比对。
3. 本周是否补做（与 Pew 修正合并），还是从下一周开始生效。
4. ~~一节被 ASR 拆成两句时按节重切放在哪一层~~：用户 2026-11-29 选了英文表确认时在 Layer 1 重切（§3.4）。2026-11-30 补充：没念完整的节不重切、不补整节，只替换对得上整节的句子，其余保留讲员原话。
5. （并入第 2 条。）

## 八、验收标准

| # | 条件 |
|---|---|
| A1 | `l1.scripture` 在真实周次产出 `scripture.json`：span 的单元、节范围、起止时间齐全；英文文字与时间轴未被改动；同输入重跑字节一致 |
| A2 | 英文表页显示「直接读经 · 书卷 章:节」；人工确认后收据绑定 `scripture.json` 与 span 决定；未确认的 span 按原话处理并记录原因 |
| A3 | 中文整节引用与 CUV 逐字相等、按节断句；`speech`/字幕/正文同一单元；受影响 TTS 批次重配；整轨听审收据绑定替换后哈希 |
| A4 | 版本未核验的语言 `skipped_edition_not_verified`、没有登记版本的语言 `skipped_no_edition`，页面与报告写明；不出现伪造标准经文 |
| A5 | 片段引用、跨节拼接、版本缺节、匹配不足等场景有明确拒绝码与测试；改动一处 span 只使该语言下游失效 |

## 九、风险

- **识别误判**：把转述判成直接引用会改写讲员原话（对内容不忠实）。用高阈值 + 人工确认 + 只替换有完整整节对应的句子来限制；没念完整、对不上的部分保留原话。
- **节边界漂移**：快速朗读或跨节连读时词时间漂移，节首尾时间可能偏。设计允许人工改节范围；下游以审核后的范围为准。
- **译文语气**：CUV 书面语与讲员口语风格差异大，按节替换会让该段语体突变；需要在语言审核页显式标出替换段，听审时重点听。
- **版权**：韩/西版本必须先确认许可；有版权文本不得入库或再分发。
- **费用**：替换使受影响批次重配，按批次计（本周约 2–4 个批次/语），不是整条重配。

## 十、相关

- [经文审核路径](../scripture-adjudication-path.zh.md)：现有 Layer 2 裁定、收据格式与拒绝码（本设计沿用其原则与校验器）。
- [逐句优先 runbook](../../experiments/sentence-first-agent/AGENTS.md)：Layer 1/2/3 的人工门与恢复方式。
- [四层合同](../multilingual-production-interfaces.zh.md)：身份、失效与审核绑定。
- [自动周产](../weekly-auto-production.zh.md)：阶段顺序与发布授权。

## 十一、实现状态

| 部分 | 状态 | 位置 |
|---|---|---|
| 识别 + 按节对齐 + 重切方案，`sermon-scripture-alignment-v1` | 已实现，离线测试 | `experiments/sentence-first-agent/l1_scripture.py`，`schemas/sermon-scripture-alignment-v1.schema.json` |
| 按节重切 | 已实现（`splitBefore`） | `experiments/sentence-first-agent/l1_anchor.py revise` |
| 英文表「直接读经」标记与确认 | 已实现（行数据 + 页面 + 演示数据） | `l1_review_rows.py --scripture`，`apps/review-web/english.mjs` |
| 审核收据 `sermon-scripture-span-review-v1` | 周六流程在批准时写 | `tools/ops/weekly_auto.py`（`scripture_recut`），`schemas/sermon-scripture-span-review-v1.schema.json` |
| 中文 CUV 逐节替换，`sermon-scripture-locale-application-v1` | 已实现，周六流程 `l2.scripture`；ko/es 用已登记的 NKRV-1998 / RVR60-1960（2026-11-29 授权启用，`config/scripture-edition-use.json`） | `experiments/sentence-first-agent/l2_scripture.py` |
| 改写、精简、落后回环、返修不碰已替换的句子 | 已实现 | `opus_tasks.py`、`lag_loop.py` |
| 开工时声明经文段（`--passage`） | 已实现（§3.5）：默认取标题表，开工确认页可改，改了重做读经标记 | `tools/ops/weekly_auto.py`（`kickoff_passages`），`apps/review-web/decisions.mjs`、`passages.mjs` |
| 真实周次验收（A1–A5）、手机上的英文表页面 | 未做 | — |

测试：`tests/test_scripture_spans.py`（跨译本识别、节边界与共有词、片段与评论不误判、重跑字节一致、重切只重组词、拒绝码、ko/es 无授权不替换而授权后从哈希校验过的文件取经文且不改登记状态、`review.json` 写入），`tests/test_weekly_auto_scripture.py`（标记 → 确认 → 重切再批准 → 收据 → 中文轨用 CUV，韩/西不变；待定段不能批准；按原话；没有读经的周次不变；标题表的经文段让没说出处的读经也被认出；开工页改经文段后重做标记、旧标记上的英文表决定过期；英文表已批准时不重做；识别关掉时只记录），`tests/review-web-passages.test.mjs`（页面与本机对同一张例表读法一致）。关掉识别：`config/weekly-sermon-auto.json` 加 `"scripture": {"detect": false}`。

# Layer 1 经文识别与按节对齐：英文保留转写，各译文用各自的标准经文

状态：**设计稿（2026-11-29）。** 本页把用户 2026-11-29 的口径写成可实现的契约与流水线；没有代码、没有固定新版本、没有改变任何已发布内容。现有引文裁定路径（[经文审核路径](../scripture-adjudication-path.zh.md)）仍然只覆盖 Layer 2、只接受 CUV，本设计不修改它，而是把「识别与对齐」提前到 Layer 1。

## 一、口径（用户决定）

1. **英文不替换**：英文表仍然是讲员的转写（含 `peer → Pew` 这类人工修正）。标准经文不进入英文正文。
2. **Layer 1 先识别、再对齐**：找出「直接读经」的片段，把片段里的词级时间对到书卷/章/节边界，产出「单元 → 节范围 → 起止时间」。英文表审核页显示标记，由人确认或改节范围。
3. **各目标语言用各自的标准经文并按节断句**：整节引用用该语言固定版本的逐节原文，并按节切分口播稿；片段引用按讲员原话翻译，不塞整节。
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
- **下游没有版本可依据**：中文可以核对 CUV，韩语/西语没有固定版本；现有裁定制对这两种语言直接拒绝。

### 2.2 现有资产

| 资产 | 内容 | 许可 | 用途 |
|---|---|---|---|
| `data/scripture/cmn-cu89s.json` + provenance | CUV（新标点和合本）**逐节全文**，含来源与哈希 | Public Domain | 中文整节替换（可发布） |
| `data/scripture/eng-web.coverage.json` + provenance | WEB **只有节覆盖与边界**，无正文 | Public Domain | 目前只用于引文边界核对 |
| `docs/scripture-adjudication-path.zh.md` + `review/scripture*.py` | Layer 2 引文裁定：候选队列、机器裁定、付费前门、收据格式 | — | 可直接复用的原则与校验器 |
| 英文表审核页（`apps/review-web/english.html`） | 逐句改字、两遍差异、标记过滤 | — | 增补「读经」标记与节范围确认 |

### 2.3 缺什么

1. 英文**边界参考正文**：只有覆盖没有正文，无法把 ASR 词对到节。需要固定一份**仅内部使用、不发布**的英文正文（建议 WEB，公有领域、与现有 provenance 同一提交）。
2. 韩语/西语**各自的标准版本**：需要选一个公有领域或有授权的版本，并固定来源、哈希与许可；未固定前这两个语言不做替换。
3. 识别与对齐的实现、契约、审核页面与测试。

## 三、契约

### 3.1 `sermon-scripture-alignment-v1`（Layer 1 产物）

写入 `layer1/scripture.json`，并纳入 Layer 1 身份（英文表 gate 的 bindings 增加它的哈希）。

```
{
  "schemaVersion": "sermon-scripture-alignment-v1",
  "sourceMediaSha256": "<media sha256>",
  "wordTimingsSha256": "<words.json 哈希>",
  "editions": {
    "eng-web": {"role": "boundary_reference_only", "sha256": "<内部正文哈希>", "license": "Public Domain",
                 "purpose": "不发布；只用于判定节边界"}
  },
  "passage": {"book": "REV", "chapters": [21, 22], "declared": "启示录 21:9–21"},
  "spans": [
    {"spanId": "s01", "kind": "direct_quote",            // direct_quote | partial_quote | paraphrase | reference_only
     "reference": {"book": "REV", "chapter": 21, "verseStart": 9, "verseEnd": 11},
     "unitIds": ["u0086", "u0087", "u0088", "u0089"],
     "startSeconds": 487.0, "endSeconds": 516.4,
     "evidence": {"method": "token_alignment", "matched": 71, "total": 78, "threshold": 0.85},
     "decision": {"status": "confirmed", "by": "human", "at": "<ISO>"}}
  ]
}
```

规则：

- **英文文字不改**；`unitIds` 只做标记与节绑定，句子内容来自转写。
- `kind` 沿用现有裁定制：整节 `direct_quote`；只念片段 `partial_quote`（按原话翻译）；明显转述 `paraphrase`；只提出处 `reference_only`。
- **对齐**：先识别（候选 + 信号 + 逐词比对），再把 span 内的词时间映射到节边界；节边界时间取该节首个词/末个词的词级时间。
- **未定 / 不一致**（匹配不足、跨节拼接、引号不配对、版本缺节）：`decision.status = pending`，在英文表页标出并要求人工处理；**不阻塞整轮**，但该 span 不做下游替换。

### 3.2 英文表审核（Layer 1 门）

- 英文表页新增标记 **「直接读经 · 启 21:9–11」**，可展开显示：转写原句、节范围、匹配证据（命中词数/总数）、对齐到的起止时间。
- 审核人可以：确认、改节范围（例如 21:9 起）、或改判为转述；每个 span 的决定写入收据 `sermon-scripture-span-review-v1`（绑定 `scripture.json` 哈希与节范围）。
- `pending` 的 span 在页面上排在最前；批准英文表时若仍有 `pending`，页面明确列出并要求逐条处理（或明确选择「按原话处理」）。
- 机器识别与对齐是**机器证据**（`humanApproval=false`），人工确认后才进入下游替换；没有人工确认时按原话翻译，并在运行报告里记原因。

### 3.3 `sermon-scripture-locale-application-v1`（Layer 2 产物，按语言）

对每个 locale 在翻译之后、口播稿之前生成：

```
{"schemaVersion": "sermon-scripture-locale-application-v1",
 "locale": "zh-Hans", "edition": {"id": "cmn-cu89s", "sha256": "<哈希>", "license": "Public Domain"},
 "spans": [{"spanId": "s01", "reference": {"book": "REV", "chapter": 21, "verseStart": 9, "verseEnd": 11},
            "units": [{"unitId": "u0086", "verse": 9, "text": "<CUV 该节原文>", "sourceUnitIds": ["u0086","u0087"]}, ...]}],
 "status": "applied"      // applied | skipped_no_edition | skipped_partial | skipped_unconfirmed
}
```

规则：

- 只对 `decision.status = confirmed` 且 `kind = direct_quote` 的 span 替换；`partial_quote`/`paraphrase`/`reference_only` 不替换。
- 替换文本必须与固定版本**逐字相等**（沿用现有裁定器的精确匹配校验）；找不到或不等就拒绝该 span（`skipped_*`），不改写、不拼凑。
- **按节断句**：整节引用每节一个单元（或连续节合并为一个单元，若合并后口播时长可控）；替换后的单元进入 `speech.jsonl`，TTS 重新合成本批次；字幕/正文按同一单元生成，保证「译文—口播—字幕」同一节边界。
- 没有固定版本（当前 ko/es）：`status = skipped_no_edition`，正常翻译并在语言审核页标注「本语言未启用标准经文替换」。
- 收据绑定：`scripture.json` 哈希、span 决定哈希、edition 哈希、替换后文本哈希；任一变化使该语言的下游审核作废（Layer 2/3 失效规则不变）。

## 四、流水线位置

```
L1：… l1.whisperx（词级时间）→ 【新增 l1.scripture（识别 + 按节对齐）】→ l1.anchor（拆句）→ l1.rows → 英文表审核
L2：翻译 → 【新增 l2.scripture（按语言替换整节、按节断句）】→ 口播稿/预检 → 独立审核 → 口播稿
L3：配音/合轨/对齐/整轨听审（替换后的批次重配）
```

- `l1.scripture` 只写 `scripture.json` 与英文表标记，不改英文、不改时间轴；重跑必须确定（同输入同输出）。
- `l2.scripture` 在翻译之后运行（此时译文已存在，替换只覆盖整节引用；片段仍用译文）；之后的 `speech` 按新单元重建，受影响的 TTS 批次重配。
- 字幕与正文使用替换后的文本；音频与文本同源，避免「字幕是 CUV、音频是意译」的分叉。

## 五、诚实标注与边界

- 机器识别、机器对齐、机器替换都不是人工批准；收据分别记 `humanApproval=false`，人工确认只在英文表页或语言审核里产生。
- 发布内容如含标准经文，页面/PDF 的披露沿用现有做法：中文用和合本（公有领域）；若将来启用有版权的译本（如 CSB、RVR1960），必须先有授权并在页面附版权声明，**不得把整本有版权文本入库或再分发**。
- 英文内部边界参考（WEB）不入发布内容，只在本机与运行产物中；运行报告记录 edition id 与哈希，不贴正文。
- 本设计不改变四层身份规则：`scripture.json` 与替换后的文本进入对应层哈希；L1 变则所有语言失效，L2 变只影响该语言。

## 六、本周补做（若批准）

- 命中 span：启 21:9–11、启 22:1–3、启 22:18–20、传 3:11（约 12–14 个单元）。
- 中文：按 CUV 逐节替换这三个启示录 span（传 3:11 为部分引用，按原话）；重配受影响批次、重开中文整轨审核。
- 韩语/西语：版本未固定前保持正常翻译，不替换。
- 与 `u0020 peer → Pew` 的 Layer 1 修正合并成一次修订（同一次英文表 revision），避免两次重配与两次发布。

## 七、需要决定

1. **英文边界参考**固定 WEB 正文（公有领域、仅内部使用、不发布），可以吗？
2. **韩语/西语**固定哪个版本（需公有领域或明确授权）：韩语（개역한글/其他公有领域译本）、西语（Reina-Valera 1909 等）。
3. 本周是否补做（与 Pew 修正合并），还是从下一周开始生效。

## 八、验收标准

| # | 条件 |
|---|---|
| A1 | `l1.scripture` 在真实周次产出 `scripture.json`：span 的单元、节范围、起止时间齐全；英文文字与时间轴未被改动；同输入重跑字节一致 |
| A2 | 英文表页显示「直接读经 · 书卷 章:节」；人工确认后收据绑定 `scripture.json` 与 span 决定；未确认的 span 按原话处理并记录原因 |
| A3 | 中文整节引用与 CUV 逐字相等、按节断句；`speech`/字幕/正文同一单元；受影响 TTS 批次重配；整轨听审收据绑定替换后哈希 |
| A4 | 无固定版本的语言 `status=skipped_no_edition`，页面与报告写明；不出现伪造标准经文 |
| A5 | 片段引用、跨节拼接、版本缺节、匹配不足等场景有明确拒绝码与测试；改动一处 span 只使该语言下游失效 |

## 九、风险

- **识别误判**：把转述判成直接引用会改写讲员原话（对内容不忠实）。用高阈值 + 人工确认 + 只对整节替换来限制；片段一律不替换。
- **节边界漂移**：快速朗读或跨节连读时词时间漂移，节首尾时间可能偏。设计允许人工改节范围；下游以审核后的范围为准。
- **译文语气**：CUV 书面语与讲员口语风格差异大，按节替换会让该段语体突变；需要在语言审核页显式标出替换段，听审时重点听。
- **版权**：韩/西版本必须先确认许可；有版权文本不得入库或再分发。
- **费用**：替换使受影响批次重配，按批次计（本周约 2–4 个批次/语），不是整条重配。

## 十、相关

- [经文审核路径](../scripture-adjudication-path.zh.md)：现有 Layer 2 裁定、收据格式与拒绝码（本设计沿用其原则与校验器）。
- [逐句优先 runbook](../../experiments/sentence-first-agent/AGENTS.md)：Layer 1/2/3 的人工门与恢复方式。
- [四层合同](../multilingual-production-interfaces.zh.md)：身份、失效与审核绑定。
- [自动周产](../weekly-auto-production.zh.md)：阶段顺序与发布授权。

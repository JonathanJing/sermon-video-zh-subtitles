# Layer 1 三层解耦：文本 / 断句 / 时间轴

**适用范围。** 2026-12-19 起，[周更驱动](weekly-auto-production.zh.md)对指定 Drive 文件夹中新接收的单讲员正式证道默认使用 Gemini Transcribe 1（en-US）。每期一次请求提供整段原文和原生词时间，v6 在本地断句并校正句尾。人工校正、断句和时间仍分别检查。以下独立对齐器选型、重对齐及回滚步骤仅适用于既有双遍运行和其他采用强制对齐的管线。

状态：`decided_2026-12-07`；S 层代码与真实候选已落地（见“实现”）。三层各自有独立的权威来源、独立产物和独立检查；时间轴对齐器由 [Cohere Transcribe 2 实测](../experiments/cohere-transcribe2-ab/README.zh.md) 与三方定标选定。**本页只管 Layer 1 内部的职责划分与判定规则；生产门禁和批准语义仍以 [WhisperX Layer 1 时间轴生产手册](whisperx-layer1-timeline-production.zh.md) 为准。**

## 为什么要拆

实测暴露了三件事同时影响一句英文的"位置"：

1. **文本**决定这一句读什么（`gpt-transcribe` 原始 + 人工校正；Cohere 的 WER 是 5.8–7.4% 对 0.9%）。
2. **断句**决定这一句从哪到哪（人工批准稿的标点 + 说话人切换；静音只够覆盖 24% 的句界）。
3. **时间轴**决定每个词落在哪（强制对齐；生产 `whisper-1` 时间轴 P95 0.235 秒，Cohere 强制对齐 0.055 秒）。

三者混在一个"ASR 结果"里时，换任何一环都会被读成"换模型"，而且断句错误和时间错误无法区分。拆开之后，每层只被自己那层的证据推翻。

## 三层定义与权威

| 层 | 权威来源 | 产物 | 谁能改 | 改了会怎样 |
|---|---|---|---|---|
| **T 文本** | `gpt-transcribe` 原始 + 人工逐句校正 | `english-source.json` 的 `sourceUnits[].english` | 只有人工审校 | 新的 Layer 1 身份，所有 locale 失效 |
| **B 断句** | 批准文本的标点 + 说话人切换（`podcast_clause_stable_speaker_split_v1`，最长 12 秒） | 单元边界：`sourceUnitId`、单元顺序、每单元包含的词 | 只有人工审校改标点 | 同上（单元 ID 变化会让英文对照逐单元对不上） |
| **S 时间轴** | 强制对齐器 + 确定性后处理规则（下节） | `words[].start/end`、单元 `start/end`、切片边界 | 对齐器版本或规则版本 | 新的 Layer 1 身份，所有 locale 失效 |

**不变量**：T 和 B 一旦批准，S 层**只能移动时间，不能增删词、不能拆并单元、不能改文本**。S 层的候选包固定 `translationEligible=false`、`review.humanApproval=false`，必须人工听审后 `--approve`。

## S 层：对齐器与规则

### 对齐器

| 角色 | 组件 | 身份绑定 |
|---|---|---|
| 主选 | Cohere Transcribe 2 强制对齐（`CohereLabs/cohere-transcribe-2.0`） | HF revision + 权重 SHA-256 + 独立 runtime + 适配器 SHA-256 |
| 默认 | Cohere 强制对齐（`--aligner` 默认值，2026-12-07 起） | 同上 |
| 备选/回退 | WhisperX 3.8.6 + `WAV2VEC2_ASR_BASE_960H`（`--aligner whisperx`） | 同上（已有生产实现） |
| 不选 | `whisper-1` 时间轴 | 仅作为历史父包保留 |

依据（11-08 三方定标，MFA 参照，5,080 可比较词）：Cohere 词中点 P50/P95 = 0.010/0.055 秒，WhisperX 0.033/0.103，`whisper-1` 0.055/0.235；句首 P50/P95：0.020/0.233、0.051/0.421、0.100/0.463。参照无关的静音校验同向（整词落静音 0.37% / 1.48% / 1.71%）。

### 对齐窗口（2026-12-08 起，生产者 v3）

对齐器只看到生产者给的那一段音频和文本。v2 的窗口取父时间轴的块起止，Cohere 适配器又把块首词钳在块起点，所以块首句的句首不可能早于父时间轴（12-02 那期 83/582 个单元的首词贴在窗口起点）。v3 每块连同前后各一个相邻单元一起对齐、外垫最多 1.0 秒，只保留本块的词；两块交界重叠 ≤0.12 秒取中点并列为必听，更大就失败。参数、风险与回退见[时间轴生产手册](whisperx-layer1-timeline-production.zh.md#对齐窗口2026-12-08-起)。

### 确定性后处理规则（S 层规则 v1）

对一个单元 `u`，对齐器给出首词 `w0` 与末词 `wn` 的时间，然后：

1. **句界吸附（默认关闭，`--snap` 才开）**：若句首前 0.30 秒内存在时长 ≥0.15 秒的静音段，把单元起点移到该静音段中点；位移上限 0.20 秒。句尾同理（向后吸附，上限 0.20 秒）。
   - 不满足条件时保留 `w0.start` / `wn.end`，不做插值。
   - 吸附不得越过相邻单元的已对齐词，也不得使单元时长为负。
   - **为什么默认关**：吸附改的是首/末词的真实时间，而词时间本身必须诚实。2026-11-08 实测：开启后对 MFA 的词中点 P95 从 0.045 秒升到 0.070 秒、句尾 P50 从 0.010 秒升到 0.043 秒。它换来的是“切点落在静音中间”，这对切片有利但需要人工听审确认后才能成为默认。
2. **词级修整**：起点单调不减；时长 >0（零/负时长按 10 ms 修到下一词起点前）；相邻词不重叠（当前词终点夹到下一词起点）。
3. **窗口夹取**：所有时间夹在批准窗口 `[windowStart, windowEnd]` 内。
4. **记录每次改动**：`boundary.snap = {applied, deltaSeconds, silenceSeconds}`；被修整的词数写进收据的 `structure` 块。

### 切片边距（S 层的下游消费者）

`slice_sentences.py` 的 `--pad` 默认从 **0.08 秒改为 0.25 秒**，并夹在 `[0.08, 0.50]`、且不越过相邻句与音频边界。依据：实测句首误差 P95 约 0.23–0.41 秒，0.08 秒余量会咬掉首辅音。切片报告要记 `leftMarginSeconds = sliceStart - unitStart`，并在听审页显示小于 0 的异常。

## 数据契约

S 层产出的目录（不改名、不迁移旧包）：

| 文件 | 说明 |
|---|---|
| `anchor-manifest.json` | `sermon-sentence-anchor-manifest-v2`；单元文本/ID 与父包逐字一致 |
| `<aligner>-words.json` | 对齐器原始输出（`whisperx-words.json` 或 `cohere-words.json`） |
| `timeline-receipt.json` | 绑定父包、媒体、窗口、文本、对齐器身份、适配器、参数与结果哈希 |
| `timeline-review.csv` / `.html` | 听审页：全部单元按新边界精确切原声，必听／移动大／分块交界优先（2026-12-08 起；之前只切位移最大的 20 句） |
| `timeline-listening.json` | 听审页导出：逐句判断与 1 倍速播放覆盖；`--approve` 只接受它 |
| `english-source.json` → `english-source.approved.json` | 候选包 → 批准包（`--approve` 写） |
| `timeline-approval-receipt.json` | 批准收据，绑定 `reviewFileSha256` |

收据新增 `aligner` 块：`{name, modelId, revision, weightsSha256, runtimePython, adapterSha256, params:{pad, language, device, dtype}}`。旧的 `sermon-whisperx-timeline-receipt-v1` 批准包继续有效，不追溯。

## 门禁

| 门 | 检查 | 失败即拒 |
|---|---|---|
| 文本不变 | 每个单元的 `english` 与父包逐字相等；单元数、顺序、`sourceUnitId` 相同 | 是 |
| 词数一致 | 每单元词数 = 该单元文本的 token 数（允许词内合并，不允许增删） | 是 |
| 结构 | 0 零/负时长、0 相邻重叠、起点单调、全部在窗口内 | 是 |
| 吸附合规 | 每次吸附满足时长/距离/上限条件，且不跨邻居 | 是 |
| 人工批准 | `--approve` 只接受听审页导出的 `timeline-listening.json`：没有问题句、必听句都听完、听过并判「对」的句子不少于 `--min-listened-units`；收据绑定该文件哈希并列出真正听过的句子（2026-12-08 起；之前绑定 CSV） | 是 |
| 候选拒绝 | `sfa.py start --timeline-package <candidate>` 报 `not translation-eligible` | 是 |

## 失效与回滚

- 任何一层改动（T、B 或 S 的规则/对齐器版本）都是新的 Layer 1 身份；所有 locale 下游失效，按新 run 重建 L2/L3，旧 run 不迁移。
- 回退：不传 `--timeline-package`，用父 `english-source.json` 与父 anchor；或把对齐器切回 WhisperX 重新生成候选并重新听审。
- 已批准的包不改写；结论变了另存新版本并把新哈希记进 `run.md`。

## 实现（2026-12-07）

| 组件 | 位置 | 说明 |
|---|---|---|
| 对齐适配器 | `tools/ops/cohere_align_runtime.py` | 与 `whisperx_align_runtime.py` 同契约；逐块精确对齐、token 序列不符即失败；权重 SHA-256 进结果 |
| 规则 | `packages/production/src/tongxing_production/source/timeline_rules.py` | 纯函数：静音解析、吸附（可选）、归一化、结构统计；`layer1-timeline-rules-v1` |
| 生产者 | `source/whisperx_timeline.py` | `--aligner cohere|whisperx`、规则参数；收据写 `aligner` 与 `rules` 块 |
| 播客入口 | 同一生产者的 `--anchor-manifest` 模式 | 没有 English Source Package 时直接修订锚点清单；`--approve` 写 `anchor-manifest.approved.json` |
| 首轮词时间 | `tools/ops/cohere_asr_runtime.py` + `experiments/sentence-first-agent/l1_cohere.py` | 默认替代 OpenAI `whisper-1`：本地、无 API 费；播客直接给 `build_anchor_manifest.py`，周六 weekly-auto 由 `l1_cohere.py` 写成 `raw-cohere.json`（`transcription.timelineBackend=cohere`）。粗时间只用于切句，最终时间仍由第二遍强制对齐决定 |
| 切片 | `experiments/sentence-first-agent/slice_sentences.py`、`prepare_clip.py` | `--pad` 默认 0.25 秒、夹在 0.08–0.50；`slices.json` 记左右边距 |
| 测试 | `tests/test_timeline_rules.py` | 14 项：静音解析、吸附边界、归一化、切片边距 |

命令（在 2026-11-08 那期素材上真实跑过，`--check` = `pass`）：

```bash
PYTHONPATH=packages/production/src python3 -m tongxing_production.source.whisperx_timeline \
  --aligner cohere \
  --runtime-python <cohere-runtime>/bin/python \
  --english-source <layer1>/english-source.json \
  --out <layer1>/layer1-cohere \
  --device mps
```

真实结果（460 单元 / 6,136 词，0 issue，0 零/负时长、0 重叠、0 非单调）：

| 指标 | 值 |
|---|---|
| 词中点对 MFA P50 / P95 | **0.005 / 0.045 秒**（WhisperX 0.033/0.103，生产 `whisper-1` 0.055/0.235） |
| 句首对 MFA P50 / P95 / ≤0.2 秒 | 0.010 / 0.043 / 98.6% |
| 句尾对 MFA P50 / P95 / ≤0.2 秒 | 0.010 / 0.120 / 96.8% |
| 相对父时间轴位移 | 句首 P50 0.12 / P95 0.48 秒；末词终点同类 |

本周播客真实资产也跑通了 `--anchor-manifest` 模式（2026-12-02 期，582 单元 / 7,544 词，媒体 `episode.mp4` 417 MB）：`--check` = `pass`，0 issue；文本与单元 ID 与父清单逐字一致；相对 WhisperX 参照词中点 P50/P95 = 0.034/0.162 秒。候选在 `artifacts/podcasts/if-i-had-more-time-jesus-will-begin-a-better-beginning/layer1-cohere/`，未批准、未进入任何 locale。

### 剩余步骤

1. **人工听审**：`timeline-review.html` 通过后才 `--approve`；候选包仍 `translationEligible=false`。
2. **一期真实周更**：用 `sfa.py start --timeline-package <approved>` 走完 L2/L3。
3. **两期通过后**再讨论把 `--aligner cohere` 写进默认命令；在此之前不宣称默认切换。

## 每周自动流程：以 `gpt-transcribe` 文本为底（2026-12-08，DEV-L1-005/006/007）

本节记录旧双遍路线。周六 weekly-auto 的英文表原来以首轮识别（Cohere 或 `whisper-1`）的文本为底，`gpt-transcribe` 只做逐句核对，和上面 T 层的权威正好相反。2026-12-08 起默认反过来（`config/weekly-sermon-auto.json` 的 `transcription.textBase=gpt-transcribe`）：

| 步骤 | 命令 | 产物 | 说明 |
|---|---|---|---|
| 1 首轮识别 | `l1_cohere.py` | `raw-cohere.json`、`words.json` | 本地、无 API 费；只用来放文本遍的切块点、给对齐窗口粗时间，以及事后逐句核对文字 |
| 2 文本遍 | `l1_transcribe.py --pass text --reference-raw raw-cohere.json` | `gpt-transcribe-chunks.json`、`raw-gpt-transcribe.txt` | 付费；每 240 秒在最近的 Cohere 词界切块；请求 `response_format=json`、`languages=["en"]`；同一时间窗、同一模型的块才复用 |
| 3 文本底稿（T） | `l1_anchor.py base` | `raw-text-base.json`（`textBase` 块：`sermon-l1-text-base-v1`，绑定文本块与首轮识别的 SHA-256，记录对上／替换／插入／无锚点的词数） | `gpt-transcribe` 的词按词序对到 Cohere 词上取粗时间，只用来给对齐器分窗；粗时间不进句表 |
| 4 强制对齐（S） | `l1_whisperx.py --aligner cohere --evidence-prefix raw-aligned` | `raw-aligned.json` 与请求／结果证据 | 带上下文窗口（见上节）；`timingQuality` 必须以 `forced_alignment` 结尾，`build` 拒绝没对齐过的底稿；同一底稿只对齐一次 |
| 5 拆句（B） | `l1_anchor.py build --raw raw-aligned.json --crosscheck-raw raw-cohere.json` | 句表候选、`english-crosscheck.json`、`english-boundaries.json` | 在对齐后的时间上拆句；Cohere 自己的识别做逐句核对 |
| 6 审核 | 英文表页 | — | 「边界可疑」与「重对齐后边界移动」两个提示，可以筛选 |
| 7 改后重对齐 | `revise` → `realign-raw` → 对齐 → `realign-apply` | `english-realign.json`（`sermon-l1-realign-v1`） | 只在有替换文字时跑；整篇按改后文本再对齐一次，句子不拆不并 |

**拆句规则（DEV-L1-006）**：句子在 `.?!` 处收尾，但称谓缩写（Dr.、Mr.、Rev.、Pr. 等）、首字母缩写（“U.S.”，不含代词 “I.”）、已知缩写和后面跟数字的书卷缩写（“Rev. 21”）之后不收。超过 `--max-seconds` 的句子在得分最高的点切开：停顿长度、切点前的逗号等标点（+0.35）、切点后的连词（+0.1）、两边是否均衡（×0.2）；每边至少 2 个词，称谓和首字母后不切，没有找不到好切点就从中间硬切的兜底。不会再产出 1 个词的单元。

**边界可疑提示（DEV-L1-007）**：`english-boundaries.json`（`sermon-l1-boundary-hints-v1`，绑定句表 SHA-256）按句列出原因：`seam`（两个对齐窗口的交界落在句内）、`low_edge_score`（首词或末词对齐分低于 0.4）、`no_pause`（与相邻句之间停顿 ≤0.02 秒，两句都标）。这是机器提示，不是结论；两个阈值未经定标。提示文件的句表哈希对不上当前句表时，审核页忽略它并在 stderr 说明，不报错。

**改后重对齐（DEV-L1-007）**：审核人提交「要求修改」时，驱动应用修改后整篇重新对齐，下一版审核页里移动超过 `realignReviewSeconds`（默认 0.3 秒）的句子带「重对齐后边界移动」并显示首尾位移。审核人直接「批准」但带了改字时，驱动先在 `layer1/realign-check/<决定 ID>/` 里重对齐：没有句子移动超过阈值就按对齐后的句表批准；有就把这份句表作为下一版候选重开审核，只标出移动了的句子，读经结论按经文跟到下一版，并发一次「要求修改」通知。多人审核时，下一版里边界没有超过阈值的句子保留原来的键，审核人已经表过的态不用重来；移动了的句子要有人再确认一次才能批准（[多人同时审核](design/multi-reviewer-review-events.zh.md) 第十一节）。

**回退与失败**：
- `textBase=timing-pass` 退回旧路线（首轮识别的文本为底、`gpt-transcribe` 核对），不需要强制对齐。
- `gpt-transcribe` 底稿配 `timelineBackend=whisper-1` 是配置错误（没有本地对齐器），阶段直接失败，不静默退回。
- 对齐器 runtime 缺失、对齐结果词数和文本对不上、相邻句重叠、或对齐结果不是这份句表的：这一步失败并通知，不发布半成品；修好后 `run --production <名> --retry`，已有的文本遍和首轮识别不重跑、不重新付费。
- 2026-12-08 之前开始的运行：已经写下的旧文本遍文件只读兼容（`weekly_auto.py` 的 `LEGACY_TEXT_PASS`），不重跑、不改名；已批准的句表不动。

**范围**：只改了 weekly-auto 的英文表路线。手动路线（`build_anchor_manifest.py` 与冻结的单元策略）没有改：那条路的单元策略被冻结身份哈希，改它要先冻结新策略。

**证据与限制**：代码与单元测试（`tests/test_l1_text_base.py`、`tests/test_weekly_auto.py`、`tests/test_sentence_first_layer1.py`）通过；审核页 demo 在浏览器里中英两种界面都看过。**还没有真实音频跑过**：没有付费的 `gpt-transcribe` 文本遍、没有真实的 Cohere 对齐，Cohere 对齐器对数字和长窗口的处理、两个提示阈值和 0.3 秒重审阈值都还没定标。

## 验收测试

- 复现 11-08：同一份父包分别用 WhisperX 与 Cohere 生成候选，文本/单元/词数逐字一致，只有时间不同；与三方定标的数字一致（Cohere 对 MFA 的 P50/P95 不超过 0.02/0.08 秒）。
- 规则：构造 10 个边界案例（静音恰好在 0.30 秒外、位移超 0.20 秒、吸附越过邻居、零时长词、窗口边缘），断言输出符合规则且 `--check` 通过。
- 切片：重建一期切片，断言 `leftMarginSeconds < 0` 的句数为 0，且 P95 边距 ≥ 0.20 秒。
- 门禁：候选包被 `sfa.py start --timeline-package` 拒绝；批准后被接受并自动填 anchor/media/window/english-package。

## 不做的事

- 不用 Cohere 的文本进 T 层（WER 5.8–7.4%，且 clean 模式黏句）。
- 不用任何 ASR 自带分段当 B 层（模型间断句不一致）。
- 不用静音检测单独切句（只有 24% 的句界有静音支撑）。
- 不直接用 Gemini Transcribe 1 未校正的词尾当句尾：它的词时间几乎连续，词尾会填到下一个词起点，11-08 句尾 P95 0.99 秒（见 [实测](gemini-transcribe1-layer1-ab.zh.md)）。
- 不在既有的旧 run 上就地改时间。

## 相关

- [Cohere Transcribe 2 实测与三方定标](../experiments/cohere-transcribe2-ab/README.zh.md)
- [Gemini Transcribe 1 实测（文本与词时间）](gemini-transcribe1-layer1-ab.zh.md)
- [WhisperX Layer 1 时间轴生产手册](whisperx-layer1-timeline-production.zh.md)
- [四层合同](multilingual-production-interfaces.zh.md)
- [逐句优先生产路线](sentence-first-agent-production.zh.md)

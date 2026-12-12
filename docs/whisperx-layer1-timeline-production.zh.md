# WhisperX Layer 1 时间轴的批准与生产测试

**先识别英文包。** 2026-12-19 起，[周更驱动](weekly-auto-production.zh.md)对指定 Drive 文件夹中新接收的单讲员正式证道默认使用 Gemini Transcribe 1 v6（en-US）。凡标记为 `gemini_native_word_offsets` 的已审英文包，直接交给逐句配音。以下转写、强制对齐及回退命令仅适用于原先采用独立对齐的运行和其他管线。

历史状态（2026-12-08）：`weekly_auto_deployed_20261128_test_passed_v3_pending_real_run`。生产工具、真实候选包、结构门禁、`prepare_clip` 消费验证和人工批准均已完成；逐句优先生产路线的默认时间轴已切到强制对齐的批准包，周六 Drive 自动流程也在英文表前接入（生产 worktree `d8460c90`，2026-11-27 部署）。**2026-11-28 的第一次真实周六自动运行已通过并发布**（[复盘](reports/runs/20261128-weekly-auto/RETROSPECTIVE.md)：英文表审核页开出时 WhisperX 词级时间已完成）。仍未验证：2026-12-08 起的 v3 上下文窗口与 `timeline-listening.json` 批准门、以及 `textBase=gpt-transcribe` 的 Cohere 周六默认路线都还没有真实音频运行；2026-12-07 之前生成的 v2 候选要用 v3 重新生成。

**2026-12-08 起（生产者 `<aligner>-timeline-v3`，即 `cohere-timeline-v3` / `whisperx-timeline-v3`）**：对齐窗口带上下文、听审页逐句按新边界精确切片、批准只接受听审页导出的 `timeline-listening.json`；English Source Package 模式和 `--anchor-manifest` 模式、Cohere 与 WhisperX 两个对齐器都一样，见下文[对齐窗口](#对齐窗口2026-12-08-起)与[检查与听审](#2-检查与听审)。11-08 的批准包是 v1 产物，身份冻结、不重跑。2026-12-07 用 v2 生成、还没批准的候选（11-08 的 `layer1-cohere`、12-02 播客的 `layer1-cohere`）没有新听审页、也导不出听审文件，批准前要用 v3 重新生成（本地对齐，不花 API 费用；时间会因上下文窗口而变，所以本来就要重听）。

本页只讲生产化和批准。A/B 方法、MFA 对比与精度证据见[实验 README](../experiments/whisperx-timeline-ab/README.zh.md)和[运行报告](reports/runs/20261127-whisperx-timeline-ab/INDEX.md)。

**2026-11-27 21:59 PST 已批准**：用户听审后批准 timing-only revision，批准包为 `artifacts/sentence-first-agent/20261108-sermon-source/layer1-whisperx/english-source.approved.json`（SHA-256 `b51086be…`），批准收据 `timeline-approval-receipt.json`（SHA-256 `c00ec9e1…`）。批准语义是「时间轴」通过；英文文本和窗口继承父包原批准。

## 自动生产（weekly-auto）

旧双遍路线默认用本地 Cohere，2026-12-08 起英文文本以 `gpt-transcribe` 为底（DEV-L1-005）：`l1.transcribe` 先用 `experiments/sentence-first-agent/l1_cohere.py` 对 `source.wav` 做本地转写，写 `raw-cohere.json` 与 `words.json`，再跑付费的 `gpt-transcribe` 文本遍（`--reference-raw raw-cohere.json`，每块在 Cohere 词界切开）；`l1.anchor` 先用 `l1_anchor.py base` 把文本铺到 Cohere 的词时间上（`raw-text-base.json`），再用同一个对齐器带上下文窗口把这份文本强制对齐（`raw-aligned.json`），最后在对齐后的时间上拆句（DEV-L1-006），Cohere 自己的识别只做逐句文字核对，并写出边界可疑提示 `english-boundaries.json`（DEV-L1-007）。`l1.whisperx` 阶段（阶段 ID 未改）在 Cohere 路线下只补跑缺失的 Cohere 转写。**英文表审核页看到的时间就是这份对齐时间，批准英文表即批准这份时间轴**，不需要再单独批一次；审核时改了英文且有替换，批准后会对改后的文本重新对齐，句子边界移动超过 `realignReviewSeconds`（默认 0.3 秒）时只把移动的句子标出来重开审核。**付费的 whisper-1 timing 遍已不再执行**（`transcription.timingModel` 仅保留给回退路径和成本估算）。

- 文本底稿：`transcription.textBase` 默认 `gpt-transcribe`；设为 `timing-pass` 退回旧路线（直接用对齐器自己的识别文本，`gpt-transcribe` 只做第二遍核对）。`gpt-transcribe` 底稿不能配 `timelineBackend=whisper-1`（没有本地强制对齐），配置错时阶段直接失败。2026-12-08 之前开始的运行仍读它们当时写下的文本遍文件，不重跑。
- 配置：`config/weekly-sermon-auto.json` 的 `transcription.timelineBackend` 默认 `cohere`；设为 `whisperx`（WhisperX 对齐 `gpt-transcribe` 文本，逐句核对改用付费的 whisper-1 timing 遍）或 `whisper-1`（原样使用 timing 遍，须同时把 `textBase` 设为 `timing-pass`）可回滚。
- runtime：生产 worktree 的 `local.json` 必须写 `coherePython`（独立 Python 3.11 + transformers + torch，权重约 4.3 GB）和可选 `cohereDevice`（默认 `mps`）；缺失时该阶段失败并通知，不静默退回 whisper-1。回退到 WhisperX 时改为写 `whisperxPython`。
- 产出：`raw-cohere.json`、`raw-text-base.json`、`raw-aligned.json`（及 `raw-aligned-request.json`／`raw-aligned-result.json` 对齐证据）、`words.json`、英文表候选与 `english-boundaries.json`、改后重对齐时的 `english-realign.json`、`layer1/english-source.json`（`transcript.model=cohere`）；weekly-auto 把它作为 `--english-package` 传给 `sfa.py`；因为包内 `transcript.model=cohere`（不是生产者写的 `whisperx` 标记），weekly-auto 同时传 `--allow-parent-timeline`，`setup.json` 的 `timelineSource` 记 `parent_explicit`（anchor 就是本阶段的对齐清单）。只有包模式显式给 `--timeline-package`、或包内带 `whisperx` 标记时才记 `explicit_english_package`；两种记法的时间轴身份都靠包与审核批准绑定。
- 本地耗时实测（2026-12-07，M1 Max，播客 2,318 秒音频）：一轮 Cohere 转写 53.9 秒（43× 实时）、7,960 词；词中点相对 WhisperX 参照 P50/P95 0.034/0.162 秒。
- 完整部署、runtime 安装和演练步骤见[周六自动开工](weekly-auto-production.zh.md)。

## 默认规则（2026-11-27 起）

使用旧父包的逐句优先运行默认选择 **WhisperX 强制对齐的批准包**。

- `sfa.py start` 传父 `--english-package` 时，自动寻找同一期目录下的 `layer1-whisperx/english-source.approved.json`（默认 sibling；也兼容 `<layer1>/layer1-whisperx/`）；找到就用它填 anchor/media/window/英文包。
- 没有批准包时 **fail closed**，提示先生成/听审/批准；不会静默退回父时间轴。自动选中前会核对批准包的 `evidence` 是否绑定当前父包 SHA-256，不同期或旧包会被拒绝。
- 显式 `--timeline-package <approved>` 仍然优先，用于页面/窗口与父包不同目录的情况。
- `--allow-parent-timeline` 是明确的回滚/旧路径：继续用父 `whisper-1` 时间轴；不要用它绕过缺失的批准。
- 候选包和未批准包都会被拒绝；2026-11-08 的批准只覆盖该期，其他期次逐期批准。

## 现在能做什么

对一份已人工批准的 `english-source.json`，在**不改英文文本、不改单元 ID、不改批准窗口**的前提下，用 WhisperX 重新生成词级时间轴，产出：

1. 新的 `anchor-manifest.json`；
2. 新的 `english-source.json` **候选包**（`translationEligible=false`、`review.humanApproval=false`）；
3. 逐单元 `timeline-review.csv`（含听审先后、必听标记、边界词对齐分数）和听审页 `timeline-review.html`（每句一段按新边界精确切出的原声，`review-snippets/<unitId>.wav`）；
4. 绑定父包、媒体、窗口、文本、运行时、适配器和结果哈希的 `whisperx-timeline-receipt.json`。

听审通过后，`--approve` 写 `english-source.approved.json`。只有这个批准包可以进入每周开工。2026-11-08 已经批准：

```bash
# 默认：只给父 english-source.json；同一期目录 layer1-whisperx/english-source.approved.json 自动选中
python3 experiments/sentence-first-agent/sfa.py start \
  --run <run> --locale zh-Hans \
  --english-package <layer1>/english-source.json \
  --units 0:459 --title "<title>" --sync --publish

# 显式指定批准包（目录不同或审核包单独放置时）
python3 experiments/sentence-first-agent/sfa.py start \
  --run <run> --locale zh-Hans \
  --timeline-package <layer1-whisperx>/english-source.approved.json \
  --units 0:459 --title "<title>" --sync --publish
```

自动选中的批准包（或显式 `--timeline-package`）会校验并自动填 `--anchor`、`--media`、`--window-start` 和 `--english-package`；候选包会被拒绝（`not translation-eligible`）。它还会把 `--margin-before/--margin-after` **夹到批准窗口内**，避免首单元不在 0 或末单元离媒体结尾不足时 `prepare_clip` 越界。

## 对齐窗口（2026-12-08 起）

v1 的对齐窗口直接取父时间轴的单元起止，分块首句的句首、末句的句尾不可能越过 `whisper-1` 给的边界；11-08 那期 460 句里约 27% 的句首处在这种位置，A/B 精度评估又丢掉了分块边缘 0.75 秒内的词，正好没评到它们。v2 的 Cohere 适配器也一样：它把块首词钳在父时间轴的块起点，Cohere 实测 12-02 那期 83/582 个单元的首词贴在窗口起点。v3 改为：

- 分块方式不变（目标 18 秒、最长 24 秒、≥1 秒停顿断开）。每块对齐时**前后各带一个相邻单元**作为上下文（文本和音频都带），再向外垫 `--context-pad-seconds`（默认 1.0 秒，不越过到下一单元间隔的一半）；只保留本块单元的词时间，上下文的词只用来核对 token 序列然后丢掉，所以上下文里对不上时间的词（例如数字）不影响结果。
- 相邻单元在父时间轴上隔得比 `--context-max-gap-seconds`（默认 3 秒，掌声、音乐、长停顿）还远时不带它，只向间隔里垫音。
- 两块是两次独立对齐。交界处后一块首词比前一块末词早开始、重叠不超过 `--seam-tolerance-seconds`（默认 0.12 秒）时，在中点切开并记为 `seam_overlap_resolved`，这两句列为必听；重叠更大就失败（`alignment_seam_overlap`），不出候选。
- WhisperX 适配器 `tools/ops/whisperx_align_runtime.py` 返回每词的对齐分数（有就记，没有不报错），对不上时间的词不再默认填 0。Cohere 不给分数，听审页对 Cohere 候选不按分数排序。
- Cohere 适配器 `tools/ops/cohere_align_runtime.py` 对带上下文的块按生产者给的窗口原样对齐（不再另加 `--pad`），也不再做跨块的单调推移：带上下文的块本来就互相重叠，交界由生产者按上一条处理并记录。不带上下文的旧请求仍按原来的方式处理。
- 窗口参数写进 `runtime-request.json` 的 `alignmentWindow` 和候选收据的 `runtime.alignmentWindow`；`producerVersion` 是 `<aligner>-timeline-v3`。
- 两种模式都走同一个对齐步骤：`--anchor-manifest` 模式先把单元换到窗口时间再对齐，听审片段按窗口起点换算后从窗口音频里切。

参数是按 A/B 实验的 ±1 秒回退和分块规则定的，**还没有真实素材的校准证据**；第一期用 v3 时，听审页会把「两段对齐交界」的句子排在前面，用来核对这次改动。带上下文后一块的音频通常 25–40 秒；Cohere 模型内部按 35 秒左右再切分，长窗口在真实 Cohere runtime 上是否稳定**还没验证**。不稳定时适配器报 `token_sequence_mismatch`、生产者不出候选，不会静默改时间；这时先用 `--chunk-target-seconds 12 --chunk-max-seconds 16` 缩小分块重跑，并把结果记进运行报告。周六自动流程的 WhisperX 回退路径 `l1_whisperx.py` 用同一条规则（按 `whisper-1` 分段带上下文）；默认的 Cohere 首轮转写（`l1_cohere.py`）是整段转写，不是分块强制对齐，不受影响，见[周六自动开工](weekly-auto-production.zh.md)。

## 2026-11-08 真实候选

| 项 | 值 |
|---|---|
| 父包 | `artifacts/sentence-first-agent/20261108-sermon-source/layer1/english-source.json`（已人工批准） |
| 媒体 | `Saturday_530pm_Live__1080-2.mp4`，2,147.055 秒，SHA-256 `daf51ba5…` |
| 输出 | `artifacts/sentence-first-agent/20261108-sermon-source/layer1-whisperx/` |
| 单元/词 | 460 / 6,136 |
| 对齐分块 | 123，`chunk_exact` 123/123，0 失败 |
| 对齐耗时 | 50.3 秒（0.023× 实时，M1 Max CPU） |
| 结构 | 0 零/负时长、0 相邻重叠、0 非单调；最长词 2.462 秒 |
| 单元起点位移 | P50 0.1275 秒、P90 0.4555、P95 0.5312、最大 4.104；>250 ms 139/460，>500 ms 34/460 |
| 单元终点位移 | P50 0.046、P90 0.180、P95 0.297、最大 2.076；>250 ms 26/460 |
| 与实验 B 复现 | 6,136 个词起点逐词最大差 0.000 秒（同一模型、同一文本、从批准媒体重新抽音频） |

候选包与批准包哈希：

| 产物 | SHA-256 |
|---|---|
| `anchor-manifest.json` | `1fccaa1b603747605f1a1f3f2bd0d2636e417e08ffc28e18968a3a9ff426b294` |
| `english-source.json` | `b1fdcd26941ebbf16fa29fa24045e5096d500829be3ff23dc72d8d6d1cbb989f` |
| `whisperx-words.json` | `b41c2d612110463c89d08a7147c0e07a4ea56e1f3514af0bc0c47a68bdf2b23b` |
| `whisperx-timeline-receipt.json` | `d4f3faac744832cfbee7fc4dafb14fe8ed8b4e4ad31b153a278a802291171393` |
| `timeline-review.csv` | `ae501cceea0bd732c992b7f7ff7c3356933894c4e5285a8b1fa0ca90d3ff92fc` |
| `timeline-review.html` | `b485d469e4e1e04217359092482fc829af0997143be440d83c2d8b194b49318e` |
| `english-source.approved.json` | `b51086be4e4cb5a56ccbe1342f5b6eb4099cbbdbf4c8f4df3449bdcc515ca879` |
| `timeline-approval-receipt.json` | `c00ec9e15c00817a78f647077ed74c0befc0ca8608840ddfaacfd4304e9dfed4` |

`source-clip.wav` 是批准媒体按批准窗口重新抽出的 16 kHz 单声道音频（66 MB），SHA-256 `27946c1f…`；它与实验中使用的 `sermon-16k.wav` 内容一致，逐词时间也与实验 B 完全一致。

## 已验证的生产门

| 门 | 命令/证据 | 结果 |
|---|---|---|
| 候选结构检查 | `python3 -m tongxing_production.source.whisperx_timeline --out <out> --check` | `pass` |
| `prepare_clip` 消费 | 用候选 anchor 建 460 句、460 个原声切片 | 句表单调、无缺失；`clip.json` 绑定候选 anchor |
| 候选包拒绝 | `sfa.py start --timeline-package <candidate>` | 拒绝：`not translation-eligible` |
| 批准包接受 | 真实批准后 `sfa.py start --plan --timeline-package <approved>` | plan 生成，`anchor/media/window/english-package` 自动填好；margin 夹到批准窗口 |
| 批准包字段 | `--check` 与候选包对比 | `translationEligible=true`、`review.humanApproval=true`、四项 `checks=approved`、`review.evidence` 绑定批准收据 |
| Setup preflight | `preflight.py --stage setup --english-package <approved>` | pass；460/460 单元、humanApproval、translationEligible 均通过 |
| 批准包开工 setup | `sfa.py start --timeline-package <approved> --no-sync --no-publish` | pass；460 句/460 切片；clip 2,147.055 秒；margin 自动夹为 0.526/3.094667 |
| 开工 plan | `sfa.py start --plan --timeline-package <approved>` | pass；自动填 anchor/media/window/english-package |
| 发布合同字段 | 逐项核对 `sfa_publish._build_clip_reference` 的绑定 | pass；anchor/transcript/receipt/unit IDs 全部一致 |

## 命令

### 对齐器选择（2026-12-07 起）

生产者支持两个对齐后端，契约相同，只有身份和产物文件名不同。`--aligner` 默认是 `cohere`；`whisperx` 是回退/复现旧路径：

| 项 | `--aligner cohere`（默认） | `--aligner whisperx`（回退） |
|---|---|---|
| 适配器 | `tools/ops/cohere_align_runtime.py` | `tools/ops/whisperx_align_runtime.py` |
| runtime | `COHERE_PYTHON` 或 `--runtime-python` | `WHISPERX_PYTHON` 或 `--runtime-python` |
| 词/分段文件 | `cohere-words.json` / `cohere-aligned-segments.json` | `whisperx-words.json` / `whisperx-aligned-segments.json` |
| 收据 | `cohere-timeline-receipt.json` | `whisperx-timeline-receipt.json` |

- 依据：[三方定标](cohere-transcribe2-layer1-ab.zh.md) 在 2026-11-08 上对 MFA 的词中点 P50/P95：Cohere 0.010/0.055 秒、WhisperX 0.033/0.103、生产 `whisper-1` 0.055/0.235。
- 两者都跑同一套确定性规则（`layer1-timeline-rules-v1`）：词级归一化必跑；`--snap` 默认关闭（会改首/末词时间，实测降低 MFA 一致性）。
- 旧 `whisperx-*` 候选与批准包继续可用：`--check` / `--approve` 按存在性解析文件名。
- **自动生产用同一默认**：周六 weekly-auto 的 `transcription.timelineBackend` 默认也是 `cohere`（走 `l1_cohere.py`，不调用本生产者的 `--aligner`）；回退见上面“自动生产”一节。

### 1. 生成候选

```bash
# 默认：Cohere 强制对齐
PYTHONPATH=packages/production/src python3 -m tongxing_production.source.whisperx_timeline \
  --english-source <layer1>/english-source.json \
  --out <layer1>-cohere \
  --runtime-python "$COHERE_PYTHON" --device mps
```

`COHERE_PYTHON` 指向独立 runtime（Python 3.11 + `transformers` main 分支 + torch；本机为 `artifacts/cohere-transcribe2-ab/runtime/bin/python`），权重约 4.3 GB。回退到 WhisperX 时显式传 `--aligner whisperx --runtime-python "$WHISPERX_PYTHON"`（WhisperX 3.8.6 + torch 2.8，模型缓存约 3.3 GB）。两者都不要装进生产轻量 `.venv`。

没有 English Source Package 的链路（双人播客 Layer 1）改用 `--anchor-manifest <清单> --media <媒体>`：校验清单媒体哈希与单元文本，产出候选清单与收据（`mode=anchor_manifest`），`--approve` 写 `anchor-manifest.approved.json` + `timeline-approval-receipt.json`。见[双人播客规范](podcast-dual-speaker-production.zh.md)第 7 节。

### 2. 检查与听审

```bash
PYTHONPATH=packages/production/src python3 -m tongxing_production.source.whisperx_timeline \
  --out <layer1-whisperx> --check
open <layer1-whisperx>/timeline-review.html
```

听审页列出**全部单元**，每句一段原声，**正好**从新时间轴的句首切到句尾，没有前后垫音（v1 的片段取新旧两条时间轴的并集再前垫 0.4 秒、后垫 0.8 秒，边界对不对听不出来）。每张卡片显示上一句结尾和下一句开头的词，听：

- 开头有没有带上一句的尾音（句首太早）、第一个词有没有被切掉一点（句首太晚）；
- 结尾最后一个词有没有被切掉（句尾太早）、有没有带下一句的开头（句尾太晚）。

卡片的先后：**必听**在最前（交界重叠已取中点、有词超过 `--flag-word-seconds`、整句超过 30 秒），然后是句首或句尾词对齐分数低于 `--flag-edge-score`（默认 0.4，未校准，只排序）、比父时间轴移动超过 0.25 秒的句子，再后是两段对齐交界的句子，其余在最后。每句选「对」或具体问题（开头带了上一句／开头被切／结尾被切／结尾带了下一句／其他）；页面记录每段以 1 倍速实际播放了多少（播放覆盖到 80% 才算听过，快放和拖动跳过的部分不算），判断存在浏览器里，刷新不丢。听完点「导出」，得到 `timeline-listening.json`。CSV 给出全部单元的时间、位移、边界停顿和分数。

### 3. 批准（2026-11-08 已执行）

只有用户亲口确认听审通过、并交来听审页导出的文件后才运行；11-08 候选已于 **2026-11-27 21:59 PST** 按 v1 批准，下面是 v3 的命令（`--anchor-manifest` 模式的候选用同一条命令，写的是 `anchor-manifest.approved.json`，拒绝条件相同）：

```bash
PYTHONPATH=packages/production/src python3 -m tongxing_production.source.whisperx_timeline \
  --out <layer1-whisperx> \
  --approve "<reviewer>" --approved-at "<ISO-8601 with timezone>" \
  --review-file <浏览器下载的 timeline-listening.json>
```

`--review-file` 缺省是 `<layer1-whisperx>/timeline-listening.json`。批准会拒绝：任何一句判了问题（`listening_found_problems`）、必听句没听完（`listening_required_units_not_heard`）、听过并判「对」的句子少于候选要求的 `--min-listened-units`（默认 20，生成候选时写进收据，`listening_too_few_units`）、文件不是这份候选的（`listening_file_for_another_candidate`）。判了问题的时间轴不能批准：改参数重出候选，或回滚到父时间轴。

它写 `english-source.approved.json` 和 `timeline-approval-receipt.json`，不改写候选包。批准语义是**timing-only revision**：英文文本和批准窗口继承父包；`wordAlignment` 是新的人工结论；`sourceIdentity`/`transcriptCompleteness`/`sentenceAndPauseBoundaries` 继承父包批准并在收据里注明。批准收据的 `reviewFileSha256` 绑定 `timeline-listening.json`，`listening` 记下真正听过并判「对」的单元（`heardUnitIds`）、必听单元、听过的秒数和 `mode`（全部听完为 `all_units`，否则 `sampled`），`wordAlignmentBasis` 写明「听了 N 句中的 M 句，其余没有逐句听」；`reviewedSourceUnitIds` 仍是全部单元，它是继承父包的英文文本覆盖，不是听审覆盖。事后改写这个文件会使收据失效，`--check` 会报 `listening_file_sha`。

### 4. 开工（默认自动选批准包）

```bash
python3 experiments/sentence-first-agent/sfa.py start \
  --run <run> --locale zh-Hans \
  --english-package <layer1>/english-source.json \
  --units <LO:HI> --title "<title>" --sync --publish
```

传父 `--english-package` 时，`sfa.py start` 自动选同一期目录下的 `layer1-whisperx/english-source.approved.json`（默认 sibling；也兼容 `<layer1>/layer1-whisperx/`）；`--anchor`、`--media`、`--window-start`、`--english-package` 由批准包填。`--units` 仍按批准的锚点单元范围给。没有批准包会报错并给生成命令，不会静默用父时间轴。

显式 `--timeline-package` 仍可用于不同目录；显式 `--anchor`/`--media`/`--window-start` 与包冲突会报错。回滚用 `--allow-parent-timeline`。

## 失效与回滚

- **新 Layer 1 身份**：时间轴变化会使所有 locale 的下游失效；必须按新 run 重建 L2/L3，不能把新时间写回旧包。旧 run 的父包和旧媒体不受影响。
- **回滚（单次 run）**：加 `--allow-parent-timeline`；若同时给父 `--english-package`，`sfa.py` 会从父包填 anchor/media/window。继续用父 `whisper-1` 时间轴；或删除 `layer1-whisperx/`（它在忽略目录，未进 Git）。回滚只影响本次 run，不改变默认。
- **不要**把候选包（`translationEligible=false`）拿去翻译或发布；`sfa.py` 和发布 gate 会拒绝。
- **不要**在没有听审的情况下运行 `--approve`，也不要手写 `timeline-listening.json`；批准收据绑定它的哈希，事后改写会使收据失效。

## 批准记录

| 项 | 值 |
|---|---|
| 批准人 | Jony（chat，2026-11-27 21:59 PST） |
| 批准时间 | `2026-11-28T05:59:19+00:00` |
| 批准包 | `english-source.approved.json`，SHA-256 `b51086be4e4cb5a56ccbe1342f5b6eb4099cbbdbf4c8f4df3449bdcc515ca879` |
| 批准收据 | `timeline-approval-receipt.json`，SHA-256 `c00ec9e15c00817a78f647077ed74c0befc0ca8608840ddfaacfd4304e9dfed4` |
| 绑定 | 候选 receipt `d4f3faac…`、anchor manifest `1fccaa1b…`、whisperx words `b41c2d61…`、听审 CSV `ae501cce…` |
| 语义 | timing-only revision；文本/窗口继承父批准；`wordAlignment` 是新的人工结论 |
| 未改变 | 没有改父包、没有发布、没有改默认值、没有跑 L2/L3 |

## 2026-11-28 首次真实生产测试清单

明天用新一期真实素材按下面顺序跑；任何一步失败先停下修，不带失败进下一步。

1. **父 Layer 1 英文包**：按原周更流程完成英文文本、窗口和人工批准，得到 `<layer1>/english-source.json`；确认 `translationEligible=true`、`review.humanApproval=true`。
2. **生成 WhisperX 候选**：
   ```bash
   WHISPERX_PYTHON=<isolated-python-3.11-with-whisperx-3.8.6> \
   PYTHONPATH=packages/production/src python3 -m tongxing_production.source.whisperx_timeline \
     --english-source <layer1>/english-source.json --out <layer1-whisperx>
   ```
   看输出：`units`/`words` 与父包一致、`chunk_exact` 全成功、0 结构问题。非 0 退出或分块回退即停。
3. **结构与听审**：
   ```bash
   PYTHONPATH=packages/production/src python3 -m tongxing_production.source.whisperx_timeline \
     --out <layer1-whisperx> --check
   open <layer1-whisperx>/timeline-review.html
   ```
   用户在听审页听完必听句和足够多的句子、点「导出」后，用 `--approve --review-file <timeline-listening.json>` 批准；批准命令写入 `english-source.approved.json` 和收据。未经听审不批准，判了问题的不批准。
4. **开工 plan**：
   ```bash
   python3 experiments/sentence-first-agent/sfa.py start \
     --run <run> --locale zh-Hans --english-package <layer1>/english-source.json \
     --units <LO:HI> --title "<title>" --sync --publish --plan
   ```
   计划里应有 `timelineSource: default_sibling` 和 `timelinePackage` 指向批准包；`windowStart` 来自批准窗口。plan 通过才正式 start。
5. **正式 start**：去掉 `--plan`。检查 `setup.json` 的 `inputs.timelinePackage`、`timelineSource`、`timelineMargins`，以及 `sentences`/`clipSeconds` 与批准包一致。preflight 必须 pass。
6. **L2/L3**：按周更继续翻译、复核、TTS；所有 locale 都以新 anchor 为准，旧 run 不复用。
7. **发布前**：`sfa_publish.py` 仍要求英文包 `status=ready_for_translation`、`translationEligible=true`、`review.humanApproval=true`、四项 checks approved；发布 gate 和 smoke 按原流程。
8. **回滚**：如果时间轴有问题，停在下游之前，用父包重开：
   ```bash
   python3 experiments/sentence-first-agent/sfa.py start \
     --run <run> --locale zh-Hans --english-package <layer1>/english-source.json \
     --allow-parent-timeline --units <LO:HI> --title "<title>" --sync --publish
   ```
   给了父 `--english-package` 时会从父包填 anchor/media/window；也可显式给 `--anchor`/`--media`/`--window-start`。不要手改批准收据或听审 CSV。

测试完成后把模型/适配器哈希、`chunk_exact` 结果、单元位移、`setup.json`、发布 gate 结果写进运行报告，并更新本页状态。

## 还剩什么

1. **2026-11-28 首次真实生产测试**：按上面清单跑一期；这是默认切换后的第一次真实运行。
2. 测试通过后保持默认；若失败，按回滚步骤回父时间轴，并记录失败阶段与原因。
3. 连续两期人工听审和真实周更通过后，才把默认写进更广的生产文档/其他形态；当前默认范围是逐句优先生产路线。

## 相关

- [A/B 实验与 MFA 精度证据](../experiments/whisperx-timeline-ab/README.zh.md)
- [A/B 运行报告](reports/runs/20261127-whisperx-timeline-ab/INDEX.md)
- [生产候选运行报告](reports/runs/20261127-whisperx-timeline-production/INDEX.md)
- [逐句优先生产路线](sentence-first-agent-production.zh.md)
- [逐句优先 runbook](../experiments/sentence-first-agent/AGENTS.md)
- [四层合同](multilingual-production-interfaces.zh.md)

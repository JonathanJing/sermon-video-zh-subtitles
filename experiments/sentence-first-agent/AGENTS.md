# 逐句优先、代理直做的配音

> **2026-10-28：回转写（ASR）不再是本线的流程或可审条件。** `spark_queue.py` 默认只排 TTS，`spark_run.sh` 默认 `--steps tts`；`finish_run.py` 的 `asr.jsonl` 只作历史可选阅读。人工整轨听审是唯一的音频结论，`asr-triage` 不再作为「可审」的前置。下文涉及 ASR 分诊的段落保留为历史说明。

这条线不走正式流水线和哈希绑定校验，所有工作在代理会话里直接完成：英文按句拆开，代理逐句翻译与复核，本机（14 英寸 M5 Max）用讲员自己的声音逐句配音，合并成整轨，经用户人工审核后可以发布成正式页面。单讲员证道和双人播客都按本文走，每周重复使用。路线的完整说明（何时用、检查、用时与花费、限制）见[路线文档](../../docs/sentence-first-agent-production.zh.md)，路径设计见[逐句优先设计](../../docs/design/sentence-first-dubbing-path.zh.md)；正式四层的双人播客另见[双人播客制作规范](../../docs/podcast-dual-speaker-production.zh.md)。

读完本文即可开工；2026-11-21 起配音在本机跑，不需要 Spark；只有显式回退到 Spark 时才读 `dgx-spark-connect` skill。不需要读 controller、speech job 或豁免的文档。

## 边界

1. 产物只写在忽略的 `artifacts/sentence-first-agent/<run>/`。原声切片是讲员原声，不出这个目录，不进 Git。
2. 可以只读正式生产已有的产物（批准窗口、锚点清单、说话人区分与标签映射、已人工批准的译文），不写入正式生产的目录。
3. 审核页上的提交算正式结论（用户 2026-11-25 决定），对已接到驱动器的步骤生效：周六自动周更是开工确认、英文表批准、每种语言的整轨听审、发布授权和发布后确认（[周六自动开工](../../docs/weekly-auto-production.zh.md)）；播客的讲员确认经 `tools/ops/sfa_review.py` 接到同一页面与收据合同（2026-12-01）。播客的英文表、整轨和发布授权仍在对话里给结论。自动流程里，发布授权页上的授权就是它列出的那几次部署的授权（用户 2026-11-26 决定）；不走自动流程的发布、页面没有列出的部署，以及研读手册、统计目录、海报的上线，仍在对话里授权。译文、配音、字幕在用户人工审核前都是机器产物。只有用户亲自听完整轨、审过译文，并要求发布时，才按[发布](#10-发布到正式页面)以 `human_reviewed` 发布；每一次正式部署都要用户授权（在对话里，或在自动流程的发布授权页上）。收据先于上线：第 10 步 `assets` 之前审核收据必须已是最终结论；发布包绑定过的收据文件不再改写，改结论就另存新版本并把新哈希记进 `run.md`（2026-10-24 重建版在听审前 84 分钟就以 `human_reviewed` 上线，随后收据被覆盖、原件无副本，绑定链断了）。
4. 讲员声音只用 Registry 里已授权配音用途、且有本语言能力的 checkpoint；不下载、不换别人的声音。
5. 同一页面还有别的代理在动（海报、统计目录、网页热修、重建）时，开工前在 `run.md` 登记对方的任务与预计时间，发布前再核对一次。2026-10-24 统计目录同步与官方录音重建并行，目录绑定的音频哈希上线 50 分钟就失效，又丢了约一个半小时的收听上报。

其余（分句微调、提示词、重跑、改字）由代理自行决定，写进 `run.md`。

## 脚本

都在本目录，每个 `--help` 可看参数。本机脚本只用标准库和 `ffmpeg`；Spark 上的脚本在固定镜像里跑。

| 脚本 | 在哪跑 | 做什么 |
|---|---|---|
| `l1_transcribe.py`、`l1_anchor.py`、`l1_review_rows.py`、`l1_english_source.py` | 本机 | 单讲员证道的 Layer 1：`gpt-transcribe` 文本遍（付费，可续跑；周六路线在本地 Cohere 词界切块）、以这份文本为底强制对齐后按词时间拆句（2026-12-08 起；`l1_anchor.py base`／`build`，旧的识别文本为底路线仍可选）、标出与另一遍识别不一致的句子和边界可疑的句子、改字后重新对齐、准备英文审核页的数据、在英文表有人工结论后生成英文来源包与收据。由 `tools/ops/weekly_auto.py` 调用，也可以单独运行；2026-11-25 之前这些脚本只存在于各期的运行目录里 |
| `opus_tasks.py`、`established-terms.json` | 本机 | Claude Code CLI（Opus）的五种有界任务：本篇用词约定、逐句翻译派发、独立审计（`--apply` 把意见写进 `review.json`）、同步改写（先口语化、再精简）、听审退回句子的改写（`repair`：照听审人写的改，或只重配）。脚本自己检查产出，不合格的重发一次。用词约定必须沿用 `established-terms.json` 里已发布页面用过的写法。2026-11-25 之前翻译和审计的派发脚本只存在于各期的运行目录里，本篇术语写死在提示词中 |
| `prepare_clip.py` | 本机 | 从锚点清单裁音频：clip.wav、clip.json、words.json、sentences.jsonl、原声切片、run.md 表头 |
| `split_sentences.py`、`slice_sentences.py` | 本机 | 没有锚点清单时拆句、切原声；`slice_sentences.py` 默认在内存一次切完（`--method wave`，890 句约 0.2 s），不是 PCM16 mono 时才用 `--method ffmpeg` |
| `assign_speakers.py` | 本机 | 按说话人区分结果给每句定讲员；映射已有时用它。归属决定抽在 `attribute_rows`，与 `speaker_route.py` 共用 |
| `speaker_route.py` | 本机 | 二人以上：测每个匿名标签的中位基频，按已知讲员锚点匹配，用 `--label-id` 做人的决定；拒绝在还有标签未定人时继续；写 `speaker-route.json`（`sentence-first-speaker-route-v1`，含标签、基频、逐句归属、待确认队列与输入哈希） |
| `train_speaker_voice.py` | 本机 | 新讲员 SFT：大写入落在 `--stage-root` 本地盘，只把选定 checkpoint 搬到证据目录；对上游训练器做三处唯一匹配替换（sdpa / float32 / 无 mixed precision）并注入种子；写 `speaker-voice-training-report-v1` |
| `run_paths.py` | 本机 | run 目录解析的唯一实现：名字、仓库相对路径、绝对路径；越界拒绝。`sfa.py` 与 `prepare_clip.py` 都走它 |
| `translate_parts.py` | 本机 | 把句表拆成几份交给并行翻译子代理（`split`），再按句序合并、检查（`merge`） |
| `deepseek_translate.py`、`coherence_core.py` | 本机 | DeepSeek 逐窗口连贯翻译（zh-Hans/ko/es），产物写 `coherence-<tag>/`，只读 run 的 sentences/slices |
| `deepseek_status.py` | 本机 | 读 `state-<label>.json`/`events.jsonl`，显示 DeepSeek 阶段的进度、调用数、失败与逐次延迟（`--watch` 刷新，`--label` 选阶段） |
| `state_check.py` | 本机 | 从 `events.jsonl`+`done.jsonl` 重算状态并比对；`--all` 查全部阶段、`--units` 报句级覆盖与失败句、`--missing` 列未覆盖句子、`--record` 写 `state-check.json`、`--write` 按事件流修复；不一致退出码 1 |
| `run_status.py` | 本机 | 观察整条 run：`register`/`mark`/`wrap`/`handoff`/`resume`/`rebuild`/`status`/`production`/`check`/`notify`；写 `status/` 与 `.status-index.json`，只读派生、不改变门禁 |
| `audit_deepseek.py`、`coherence_check.py`、`spoken_forms.py` | 本机 | 独立审计与 issue-bound 门（`--locale` 三语）、连贯性检查、数字读法与 TTS 专用读法（`spoken_forms.py --run --locale`） |
| `lag_loop.py` | 本机 | 落后回环（同步 run 必跑）：读 `schedule.json` → 按 dub−source 精简推后句 → 重建 speech → 清 tts → `--local` 在本机重配该语 → `finish_run`，最多 `--iterations` 轮；`--require-clean` 把闸门变成退出码，`--check-only` 只判不配；`--remote/--session` 回到 Spark 队列 |
| `l1_cohere.py` | 本机 | 周六自动流程的默认首轮词时间：调独立 runtime 跑 `tools/ops/cohere_asr_runtime.py`，写 `raw-cohere.json`（`text`/`words`/`segments`）和 `words.json`，供 `l1_anchor.py build` 使用；替代付费 whisper-1 timing 遍；`transcription.timelineBackend=whisperx/whisper-1` 时走旧路径 |
| `l1_scripture.py` | 本机 | 读经识别与按节对齐：`anchor-manifest.json`（+ `--passage`，可跨章、可用标题表的写法如 `启 19:11–21:8`）→ `scripture.json`（机器证据，英文与时间轴不变）；设计见 [Layer 1 经文识别与按节对齐](../../docs/design/l1-scripture-alignment.zh.md)；周六流程在 `l1.scripture` 调用它，经文段默认取标题表、开工确认页可改 |
| `l2_scripture.py` | 本机 | 英文审核确认过的整节引用按固定版本逐字替换（zh-Hans 用 CUV；ko/es 用 `scripts/scripture_editions.py` 登记的 NKRV-1998 / RVR60-1960，2026-11-29 起按 `config/scripture-edition-use.json` 的授权启用（版本文件要在 `artifacts/scripture-downloads/`））；`--review-out` 写进 `review.json` 的修订，在 `build_speech.py` 之前跑 |
| `build_speech.py` | 本机 | 套用复核修订和口播读法，写 speech.jsonl |
| `spark_queue.py` | 本机（Spark 回退） | 把所有语言、所有讲员的配音排成一条 Spark 任务队列（2026-10-28 起不再排回转写）；本机路径不需要它 |
| `spark_session_job.py` | 本机（Spark 回退） | 在 Spark 独占会话里把一步登记成任务并等它结束（spark_queue 调用它） |
| `spark_run.sh` | Spark（可选回退） | 一个语言、一位讲员的逐句 TTS（batch 1；`--steps asr` 仅保留为历史诊断），可续跑；每步开工前按宿主 `MemAvailable` 做预算准入，容器带 `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` |
| `tts_sentences.py`、`asr_check.py transcribe` | 本机（mbp14）或 Spark 容器内 | 本线正式配音渲染器：本机由 §6 直接调用（`--device mps --dtype float32 --batch-size 8`），Spark 由 `spark_run.sh` 调用；每批后释放设备缓存，起跑前做宿主内存准入（MPS 默认 15 GiB 才加载模型）；`tts-log.jsonl` 每行记 `memAvailableBytes` 与 `mpsAllocatedBytes`／`cudaReservedBytes` |
| `render_lock.py` | 本机 | 全局单路锁（`artifacts/.tts-render.lock`）：`tts_sentences.py` 起跑前取锁，另一路在跑就直接退出，`--allow-concurrent` 只给组件测试用 |
| `trim_tts_silence.py` | 本机 | 同步 run 合并前先裁句首句尾静音（峰值 2%、句首留 20 ms、句尾留 50 ms）；原 WAV 备份 `tts-raw-before-trim/`，报告 `tts-silence-trim.json`；`finish_run.py` 默认调用，`--no-trim-silence` 关闭 |
| `finish_run.py` | 本机 | 合并、混回视频、出手机预览，打印落后摘要；先调 `trim_tts_silence.py`，`--remote` 只在 Spark 回退时拉回 `tts/`；有历史 `asr.jsonl` 时附带回转写打分与摘要（可选） |
| `merge_track.py`、`asr_check.py score` | 本机 | 有历史 `asr.jsonl` 时由 finish_run.py 调用；默认不生成 |
| `review_sheets.py` | 本机 | 每种语言一张人工审核表（CSV），标出要重点听的句子 |
| `sfa_publish.py` | 本机 | 页面发布单一驱动（`DEV-SF-004`）：读 `pages/<pageId>.json`；`validate`/`preflight`/`check-title`/`publish-check` 门禁与 assets→baseline→stage1→publish→verify→stage2→publish→readback→english-reference |
| `tools/ops/build_alignment_sidecar.py` | 本机 | 从 Hosting 快照 + 三语索引生成现场对齐 sidecar（release 用文件字节哈希、窗口与 content 一致、`indexUrl` 按 sha 前 16 位）；默认 dry-run，`--write` 落盘 |
| `tools/ops/reseal_snapshot.py` | 本机 | 目录重绑或新增文件后重算 `seal-report.json` 的目录哈希与文件清单，否则 guarded publisher 会以 `Baseline catalog differs`／`incomplete` 拒发 |
| `tools/ops/sfa_publish_gate.py` | 本机 | 发布前/后完整性门禁（`sentence-first-publish-gate-v1`）：目录↔release↔资产、英文对照、对齐 sidecar/指纹/窗口、手册条目、页面标题渲染；任一必检失败退出码 1。规则见[发布门禁](../../docs/sentence-first-agent-publish-gate.zh.md) |
| `tools/ops/notify.py` | 本机 | Bark 与邮件传输（P2）：`test-push` / `send`；keychain 服务 `org.sermonvideo.production-progress`，group `sermon-production`；非 passive 的通知在配置了 `gmail-user`／`gmail-app` 时同时发邮件；不进任何门禁 |
| `tools/ops/weekly_auto.py`、`tools/ops/review_gate_server.py` | 生产机 | 周六自动开工的驱动和接收审核页决定的本机服务：从 Drive 触发文件做到三种语言的整轨听审（含听审退回后的改句重配），再经发布授权页做本文第 10 步的两次部署和发布门禁（`tools/ops/weekly_auto_publish.py`；英文对照和现场对齐并进第二次部署）。研读手册条目、统计目录和学习内容仍按本文手工做；海报可以由同一个驱动在页面上线后自动做到海报审核页（`automation.poster`，2026-11-26 起打开），批准后上传。安装、规则和限制见[周六自动开工](../../docs/weekly-auto-production.zh.md) |
| `tools/ops/production_notices.py` | 本机 | 全流程通知清单：每个状态的级别、渠道、链接和措辞；`list` 看全表，`preview`／`send` 生成或发送一条。规则见[人工审核页与通知](../../docs/design/review-gates-and-notifications.zh.md) |
| `publish_podcast_page.py` | 本机 | 旧版按页复制驱动；未迁移页面与特殊修复路径（撤回、alignment、fix-content）仍可用 |
| `build_study.py` | 本机 | 生成大纲与默想的 `sermon-study-artifact-v1`、审核收据、元数据/窗口批准与四产品清单 |
| `publish_study.py` | 本机 | 把大纲与默想以 release v3 发布：页面学习段、`/study/<pageId>/<locale>/`、三语 release 与目录 |
| `srt_normalize.py` | 本机 | 没有锚点清单时从滚动 SRT 建句表；去重、内插、清洗已核实名称、强制单调不重叠，写验证报告 |
| `preflight.py` | 本机 | 开工/发布前检查 run、`speakerId→speakerKey`、Registry 用途/能力、英文包证据路径、Spark（`--spark-session` 才查）、Firebase；`--stage setup` 是开工子集（只要 clip.json/sentences.jsonl） |
| `sfa.py` | 本机 | 开工默认路径：环境检查 → 裁切拆句 → 讲员分配 → 三语分发 → `preflight --stage setup`；回执 `setup.json` |
| `review_player.py` | 本机 | 逐句听审 HTML：按句播放、标记、跳转、逐句结论导出 |
| `repair_sentence.py` | 本机 | 按 `tts/tts-batches.jsonl` 重配一句所在的 batch 窗口；`--local`（默认路径）在本机重配，`--remote/--session` 回退到 Spark；`--single` 用 batch 1 |
| `tts_pool.py` | Spark 容器内（可选回退） | 同语言两讲员共用 N 个模型副本（8 → 4+4），每副本 batch 8 |
| `consistency_check.py` | 本机 | 合并后检查称呼、术语、数字一致性 |
| `asr_triage.py` | 本机 | 把 ASR 差异分成同音/数字/变体与内容差异 |
| `runlog.py` | 本机 | journal/outcome/timings 包装；导出器自动读 |

### Layer 1 时间轴（WhisperX，2026-11-27 起默认）

逐句优先新 run 的默认时间轴是已批准的 WhisperX 包。`sfa.py start` 传父 `--english-package` 时自动选同一期目录下的 `layer1-whisperx/english-source.approved.json`（也兼容 `<layer1>/layer1-whisperx/`）；没有批准包就 fail closed，不会静默用父 `whisper-1` 时间轴。`--allow-parent-timeline` 是明确的回滚/旧路径；`--timeline-package` 可显式指定批准包。周六的 Drive 自动流程也已在英文表审核前加入 `l1.whisperx`，见[周六自动开工](../../docs/weekly-auto-production.zh.md)。

2026-11-08 的候选已由用户在 **2026-11-27 21:59 PST** 批准：批准包 `artifacts/sentence-first-agent/20261108-sermon-source/layer1-whisperx/english-source.approved.json`（SHA-256 `b51086be…`），收据 `timeline-approval-receipt.json`（`c00ec9e1…`）。这期批准只覆盖这一期；其他期次必须逐期生成、听审、批准，不能复用。

不换文本、只换词级时间轴时，按[WhisperX Layer 1 时间轴生产手册](../../docs/whisperx-layer1-timeline-production.zh.md)执行。**2026-12-07 起生产者的 `--aligner` 默认是 `cohere`**，复现本节这条 WhisperX 链路必须显式加 `--aligner whisperx`；新一期默认用 Cohere，见[三层解耦](../../docs/layer1-three-layer-decoupling.zh.md)与[播客规范](../../docs/podcast-dual-speaker-production.zh.md)第 7 节。

```bash
# 1. 生成候选（独立 runtime；不要装进生产 .venv）
WHISPERX_PYTHON=<isolated-python-3.11-with-whisperx-3.8.6> \
PYTHONPATH=packages/production/src python3 -m tongxing_production.source.whisperx_timeline \
  --aligner whisperx \
  --english-source <layer1>/english-source.json --out <layer1-whisperx>

# 2. 结构检查 + 听审页
PYTHONPATH=packages/production/src python3 -m tongxing_production.source.whisperx_timeline \
  --out <layer1-whisperx> --check
open <layer1-whisperx>/timeline-review.html

# 3. 用户在听审页听完、点「导出」后才批准；机器检查不是人工批准
PYTHONPATH=packages/production/src python3 -m tongxing_production.source.whisperx_timeline \
  --out <layer1-whisperx> --approve "<reviewer>" --approved-at "<带时区 ISO-8601>" \
  --review-file <浏览器下载的 timeline-listening.json>

# 4. 默认自动选同目录批准包；先看 plan，再正式开工
python3 experiments/sentence-first-agent/sfa.py start --run <run> --locale zh-Hans \
  --english-package <layer1>/english-source.json \
  --units <LO:HI> --title "<title>" --sync --publish --plan
python3 experiments/sentence-first-agent/sfa.py start --run <run> --locale zh-Hans \
  --english-package <layer1>/english-source.json \
  --units <LO:HI> --title "<title>" --sync --publish
```

规则：

- 默认路径：`sfa.py start --english-package <parent>` 自动选同一期目录的 `layer1-whisperx/english-source.approved.json`（也兼容 `<parent>/layer1-whisperx/`）；plan 里 `timelineSource=default_sibling`。
- 没有批准包时 fail closed；自动选中前核对批准包 `evidence` 是否绑定当前父包 SHA-256。`--allow-parent-timeline` 才回父 `whisper-1` 时间轴，不要用它绕过批准。
- 候选包固定 `translationEligible=false`、`review.humanApproval=false`；`sfa.py start --timeline-package` 会拒绝并报 `not translation-eligible`。
- 对齐窗口（2026-12-08 起，`<aligner>-timeline-v3`，Cohere 与 WhisperX、包模式与 `--anchor-manifest` 模式相同）：每块连同前后各一个相邻单元一起对齐、只保留本块的时间，单元边界不再被父时间轴钉住；两块交界的小重叠取中点并列为必听，大重叠失败。12-07 用 v2 生成、未批准的候选要用 v3 重新生成才有新听审页。
- 听审页列出全部单元，每句原声正好按新边界切（不垫音），按必听→分数低/移动大→分块交界的顺序排；页面记录逐句判断和实际播放覆盖，导出 `timeline-listening.json`。
- 批准包四项 `checks=approved`：`sourceIdentity`／`transcriptCompleteness`／`sentenceAndPauseBoundaries` 继承父包批准，`wordAlignment` 是听审后的新人工结论；`--approve` 只接受导出的 `timeline-listening.json`，有问题句、必听句没听完或听过的句子少于 `--min-listened-units`（默认 20）都拒绝；收据的 `listening.heardUnitIds` 只写真正听过的句子，`reviewFileSha256` 绑定这个文件，事后改写会使收据失效。
- `--timeline-package` 自动填 `--anchor`、`--media`、`--window-start`、`--english-package`，并把 `--margin-before/--margin-after` 夹到批准窗口内；不要再手填与包冲突的 anchor/window。
- 开工 preflight 必须带批准包：`preflight.py --stage setup --english-package <approved>` 要 pass；发布阶段 `sfa_publish.py` 仍要求 `status=ready_for_translation`、`translationEligible=true`、`review.humanApproval=true` 和四项 checks approved。
- 时间轴变化就是新的 Layer 1 身份：所有 locale 的下游失效，按新 run 重做 L2/L3；旧 run、旧包不迁移，也不要用新时间改旧字幕。
- 回滚：加 `--allow-parent-timeline`；给了父 `--english-package` 时会从父包填 anchor/media/window，继续用父 `whisper-1` 时间轴。`layer1-whisperx/` 在忽略目录，可保留或删除。
- 运行时：独立 Python 3.11 + `whisperx==3.8.6` + torch 2.8；模型缓存约 3.3 GB。生产 `.venv` 不安装 torch。
- 默认生产路径尚未切换；第一期真实周更完成后才讨论默认值。

## 目录

```text
artifacts/sentence-first-agent/<run>/
  run.md              工作日志：来源、决定、改动、用户结论
  status/             进度事件、派生快照与通知去重账本（run_status.py；忽略 Git、不公开）
  clip.json           媒体路径、媒体起止、单元范围
  clip.wav            音频，16 kHz 单声道
  words.json          词级时间，相对 clip.wav
  sentences.jsonl     每句一行：id, english, start, end, pauseAfter, words, sourceUnitId（双人另有 speakerId）
  speakers.json       双人：讲员分配与一致度低的句子
  slices/             每句原声切片；slices.json 记 budgetSeconds
  translate/          并行翻译的 input-<k>.jsonl 与 output-<k>.jsonl
  translations.jsonl  每句一行：id, locale, target, reviewNote
  review.json         复核修订、备注、口播读法、讲员声音
  speech.jsonl        每句一行：id, spokenText, language, speaker, hint, budgetSeconds, estimatedSeconds
  tts/                每句配音；tts-log.jsonl 记时长和墙钟，tts-batches.jsonl 记每个批窗口的 ids/seed
  asr.jsonl           历史回转写记录（默认不生成）；asr-report.json 是历史打分结果，非可审条件
  track.wav           合并音轨；schedule.json 记每句计划起点、实际起点、落后
  dub.mp4             视频 + 配音；dub-preview-640.mp4 是手机预览
```

每种语言一个 run 目录。第一种语言裁音频，其余语言用 `--share-from`／`--clip-from` 指向它，不重新裁。**其余语言的 run 目录要先手抄三样**：`clip.json`、`sentences.jsonl`、`slices/`（2026-10-30 实测：`--share-from` 只补 `sentences.jsonl` 和 `slices/slices.json`，`--clip-from` 只给 `finish_run.py` 读媒体路径）。

## 每周步骤

命令里的 `$EXP` 指 `experiments/sentence-first-agent`，`$RUN` 指本语言的 run 目录，`SPARK` 指 `achillesjing@192.168.1.152`。本机命令里的 `python3` 建议换成 §0.5 的锁定环境 `.venv-sfa/bin/python`；用系统 `python3` 时至少带 `PYTHONPATH="packages/production/src:."`。

### 0.5 环境预检（本机，开工前几分钟）

这些检查由 §2 的 `sfa.py start` 一次执行：默认查脚本、ffmpeg/ffprobe 与 run 路径；`--check-git` 才 fetch 并报落后 `origin/main`，`--check-package`（或 `--publish`）才验 `tongxing_production` 导入，`--spark-session`（只有 Spark 回退时才用）与 `--firebase`/`--publish` 分别查 Spark 会话与 ADC。单独跑脚本或命令报错时按下面各项手工排查：

1. 确认代码与脚本齐：`git fetch origin`，`git rev-list --left-right --count origin/main...HEAD`。落后很多时（2026-10-23：落后 2759 个提交，实验目录缺 11 个脚本），在 `artifacts/worktrees/sfa-main` 建 origin/main worktree，不要改当前分支。
2. 确认环境与导入：推荐 `tools/ops/bootstrap_sentence_first_env.sh` 建 `.venv-sfa`（uv + 锁定 `requirements-sfa.lock`，不做 editable 安装），本机脚本用 `PYTHONPATH="packages/production/src:." .venv-sfa/bin/python ...`；`--check` 会打印并校验 `tongxing_production` 的路径在 checkout 内。主 checkout 的 `.venv` 是 editable 安装（指向旧包），只作兜底；用 worktree 时务必用 `PYTHONPATH` 把当前 checkout 放最前。
3. 确认 run 目录位置：`slices/slices.json` 存仓库相对路径（`artifacts/sentence-first-agent/<run>/slices/...`），所以 run 放在主 checkout 的 `artifacts/sentence-first-agent/`，所有本机步骤从仓库根运行；不要放 worktree。
4. 要发布时确认 Firebase 与 ADC：`XDG_CONFIG_HOME=<可写 configstore 副本> firebase login:list` 和 ADC token 各一次；沙箱下 `~/.config/configstore` 不可写会让 firebase 报 “credentials no longer valid”。
5. 确认配音机（mbp14）运行时与 checkpoint 存在（§1）。**本机内存是硬约束**：单副本 batch 8 要 free+inactive+speculative ≥ 15 GiB 才加载模型（2026-11-21 实测冷首窗峰值 15.6 GiB、13.7 GiB 起跑也能完成），`tts_sentences.py` 默认按设备取 15 GiB，不够就带着数字退出；开工前退出 Chrome 等重活，36 GiB 机身只允许一路。Spark 回退时另按会话预算（24 GiB 保留 + 每副本 9 GiB，8 副本 96 GiB），判断预算要在 `begin` 之后做（2026-10-30 实测带 llama-server 时 `inspect` 只看到 76 GiB 可用）。
6. 确认发布与翻译的 CLI：`firebase --version`（发布用 `firebase deploy`；没有就 `npm i -g firebase-tools@15.29.0`）并 `firebase login:list`；`claude --version` 与 `claude auth status`（翻译用 Claude Code CLI；没有就 `npm i -g @anthropic-ai/claude-code@2.1.325`，再 `claude auth login`）。OpenAI 转录用 `--environment prod` 的启动器；`--check` 只验本地配置，模型可见性另用 models 列表确认 `gpt-transcribe`（还跑 timing 遍时加 `whisper-1`）。
7. 确认 Synology 镜像没有漏点目录：`firebase/dev/public/.well-known/apple-app-site-association` 与 `firebase/production-overlay/public/.well-known/apple-app-site-association` 必须在；缺了就从锁定 checkout 复制（Synology 不落点目录），否则 baseline 的规范 AASA 覆盖会静默缺失。
8. **仅 Spark 回退时**：Spark 上未登记的容器或服务会挡住独占会话：`h3image` 容器与 `h3-image-studio.service` 要在 `begin` 前停；`begin`/`resume-begin` 停 `spark-api`/`llama-server` 后单元可能是 `failed`（OOM-kill），用 `systemctl --user reset-failed <unit>` → `reconcile` → `resume-begin` 继续，不要新开 session。
9. 锚点单元 0 从 0.0 开始时，`prepare_clip.py` 默认 `--margin-before 1.0` 会报 “clip would start before the media”；显式传 `--margin-before 0 --margin-after 8`。

### 0 开工前向用户问清

写进第一个 run 的 `run.md`：

1. **目标语言和讲员。** 逐一查每位讲员在每种语言的 Registry 授权与能力；缺一项的讲员不能配，先告诉用户。
2. **跟不跟视频同步。** 不同步：独立音轨，自然语速，不精简。要同步：第 5 步按 `budgetSeconds` 精简口播稿，并请用户认可精简后的稿子（对谈通常要删约四分之一）。
3. **发不发正式页面。** 要发就是 `human_reviewed`：用户要听完每条整轨（时长约为原片的 1.25–1.3 倍）并审译文，先把这个工作量告诉用户。页面标题、类别小标题、讲员栏一起问；标题先查[标题表](../../docs/series-sermon-titles.zh.md)，英文标题与来源一致就直接用表中三语标题和「系列名 · 本篇标题」格式，不另造译名。发布 preflight 会读页面配置的 `titleCheck` 自动核对：`mode: table` 按表中三语标题加 `meta.<locale>.series` 前缀比对；已发布页面用 `mode: published` 冻结 `publishedTitles`，偏离标题表的新页面用 `mode: approved_exception` 并写 `reason` 与 `approvedBy`（2026-10-24 两版都用了与表不同的韩、西标题和「讲题 · 经文」格式，海报为此多返工一次）。发布的页面都带英文对照（字幕和全文下的英文），不需要问；先确认正式 Layer 1 的英文来源包已经人工批准，没批准就先补英文审核，否则第 10 步的英文对照会被拒。

**冻结决策（开跑前一次问清，写进第一个 `run.md` 的「冻结决策」表）。** 中途改任何一项都记为变更，不混进返工。逐句线的冻结表：

| 决策 | 取值 | 谁定 |
|---|---|---|
| 形态 | 整期 / 10 分钟片段（两种时间模板见 0.1） | 用户 |
| 语言 | 默认 zh-Hans、ko、es | 用户 |
| 同步 | 跟视频同步（按 `budgetSeconds` 精简）或独立音轨 | 用户 |
| 发布 | 正式页 / 只出 Dev 审核 / 不出页面 | 用户；正式页要听完每条整轨 |
| 标题 | 先查标题表；表中一致就直接用三语，不一致问用户并补表 | 表 + 用户 |
| 讲员 | 直播场次确定后填，同时核对 checkpoint 路径 | 来源 + Registry |
| 窗口 / 单元 | 来源到达后填 | 来源 |

开工时由 `sfa.py start` 跑 `preflight.py --stage setup`（有英文包时加 `--english-package <layer1-srt/english-source.json>`）：它检查 run 文件、`speakerId→speakerKey`、Registry 用途与语言能力、英文包证据是否能解析。退出码非 0 先修，不要带着失败进 TTS 或发布。**完整 `preflight.py`（默认 `--stage full`，需要 translations/review/speech）在第 5 步末、TTS 之前跑**，见 §5 末尾的命令；它记 `l1.preflight`。

英文来源包（Layer 1）在第 4 步翻译之前就要建好，并让用户批准英文表：保存 `english-review.csv`，收据 `reviewedAt` 不得早于用户在对话里给结论的时间。`preflight.py --english-package` 必须在第 6 步 TTS 之前通过——2026-10-24 它在 Spark 跑完后才跑，`sourceUnitId` 缺失才暴露，白占一次 GPU。换媒体重建（新哈希、新句表）同样要重审英文表，不能沿用上一版的批准。

### 0.1 审听计划与预计时间（固定交付物）

开工时先把审听计划发给用户，并写进第一个 `run.md`；之后每个环节就绪再发“可审”，不要等文件全好了才叫人。

```text
【审听计划 · 预计 PDT】
- 英文表：T+15–20 分钟（审 10–20 分钟）
- 讲员映射：T+50–55 分钟（确认 5 分钟）
- 中文轨：T+80–90 分钟（整轨约 60 分钟；只跟标记 20–30 分钟）
- 韩语轨：T+130–140 分钟（整轨 60–70 分钟）
- 西语轨：T+160–170 分钟（整轨 60–70 分钟）
- 页面发布：T+180–200 分钟；手机确认约 10 分钟
TTS 可能 ±15 分钟；每条就绪我发链接和“先听这 5–10 句”。
```

预计时间按下面算，不凭感觉：

```text
audio(语言) ≈ Σ build_speech 的 estimatedSeconds
              （或用原声讲话秒数 × 语言系数：zh 0.95、ko 1.06、es 1.07）
TTS 墙钟 = audio / 速度 + 约 20 秒模型加载（本机 MPS 单路）
可审 = TTS 开始 + TTS 墙钟 + 约 20 秒加载 + 3–5 分钟（合并、review MP3/播放器；本机不再拉回）
下一条语言 TTS 开始 = 上一条可审（本机单路串行，同一时间只跑一种语言）
速度：mbp14 单路 batch 8 取 2.4×（2026-11-09 组件实测 RTF 0.368；按整篇落盘开销折算 0.40–0.42）
      Spark 回退 8×8 仍是 4.3–5.9×（2026-10-24 两轮生产实测）
TTS 开始（首语）= max(讲员映射确认, 首语翻译 + 口播规格)；其余语言翻完依次渲染（见 0.2）
内存：起跑要 free+inactive+speculative ≥ 15 GiB；中途低于 6 GiB 自动停，续跑跳过已完成的句子
      （单路每批后释放 MPS 缓存；每条配完用 tts-log.jsonl 核对 memAvailableBytes 首尾）
```

本次校准（2026-10-23，Spark 8×8）：英文表 12:27、映射 13:20、中文可审 13:59、韩语 14:47、西语 15:16、页面 15:50；TTS 46/51/29 分钟；整轨 60.5/66.5/67.3 分钟；用户实际 21/17/15 分钟/条（偏标记）。计划里整轨和标记两种时间都写，由用户选；不要用标记时间承诺整轨。**2026-11-21 起配音改在本机单路，TTS 段比这份 Spark 校准慢约 1.7–1.8×**（31 分钟证道每语约 12–13 分钟、三语约 36–39 分钟），排计划时按这一行调整，不要直接套 10-23 的 TTS 数字。

50 分钟单人的参考（原始断句、batch 8、三语；Spark 8×8 校准，本机单路把每语 TTS 再拉长约 1.8×）：19:00 开工 → 19:10 英文表 → 19:25 TTS → 19:50/20:17/20:44 可审 → 21:15 页面。音频对齐（ASR/合并/review MP3/播放器）已计入每条可审；不跑 MFA。若改用正式 MFA 锚点，Layer 1 机器段 +10–15 分钟、英文/句界审核 +10–20 分钟。

**片段的计划另算**：10 分钟片段三语约 12–13 分钟/条（配音 1.25–1.3 倍），每条 TTS 约 4–5 分钟（本机单路 batch 8），可审时间仍按上面的公式算。不要把整期的 60 分钟模板套到片段上。同步 run 还要给落后回环留 2–4 分钟/语（60 句一轮约 2 分钟，整期 5–8 分钟）。

**海报与推送（独立交付）**：海报由用户的独立 agent 制作/上传，不占主生产线关键路径；开工时冻结标题/日期/讲员/类别，把 pageId 的固定页面 URL 交给海报 agent；页面发布后海报随 iOS 推送一起发。主生产线只给交接包（pageId、三语 URL、英文对照 URL、标题/日期/讲员/来源、部署版本），不生成、不发送海报；推送由 App 侧或用户触发，代理只准备标题/正文/深链。

**听审要准备的环节**

| 环节 | 产物 | 准备什么 | 建议时间 |
|---|---|---|---|
| 英文来源（SRT 路径） | 英文审核 CSV | 浏览器/表格；重点人名、句界、数字 | 10–20 分钟 |
| 讲员映射 | 占比 <0.8 的样本 | 确认 `SPEAKER_01=Eric`、`SPEAKER_00=Steve` | 约 5 分钟 |
| 页面元数据 | 标题/类别/讲员/日期/来源 | 开工时定，避免发布前返工 | 约 5 分钟 |
| 每条整轨 | MP3 + `review-player.html` | 耳机、安静环境；整轨 60–80 分钟或跟标记 20–30 分钟 | 每条 20–80 分钟 |
| 发布后页面 | 正式页 URL | 手机刷新，确认播放、字幕、英文对照 | 约 10 分钟 |

播放器提前备好：审核目录放 MP3 和 `review-player.html`，`python3 -m http.server` 起服务；先听人名、数字、否定词不一致的句子。

**通知节奏**

- 开工发计划；英文表、映射、每条轨、页面各自发“可审”（链接 + 整轨长度 + 先听哪几句）。
- 延误主动更新预计；一条轨发出去后下一条语言继续配，不要求用户空等。
- 发轨和收到结论时用 `run_status.py handoff --run $RUN --stage l3.review.<locale> --waiting-on "user track review" --url <播放器>`，收到结论再 `run_status.py resume --run $RUN --stage l3.review.<locale>`；两者同时写 journal 的 `waiting`/`resumed`，导出器会把它算成等待，而不是计算。

### 0.2 并行分工（子代理与排程）

关键路径是 GPU 队列和人工听审，两者都压不短；子代理只能压缩两侧的本机准备与核验。哪些重复劳动算返工、怎么在开工前挡住，见[少返工手册](../../docs/rework-avoidance.zh.md)。按 2026-10-23 校准估算，可并行带约省 10–20 分钟/期，串行的 TTS 与三语听审不变。首次按本节跑完用 `timings.tsv` 核对，再改这里的估算。

**可以派子代理的**

| 任务 | 时机 | 子代理只碰 | 主代理做 |
|---|---|---|---|
| 翻译分片 | 第 4 步，英文表批准后 | 一份 `translate/input-<k>.jsonl` → 对应 `output-<k>.jsonl` | `split`、`merge`、写 `translations.jsonl` |
| 独立保真审计 | 每语 `merge` 后 | 只读 `translations.jsonl`，返回 `revisions` | 写进 `review.json` |
| 每语收尾 | 本机渲染进程退出码 0 | 该语 run 目录的 `finish_run.py`、审核表、播放器 | 发「可审」、补 journal 的 waiting |
| 发布前只读审计 | 第 10 步 `assets` 前 | 只读五项：英文对照逐单元覆盖、审核收据、固定路径与文稿时间、release 七资产与 `fourProducts`、`catalog.json` 与 sidecar 绑定 | 按报告修完再部署 |
| 学习内容草稿 | 第 10.5 步，译文定稿后 | 一语草稿与 `sourceUnitIds` | 交用户批准；`humanApproval` 只由用户给 |
| 仓库卫生 | 第 11 步 | `git diff --check`、链接与命令检查、报告叙述 | 跑导出器、开分支、提交 |

三语同时翻时 12 份一起发。一分钟级的本机脚本（`preflight.py`、`consistency_check.py`）不派：启动加读上下文比它本身还慢。

**发布前只读审计的五项**（第 10 步 `assets` 前跑，子代理只读、只返回结论；缺一项不部署）：

1. **英文对照覆盖**：`GET /english-reference/<pageId>.json`，每种语言的 `blocks` 数等于本页句数；片段用 `build_clip_reference` 的连续子集模式，整期页必须全覆盖。
2. **审核收据**：`verdict=approved`、`reviewedAt` 不晚于当前时间、`note` 不含「未听审」；收据里记的 `review.mp3`／`track.wav` 哈希与要发布的音轨一致；发布过的收据没有被改写。
3. **固定路径与文稿时间**：`/pages|content|captions/<pageId>/<locale>…` 三个前缀都对；文稿 `durationSeconds` ≥ 末句 `end`，并逐句过与 iOS `validateCues` 相同的检查。
4. **release 合同**：v3 恰好七个资产，`fourProducts` 十个哈希；`validate_public_study`／`validate_v2_release_target` 通过。
5. **旁路三件套**：`/english-reference/<pageId>.json`、`catalog.json`、`weekly-announcements-v1.json` 都引用当前 release／音频哈希；先列出仍引用旧哈希的文件（见第 10 步「旁路三件套」）。

**不能并行的**

- **配音机上的任何事**：mbp14 单路已把 GPU 用满，第二路只会争内存（36 GiB 放不下两路）；`repair_sentence.py` 与 `lag_loop.py` 也要等本次渲染结束再跑，不能和正在跑的 TTS 同时来。Spark 回退时同理：会话一次只接一个任务，8 副本已占满 GPU。
- **部署**：第 10 步的 `baseline`／`stage*`／`publish` 顺序固定，每次 publish 要用户在对话里授权；同一页面还有别的代理时按[边界](#边界)第 5 条先登记。
- **单写者文件**：`run.md`、`review.json`、`translations.jsonl`、`speech.jsonl`、审核收据、`journal.ndjson`／`outcome.json`／`timings.tsv` 只由主代理写。子代理返回文本或 JSON，由主代理落盘；两边各写一次就是后写覆盖先写，收据与哈希绑定会断。
- **`sentences.jsonl` 的句界**：三语共用的输入，改一次三语全失效，只在一个地方改。
- **人审与授权**：子代理的审计是机器复核，不是人审；`human_reviewed`、`humanApproval` 和每次部署授权都只来自用户。

**派发纪律**：每个子代理的提示自带 run 目录绝对路径、语言、输入与输出文件、本期术语表条目、输出格式，并写明「除了这个文件不要写别的」。开工前把它的任务与预计时段登记进 `run.md`——[边界](#边界)第 5 条把并发代理算在内，子代理同样适用；发布前再核一次。

**增量喂（第 6 步）**：翻译期间 GPU 是空的，不必等三语都翻完。首语口播稿一通过第 5 步就先在本机渲染这一语，其余语言翻完再依次渲染。`tts_sentences.py` 跳过已有 WAV，所以分几次跑不会重配已完成的句子。

```bash
# 首语就绪就开；本机单路，一次只跑一种语言（命令见 §6）
python3 $EXP/tts_sentences.py --speech $RUN/speech.jsonl --checkpoint <checkpoint> --out $RUN/tts \
  --device mps --dtype float32 --seed 7 --batch-size 8 \
  --expect-checkpoint-sha256 <Registry hash> --min-available-gib 15
```

两次渲染**不能重叠**：起下一种语言前先 `pgrep -f tts_sentences.py` 为空（上一次进程已退出），否则两路会互相争内存。省下的是「首语不等其余语言」那段，等于其余语言翻译完成比首语晚的时间（2026-10-23 校准约 5–10 分钟）；实际值记进 `run.md`。Spark 回退时仍用 `spark_queue.py` 的两批登记，规则是同一会话内不能重叠、必须看到 `locale done <语言>`。

### 0.3 发布意图七件套（开跑前填，收尾逐项打勾）

周日证道默认就是**一次完整发布意图**。开工时 `prepare_clip.py` 已经把「发布意图清单」写进第一个
`run.md`，把这七行填掉（本轮不做的那行写「本轮不交付」并写原因），发布前再按证据逐行核对：

| # | 产物 | 证据落点 |
|---|---|---|
| 1 | 页面 + 三语 assets（page/content/audio/captions） | `assets` 目录 + HTTP 逐文件 SHA |
| 2 | release 包（v2；含四产品时 v3） | `assets/releases/*.json` |
| 3 | 目录（multilingual-v5/v4/v3） | `stage2`/`replace-B` 快照 + readback |
| 4 | `/english-reference/<pageId>.json` | `stage-english-reference` + readback |
| 5 | 现场对齐（sidecar + 每语指纹索引 + 目录 `audioFingerprint`/`capabilities`） | `/alignment/<pageId>.json` + gate `--require-alignment` |
| 6 | 研读手册 `/weekly-guides/manifest-v1.json` 条目 | `candidate` 快照 + gate `--require-guide` |
| 7 | 统计目录（`sermon-feedback-api` 函数目录） | 函数 `updateTime` + 三语 `/api/session` 200 |

- 海报是发布后的独立交付，不占这七件的关键路径；只在页面 gate 通过后制作。
- 一个发布意图最多 **3 次托管部署**。超了先停下查清单是不是没列全，不是继续发。
- 2026-11-07 复盘：第一轮只发页面和英文对照，七件里漏了第 5、6、7 三件，用户追问后才补；
  原因就是开工时没填这张表，把 `sfa_publish` 的子命令顺序当成了完整清单。

### 1 开本机配音运行（不再需要 Spark 会话）

2026-11-21 起本线配音在本机跑：第 6 步直接调用 `tts_sentences.py`，不需要 Spark 独占会话、上传或容器。

1. 确认运行时：本机 `artifacts/model-routing/macbook-tts/runtime/bin/python`（符号链接到 `~/tts-runtime/venv`：CPython 3.12.16、torch 2.14.0、qwen-tts 0.1.1，2026-11-21 建，`torch.backends.mps.is_available()` 为 True），checkpoint 在 `artifacts/model-routing/macbook-tts/checkpoint-75d28`（→ `~/tts-runtime/checkpoint-75d28`）。这两个链接指向仓库外的 `~/tts-runtime`，清 `artifacts/` 不影响它们；2026-11-09 的 A/B 副本 `artifacts/local-tts-ab-20261109/{venv,inputs/checkpoint-eric}` 版本相同，只作备份，不再作为默认路径。
2. 核对 checkpoint：按 Registry（`config/speaker-voice-registry.json`）的 `checkpointRef` 哈希逐个核对——Eric `75d28ce6…`、Steve `b480bc6a…`、John `3f722b17…`；第 6 步的 `--expect-checkpoint-sha256` 会在加载前直接拒绝不符的权重。本机已备 Eric（`checkpoint-75d28`，`75d28ce6…`）与 **Steve**（`checkpoint-b480bc6a`，`b480bc6a…`，2026-11-21 从 mbp16 的 Spark 备份拷入并核对）；John（`3f722b17…`）尚未落地，需要时先取到本机并核对哈希。
3. 确认内存：`vm_stat` 的 free+inactive+speculative ≥ 15 GiB；不够就退出 Chrome 等重活，不要改门槛。36 GiB 机身只允许一路。
4. 把渲染身份写进每个 run 的 `run.md`：模型 Registry `fd4b254…`、speaker checkpoint 哈希、`device=mps dtype=float32 seed=7 batch=8`、开始/结束时间、`tts-log.jsonl` 的内存首尾值。
5. **Spark 回退**（只有用户明确要求，或本机内存长期不够时）：用会话工具（`packages/production/src/tongxing_production/compute/spark_exclusive_session.py`）`status` 看有没有别人的会话，有就问用户，不要收尾别人的会话；`begin`/`finish` 开收自己的会话（`--session-id sfa-<run> --owner sentence-first-agent`），预算 96 GiB（24 + 9×8），`begin` 默认要 110 GiB 可用，腾不出就加 `--minimum-available-gib 96`。`begin` 会停 llama-server 等服务，判断预算要在 `begin` 之后做。停 `spark-api`/`llama-server` 后单元可能 `failed`，按 §0.5 第 8 条 reset-failed → reconcile → resume-begin，不要新开 session。所有容器经 `spark_queue.py`／`spark_session_job.py` 登记，收尾 `finish` 并按会话标签删掉停止的容器。

### 2 裁音频、拆句（本机）

默认用一条命令 `sfa.py start`：环境检查（§0.5）→ `prepare_clip.py`（裁切、拆句、切片）→ 可选 `assign_speakers.py` → 把 `clip.json` + `sentences.jsonl` + `slices/` 复制给其余语言 → `preflight.py --stage setup`；写 `setup.json`，stdout 一行 JSON。

整期、同步、发布（今晚的形态）：

```bash
python3 $EXP/sfa.py start --run <zh-run> --locale zh-Hans \
  --share-to ko=<ko-run> --share-to es=<es-run> \
  --anchor <anchor-manifest.json> --media <video> --window-start <窗口起点秒> --units <LO:HI> \
  --title "<一行说明>" --sync --publish --form full \
  --english-package <english-source.json> [--spark-session <session>] \
  [--segments <segments.json> --speaker-map <speaker-label-mapping.json> [--use-text]] \
  [--check-git] [--check-package] [--plan] [--pretty] [--out <json>]
```

`--spark-session` 只有 Spark 回退时才传；本机配音路径不需要它。

片段、不同步、只出审核包时把两个决策换成 `--no-sync --no-publish --form clip`。
可选参数：`--segments/--speaker-map/--use-text`（双讲员提前定讲员）、`--english-package`、`--spark-session`（仅 Spark 回退）、
`--check-git`、`--check-package`、`--plan`、`--pretty`、`--out`。

- `--plan` 先看步骤再跑；`--pretty` 缩进输出；`--out` 另存 JSON。
- **同步与发布是必填决策，不是默认值**：`--sync`/`--no-sync`、`--publish`/`--no-publish` 由用户在第 0 步给定；命令把形态、语言、同步、发布、标题、窗口写进每个 run 的 `decisions.json`，并把同一张「冻结决策」表追加到第一个 run 的 `run.md`；`preflight.py --stage setup` 会校验 `decisions.json`。
- 幂等：已有 `clip.json`+`sentences.jsonl` 跳过裁切（`--force-prepare` 重跑）；分发目标一致时不动，目标已有 `translations.jsonl`/`review.json`/`speech.jsonl` 时拒绝覆盖（`--force-share` 才写）。
- 门禁：`--stage setup` 只查开工时存在的 `clip.json`/`sentences.jsonl`、`speakerId→Registry`、英文包证据，journal 记 `l1.start` 与 `l1.preflight.setup`；完整 `preflight.py`（需要 translations/review/speech）仍在 TTS 前跑，`l1.preflight` 由它记。
- 双人 run 可以在这里加 `--segments`/`--speaker-map` 提前写入 `speakerId`；一致度低的句子仍按第 3 步交用户确认。
- 不写 `translations.jsonl`、`review.json`、`speech.jsonl`、`run.md`（表头仍由 `prepare_clip.py` 写）；发布仍需第 10 步的固定顺序与每次授权。
- 输入文件按当前工作目录解析；`--run`/`--share-to` 按 `artifacts/sentence-first-agent/` 解析。

手工路径（命令不适用、只重做一种语言或排查单个步骤时）：

```bash
python3 $EXP/prepare_clip.py --anchor <anchor-manifest.json> --media <video> --window-start <窗口起点秒> --units <LO:HI> --run $RUN --title "<一行说明>"
```

锚点清单（`sermon-sentence-anchor-manifest-v2`，时间相对批准窗口）取正式 Layer 1 已有的那一份。`--units` 是锚点单元下标，两端都含；整期就是全部单元。分句沿用锚点单元。没有锚点清单时，按 `sermon-mfa-word-alignment` skill 拿词时间，存成 `[{"text","start","end"}]`，再用 `split_sentences.py`、`slice_sentences.py`，并手写 clip.json。只有滚动 SRT、没有锚点清单时，也可以先用 `srt_normalize.py`：

```bash
python3 $EXP/srt_normalize.py --srt <episode.srt> --out <layer1-srt> --media <video> --source-url <url> --date <date>
```

它去重、按 cue 内插、清洗已核实的名字、强制单调不重叠，写 `srt-normalization-report.json` 和 `anchor-manifest.json`；先看 `rawIssues` 与 `issues` 都为 0 再继续。它仍是时间近似，不是 MFA，英文仍要人审。代理读一遍句表，断得不对就改 `sentences.jsonl`，在 `run.md` 记原因。改句界时，每个锚点单元仍要按原顺序恰好出现一次（`sourceUnitId`），不改单元里的英文：App 的英文对照逐单元取自正式英文来源包，覆盖不全就整页没有英文。

### 3 双人：定讲员，用户确认后再往下

§2 的 `sfa.py start` 已带 `--segments`/`--speaker-map` 时 `speakerId` 已写入，跳过下面的命令，直接做用户确认；否则单独跑：

```bash
python3 $EXP/assign_speakers.py --run $RUN --segments <segments.json> --mapping <speaker-label-mapping.json> --use-text
```

说话人区分结果和用户确认过的标签映射取正式生产已有的那一份，不重跑区分模型。每句写入 `speakerId`；`--use-text` 按转写逐词对齐投票，短附和不会落到对方名下。`speakers.json` 里一致度低于 0.8 的句子交给用户确认，确认后再翻译、再配音。

也可以把这一步放到审核页上（与周六周更同一套页面、决定和收据）：

```bash
python3 tools/ops/sfa_review.py --work-root <checkout> register --production <run 前缀> --run $RUN [--rehearsal]
python3 tools/ops/sfa_review.py --work-root <checkout> open speakers --production <run 前缀>
python3 tools/ops/sfa_review.py --work-root <checkout> open english --production <run 前缀>
python3 tools/ops/sfa_review.py --work-root <checkout> open track --production <run 前缀> --locale zh-Hans
python3 tools/ops/sfa_review.py --work-root <checkout> open publish --production <run 前缀> --intent <publish-intent.json>
python3 tools/ops/sfa_review.py --work-root <checkout> apply --production <run 前缀>   # 页面提交后由审核服务自动拉起
```

`register` 要在句表已复制到各语言 run 之后执行（runs 在登记时固定）并从 `setup.json` 读区分片段与映射；`open speakers` 把两个标签的样本和一致度低于 0.8 的句子放上审核页；批准后 `apply` 核对句表、区分片段、映射和逐句标签四个哈希，写回每种语言的 `sentences.jsonl`，并生成 `sentence-first-speaker-mapping-v1` 收据。演练加 `--rehearsal`，收据 `humanApproval=false`。页面与决定合同见[人工审核页与通知](../../docs/design/review-gates-and-notifications.zh.md)。

没有正式 segments/mapping 时（例如 artifacts 已清理），不要重跑区分模型或换声音：按上一期已人工审核并发布的整期 `speech.jsonl` 逐单元复用讲员。先核对 `id ↔ sourceUnitId` 的偏移与英文/译文对齐，再写入 `speakerId`；`speakers.json` 记明“未重算置信度”，整轨听审时核对声音归属。这条回退不替代新句的独立审核。

### 4 逐句翻译与复核

不调用外部翻译 API。逐句要求：

1. 读这一句英文、前 3 句后 2 句英文、[术语表](../../docs/series-terminology.zh.md)里本系列的条目；韩语、西语参照该周正式译文的用词约定（如 하나님、에스겔；Dios、Ezequiel、ustedes）。
2. 完整覆盖本句；经文出处、数字、人名、系列名按英文和术语表；不借邻句内容。
3. 全部写完后做独立的第二遍复核，判漏译、增译、否定、数字、人名、经文、意思偏移。

翻译栈固定为 Claude Code CLI `opus`（2026-11-14 验证为 `claude-opus-5-5`，CLI 2.1.325）：`claude -p <prompt> --model opus --permission-mode acceptEdits`，每语 4 片、4 并发；合并后由另一个 Opus 子代理做只读保真审计。开工前 `claude auth status` 必须是 `loggedIn: true`。完整栈与哈希见[模型栈](../../docs/sentence-first-model-stack.zh.md)。

已有人工批准的中文译文时，按句对过去直接用，不重译。其他语言用子代理并行：

```bash
python3 $EXP/translate_parts.py split --run $RUN --parts 4 --reference-run <中文 run> --name "john_thomas=JT (John Thomas)" --name steve_bang_lee=Steve
```

每个子代理只拿一份 `translate/input-<k>.jsonl`，提示里给出本语言的术语表条目与用词约定、上面三条要求，以及输出格式：每句一行 `{"id","locale","target","reviewNote"}`（`reviewNote` 为 `pass` 或 `revised: …`），写到 `translate/output-<k>.jsonl`。约 750 句分 4 份，每份几分钟。全部写完后：

```bash
python3 $EXP/translate_parts.py merge --run $RUN --locale <locale>
```

缺句、多句、空译文都会报错；它列出改过的句子和仍含数字的句子。复核结论写进 `review.json`：

```json
{"locale": "ko",
 "speakers": {"steve_bang_lee": "steve_bang_lee", "john_thomas": "john_thomas"},
 "revisions": {"s0036": {"target": "이 메시지가 왜 달콤한지 아십니까?", "note": "revised: …"}},
 "notes": {"s0084": "note: …"},
 "spokenForms": {"19쪽": "십구 쪽", "12장 10절": "십이장 십절"}}
```

单讲员用 `"speaker": "<speaker key>"` 代替 `speakers`。合并后跑 `consistency_check.py --run $RUN --rules <episode-glossary.json>`；按报告改称呼/术语/数字，再进第 5 步。`--rules` 的 `terms` 是本期术语的 wrong→right 变体。`spokenForms` 把字幕写法换成 TTS 读法，字幕仍保留阿拉伯数字。

独立复核不是可选项：每种语言合并后由另一个子代理做一遍逐句保真审计（漏译、增译、否定、数字、人名、经文），改动写进 `review.json` 的 `revisions`；`revisions` 为空又没有审计文件，就不进第 5 步（2026-10-24 重建版跳过了这一步）。审计子代理只拿只读副本、只写固定输出：先 `mkdir -p audit && cp translations.jsonl audit/translations.audit.jsonl` 并把 sha256 记进 `run.md`，提示里写明「只读 `audit/translations.audit.jsonl`，只写 `audit/audit-<locale>.jsonl`」；`translations.jsonl` 由主代理按它的结论改。术语落地不要做全局字符串替换：韩语助词随词尾音变（고발을→참소를、고발이→참소가），把变体写进 `--rules` 的 `terms`，替换后再跑一次 `consistency_check.py`；2026-10-24 这类错误 13 处，有 3 处进了配音，靠 ASR 打分才发现。

**独立审计（三语）**：`audit_deepseek.py --source-run $RUN --arm-dir $RUN/coherence-<tag> --out $RUN --locale <locale> --execute`，DeepSeek high 按 25 句窗口复核，合并进已有 `review.json` 的 `revisions`（保留 `speaker`/`speakers`、`notes` 与之前的修订；同一句已有修订时保留原修订，审计建议记进 `rejectedRevisions`）；`review.json` 里没有讲员时要传 `--speaker <registry key>`，不再默认 `eric_pilot`。2026-10-30 实测 zh 24 条修订 $0.14、ko 28 条 $0.22、es 37 条 $0.17。

**DeepSeek 连贯翻译（实验路线，2026-10-30 起支持三语）**：`deepseek_translate.py --source-run <首个 run> --out <run>/coherence-<tag> --locale {zh-Hans,ko,es} --chains 4 --window 12 --prior 8 --execute`，用 `tools/ops/run_with_openai_environment.py` 注入 key（不手写环境变量）。产物 `coherence-<tag>/translations.jsonl` 由主代理 `cp` 成 run 的 `translations.jsonl` 再进第 5 步；脚本只读 run 的 sentences/slices，不改主文件。2026-10-30 实测 418 句：zh $0.16／219 s，ko $0.39／443 s，es $0.32／371 s。ko/es 提示词是本日新写的，尚未经人工审校；独立审计仍要另跑（`audit_deepseek.py`）。

**看 DeepSeek 跑到哪了**：每次调用在 `state_dir`（翻译是 `coherence-<tag>/`，审计是 `--out`，回环是 run 根）写一行 `events.jsonl`，并原子更新 `state.json`（label、done/total、calls/hits/failed、costUsd、avgSeconds、lastError）。`python3 $EXP/deepseek_status.py --run <dir>` 直接读，`--watch 2` 刷屏看；`--tail 8` 显示最近调用的 context（`chain-02:window-0012`）、延迟与 token。缓存命中记 `hit`，失败记 `error` 并留最后 300 字符。每个阶段一个状态文件（`state-translate.json`、`state-audit.json`、`state-trim.json`），同一 run 目录里互不覆盖。`state_check.py --run <dir> --label <stage>` 用事件流重算状态并比对，计数对不上就以退出码 1 拦下（`--write` 可按事件流修复），这是防止「续跑重复计数」这类错误的守卫。这些文件在 `artifacts/` 时被忽略，不进 Git。

**看整条 run 跑到哪了（P0，2026-11-01 起）**：`sfa.py start` 把每种语言登记到 `artifacts/sentence-first-agent/.status-index.json`；TTS 阶段的状态写 `l3.tts.<device>`（Spark 回退时由 `spark_queue.py` 自动写；**2026-12-08 起本机 `tts_sentences.py` 自己写 started/finished**，因为当天三语渲染占了全程一半以上却没进 `timings.tsv`，原因就是这一步靠人记。渲染器写状态失败只 warn，不影响渲染）。代理在长命令和人工交接处用：

```bash
python3 $EXP/run_status.py status --run $RUN --watch 2
python3 $EXP/run_status.py wrap --run $RUN --stage l4.assets -- python3 $EXP/sfa_publish.py --config $EXP/pages/<pageId>.json assets --out <assets>
python3 $EXP/run_status.py handoff --run $RUN --stage l3.review.zh-Hans \
  --waiting-on "user track review" --url <播放器> --expected-minutes "20-80"
python3 $EXP/run_status.py resume --run $RUN --stage l3.review.zh-Hans
python3 $EXP/run_status.py production --production <首个 run 名>
```

不要 wrap 自己会写 journal 的脚本（`sfa.py start`、`preflight.py`、`finish_run.py`、`lag_loop.py`、`consistency_check.py`），否则同一 stage 会写两次迁移。P1 起：`finish_run.py` 自己写五个子步骤的 progress；`lag_loop.py` 写每轮 iterations、成功记 E2、不过闸门记 failed；`sfa_publish.py` 每个子命令自动写 `l4.<command>` 的 started/finished/failed（首个 locale 的 run 为观察点）。手工开工、没有经过 `sfa.py start` 的 run 先用 `run_status.py register --run $RUN --locale <locale> --production <首个 run 名> --sync/--no-sync --publish/--no-publish` 登记。

**离开电脑时（P2）**：状态里的开工、可审、失败、停滞、完成可以推到 Bark；钥匙串里另存了 `gmail-user`（发件地址）和 `gmail-app`（应用专用密码）时，非 passive 的通知同时发一封邮件作为第二条路（`gmail-to` 可改收件人；邮件不能像 Bark 那样穿透静音）。key 和密码只放登录钥匙串，不进 URL/日志/仓库；先用 `test-push` 真机确认，邮件已配置却没送达时退出码为 1：

```bash
security add-generic-password -s org.sermonvideo.production-progress -a bark-iphone -w
security add-generic-password -s org.sermonvideo.production-progress -a bark-mac -w
security add-generic-password -s org.sermonvideo.production-progress -a gmail-user -w   # 可选：邮件第二通道
security add-generic-password -s org.sermonvideo.production-progress -a gmail-app -w
python3 tools/ops/notify.py test-push --level timeSensitive
python3 $EXP/run_status.py notify --run $RUN              # dry run，只打印计划
python3 $EXP/run_status.py notify --run $RUN --execute    # 发一次
python3 $EXP/run_status.py notify --production <首个 run 名> --execute --watch 30
```

策略：开工 passive；可审/缺步骤/完成 active；失败/停滞 timeSensitive；`unknown_outcome` critical（需手机「重要警告」权限）。同一事项只发一次，停滞默认 900 秒冷却；缺步骤在到期后宽限 600 秒，避免刚进入下一步就误报；本地播放器地址不会转发到手机。`status/notify-sent.ndjson` 是去重账本；默认 dry-run，`--execute` 才发送，`--no-push` 只打印。不要按句/按批推送。开工时把 `notify --production ... --execute --watch 30` 作为后台任务跑；否则只有手动执行 `notify` 时才会推送。

**人工审核步骤都要 handoff**（Bark 只把 attention 当作“需要你”；不 handoff 就不会有可审推送）：

| 人工步骤 | stage | handoff 的 `--waiting-on` |
|---|---|---|
| 英文表批准 | `l1.english-review` | `user English review` |
| 讲员映射确认 | `l1.speakers` | `user speaker mapping` |
| 每条语言轨听审 | `l3.review.<locale>` | `user track review`（带 `--url <播放器>`） |
| 页面发布授权 | `l4.publish.authorization` | `user publish authorization` |
| 学习内容批准 | `l4.study` | `user study approval` |

发出链接/请求的同一个动作里调用 `run_status.py handoff --run $RUN --stage <stage> --waiting-on <...>`；收到结论后先 `resume`，批准时再 `mark --stage <stage> --event finished --evidence-level E3`，退回时 `mark --stage <stage> --event failed --error-class content --message <原因>`。`resume` 只关闭等待，不会自动把人工阶段判成功；不补 finished，run 会一直停在 active，完成通知也不会发。只有 `l3.review` 在脚本里没有自动边界，其余人工步骤同样需要代理显式 handoff，不能只写在对话里。

状态写在 `<run>/status/`：`events.ndjson` 是高频进度/心跳，`status.json` 由 `journal.ndjson` + `state-*.json` + 状态事件派生。`check` 重放比对，不一致退出码 1；`mark` 用于 audit 等尚无自动打点的阶段（`--stage`、`--event`、`--evidence-level`）。它只用于观察，**不是门禁**，写入失败不影响生产；`status.json` 不公开，公开前必须脱敏。`register`/`mark` 写完事件会顺手刷新 `status.json`（fail-open），所以 DSH 插件和 `status` 命令不需要自己重建。

**DSH 内嵌进度（P3）**：`tools/ops/dsh-production-progress/` 是本地 DSH 插件（host 路由 + 右侧栏「进度」tab）。它只读 `<statusRoot>/.status-index.json` 和各 run 的 `status/status.json`；默认找本机主 checkout 的 `artifacts/sentence-first-agent`，可用 `SFA_STATUS_ROOT` 或 profile 的 `cordis.patch.yml` 按 id `production-progress` 覆盖。装进 desktop profile 后重启 DSH，在右侧栏打开「进度」：每个 run 一张卡片，显示当前阶段、`done/total`、心跳/等待、active 阶段的 `预计 HH:MM` 和 `⚠ n`，点击展开全部阶段与 attention；阶段行对 running/waiting 显示预计完成、对 succeeded/failed 显示实际完成/失败时间。行尾 `×` 只关闭该 run 的卡片（按 `runId` 持久化到 `localStorage`，切换/重开会话不会回来；tab 保留，可“恢复显示”），不再占用输入框上方 dock；新 run 会显示。人工 waiting 且 `handoff` 记录了 `DSH_SESSION_ID` 时，行内出现“打开对话 ↗”，点击切到发起该审听的 DSH 会话；`handoff` 不传 `--session-id` 时自动读 `$DSH_SESSION_ID`。Bark 的开工、可审、失败、停滞、缺步骤、完成消息也带 `预计完成`（等待人工按 `expectedMinutes` 上限）或“需重估/实际完成”。安装/测试命令见该目录的 `README.md`。

### 5 口播规格（本机）

```bash
python3 $EXP/build_speech.py --run $RUN --review $RUN/review.json [--share-from <第一种语言的 run>]
```

它把修订写回 `translations.jsonl`，生成 `speech.jsonl`，列出粗估超预算的句子和仍含数字的口播句。`spokenForms` 有一项没对上任何句子就报错；仍含数字的句子要补读法。不同步时超预算不用处理；要同步时精简只删重复、填充、同义复述，不删论点、否定、数字、人名、经文出处。

**口播读法用工具生成**：`python3 $EXP/spoken_forms.py --run $RUN --locale <locale>` 把经文引用、页码、比分和剩余数字转成各语读法，写入 `review.json` 的 `spokenForms`（最长匹配优先，重叠键自动剔除）；跑完再 `build_speech.py` 一次，`spokenTextWithDigits` 应为空。2026-10-30 实测 zh 33 条、ko 34 条、es 27 条，重建后三语都是 0。仍要人看一眼：韩语助词（까지/부터）和西语的 veinti- 变体只保证读法、不保证语法。

**TTS 前跑完整 preflight（会记 `l1.preflight`；`pub preflight` 的 journal 门禁要靠它）**：

```bash
python3 $EXP/preflight.py --stage full --run $RUN --locale <locale> --english-package <layer1-srt/english-source.json> \
  [--spark-session <session>] [--firebase]   # --spark-session 只在 Spark 回退时需要
```

每种语言都要通过（三语各跑一次，或用主 run 一次 + 每语 `--run`）。失败先修，不要进 §6。

### 6 本机配音：单路 batch 8（mbp14）

TTS 栈固定为 Qwen3-TTS 12Hz 1.7B Base（Registry `fd4b254…`）、MPS/float32、batch 8、seed 7；渲染器是本目录的 `tts_sentences.py`，本机直接跑，不上传、不进容器。完整栈见[模型栈](../../docs/sentence-first-model-stack.zh.md)。

**2026-11-21 起本线配音从 Spark 8×8 改为 14 英寸 M5 Max 本机单路。** 代价（2026-11-09 组件实测）：同一 checkpoint 与输入下本机单路 RTF 0.368（约 2.7× 实时），Spark 8×8 是 4.3–5.9× 实时；31 分钟证道每语约 12–13 分钟、三语串行约 36–39 分钟，Spark 是 6–8 分钟/语、18–24 分钟三语。换来的是不开 Spark 会话、不上传、不排队。

**先 dry run，再正式跑**：dry run 只读 speech、打印窗口/seed 与内存准入，不加载模型。

```bash
RT=artifacts/model-routing/macbook-tts/runtime/bin/python   # → ~/tts-runtime/venv（torch 2.14.0 + qwen-tts 0.1.1）
CKPT=artifacts/model-routing/macbook-tts/checkpoint-75d28    # → ~/tts-runtime/checkpoint-75d28（Eric）
SHA=75d28ce6022b3df3a72df3dd6dbc01e53f584d685770d60ea04b341920968c9a
# 换讲员只改这两行；Steve：CKPT=artifacts/model-routing/macbook-tts/checkpoint-b480bc6a \
#   SHA=b480bc6ab05863ccf1971bb7d968d99b31f64c5570d21d9cb7d10d4c993953a9

$RT $EXP/tts_sentences.py --speech $RUN/speech.jsonl --checkpoint $CKPT --out $RUN/tts \
  --device mps --dtype float32 --seed 7 --batch-size 8 \
  --expect-checkpoint-sha256 $SHA --min-available-gib 15 --dry-run
```

正式渲染（stdout 留日志）：

```bash
$RT $EXP/tts_sentences.py --speech $RUN/speech.jsonl --checkpoint $CKPT --out $RUN/tts \
  --device mps --dtype float32 --seed 7 --batch-size 8 \
  --expect-checkpoint-sha256 $SHA --min-available-gib 15 | tee -a $RUN/tts-run.log
```

- `--out` 必须是 `$RUN/tts`：`finish_run.py`、`merge_track.py`、`repair_sentence.py` 都按 `<run>/tts/<id>.wav` 与 `tts-batches.jsonl` 读。
- dry run 会打印 `memoryAdmission` 和 `plan`；内存不够时退出码 1 并给出可用/所需两个数字，不要继续。
- `tts-log.jsonl` 每句一行（含 `memAvailableBytes`、`mpsAllocatedBytes`、`mpsDriverAllocatedBytes`），`tts-batches.jsonl` 每个窗口一行（`ids`、`seed`、`batchSize`）。

**内存（36 GiB 机身，硬约束）**

- **只开一路**：单副本 batch 8 的 MPS 驱动分配实测冷首窗 **16.73 GB**、整期峰值 **17.52 GB**，批后回落到 8.66 GB（2026-11-21，本机第 10 周 zh 整期 435 句）；两路要 ~33 GB 驱动加系统，36 GiB 放不下。两路 1×8 只适用于 64 GiB 机器（[两路 1×8](../../docs/mac-tts-two-way.zh.md)）。
- **起跑门**：free+inactive+speculative ≥ 15 GiB 才加载模型；脚本按设备默认 15 GiB，低于就拒绝。这个数来自 2026-11-21 本机实测：冷首窗 MPS 驱动峰值 16.73 GB（15.6 GiB），13.7 GiB 起跑也能跑完（floor 10.8 GB、swap 只涨约 0.45 GB），15 GiB 在其中间留了余量。不要为绕过它硬压——先退出 Chrome、Codex／Claude CLI 等重活。
- **运行中**：每批写 `memAvailableBytes`；低于 6 GiB 会在下一批之前停（`--abort-below-gib` 默认 6）。已完成的 WAV 保留，重跑同一条命令续跑。
- **不要在渲染期间跑** `firebase deploy` 或第二个大 Node 进程：2026-11-15 这台机器就是被部署进程推到 jetsam 的（[复盘](../../docs/reports/runs/20261115-jesus-is-better-podcast/RETROSPECTIVE.md)）。
- 每条配完在 `run.md` 记 `tts-log.jsonl` 的 `memAvailableBytes` 首尾值和 `mpsDriverAllocatedBytes` 最大值；首尾差超过几 GiB 是异常，先查再续跑。

**续跑、身份与双讲员**

- 已有 `<out>/<id>.wav` 会跳过；断了直接重跑同一条命令，不要换 `--out`，也不要手工拼接。
- batch 固定 8、seed 固定 7；batch>1 的批成员共享声音身份，改一句按第 9 步重配它的窗口。改批量要先问用户。
- 双讲员：每个 speaker 各跑一次，加 `--only-speaker <key>` 和该讲员自己的 `--checkpoint`／`--expect-checkpoint-sha256`；不要用一份 checkpoint 配两位讲员。
- checkpoint 只从 Registry 取哈希核对，路径或哈希不符就停。本机已备 Eric（`artifacts/model-routing/macbook-tts/checkpoint-75d28`，`75d28ce6…`）与 Steve（`artifacts/model-routing/macbook-tts/checkpoint-b480bc6a`，`b480bc6a…`）；换讲员只改 `CKPT`/`SHA` 两行。John（`3f722b17…`）尚未落地，缺就问用户，不自行下载。
- 续跑前先 `pgrep -f tts_sentences.py` 为空；两路并发不是“更快”，只会争内存。

**Spark 回退（可选，默认不用）**：需要显式改回 Spark 时，上传 `spark_run.sh`／`tts_sentences.py`／`tts_pool.py`／`asr_check.py` 到 `SPARK:sentence-first-agent/tools/`，用 `spark_queue.py --batch-size 8` 排队，产物与 `finish_run.py --remote` 仍兼容；那是 CUDA/BF16 的另一条执行身份，同一个 run 不要混着配。队列侧（上游 2026-11-21 前已定）：`spark_session_job.py` 只认带本任务 `job=<id>` 的退出行；内存准入拒绝（`refused`）立即结束任务；连续 `--max-poll-failures`（默认 20 次，约 10 分钟）ssh 轮询失败就报错退出，队列随之标记失败，Spark 恢复后用 `--resume-job <id>` 接着等；会话一次只接一个任务，所以语言与讲员排成一条队列。

### 7 每种语言完成就收尾（本机）

本机渲染进程退出码 0 后立刻收尾这种语言，不必等其余语言：

```bash
python3 $EXP/finish_run.py --run $RUN [--clip-from <第一种语言的 run>] [--gap 0.05]  # 同步 run 必带 --gap 0.05；Spark 回退时再加 --remote SPARK:<run>
```

它读本机 `tts/`（Spark 回退才用 `--remote` 拉回；有历史 `asr.jsonl` 时一并拉回，可选），合并音轨（每句放在英文起点，放不下就接在上一句后 0.25 秒），生成 `review.mp3`（96 kbps）、`review-player.html`（逐句播放器）和手机预览 `dub-preview-640.mp4`（`--preview-encoder auto|quality|fast|hardware`；auto 在 macOS 用硬件编码、无视频流自动回退，约为 quality 耗时的 60–70%，文件约 2 倍），打印落后最多的句、配音与原声时长比和 TTS 速度；有历史 `asr.jsonl` 时另打分并打印相似度低的句。**音频对齐（`schedule.json`）、review MP3 和播放器在这一步一并生成，不等发布。**

跟视频同步的 run 显式传 `--gap 0.05`：默认 0.25 秒会把连续句逐句推后（2026-10-24 三语分别有 60、78、144 句落后超过 1 秒，三语各重出一次）。一种语言「可审」的最低条件是 journal 里 `l1.preflight`、`l2.consistency` 两条都 `finished`，同步 run 再加 `lag-loop-report.json` 的 `gate.clean=true`；缺一条先补再发链接。回转写不再是可审前提。

**同步 run 的第一手段：先剪静音，再考虑删字（2026-11-21 用户定，默认执行）**

Qwen3-TTS 逐句 WAV 自带边缘静音：2026-11-21 第 11 周 zh 实测句首平均 **0.372 s**、句尾 **0.066 s**，
每句约 0.44 s，457 句合计 **≈200 s**；而中文整轨比英文原声只长约 145 s。也就是说**先剪句首句尾静音通常就够了**，
而且剪掉句首静音还让每句正好落在英文起点上，对齐更准，一个字都不用删。

顺序固定为：`finish_run.py` → `merge_track.py` **之前**依次跑

1. `trim_tts_silence.py --run $RUN`：按峰值 2% 阈值裁句首（留 20 ms）/句尾（留 50 ms），只裁句子边缘、
   不动句内停顿；原 WAV 备份 `<run>/tts-raw-before-trim/`，逐句回收秒数写 `tts-silence-trim.json`。
2. `speed_fit_tts.py --run $RUN`：剪完仍超出自己英文时隙的句子，逐句 atempo 加速（默认上限 **1.15**，
   按 `本句时长 / 本句时隙` 单独计算，本来就放得下的句子一个字节都不动）；原 WAV 备份
   `<run>/tts-before-speed/`，逐句系数写 `speed-fit.json`。两句都可 `finish_run --no-trim-silence`／
   `--no-speed-fit` 关闭。

剪完、加速完再合并、看落后；
只有「剪静音 + 逐句加速」之后仍有句子落后超阈值，才进 `lag_loop.py` 做最小删字（2026-11-21 用户定的三层顺序：
去静音 → 逐句加速 ≤1.15 → 最小删字）。`lag_loop.py` 现在**自己检查**这条顺序：run 里没有可用的
`tts-silence-trim.json` 也没有 `speed-fit.json` 时直接退出，要求先跑 `finish_run.py`（测试才用 `--skip-lever-check`）。

**渲染只允许一路（锁）**：`tts_sentences.py` 起跑前在 `artifacts/.tts-render.lock` 取全局锁，另一路（含
`repair_sentence.py` 触发的窗口重配）在跑就带 PID 退出；2026-11-21 一次窗口修复与韩语渲染重叠，把驱动峰值推到
24.8 GB 并把该语拖慢约 15%，所以这条从「纪律」变成「机制」。`--allow-concurrent` 只给组件测试。

**配音前先看预算**：`build_speech.py` 输出里的 `budget`（estimated/budget/ratio/超预算句数）是本轮配音的相对长度；
加 `--fail-over-budget-ratio 1.15` 可在渲染前直接拦下明显超长的语言（2026-11-21 韩语到 1.29，剪静音+1.15 加速
仍不够，只能事后删 80 句）。语速常数已按 2026-11-21 实测校准（去静音后 zh 5.10、ko 6.00、es 14.67 字/秒）。**不要一上来就全局压缩译文**：
2026-11-21 第一版让 DeepSeek 把 82 句压短，出现「可后靠，我不因失礼。」这类残句，整轮作废重渲。

**2026-11-25 用户决定：落后时的改写只用 Opus，先口语化、不够再精简，不再调用 DeepSeek。** 工具是 `opus_tasks.py rewrite --mode colloquial|condense --select estimate|measured`；自动流程在配音前对估计放不下的句子先口语化一次，合轨后仍不过闸门时依次对实测落后的句子口语化、精简，每次采纳后整条重配。下面 `lag_loop.py` 的 `--check-only` 仍可用来看闸门，它的 DeepSeek 精简不再是默认做法。

**落后的闸门（同步 run 的固定步骤）**：`finish_run.py` 之后、发「可审」之前，必须跑一次落后回环；它按「dubSeconds − sourceSeconds」挑出推后句，交 DeepSeek 精简、重建 speech、清 `tts/` 重配，再跑 `finish_run.py`，最多 `--iterations` 轮：

```bash
python3 $EXP/lag_loop.py --run $RUN --locale <locale> --local \
  --voice <speaker key>=<checkpoint> [--voice <第二位讲员>=<checkpoint>] \
  --threshold 8 --iterations 2 --require-clean --execute
```

`--voice` 每个 `speech.jsonl` 里的讲员一条；旧参数 `--checkpoint` 只够单讲员（用它时从 speech 的 speaker 推出 key）。回环会重配该语全部句子（删 `tts/` 后在本机重跑，`--min-available-gib` 默认 15），双讲员两条 voice 都要给，不能只给一位。

- 退出码 0 才表示 `sentencesOverLag8s == 0` 且 `maxLagSeconds ≤ 8`；非 0 就是没过闸门，不能发「可审」。
- 只看当前音轨、不重配：`lag_loop.py ... --check-only --require-clean`（不调用 DeepSeek、不重配）。
  **先跑一次 `--check-only` 再决定精简范围**：2026-11-07 三语各做了一轮全量重渲（22 分钟），
  如果先看到 maxLag 只有几秒、超阈值的句子集中在少数窗口，就只重配那些句子，不做全量。
- 闸门已干净、或一轮里没有被采纳的精简时就停，不再多跑一轮全量重配。重建 speech 后、新音轨合并前中断时，run 里留着 `lag-loop-pending-render.json`；重跑先把这次未完成的重配跑完（已配好的句子跳过），不会用旧的 `schedule.json` 再精简一次。
- 结果写 `lag-loop-report.json`（threshold、每轮 selected/accepted/rejected、final、gate）并进 journal 的 `l3.lag-loop.<locale>`。
- 2026-10-30 实测：60 句片段 ko 29.3 s（53 句）→ 1.31 s、es 22.8 s（56 句）→ 2.34 s，各一轮；整期不精简时 zh 6.7 s / ko 14.0 s / es 26.5 s。不同步的 run 跳过这一步。

### 8 人工审核：边配边审

```bash
python3 $EXP/review_sheets.py --out <审核目录> --window-start <窗口起点秒> --run <locale>=$RUN [--doubt doubts.json]
```

2026-10-30 起 `asr.jsonl` 可以不存在：没有它时审核表只按讲员存疑、复核修订和 `--doubt` 标重点，不再把每句都标成「回转写不一致」。`asr_triage.py` 仍然需要 `asr.jsonl`；不跑 ASR 的 run 跳过它。

一种语言收尾后就把整轨和审核表发给用户，并生成逐句播放器（音频放在审核目录）：

`finish_run.py` 已生成 `$RUN/review.mp3` 和 `$RUN/review-player.html`；直接：

```bash
python3 -m http.server -d $RUN 8765
```

需要把播放器/音频另存到审核目录时再跑 `review_player.py --run $RUN --audio ... --out ...`。

播放器按句播放合并音轨，标出讲员存疑、复核修订和备注（有历史 `asr.jsonl` 时另标 ASR <0.85）；逐句写结论，导出的 JSON 可作为审核收据附件。整轨 MP3 仍是给用户完整听一遍的版本。

用户听这一条时下一种语言还在配。有历史 `asr.jsonl` 时可在收尾后跑 `asr_triage.py --run $RUN`（可选）；不跑就跳过。有历史 `asr-report.json` 时播放器用同一分类标出 `asr_variant` / `asr_content`，先听 `asr_content`。`--doubt` 传翻译时发现的可疑英文源句（`{"s0043": "原因"}`）。历史回转写的同音字差异（它/他、再/在）不算问题；人名、数字、否定词不一致要人听；分数只是提示，不是听审。用户的结论写成审核收据，放在审核目录，并记进 `run.md`。收据格式（`sentence-first-human-review-verdict-v1`；`publish preflight` 会核对 `pageId`、`reviewedAt`、`note`、每语 `trackWavSha256`）：

```json
{
 "schemaVersion": "sentence-first-human-review-verdict-v1",
 "pageId": "<pageId>",
 "verdict": "approved",
 "reviewer": "<user>",
 "reviewedAt": "2026-11-01T12:34:56+00:00",
 "note": "听完三条整轨，译文已审",
 "locales": {
  "zh-Hans": {"trackWavSha256": "<sha256 of run/track.wav>", "trackSeconds": 1234.5},
  "ko": {"trackWavSha256": "…", "trackSeconds": 1300.0},
  "es": {"trackWavSha256": "…", "trackSeconds": 1310.0}
 }
}
```

`reviewedAt` 必须带时区；`note` 不得含「未听审」。结论变了另存新版本，已发布收据不改写。

收据要能回答「听了哪一版、怎么听的」：写 `reviewMode`（`whole_track` 或 `flagged_only`）、听审用的 `review.mp3` 与 `track.wav` 哈希；结论之后又重配或重出的，另写发布时音轨哈希并标 `unheardAfterApproval`；附播放器导出的逐句结论 JSON（哪些句被听过）。整轨听审耗时约等于音轨时长乘语言数，三条 31 分钟音轨不可能在 45 分钟内整轨听完；时间窗对不上就记 `flagged_only`，不要写成整轨。发出可审时用 `run_status.py handoff --run $RUN --stage l3.review.<locale> --waiting-on "user track review" --url <播放器>`，收到结论时用 `run_status.py resume --run $RUN --stage l3.review.<locale>`；它们同时写 journal 的 `waiting`/`resumed`。2026-10-24 两轮都没记，复盘里等待为 0。这两条是必做步骤，不是可选记录：发链接的同一个动作里打 `waiting`，收据落盘后立刻打 `resumed`；脚本仍不能自动判断用户是否开始听，漏了这段时间就会被算成计算时间。

### 9 改句

改 `translations.jsonl` 或 `review.json` 里那一行，重跑第 5 步，再按批窗口重配：

```bash
python3 $EXP/repair_sentence.py --run $RUN --id s0123 --local --locale <locale> \
  --voice <speaker key>=<checkpoint> [--voice <第二位讲员>=<checkpoint>] [--single] --apply
```

自动流程里这一步由 `tools/ops/weekly_auto.py` 的 `l3.repair.<locale>` 阶段执行：听审页提交的「要求修改」里标出的句子先交 `opus_tasks.py repair` 改字，再对每个批窗口调用一次下面的命令，然后重新合轨、重新打开听审（见[周六自动开工](../../docs/weekly-auto-production.zh.md)）。手工执行时：

它从 `tts/tts-batches.jsonl` 找到该句所在的窗口（默认 8 句），删掉窗口的 wav，在本机用 `tts_sentences.py --only-ids-file` 重配整个窗口（`--remote`+`--session` 才是 Spark 回退）；`--single` 只重配这一句（batch 1，接受声音身份例外）。之后跑第 7、8 步（`finish_run.py` 与 `review_player.py`），把窗口/这一句请用户再听。没有 `tts-batches.jsonl` 时先按 §6 跑一次（本机会写它），或用 `--single`。

### 10 发布到正式页面

发布前确认 `firebase --version` 可用且 `firebase login:list` 已登录：`publish` 走 `firebase deploy`，没有 CLI 会在部署时直接失败。

只在用户审核通过并要求发布时做。`assets` 的前提，缺一项不生成资产：三语 journal 各有 `l1.preflight`、`l2.consistency` finished；审核收据 `verdict=approved`，`reviewedAt` 不晚于当前时间，`note` 不含「未听审」；英文表人审文件存在。发布过的收据不再改写。`stage2` 可加 `--with-english`：在 stage2 快照上生成英文对照、随第二次部署上线，省第三次部署；仍要 readback/HTTP 核验。未在 Dev 验证合同前保留第三次部署的路径。先跑 `preflight.py --run $RUN --english-package <layer1-srt/english-source.json> --firebase`：英文包证据路径必须能解析（相对路径按仓库根解析），否则第 7 步的英文对照会失败。发布用单一驱动 `sfa_publish.py` + 页面配置 `$EXP/pages/<pageId>.json`（改造2，`DEV-SF-004`）：新页面先复制一份已发布页面的配置（例如 `cp $EXP/pages/if-i-had-more-time-jesus-promises.json $EXP/pages/<pageId>.json`），改 pageId/environment/locales/runs/source/title/meta/verdict 与 `titleCheck`，再跑 `$PUB validate`。配置里显式写 pageId、语言列表、run 目录、窗口、标题/类别/讲员、来源 URL/日期、environment、句数、verdict 路径、英文源包、候选/音频/校验 schema 名与 release id 模板；字段定义见 `pages/page-config.schema.json`，未知字段会被 schema 拒绝，拼错常量会在写资产之前失败。旧版按页复制的驱动只用于尚未迁移的页面和特殊修复路径（撤回、alignment sidecar、fix-content）；路径一律 `Path(...).resolve()`。撤回重建或修正已发布字节走 `published_page_replace`（#1367），不再手写撤回步骤。顺序固定，每步一个子命令：

0. 页面配置：从已发布页面复制一份 `pages/<pageId>.json`，改 pageId/environment/locales/runs/source/title/meta/verdict 与 `titleCheck`（今晚第 8 周用 `mode: table`、`englishTitle: "Jesus marks His own"`、`seriesKey: revelation-comfort-and-hope`），`$PUB validate` 通过再往下。

1. `assets`：生成每种语言的页面、文稿、字幕、MP3 和 release 模板；要求审核收据为 `approved`。文稿 `durationSeconds` 取窗口终点的媒体时间，并逐句跑与 iOS `validateCues` 相同的检查。
2. `baseline`：取线上完整快照。线上 v4/v3 和 v5 的投影只在页面默认语言上不同时，`stage1` 按 v5 重新投影并记下改了哪几页；其他差异一律拒绝。

```bash
# 用装了 jsonschema 的解释器（系统 python3 没有）；.venv 今天可用，bootstrap 出来的是 .venv-sfa
PY=".venv/bin/python"; export PYTHONPATH="packages/production/src:."
PUB="$PY $EXP/sfa_publish.py --config $EXP/pages/<pageId>.json"
$PUB validate                                   # 先确认 pageId、environment、origin、run 与英文包路径
$PUB preflight                                  # 发布门禁：英文包人工批准、回执 approved/reviewedAt、track 哈希、decisions
$PUB assets --out <run>-publish/assets
$PUB baseline --out <run>-publish/baseline
$PUB stage1 --baseline <run>-publish/baseline --assets <run>-publish/assets --out <run>-publish/stage1
$PUB publish-check --snapshot <run>-publish/stage1 --assets <run>-publish/assets --baseline <run>-publish/baseline
$PUB publish --snapshot <run>-publish/stage1    # 需要用户对话授权
$PUB verify --assets <run>-publish/assets --out <run>-publish/http-verification.json
$PUB stage2 --stage1 <run>-publish/stage1 --assets <run>-publish/assets --evidence <run>-publish/http-verification.json --out <run>-publish/stage2
$PUB publish-check --snapshot <run>-publish/stage2 --baseline <run>-publish/baseline
$PUB publish --snapshot <run>-publish/stage2
$PUB readback --stage2 <run>-publish/stage2
$PUB baseline --out <run>-publish/baseline-english
$PUB stage-english-reference --base <run>-publish/baseline-english --out <run>-publish/stage-english
$PUB publish-check --snapshot <run>-publish/stage-english --baseline <run>-publish/baseline-english --require-english-reference
$PUB publish --snapshot <run>-publish/stage-english
$PUB readback --stage2 <run>-publish/stage-english   # 英文对照上线后也要回读
```

`verify`、`readback` 失败时退出码非 0（结果里 `ok=false`），不要只看打印。

- `preflight` 是资产生成前的门禁：英文来源包必须已批准、回执 `approved` 且 `reviewedAt` 不晚于现在、回执里的 `trackWavSha256` 必须等于当前 `run/track.wav`（结论后重配会失败，需要重新听审或按边界第 3 条另存收据）、每个语言 run 的 `decisions.json` 必须记录 sync/publish/标题。旧 run 没有 `decisions.json` 时加 `--allow-missing-decisions` 并在 `run.md` 记明。
- 标题门禁：`titleCheck` 缺省视为失败（旧配置可加 `--allow-missing-title-check`）。`check-title` 可单独跑：按英文标题在标题表定位行，`mode: table` 要求每语标题等于 `meta.<locale>.series + " · " + 表中该语标题`，并核对 zh 系列名等于表章节名；`mode: published` 用 `publishedTitles` 冻结已发布标题；`mode: approved_exception` 必须写 `reason` 与 `approvedBy`。表里登记过「已发布 vs 本表」差异的周次会给出提示。
- `publish-check` 是每次 deploy 前的哈希绑定检查：catalog ↔ release ↔ page/content/captions/audio、`/english-reference/<pageId>.json` 与 `weekly-announcements-v1.json` 必须绑定当前 release/content/captions 哈希；`--baseline` 还会扫出仍引用旧 release/content/captions 哈希的文件。**第一次部署（stage1）用 `--assets <assets 目录>`**：此时页面还没进 catalog、release 也还没进快照，这个模式核对 `assets/releases/*.json` 与快照 `public/` 的资产哈希，并确认 catalog 尚未含本页；stage2 与英文对照部署前的检查不带 `--assets`。它覆盖旁路三件套里的英文对照与公告；统计目录 `catalog.json` 在 `sermon-feedback-api` 仓库，仍按本节手动同步。
- `preflight` 也检查每语 journal 里有 `finished` 的 `l1.preflight`（缺则失败；旧 run 可 `--allow-missing-journal-gates`）；`l2.consistency` 缺只告警。这正是第 5 步末必须跑完整 preflight 的原因。
- 公告 sidecar `weekly-announcements-v1.json` 与统计目录 `catalog.json`（在 `sermon-feedback-api` 仓库）不由驱动生成：发布后按下面清单手动重生成/同步；如果快照里已有公告侧车，可在最后 `publish-check` 加 `--require-announcements`。
- `stage2` 也可以加 `--with-english`，把英文对照并进第二次部署，省第三次部署。
3. `stage1` → `publish`：第一次部署，只加资产（和上面的投影修正）。
4. `verify`：逐个 GET 新资产比对 SHA，MP3 查 Range。
5. `stage2` → `publish`：第二次部署，release 与 v5/v4/v3 目录。
6. `readback`：回读线上目录和 release，与 stage2 逐字节比对。
7. `baseline` → `stage-english-reference` → `publish`：第三次部署，加 `/english-reference/<pageId>.json`。App 的字幕和全文靠它显示英文；没有它，页面照常能播，但只有译文（2026-10-22 播客首次发布就漏了这一步）。它的英文逐单元取自已人工批准的英文来源包，并绑定每种语言 release、文稿、字幕的哈希，所以必须在 release 上线之后生成；以后任何一种语言的 release、文稿或字幕变了，都要重新生成并部署这个文件，否则 App 会悄悄不显示英文。英文来源包未经人工批准时这一步会拒绝，先补英文审核。

**旁路三件套（release、文稿或字幕的哈希一变就重生成）**：这三个文件不在 release 包里，漏一个就是页面能播、App 里缺东西：

1. `/english-reference/<pageId>.json`：App 的字幕与全文靠它显示英文，必须在 release 上线后生成。
2. 统计目录 `catalog.json`：`sermon-feedback-api` 的来源目录要含本页每条音轨的当前 MP3 哈希，否则该页赞踩与收听统计全部 400（`DEV-USAGE-001`）。
3. 公告 sidecar `weekly-announcements-v1.json` 与海报收据的 release／sourceIdentity 绑定（`DEV-SF-005`）。

做法：部署前先列出仍引用旧哈希的文件（`grep -rl "<旧 release sha256>"` 对快照或线上目录），逐个重生成，再部署；`verify`／`readback` 要覆盖这三项。

每次 `publish` 都要用户在对话里授权；权限检查拒绝时不要绕过，把命令交给用户。发布后按 App 的读取路径（目录 → release → 文稿与字幕）再查一遍线上文件，然后请用户在手机上刷新确认。

发布后清单，每项一条证据，缺项写进报告：

1. 统计目录：`sermon-feedback-api` 的 `catalog.json` 含本页每条音轨的当前 MP3 哈希，三语 `/api/session` 返回 200（`DEV-USAGE-001`）。2026-10-24 两次漏同步，共丢约两小时上报。
2. 旁路绑定：撤回、重建或任何 release 哈希变化后，重新生成英文对照、公告 sidecar `weekly-announcements-v1.json` 和海报收据的 release／sourceIdentity 绑定；先列出所有引用旧哈希的文件再部署（`DEV-SF-005`）。
3. 手机确认与三语浏览器 smoke。
4. 当天导出运行报告并开 PR；重建也是一次运行。

撤回重建的页面在撤回部署到 release 上线之间会从目录消失几分钟（2026-10-24 约 3 分钟），先告诉用户再部署。

**发布到 Dev（实验页）**：目标是 `ai-for-god-sermon-audio-dev` / `https://ai-for-god-sermon-audio-dev.web.app`，channel `dev`。`publish_podcast_page.py` 写死 production（`stage()`、`baseline()` 的 environment、`ORIGIN`、句数、run 目录名、verdict 路径），复制后必须改成 dev 并参数化这些值，不能只改顶部常量（2026-10-23 实测）。Dev 目录有 25 页，v4 还有 v5 没有的 edition fan-out（26 页）；`baseline` 用 `allow_default_locale_drift=True`，`stage1` 修默认语言漂移。复制后逐项核对这份清单，缺一项就会出现「Dev 看得到、正式看不到」或反过来：pageId、语言列表、run 目录名、窗口起止、标题/类别/讲员、来源 URL 与日期、`environment`（production→dev）、`ORIGIN`、句数、verdict 路径、`allow_default_locale_drift`。部署前 `grep -n "ENVIRONMENT\|ORIGIN\|SITE\|environment=" <驱动>` 应只剩 dev 的那几行（`packages/production/src` 是导入路径，不算）。

**片段页的英文对照**：规范 `build_reference` 要求页面覆盖英文来源包的全部单元，10 分钟片段只有连续子集，会被拒绝（2026-10-23 在本地合成快照验证）。用 dev 驱动里的 `build_clip_reference`：沿用同样的审批/哈希检查，只把覆盖改成连续有序子集；先在本地合成快照上验证每种语言的 `blocks` 等于本页句数（例如 187），不是整期 746。以后给规范 builder 加子集模式时，保留“整期页必须全覆盖”的检查。

页面、文稿、字幕的路径是固定的：`/pages/<pageId>/<locale>/index.html`、`/content/<pageId>/<locale>.json`、`/captions/<pageId>/<locale>.json`。正式版 App 遇到别的路径会把这种语言、乃至整页隐藏（开发版不做这项检查，所以开发版里看得到不代表正式版看得到）。要修已发布的文稿或字幕，就在原路径写入修正后的字节，先部署、HTTP 核验，再部署改了哈希的 release 和目录；不要换新路径。发布合同 `validate_v2_release_target` 会拒绝不在固定路径上的 release。

列表里的小标题只来自目录页面的 `displayCategory`（两个早期页面在 App 里写死为“正式播放版”）；新页面要显示小标题，就在 v5 页面上写这个字段，投影会带到 v4/v3。

### 10.5 大纲与默想（学习内容）

每个正式页面都带本语言的**大纲**和**默想**（App 的四产品之一）。规则：

1. **来源**：从已批准的英文全文和当周已定稿译文写，不改经文、不加原文没有的论点；每节给出 `sourceUnitIds`（本页 `sentences.jsonl` 的 `sourceUnitId`），经文出处写清。术语用[共享术语表](../../docs/series-terminology.zh.md)的本系列条目。
2. **审核是人的**：`sermon-study-review-v1` 的 `humanApproval: true` 只能来自用户对这份文本的批准；代理草稿、代理自查都不算。未经用户批准就不发布，页面保持没有学习内容。
3. **冻结与发布**：

```bash
python3 $EXP/build_study.py --out artifacts/sentence-first-agent/<run>-study     # 文本、artifact、review、元数据/窗口批准、products.json、哈希
python3 $EXP/publish_study.py build                                              # 学习页 HTML + v3 release 草稿
python3 $EXP/publish_study.py assets                                             # 快照 A：页面学习段 + /study 文件（pending 替换）
.venv/bin/python experiments/sentence-first-agent/publish_sat400_v2.py publish --snapshot <A>
python3 $EXP/publish_study.py verify                                             # GET/SHA 核验页面、文稿、大纲、默想、products
python3 $EXP/publish_study.py finish                                             # 快照 B：v3 release（四产品）+ 目录 + 对齐 sidecar
.venv/bin/python experiments/sentence-first-agent/publish_sat400_v2.py publish --snapshot <B>
# 重新生成并部署 /english-reference/<pageId>.json（release 哈希变了）
```

4. **合同**：release v3 恰好七个资产（page/content/audio/captions/outline/meditation/product_manifest），`fourProducts` 十个哈希；`contract.validate_public_study` 会核对 artifact、review、manifest、content 与 candidate 哈希。`products.json` 的 `contentSha256` 是文稿文件哈希，`candidateSha256` 由 `products+metadataApproval+content` 推导。
5. **改内容**：改 `build_study.py` 里的文本 → 重建 artifact 与 review → `publish_study.py build/assets → publish → verify → finish → publish` → 重新生成英文对照。只改字节不改身份时也可以直接用 `published_page_replace`（页面本地新增只允许 `/study/<pageId>/`）。
6. **状态**：`outcome` 只代表文本就绪；发布以部署版本、`validate_public_study` 线上核验和英文对照重新上线为准。设备、现场、推送仍是各自的 `not_run`。

### 10.6 发布意图、完成信号与部署粒度（2026-11-07 复盘整改，强制）

完整规则见[发布门禁](../../docs/sentence-first-agent-publish-gate.zh.md)。三条硬规则：

1. **一个发布意图一批做完**：页面/assets/release/目录/英文对照/对齐/手册条目/统计目录同批构建、
   同批部署（计划内 ≤3 次），不得发布后单改身份字节（标题、文稿、音轨、字幕、页面 HTML）。
   要改就开新的发布意图。
2. **release 一变，四件下游同批重做**：`/english-reference/`、对齐绑定（sidecar + 每语索引 + 目录）、
   手册条目（`weekly_guide_staging candidate`，`operation: update` 要带旧条目 SHA 与原因）、
   反馈统计目录。任何一件留到「下次」都算未完成。
3. **部署后、smoke 前必须过 gate**，退出码 1 阻断收尾（smoke/报告/发布宣布）：

```bash
PYTHONPATH=packages/production/src:. .venv/bin/python tools/ops/sfa_publish_gate.py \
  --page-id <pageId> --origin https://ai-for-god-sermon-audio.web.app \
  --require-guide --require-alignment \
  --json-out artifacts/sentence-first-agent/<run>-publish/publish-gate.json
```

候选快照构建完先在 dev/staging 跑一遍；正式部署后对 production 再跑一遍。产出 `publish-intent.json`
随运行报告归档。手册与对齐不是可选项：页面具备对应能力/条目时必须带这两个开关。

#### 八条整改（2026-11-07 第 9 周复盘）

| # | 整改 | 依据 | 落点 |
|---|---|---|---|
| 1 | 开跑前先把七件套写进 `run.md` 并填「本轮/不交付」 | 首轮漏现场对齐、研读手册、统计目录三件，用户追问才补 | §0.3 + `prepare_clip.py` 模板 |
| 2 | 完成信号只认带 `--require-guide --require-alignment` 的 gate + smoke（含 `/api/session`） | 首次 gate 不带开关返回 pass，被当成收尾 | 本条规则 3 + gate 文档 |
| 3 | 英文包在 assets 前先跑 `published_english_reference.build_reference` 干跑（对候选快照） | 包缺 `approvedWindow.evidence`/`transcript`/`review.evidence`，部署后才暴露 | §10 步骤 1 前的预检 |
| 4 | 候选快照阶段先跑 gate，再首次部署（三处都要跑，不是只跑线上） | `content.drift` 是线上 gate 才发现的 | 本条规则 3 |
| 5 | 精简后先 `lag_loop --check-only` 估收敛，再一次全量重配 | 三语各做了一轮全量重渲（22 分钟） | §7 落后回环开头 |
| 6 | 对齐索引绑**已发布 MP3** 的 sha，`track.wav` 只用于听审收据 | 绑 `track.wav` 触发 `Invalid fingerprint binding` | §10 对齐步骤 |
| 7 | 手册/页面/海报标题统一取 `docs/series-sermon-titles.zh.md`；工具常量随表更新 | 手册第 9 周标题与标题表不一致，bind 被拒（`b1180124`） | §10 手册步骤 |
| 8 | 发布型子命令与发布返工也走 `run_journal` | journal 记 1h27m/计算 3m17s，实际墙钟 2h57m | §11 + `DEV-SF-007` |
| 9 | 对齐 sidecar 必须与 catalog 的 release 哈希一致；release 一变就重绑 | 并发代理改页面后 sidecar 停在旧 release，旧门禁没查这条，照样 pass | `sfa_publish_gate` 的 `alignment.sidecar.release.<locale>`（2026-11-07 补） |
| 10 | 标题区四端同一套行：系列 / 标题 / 日期 · 讲员 / 经文；标题以「系列 · 」开头（播客批准格式）时不再单列系列 | 2026-11-24 核对：网页不显示系列、iOS 不显示经文、静态页两样都没有、播客系列在 iOS 出现两次 | `tools/ops/page_heading.py`（web `headingLines`、iOS `SermonHeading.displayedSeries` 同规则）；gate 的 `<locale>.page.heading` 对照文稿 JSON 检查静态页。此前发布的静态页是旧模板，重新发布该页后才会通过 |

### 10.7 发布后三项旁路（对齐、研读手册、统计目录）

这三项与页面共享同一套 release 哈希，漏一项就是「页面能播、App 缺东西」。2026-11-07 第 9 周
第一轮就是漏了这三项、用户追问后才补，所以写在这里当固定步骤；完成后必须重跑
`--require-guide --require-alignment` 的 gate。

**现场声音对齐（iOS 现场音频对齐）**

```bash
# 1) 源指纹只算一次（相对媒体 0 → 窗口终点）
SHA=$(shasum -a 256 <media.mp4> | cut -d' ' -f1)
node packages/fingerprint/bin/build_fingerprint_index.mjs --mode precompute \
  --source <media.mp4> --source-sha "$SHA" --start 0 --end <windowEnd> --out <run>/source-landmarks.json
# 2) 每种语言 bind 到**已发布 MP3**（不是 track.wav；合同要求等于 release 的 audio asset 哈希）
node packages/fingerprint/bin/build_fingerprint_index.mjs --mode bind \
  --precomputed <run>/source-landmarks.json --precomputed-sha <上一步 sha256> \
  --source-sha "$SHA" --start 0 --end <windowEnd> --track <assets>/public/media/<pageId>/<locale>.mp3 \
  --page-id <pageId> --out <run>/index-<locale>.json
# 3) sidecar：/alignment/<pageId>.json —— 用工具生成，别手搓（手搓过四次口径错误）：
.venv/bin/python tools/ops/build_alignment_sidecar.py --public <快照>/public --page-id <pageId> \
  --index zh-Hans=<run>/index-zh-Hans.json --index ko=<run>/index-ko.json --index es=<run>/index-es.json \
  --write            # 默认 dry-run；release 哈希取文件字节、窗口与 content 的 sourceWindow 对齐
# 4) 重绑 v5/v4/v3 目录（原地写；必须经 run.py，直接 python -m 会因没有 DeliveryBackend 报错）：
.venv/bin/python tools/ops/run.py delivery.published_alignment_catalog --public <快照>/public --page-id <pageId>
# 5) 目录重绑之后再重新封存（顺序不能反：封存记录目录哈希和完整文件清单），否则 deploy 报
#    Baseline catalog differs / incomplete；快照要含 sidecar + 三个索引 + 新目录，再走 guarded publisher 部署：
.venv/bin/python tools/ops/reseal_snapshot.py --snapshot <快照>
# 6) 核验：GET sidecar 200、三个索引 200 且 sha 与 sidecar 一致、gate --require-alignment pass
```

**研读手册**

```bash
# 标题先从 docs/series-sermon-titles.zh.md 取；工具里的周次常量与表不一致就先改常量再 stage
python3 tools/ops/run.py delivery.weekly_guide_staging stage \
  --source <series-guide.zh-Hans.md> --cuv <cuv-1919-revelation.json> --output <忽略目录>/v1
python3 tools/ops/run.py delivery.weekly_guide_staging candidate \
  --staging <上面的 v1> --snapshot <线上快照> --environment production \
  --bindings <bindings.json> --source <…> --cuv <…> --output <忽略目录>/candidate \
  --rich --english <en-extracted.txt> --evidence-dir <已核对原页截图目录>
# candidate 会保留既有条目与资源；部署后 GET /weekly-guides/manifest-v1.json 核对新条目
```

`--rich` 需要 22 张已核对原页截图（`weekly_guide_rich.CHECKED_PAGES`）；截图不全时不要退回 v1，
已知错误页（第 5、9 周）禁止按 v1 发布。手册是机器译稿：清单顶层保持
`review=machine_translation_not_human_reviewed`、`humanApproval=false`。

**统计目录（`sermon-feedback-api`）**

```bash
# 取当前线上目录（最近一次部署的 source/catalog.json），按 week/trackId/audioSha256/cues 追加本页三语：
#   week = <页面日期>；trackId = <pageId>-<locale>-<MP3 sha 前12位>；audioSha256 = 已发布 MP3 sha；
#   cues = content 的 cue 列表（id 从 "0" 递增，blockId null）；weekIds 追加该周
# 只换 catalog.json、函数代码沿用线上 revision；源目录放到新的忽略目录后部署：
gcloud functions deploy sermon-feedback-api --project=ai-for-god-caption-dev --gen2 --region=us-west1 \
  --runtime=nodejs22 --entry-point=sermonFeedback --source <新目录> --trigger-http --allow-unauthenticated \
  --service-account=sermon-feedback-runtime@ai-for-god-caption-dev.iam.gserviceaccount.com \
  --build-service-account=projects/ai-for-god-caption-dev/serviceAccounts/sermon-feedback-build@ai-for-god-caption-dev.iam.gserviceaccount.com \
  --docker-repository=projects/ai-for-god-caption-dev/locations/us-west1/repositories/sermon-feedback \
  --memory=256Mi --cpu=1 --concurrency=20 --min-instances=0 --max-instances=2 --timeout=15s --quiet
# 核验：本页三语与上一周三语 POST /api/session 全部 200（key = week + trackId + audioSha256）
```

### 11 结束

（仅 Spark 回退时）`finish` 关闭会话，再按会话标签删掉停止的容器（`docker rm $(docker ps -aq --filter label=tongxing.spark.session=<session>)`）。按[运行报告](../../docs/test-run-retrospective.zh.md)导出本次报告：`sfa_publish.py readback` 通过时会自动运行 `tools/development/export_production_report.py`，把各语言、`-source`、`-review`、`-publish` 等同词干目录导成一份报告（超过 2 MB 时自动拆出 `-publish`），并把这些目录的文本证据传到私有证据库；同时默认用 `workflows.dual_pdf.content_json_pdf --gcs-uri` 把本周中英对照阅读版渲染到该语 run 的 `reading-pdf/`，再把 PDF 与 `.qa.json` 存到 `gs://sermon-zh-artifacts-ai-for-god/sundays/<日期>/reading-pdf/`（上传前复查桶是统一访问且禁止公开，上传后按 MD5 与本地字节比对，QA 记对象 generation；失败只打印原因，不改发布结果与退出码，`SFA_READING_PDF=0` 关闭）；`readback` 没通过、生产中止，或之后又做了替换、对齐、手册、海报时，手动运行 `.venv/bin/python tools/development/export_production_report.py <任一运行目录> [--also <共享目录>]`。它只写被忽略的 `artifacts/run-reports/`，公开仍是单独一步 `publish_run_report.sh`（[每周迭代链路](../../docs/design/weekly-iteration-loop.zh.md)）。各脚本经 `runlog.py` 写 `journal.ndjson`、`outcome.json`、`timings.tsv`；导出器自动出墙钟/计算/等待/返工。人工听审由代理在发出和收到结论时补 `waiting`/`resumed`。发布型子命令（assets、stage、publish）也经 `runlog.py` 写 outcome 与 timings，否则报告里发布阶段没有时间（`DEV-SF-007`）。导出前跑一次 `state_check.py --run $RUN --all --source-run $RUN --units --record`：每个 DeepSeek 阶段的实时状态与事件流重算结果必须一致、且没有未覆盖的句子，否则先修再导出；`state-check.json` 就是这条证据，导出器会把它写进报告的「DeepSeek 状态」一节（一致/不一致、各阶段窗口与句数、未覆盖句数）。CI 恢复后同名的 `tests/test_sentence_first_state.py` 与 `tests/test_state_check_cli.py` 会随 `run_unittest_ci.py` 的发现一起跑。重建、热修、海报、统计目录同步各自导出报告，不并入主报告。本轮新写或改过的驱动随报告 PR 一起提交，开自己的分支，不推到已合并的分支上。

发布后保留小文本表（`sentences.jsonl`、`translations.jsonl`、`speech.jsonl`、`speakers.json`、`review.json`、`schedule.json`、`run.md`、审核表），只删 `tts/`、`slices/`、`clip.wav`、`track.wav`、`dub*.mp4`；否则下一轮无法 resume 或复用讲员分配/已批准译文（2026-10-23 实测：上一期 run 目录被清理，只能从 Spark 拉回 `speech.jsonl`）。清理前把保留清单写进 `run.md`，删完 `test -f` 逐个核对，确认该有的小表都在（单讲员没有 `speakers.json`）。

## 完成的样子

每种语言的 `run.md` 能让另一个人复现：来源、窗口、模型与 checkpoint、每步的决定、改过哪些句、用户结论、每步用时。审核收据在审核目录；音频留在本机；发布了的话，报告里写明线上版本号和哪些检查没做。发布的页面要同时满足：每种语言在正式版 App 的解码规则下都能显示（固定路径、文稿时间），英文对照已上线且每一句都有英文。缺英文对照不算发布完成。整期用 batch 8；配音在本机单路（§6 的 dry run 内存准入通过、`tts-log.jsonl` 无内存下滑）；同步 run 的 `lag-loop-report.json` 必须 `gate.clean=true`；每条可审前 `finish_run.py` 一并生成 `review.mp3`/`review-player.html`；改句按窗口重配；开工用 `sfa.py start`（含 `preflight --stage setup`），发布前 `preflight.py` 通过；审核用 `review_player.py`；合并后跑 `consistency_check.py`；ASR 分诊（`asr_triage.py`）仅历史可选，不是可审或发布条件；`--pool-replicas 8` 的链路目前未打通（`spark_session_job.py` 不接受 `tts-pool`、日志名与 `finish_run` 拉取不一致），**修好前不要用**；双讲员先按每讲员一条 `--voice` 排队。

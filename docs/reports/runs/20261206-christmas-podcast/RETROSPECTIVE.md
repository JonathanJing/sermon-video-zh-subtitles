# 复盘：20261206-christmas-podcast（第 1 周三人播客《爱我们的神看重被轻看的人》)

数据见同目录 INDEX.md 和 manifest.json。

## 结论先行

- **交付类型**：`four_layer_release` 的播客页（`mediaType=podcast`，类别「证道播客」），三语 zh-Hans / ko / es。
- **最终状态**：正式站 `https://ai-for-god-sermon-audio.web.app` 页面 `if-i-had-more-time-our-loving-god-wants-the-unwanted` 三语上线。两次部署：assets `9ca685b907ba4227`、release 与目录加英文对照 `f5c9f595b8bb9739`；`readback` 7/7 通过，`sfa_publish_gate` = pass（failed 空），三语页面/文稿/字幕/MP3 与英文对照 smoke 全部 200，MP3 Range 206。
- **音轨**：独立音轨、自然语速、不跟视频钟；zh 1949.4 s（32:29）、ko 2208.2 s（36:49）、es 2098.4 s（34:58）；MP3 192 kb/s，39.0 / 44.2 / 42.0 MB。
- **审核**：英文表与讲员归属由用户 2026-12-08 10:54 PST 批准；三条整轨用户 2026-12-08 12:10 PST 明确「三条整轨都听完，记 whole_track」。审核收据 `human-review-verdict.json` 绑定三条 `track.wav` 与 `review.mp3` 的 SHA-256。
- **新讲员**：Esther Chung 用本期 37 段、363.6 s 训练了单讲员 SFT checkpoint（`4ced07d0…`），三语试听后由用户确认三种语言都可用于配音。单期素材，属于训练工程 smoke，泛化未经证明。
- **证据边界**：翻译为 Opus 初译 + 独立 Opus 保真审计（机器复核），不是逐句人工审校；无现场对齐 sidecar、无研读手册（播客页合同不含）；统计目录未同步、真机与推送 `not_run`。

## 总时间

墙钟 **08:53 – 12:16 PST（约 3 小时 23 分）**，从下载到发布门禁通过。

| 阶段 | 时间 | 性质 |
|---|---|---|
| 下载、音频提取、Cohere 词时间 | 08:53–09:10 | 计算（约 17 分） |
| gpt-transcribe 文本 + 三讲员说话人区分 | 09:10–09:35 | 计算（约 25 分，含并发限流返工） |
| 句表、基频归类、代理校正 | 09:35–09:45 | 计算 |
| Esther 声音训练（2 epoch） | 09:28–09:41 | 计算（约 13 分，与上一步并行） |
| 三语翻译 + 独立审计 | 09:45–10:00 | 计算（约 15 分） |
| 配音（9 路，单路串行） | 10:03–12:02 | 计算（约 2 小时） |
| 合轨、审核表、播放器 | 10:43–12:04 | 计算（三种语言各一次） |
| 收据、preflight、两次部署、readback、gate、smoke | 12:05–12:16 | 计算（约 11 分） |
| 人工：英文表与音色确认、整轨听审 | 与计算重叠 | 用户 10:54、12:10 两次结论 |

计算约 3 小时，其中配音占约 2 小时；人工等待与计算基本重叠，没有空挡。上一轮同类运行（2026-11-22 双人播客）墙钟 2 小时 40 分、493 句、两条讲员；本轮 620 句、三条讲员、三种语言共 1,860 次合成，时间更长主要是渲染在单路上串行。

## 各层模型、耗时与速度

| 层／阶段 | 模型或后端 | 调用次数 | 计算耗时 | token 或音频秒数 | 速度 | 费用 | 证据 |
|---|---|---|---|---|---|---|---|
| L1 词级时间 | CohereLabs/cohere-transcribe-2.0，本机 MPS | 1 | 50 s | 1,927 s / 6,616 词 | ≈38× 实时 | 0 | `layer1/cohere-raw.json` |
| L1 文本 | OpenAI `gpt-transcribe`，9 块 | 9 | ≈110 s | 1,927 s / 6,176 词 | — | ≈$0.22（估算） | `layer1/gpt-transcribe-chunks.json` |
| L1 说话人区分 | OpenAI `gpt-4o-transcribe-diarize`（Eric、John 已知声音参考） | 9（240 s 分块 × 2 并发） | ≈20 分墙钟 | 867 段 | ≈0.4× 实时 | 未结算 | `openai-asr/openai-diarize-raw.json` |
| L1 匿名标签归类 | 本机基频（librosa yin），每标签 12 段中最长者 | 9 标签 | <2 分 | — | — | 0 | `layer1/label-pitch.json` |
| L1 句表与校正 | 本机对齐 + 代理校正 | — | <10 分 | 620 单元 | — | 0 | `layer1/anchor-manifest.json`、`english-corrections.json` |
| 新讲员训练 | Qwen3-TTS 12Hz 1.7B Base 单讲员 SFT，本机 MPS fp32、sdpa、batch 1、lr 2e-6 | 2 epoch | ≈13 分 | 363.6 s / 37 段 | — | 0（本机 GPU） | `artifacts/esther-voice-training/training-report.json` |
| L2 初译 | Claude Code CLI `opus` 2.1.292 | 12 分片 | zh 108–134 s／片，ko 134–187 s，es 108–121 s | 620 句 × 3 语 | — | 订阅额度，未结算 | `translate/`、`opus-tasks-*.json` |
| L2 独立审计 | Opus 只读 | 3 | 约 90 s／语 | zh 1 条（中，采纳）、ko 1 条（低，记录）、es 2 条（1 中采纳、1 低记录） | — | 订阅额度 | `review.json` 的 `revisions`／`notes` |
| L2 一致性 | `consistency_check.py`、`spoken_forms.py` | 6 | <10 s | 三语 | — | 0 | `journal.ndjson` |
| L3 配音 | Qwen3-TTS 1.7B Base × 3 checkpoint（eric_pilot / john_thomas / esther_chung），MPS float32 batch 8，单路锁 | 9 路 | zh 2,298 s、ko 2,367 s、es 2,210 s 墙钟 | 1,860 句 | 0.78–0.88× 实时 | 0（本机 GPU） | `tts/tts-log.jsonl`、`tts-batches.jsonl` |
| L3 合轨 | `trim_tts_silence.py` + 逐句加速（≤1.15）+ `finish_run.py` | 3 | ≈2 分／语 | zh 5,525 WAV | — | 0 | `track.wav`、`schedule.json`、`tts-silence-trim.json`、`speed-fit.json` |
| L4 构建与发布 | `sfa_publish.py` + Hosting 增量发布 | 2 次部署 | ≈11 分 | 13 + 7 个文件 | — | 0 | `stage1/`、`stage2/`、`http-verification.json` |

## 错误

| 层／阶段 | 现象 | 原因 | 发现时机 | 处理 | 回归测试 | 提交或 PR |
|---|---|---|---|---|---|---|
| L1 | 6 并发跑说话人区分，13 分钟一个响应都没有 | API 侧并发限流，2 MB 请求排队 | 等待超时 | 改成 240 s 分块 × 2 并发 | 9 块全部返回、867 段 | 本轮 `run.md` |
| L1 | 240 s 槽位复用了 1,350 s 的旧 chunk | 脚本按文件名判断已存在，没校验时长 | 首个响应迟迟不回 | 删掉 chunk 与缓存重跑 | 音轨时长与块区间一致 | 本轮 `run.md` |
| L1 | 9 个匿名标签，其中一个是 Eric | 分块后每块独立编号未知说话人 | 基频统计 | 152–170 Hz 的五个并给 Esther，94.7 Hz 的还给 Eric | 三人时长与对话逻辑一致 | `mapping.json`、`label-pitch.json` |
| 训练 | `flash_attention_2`/bf16 在 MPS 不可用 | 官方脚本写死 CUDA | 首次 smoke | 三处补丁：sdpa、float32、无 mixed precision | 训练与推理均跑通 | 本轮 `training-report.json` |
| 训练 | `Only support 24kHz audio` | 训练器要求 24 kHz | 首次 smoke | 切片改 24 kHz mono | 37 段全部编码成功 | 同上 |
| 训练 | 第 3 个 epoch 墙钟从 3 分钟涨到 11 分钟以上 | 7.7 GB checkpoint 每次落盘到 Synology Drive，MPS 吞吐下降 | 监控 | 在第 2 个 epoch 后停止，用 `checkpoint-epoch-1` | 试听与推理通过 | 同上 |
| L3 | `Unsupported speakers: ['eric_geiger', ...]` | `--only-speaker` 比较的是 `speech.jsonl` 的 speaker key（`eric_pilot`），我写成了 speakerId | 第一路渲染立即失败 | 改 `review.json` 的 speakers 映射并重建 speech | 三语 speech 的 speaker 全部对上 Registry key | 本轮 `run.md` |
| L3 | 渲染吞吐只有约 15 句/分钟 | 同机 Dante 虚拟声卡、Spotlight 索引与桌面进程争用 CPU | 观察 | 未处理，记录在案 | — | 待登记 |
| L2 | es/ko 审计报 `review.json` 不存在 | 只有 zh run 建了 `review.json` | 审计启动即失败 | 补两份再跑 | 两条审计完成 | 本轮 `run.md` |
| L4/海报 | 810 缩略图二维码校验失败（`found 1`） | 整图降采样把长链接码（45 模块）的模块边缘插值糊掉；1080 原图与 900 缩放都能解 | 渲染器自检 | 缩略图按预览比例重画两枚二维码（位置与边长同版面，模块不插值） | 两张图各解出 2 个、payload 逐字一致 | PR #1693 |
| L4 | 私有证据上传失败 | evidence store 的 bundle 路径按 layer1 固定，与 2026-11-21 的记录冲突 | 发布后自动导出 | 报告已生成本地版本，记入遗留 | — | 待重推 |

## 可以改进的地方

| 类别 | 改进 | 依据 | 预期收益 | 负责人 | 跟踪 |
|---|---|---|---|---|---|
| 合同 | 三人及以上播客要有正式的说话人路由 producer | 本期靠「已知参考音 + 基频归类 + 逐词投票」拼出三人归属，没有 schema | 换人或重叠多的一期不必重做判据 | 生产代理 | `DEV-POD-001` |
| 训练 | 训练产物先写本地盘再移动到证据目录 | 每次 7.7 GB 落盘让 epoch 从 3 分钟变 11 分钟 | 同样数据能跑 3 epoch | 本地模型开发者 | 新增 |
| 流程 | `sfa.py start` 支持从 anchor manifest 直接建 run 并写 decisions | 本期手工跑 `prepare_clip` 再手写 decisions 与 run.md | 少一次编号与路径错位（本期 `--run` 误写成路径写到仓库根一次） | 工具维护 | 新增 |
| 渲染 | 开工前检查重 CPU 进程（Dante、Spotlight、桌面端） | 15 句/分钟，参考机单路能到 20+ | 三语配音可能省 30–50 分钟 | 生产代理 | 新增 |
| 发布 | 私有证据 store 的 bundle 路径带运行身份 | 与 2026-11-22 复盘同一项，本轮再次撞名 | 云端复盘可读 | 工具维护 | 新增 |

## 复盘要点（收尾补）

### 时间账（实测）

| 段 | 分钟 | 说明 |
|---|---|---|
| L1（词时间 + 文本 + 区分 + 句表 + 校正） | 42 | 含一次并发限流返工与一次陈旧分块返工 |
| Esther 训练 | 13 | 2 epoch；与 L1 尾段并行 |
| L2（三语初译 + 审计 + 读法） | 17 | 12 个分片并行，审计串行 |
| L3（9 路渲染） | 119 | 单路串行，占全程一半以上 |
| 合轨与审核材料 | 12 | 三语各一次，分散在各语言渲染结束后 |
| L4（收据到发门禁） | 11 | 两次部署 + 核验 + 回读 |
| 海报与渲染器修复 | 9 | 含一次失败重渲与三组定位实验 |

端到端 08:53–12:16 为 3 小时 23 分（发布），到海报 13:26 为 4 小时 33 分（其中 12:16–13:22 是等你指示，不算生产）。

### 归一化对比（与上一期双人播客）

| 运行 | 句数 | 讲员 | 语言 | 渲染 | TTS 墙钟 | 端到端 / 句 | TTS / 句 |
|---|---|---|---|---|---|---|---|
| 本期 20261206 | 620 | 3 | 3 | 9 路单路 | 6,875 s（1,860 句） | **19.7 s** | **3.70 s** |
| 上一期 20261122 | 493 | 2 | 3 | 6 路（中文双路） | 5,292 s（1,479 句） | 19.5 s | 3.58 s |

多一位讲员、多 26% 的句子，端到端每句只多 0.2 s——因为本期渲染真正受限于 CPU 争用而不是讲员数。真正的成本变化是**人工听审时长**（三条整轨 vs 三条，句数无关）与**训练一位新讲员**（13 分钟 + 三语试听）。

### 三条教训

1. **数据形状要在大规模渲染前验证一次**。讲员 key 写成 speakerId（`eric_geiger` vs `eric_pilot`）导致第一路渲染瞬间失败；如果当时直接排了九路，代价会是九次重启。一次一句的 dry run 只要 20 秒。
2. **共享渲染器要按最终消费者的分辨率自检**。海报 1080 过得去、810 过不去，靠渲染器自带的 QR 识别才发现；同类问题（缩略图、App 预览、通知卡片）都该在生成端用目标尺寸验证，而不是靠人眼看。
3. **新讲员的成本不在训练，在听审**。训练 13 分钟、三语试听 3 条；真正决定能不能上的是用户对三语的逐语判断，这一步不能并行、不能代劳，排期时要放在关键路径上。

### 需要登记的新增项

| 项 | 问题 | 建议跟踪 |
|---|---|---|
| 三人及以上讲员路由 | 目前靠「已知参考音 + 基频聚类 + 逐词投票」现场拼 | `DEV-POD-001` |
| 训练产物落盘位置 | 每次 7.7 GB 写进同步目录，epoch 从 3 分钟变 11 分钟 | 新增 |
| 渲染前的重负载检查 | Dante 虚拟声卡与 Spotlight 索引让单路吞吐掉到 15 句/分钟 | 新增 |
| 页面徽章按 reviewMode 生成 | 三语徽章文案手写，容易与实际听审范围不一致 | 新增 |
| 播客页统计目录 | 播客页的 catalog.json 仍要人工同步另一个仓库 | `DEV-USAGE-001` |
## 实际覆盖范围

- **L1**：执行（下载、Cohere 词时间、gpt-transcribe 文本、三讲员说话人区分、基频归类、620 句句表、5 处代理校正、用户批准英文表与讲员归属）。未执行 MFA 与正式 Layer 1 机器裁判。
- **L2**：执行（三语 Opus 初译、独立 Opus 审计、口播读法、一致性检查）。机器审计不是逐句人工审校。
- **L3**：执行（三语 × 三讲员本机 TTS、静音裁剪与逐句加速、合轨、review MP3、逐句播放器、审核收据）。用户声明三条整轨听完，收据记 `reviewMode=whole_track`。未执行回转写（2026-10-28 退役）。
- **新讲员**：执行（单期语料、2 epoch SFT、三语试听、用户逐语确认、Registry 与 adapter 改绑）。单期素材，泛化 `not_run`。
- **L4**：执行（页面/文稿/字幕/MP3、release v2、v5/v4/v3 目录、英文对照、gate、smoke）。对齐 sidecar、研读手册、统计目录、真机与推送 `not_run`。

## 遗留状态

- 统计目录（`sermon-feedback-api` 的 `catalog.json`）未同步本页三条音轨；该仓库不在本机，`/api/session` 未验证。
- 私有证据 store 上传失败（见错误表）；`private-evidence.json` 记录了所需的 store URI。
- 海报未制作：按规范要在页面 HTTP 核验之后单独做，且没有用户指示不上传、不外发。
- 未做真机 App 播放验收与推送（`not_run`）。
- 本机 `artifacts/` 内 1,860 句 WAV、三条 track、MP3、快照保持忽略，不进 Git。

## 外部可见的变化

- 正式页三语上线：
  - https://ai-for-god-sermon-audio.web.app/pages/if-i-had-more-time-our-loving-god-wants-the-unwanted/zh-Hans/index.html
  - …`/ko/`、…`/es/`
- `/english-reference/if-i-had-more-time-our-loving-god-wants-the-unwanted.json` 上线（每语 620 blocks）。
- 目录 v5/v4/v3 已含本页；`defaultPageId` 仍为周日证道 `shocking-our-loving-god-wants-the-unwanted-20261206`（播客不抢默认页）。
- 部署版本：`9ca685b907ba4227` → `f5c9f595b8bb9739`（本次发布意图共两次托管部署）。
- 海报已出图（1080×1080 + 810×810），YouTube 封面整张 + 中文信息带，收据 `status=draft_shown_not_uploaded`；未上传、未替换线上图、未外发；真机扫码与印刷 `not_run`。
- `config/speaker-voice-registry.json` 新增第 8 位讲员 Esther Chung；三个 `config/layer3-adapters/` 已改绑新 Registry 哈希。

## 观察（发布后核对）

1. **三路配音确实是三个人**：对中文轨随机抽每讲员 12 句做基频统计——John 中位 120.2 Hz（原声 123.2）、Esther 174.4 Hz（原声 152–170）、Eric 133.7 Hz（原声 94.0，范围 83–166）。中文四声会把男声基频抬高，Eric 的差距最大；听感上是否仍然像他，属于用户听审结论的范围，本轮用户已听完并通过。
2. **页面徽章三语不一致**：中文写「已人工审核」，韩语写「사용자 승인 배포」、西语写「Publicación autorizada」。这三条整轨用户都听完并记了 `whole_track`，所以韩/西的徽章其实**低估**了审核程度（不是虚报）。徽章文字来自页面配置的 `meta.<locale>.badge`，对齐需要再生成资产并多一次托管部署；本轮已用掉两次部署，先记录，不为此单独再发。
3. **字幕时间口径与既往播客页一致**：cue 时间取英文原时间轴（末句 1915.15 s），文稿 `durationSeconds` 是源窗口 1927.194 s，`audioDurationSeconds` 是实际配音长度（1949.4 / 2208.2 / 2098.4 s）。2026-11-22 与 2026-11-08 两期播客页同样是这个口径（例如 11-22 韩语音轨 2570.1 s、末句 2223.7 s），不是本轮新引入的偏差。

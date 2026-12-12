# 项目工作流总览：四层多语言生产、双 PDF 与周日实时字幕

媒体获取参考：[Resi 直播已播内容下载](../resi-live-download.zh.md)（冻结公开清单、合并、校验；下载完成不等于证道范围批准）。

日常代码开发遵循 [`feature/*`／`codex/*` → `dev` → `main`](../development-branch-and-firebase-environments.zh.md) 的两级 PR 门禁（`dev → main` 晋升自 2026-10-24 起用 merge commit，不再 squash）；Firebase 听译 App 的 Dev 与 Production 环境必须使用独立 project，避免多语言候选影响当前生产 App。

这份 README 是项目的 workflow source of truth。它描述三条相互独立但可共享证据的交付路径：四层多语言预制内容与同行页面、post-live 双 PDF、周日本地实时字幕。三条路径按交付类型划分（`four_layer_release`、`dual_pdf`、`live_session`）；其中第一条有两条生产路线——正式四层流水线与逐句优先代理直做——它们共享 Layer 1，产出同一种发布页面。执行时先按 [AGENTS.md](../../AGENTS.md) 的任务路由读取对应入口，不必加载全部历史文档。

正文校准日期：**2026-10-31**。本轮补齐逐句优先代理直做与双人播客两种预制生产形态、2026-10-28 音频门禁退役，并接入 2026-10-31 的系统总览图与逐句优先流程图；模型默认以[运行时策略](../production-model-runtime-policy.zh.md)为准：新 Layer 2 默认 DeepSeek Flash low 初译／high 复核，Sol／Opus 5.5 为显式回退；策略切换不代表 canonical DeepSeek 真实生产已验收。历史运行、9 月现场反馈及回放数据保留原日期与冻结身份。当前提交、push、远端部署、实时服务健康、实体设备和现场验收仍须分别核对。

状态定义：

- **Working：** 已经有当前代码与测试，或有可追溯的 tracked 真实产物报告；不等于外部服务此刻健康。
- **POC：** 核心路径可运行，但仍包含 fixture、人工步骤或未完成的现场门槛。
- **Discovery：** 只有方案或局部实验，不能描述成端到端能力。

## 总体关系

![周六、周日与 Discovery 的总体关系](../diagrams/project-map.svg)

正式四层路线的系统总览见[四层制作与发布架构图](../diagrams/tongxing-system-architecture.svg)（2026-10-31，Archify 生成；只覆盖正式路线，不含逐句优先线）。图稿清单、Dev 预览站与再生成命令见[流程图清单](../diagrams/README.md)与 [Archify 源与再生成](../diagrams/archify-sources.md)；图稿更新不证明任何运行或部署状态。

当前三条交付路径（第一条有两条生产路线）：

1. **预制每周内容：** 绑定已批准来源与英文事实，按 locale 独立生成经审校文字、讲员音色音轨、同步字幕、学习产物、页面和分享海报；同篇不同来源通过 v5 family 汇聚，target 保留各自源身份。
2. **周六双 PDF：** 从完整 post-live 媒体与人工范围生成中英阅读版和中文证道同行 PDF，并可导出受控的周日 Context Pack。
3. **周日实时字幕：** 以当场麦克风和当下英文 ASR 为事实来源，本地生成中文字幕并保留独立恢复录音。

第 1 条的两条生产路线产出同一种 `four_layer_release` 页面：正式四层流水线（第 0 节主线）与逐句优先代理直做（第 0 节末）；同一个 `pageId` 只能由一条路线发布。

**多语言生产合同：** 今后正式四层预制生产统一使用 Layer 1“共享英文事实与锚点”、Layer 2“目标语言文字”、Layer 3“目标语言音频与同步”、Layer 4“多语言发布与播放”。四个版本化接口见[多语言生产四层接口](../multilingual-production-interfaces.zh.md)，按 locale 的 DAG 调度与长期讲员 checkpoint 管理见[多语言每周调度与 Speaker Voice Registry](../multilingual-speaker-voice-registry.zh.md)。后续预制内容以 English Source Package 和 Canonical English Content 为共同主干，中文、韩语、西班牙语、越南语及其他语言作为独立同级分支；禁止以中文作为其他语言的默认翻译源。当前四层 producer、按语言恢复和 Layer 4 release v3／v4、catalog v5／v4／v3（family 投影）发布合同见各层文档；2026-09-27 起已有三语正式内容，不能再以早期六句韩语演示概括全部实施状态。独立机器裁判不授予人工批准；每周仍须核对四个 canonical package、该语言人工审核或有效文本豁免、音频人工整轨听审、发布及 HTTP 证据。现有 legacy 工具只证明其明确的 PDF、中文音频或页面范围；设备、全篇听感与现场同步另记。迁移顺序见[英文源到多语言证道生产 POC](../english-to-multilingual-production-poc.zh.md)。
环境首次准备与周更开工核对见[多语言证道生产环境准备](../environment-preparation.zh.md)，其中按四层列出凭据、工具、Codex Skills、Layer 4 发布及海报收尾。

![四层多语言生产：每层流程、模型、输出与门禁](../diagrams/four-layer-production-workflow.svg)

核心边界：

- 周六路径的目标是生成经过 QA 的 durable 文档。
- 周日路径的目标是低延迟显示，同时保留足够录音和日志供回放、A/B 与后续训练。
- 周日实时录音不能依赖 ASR 或翻译成功；模型失败时继续录音，并显示英文或降级状态。
- 周六 content pack 是可选增强；`A0 / none` 始终保留为可比较基线。
- 双 PDF 的 `complete`、周日实时 session 的 `finalized` 和四层预制发行的 `complete` 是三个不同范围，Agent 和报告必须显式标记。逐句优先路线发布的页面属于同一个四层预制发行 `complete`，不另立第四种完成状态，区别在审核依据（人工整轨听审，无机器质检豁免）。

## 0. 预制每周内容：英文视频到同行页面

![两路来源、中文配音审核与同行页面发行](../diagrams/saturday-chinese-voice-workflow.svg)

预制内容有两条生产路线：正式四层流水线（本节主线）与逐句优先代理直做（见本节末）；两者产出同一种 `four_layer_release` 页面。Drive 周更的自动任务、人工接手和恢复共用[周更操作入口](../weekly-auto-production.zh.md)。其他来源见[本地周末生产手册](../codex-local-production-runbook.zh.md)与[周更运行配置](../weekly-run-profile.zh.md)。中文配音 legacy adapter 见[配音操作 Runbook](../../experiments/sermon-dubbing-poc/SATURDAY_AUDIO_RUNBOOK.zh.md)，经文引用见[CUV 生产合同](../sermon-cuv-production.zh.md)，页面与资产发布见[每周发行流程](../tongxing-weekly-release.zh.md)。早期的[原讲员音色方案草案](../saturday-to-sunday-chinese-voice-plan.zh.md)只保留设计历史，不再描述当前实现状态。

**单讲员 Drive 周更。** 2026-12-19 起，指定文件夹内新接收的正式证道默认使用 Gemini Transcribe 1（en-US）。每期一次请求取得整段英文和逐词时间，v6 在本地断句并调整时间。授权或预算不足时停止派发，不自动换模型。开工和英文表经人工批准后，周更驱动与手工逐句配音复用同一份英文包。2026-12-12 沿用原单期授权，已建档任务保留原路线。统一 Source v4、播客、双 PDF、现场字幕和演练各按原入口执行，不继承周更授权。

2026-09-20 的 legacy 中文链已连接以下阶段；下列模型与算力说明按当前策略校准，不改写该次运行身份：

- 人工批准的完整礼拜窗口或核验后的 sermon-only 来源；不再用模型自动寻找证道边界。
- `gpt-transcribe` 英文、MFA 阅读对齐；当前双 PDF／阅读稿使用 `gpt-6.1-sol / high`，旧 Astra 配音 job 保留其冻结模型与审核回执；2026-10-01 起，本地模型按 [Spark 默认、MacBook fallback](../local-production-compute-policy.zh.md) 路由，已存在任务保留原后端恢复身份。
- 讲员检查点 TTS、中文回转写、原声锚点、同步组装、人工听审、页面构建、声音指纹绑定、发行和 HTTP 文件核验。
- 页面发行后由 Codex 单独生成并检查本周二维码海报；现有定时 Supervisor 不自动调用 ImageGen，也不自动上传或发送海报。

**音频门禁（2026-10-28 起）：** ASR 初筛、二级 ASR 与机器试听豁免已从正式与实验路径移除；正式 Layer 3 由[正式配音 renderer](../formal-layer3-renderer.zh.md) 逐单元合成、`audio.package` 打包，再由 `audio.human_review` 在真人完成整轨 1 倍速播放与视频同步核对后签发 `audio-human-review-receipt-v5`。确定性音频 QC（时长／静音／削波）只是预检，不构成接受依据；[机器质检豁免](../machine-quality-waiver.zh.md) 从此只保留文字豁免，上文 2026-09-20 链里的「中文回转写」与「机器豁免」保留为历史说明。

### 预制播放质量门槛（2026-09-20 现场反馈）

9 月 20 日实际播放反馈指出，部分中文未完整覆盖英文，且部分段落的中文听感快于英文节奏。该反馈推翻的是现场播放质量通过状态，不回写或抹除此前页面可访问、文件哈希、预览播放和用户试听的独立证据；逐段现场录音与播放器遥测尚未取得，因此具体根因仍待复现。

后续预制音轨必须按以下顺序推进，不能把阅读段落、合成估时或下游机器锚点当成前置步骤已经完成：

1. 从批准的原声窗口生成并冻结英文逐字稿，保留可辨识口播、重复、修正和不可辨识标记。
2. 将冻结英文与原声做词级时间轴对齐；低置信、未覆盖、非单调和边界不连续处须显式审核，不用阅读版时间填补。
3. 从已对齐英文生成逐句完整中文，并保存一对一、一对多或多对一的来源映射与覆盖报告。中文可以自然表达，但不得为时槽静默删义。
4. 完整性通过后才生成 TTS 和同步音轨。中文保持自然语速；若完整中文无法自然放入原声时槽，该段停止发布并重新分段或修订，不自动变速、拉伸或裁切。
5. 正式发行的音频门禁是同一录音正常 1 倍速的全篇播放听审（`audio-human-review-receipt-v5`），分别记录英文覆盖、中文语速和同步状态。2026-10-28 起音频机器听审（ASR 初筛、二级 ASR、机器试听豁免）已退役，确定性音频 QC（时长／静音／削波）只作预检、不构成接受依据；文件可播、回转写、指纹定位或 HTTP 核验也不能单独满足该门槛。

英文词序、句／停顿锚、逐句覆盖、独立语义复核、自然语速音频和滚动同传排程已实现为版本化 shadow 合同，见[句级锚定与滚动同传设计](../sentence-aligned-interpretation.zh.md)及[英文逐字稿与词级时间轴 POC](../../experiments/english-word-timeline-poc/README.zh.md)。13 个分层区块的 99 个意义单元已完成 Astra 初译和不同 request 的独立复核，99/99 机器语义检查通过；99 组自然语速 Qwen TTS 也已生成并完整解码，但实测滚动结束延迟中位数 8.33 秒、P95 20.56 秒、最大 26.13 秒，52/99 组超过 8 秒门槛，因此状态仍为 `candidate_blocked`。

双 PDF 流程保留 Layer 1 clause-stable v2 的**自动 shadow 阶段**。入口 `workflows.dual_pdf.post_live`（`.venv/bin/python tools/ops/run.py workflows.dual_pdf.post_live`；旧脚本名 `run_post_live_subtitle_generation.py` 已于 2026-10-19 移除）配置 `--dubbing-config` 时，默认从同一 run 的 `segments_timed_en_corrected.json` 生成哈希隔离的 `anchor-manifest.json`、`english-source-package.json` 和 `receipt.json`。干净锚点先记录 `waiting_machine_judge`；绑定独立逐句机器裁判通过的收据后，`candidate_ready_for_translation` 才允许 Layer 2 shadow 实验。用 `--sentence-interpretation-english-review` 绑定来源、完整性、字词对齐和句／停顿人工审核后，才可进入 `ready_for_translation`。锚点问题写入 `waiting_anchor_review` 并停止新候选链。只做双 PDF 时可以显式关闭 shadow，但那个 run 不得称为四层生产完成。Layer 1 不调用翻译或 TTS，也不改变双 PDF 产物；完整 Layer 2–4 及全篇听审通过前，不宣称播放问题已解决。详见[四层接口](../multilingual-production-interfaces.zh.md)与[9 月 20 日制作记录](../production-2026-09-20.zh.md#当日实际播放复盘)。

[9 月 20 日制作记录](../production-2026-09-20.zh.md)保存了一次已完成页面、音频修复、用户听审／Firebase／iOS 播放确认及海报交付的运行证据。该记录不证明未来周次自动成功，也不证明真实现场同步；同录制声音定位、实体设备、现场音频路由与其他场次复用仍分别验收。

### 逐句优先代理直做（第二条预制生产路线，2026-10-21 起有运行记录）

另一条预制生产路线不走正式四层流水线的哈希绑定与机器质检门禁：英文按锚点单元逐句拆开，代理逐句翻译与独立复核，Spark 用讲员自己的 checkpoint 逐句合成，合并成整轨后由用户听完整轨、审过译文，再以 `human_reviewed` 发布为 `four_layer_release` 的 Layer 4 页面；除发布使用受保护发布器 `sfa_publish.py` 外，其余都在代理会话里完成。开工用 `sfa.py start`，发布已改为单一页面配置驱动（2026-10-31 合并，`DEV-SF-004`；旧按页驱动仍保留给未迁移页面与特殊修复路径）。它只读正式 Layer 1 的批准窗口、锚点、讲员映射与已人工批准的译文，不写正式目录；没有机器质检校准（不能用豁免代替人审）、没有声音指纹同步，实验目录里的中间产物不做哈希绑定（发布包本身仍绑定来源、候选、音频与审核收据的哈希），每次正式部署单独授权。同一个 `pageId` 只能由一条路线发布。

![逐句优先配音的每周运行流程：用户人审、本机脚本与 DGX Spark 独占会话](../diagrams/sentence-first-weekly-workflow.svg)

单讲员证道和双人播客都按这条路线走。状态：**Working**（2026-10-21 首个片段；2026-10-22／10-23 连续两个三语双人播客正式页以 `human_reviewed` 发布，10-23 整期 946 句；2026-10-24 重建；2026-10-30 dry run；2026-10-31 单一发布驱动合并），不代表无人值守发布、设备或现场验收。路线说明、检查、用时与限制见[逐句优先、代理直做的配音生产路线](../sentence-first-agent-production.zh.md)，命令见 [runbook](../../experiments/sentence-first-agent/AGENTS.md)，运行记录见[播客正式发布](../reports/20261022-podcast-production-publication.zh.md)与[整期流程复盘](../reports/20261023-sentence-first-full-episode-flow-review.zh.md)。

### 双人播客（正式四层的两人形态，2026-10-21 起采用合同）

两位讲员对谈的播客按[双人播客制作规范](../podcast-dual-speaker-production.zh.md)在正式四层内制作，交付类型同样是 `four_layer_release`，不是 `live_session`。相对单讲员周更，它另加独立的说话人区分产物与人工映射收据、按讲员切分的锚点与路由、两位讲员各自的语言能力与声音授权，以及按讲员路由的 Layer 3 speech job。状态：**合同生效（2026-10-21）**；Layer 2 可按合同走，但 Layer 1 的说话人区分 producer 与正式 Layer 3／Layer 4 的双人入口尚未在 dev 实现（缺口与跟踪见该页「现有代码的缺口」），因此不按 Working 计。2026-10-22／10-23 的两期双人正式页面来自逐句优先路线，不能记作本合同的验收；2026-10-03 那期保留冻结身份，不按本合同迁移。

## A. 周六：直播/归档到两个 PDF

2026-09-19：[生产并发与 MacBook 调度](../parallel-production.zh.md)已接入分块 ASR、双 PDF、原声对齐与 TTS 的受限并发；配音前置条件通过时可与 PDF 渲染重叠。真实双模型短样本已验证，整篇提速与听审仍待实际运行。最终来源、PDF、音轨和人工审核门槛保持不变。

**可选全流程扩展：** [Agents API 到页面发行](../agents-end-to-end-workflow.zh.md)通过 `--release-workflow-config` 接入配音候选、同步、页面、发行准备、授权部署、HTTP 核验和登记。长任务有持久化任务 ID，PDF 完成不会提前结束全流程。人工听审及发布授权仍按证据放行；默认入口与现有定时任务未自动切换，真实整篇与线上验收单独执行。

可选的[统一检查与执行入口](../saturday-harness.zh.md)按顺序连接原 PDF Supervisor 和配音桥接器，分开报告 PDF、候选、听审、同步与发布。[执行保护](../sermon-execution-harness.zh.md)连接 [Promptfoo 真实固定回归集](../saturday-quality-harness.zh.md)、[本机持久化追踪与自动观察](../sermon-trace-export.zh.md)及 [Temporal 持久工作流](../sermon-temporal.zh.md)。各自的实际集成证据和运行命令见专题文档；不表示真实生产或现场已通过，也未自动替换定时任务。

统一入口与持久化推进的开发说明见[统一 CLI 与持久化执行](../unified-cli-pipeline.zh.md)，流程、产物和命令的字段合同见[协议](../unified-cli-protocol.zh.md)。命令、owner 服务和验收目标仍是拟议能力，不代表正式生产已经打通或提速已经实测。

**Layer 2 新生产模型流程：** 已审核的 `ready_for_translation` 英文包按[当前模型及调用策略](../production-model-runtime-policy.zh.md)执行：DeepSeek Flash low 初译、high 逐组独立复核为新 policy 默认，Sol 6.1 high／medium 和 Opus 5.5 high／medium 为显式回退，按冻结后端与已批准的 tier、预算调用，之后运行冻结语言插件和候选准入。正式后继门禁消费人工收据，或在已支持路径消费有效的[文本机器质检豁免](../machine-quality-waiver.zh.md)；机器豁免保持 `humanApproval=false`。音频没有机器豁免：人工整轨 1× 听审是唯一音频发布门禁（2026-10-28 起）。单组失败的修复边界与预检清单见[Layer 2：只重跑缺失组](../layer2-targeted-repair-and-resume.zh.md)。旧运行保持其原 policy／收据身份；双 PDF 路径和 Layer 1 shadow 不会自动升级为 Layer 2 完成。

**当前控制层：** [Production Supervisor](../sermon-production-supervisor-agent.zh.md) 的新 dev／正式本地任务默认 `--agent-backend codex-cli`，使用 Luna medium fast。旧 Agents API 会话以显式 `--agent-backend agents-api` 按原身份恢复，新 SDK 会话禁用，自动后端 fallback 禁用。source、审批或适用的豁免、lease、恢复、QA 与发布继续由确定性层约束，完成状态须重新读取 production snapshot。

**历史控制层迁移（2026-09-11）：** 当时接入的 Agents API 只接收固定 allowlist 的日期、动作枚举与证据布尔状态；完整 snapshot 和用于恢复配置核对的 `configFingerprint` 留在本地。Session 状态和工具结果持久化，同一会话恢复；新建会话前须确认远端 completed/failed/cancelled 且无执行中或结果未确认的工具，本地 timeout 或取消 ACK 不足以放行。旧 Astra／Sol 会话仍按原模型恢复，未决会话不得因切换默认值而被跳过；当时的模型及后端不是新任务默认值。

真实 Agents API 的两个全模拟用例已核验：`live-synthetic-01` 缺审批用例完成 2 次工具调用、未调用生成并返回 usage；`live-synthetic-advance-01` 完成 4 次工具调用，模拟 generation 执行恰好 1 次。`live-real-shadow-minimal-01` 对 2026-09-13 实际生产 GCS 状态作只读检查，当时结果为 `waiting_for_matching_sunday`。这些都是带日期的切换证据，不代表 9 月 20 日以后仍处于相同业务状态；当前周次必须重新读取本地和 GCS snapshot。[报告链接与验证限界](../sermon-production-supervisor-agent.zh.md#验证进度)也不能代替真实产物或现场验收。

**人工范围更新（2026-09-19）：** 完整礼拜的证道起止位置由操作员提供，已移除模型边界探测。前置阶段只下载并核验媒体，后续转写／翻译模型保持各自职责。旧 tool/action 与审批哈希字段为恢复兼容保留；[媒体证据 v2 与旧会话迁移](../codex-local-production-runbook.zh.md#人工范围流程2026-09-19-代码更新)说明具体合同。这是本地代码状态，不是远端发布或现场验收。

**新页面自动听音定位（2026-09-19）：** 同步中文音轨进入 `build_weekly_app.py` 后，固定生成原声指纹、绑定来源／人工范围／页面／音轨，并纳入发行校验。自然语速未同步试听候选明确标记不可用；新同步页面不能漏掉指纹后继续发行。用户主动授权麦克风，本地匹配同一录制并自动定位播放；真实设备与现场效果单独验收。详见[每周发行流程](../tongxing-weekly-release.zh.md#新页面固定包含自动听音定位)及[双语制作流程页](../tongxing-video-to-page.html)。

**每周与临时海报交付：** 内容页发行并完成 HTTP 核验后，由 Codex 继续完成 ImageGen 主视觉、目录文字与真实二维码合成，以及最终 PNG／缩略图解码和目视 QA；每周无需用户重复要求。临时制作、历史重做和单语补图同样使用[单行标题海报模板](../tongxing-weekly-poster-format.zh.md)及 `tools/ops/run.py delivery.posters.build`，单语以 `--locales` 限定。主题、日期、经文、讲员取精确 `pageId` 的 catalog，网页二维码绑定 `?week=<pageId>&contentLang=<locale>&lang=<interfaceLang>`。这不代表 Supervisor 自动调用图像工具、付费 API 或自动发送／上传；海报不能提升页面的发布或人工验收状态。命令与证据要求见[每周海报交付](../tongxing-weekly-release.zh.md#每周海报交付)。

**CUV 引用与恢复：** 正文翻译前，区分直接读经、重述、混合引述和未决来源，冻结精确范围与真实证据；图像和共享经节要进入审校请求。新 run 默认本地预检并按块聚合选择失败，全篇独立审校通过后冻结引用预检产物再翻译；结构分类不是语义裁定，也不保证同块问题一次穷尽。增量复用不得改写旧收据，旧新策略迁移首次可能重算，最终保留全篇审核；本周成品通过后，还须将通用临时修复和回归测试收回主线。详见[CUV 流程](../sermon-cuv-production.zh.md)与[本周复盘](../cuv-retrospective-2026-09-20.zh.md)。

### 双 PDF 子流程图

![周六 post-live 双 PDF 完整流程](../diagrams/saturday-post-live-workflow.svg)

当前双 PDF 的翻译、阅读稿审核和证道同行生成默认使用 **`gpt-6.1-sol / high`**；实际模型／provider 记录在各次 QA 与运行回执中。Supervisor 控制层默认 **Codex CLI／Luna medium fast**，不把控制层后端等同于内容模型调用后端。双 PDF QA 通过后，Supervisor 自动导出周日 Context Pack 与 readiness；导出的同篇身份初始为 `unknown`，不能自动获得 live 注入资格；操作细节见[每周生产配置](../codex-local-production-runbook.zh.md)。这项配置不重做历史周次，模型审核也不替代人工确认。

### Canonical 输入与产物

| 阶段 | 必须保留的证据 |
|---|---|
| Source | canonical URL、service date、source ID、完整媒体 hash/时长 |
| 人工边界 | operator、绝对 start/end、审批时间、绑定的 source hash |
| ASR/阅读稿 | ASR reference、分段英文、中文阅读稿、prompt/model/version |
| QA | reading quality report、两个 PDF QA report、run status |
| 最终交付 | `sermon_zh_en_reading.pdf`、`sermon_interpretation_zh.pdf` |

`sermon_zh_en_reading.pdf` 是翻译稿/阅读版。`sermon_interpretation_zh.pdf` 是证道同行/大纲，只保留核心信息、结构、经文背景、神学重点、例证与必要的牧养辨析；不加入讨论题或与证道无关的应用任务。

中英对照阅读版每周导出后存档到私有桶 `gs://sermon-zh-artifacts-ai-for-god/sundays/<周日>/reading-pdf/`，用 `workflows.dual_pdf.content_json_pdf --gcs-uri` 一步完成：命令先复查桶是统一访问且禁止公开，再上传 PDF、把对象 generation 与 MD5 写进 `.qa.json`、上传该报告，并逐项按 MD5 与本地字节比对，不一致即失败。存档只是已发布文稿的副本，不产生新的发行身份；不带 `--gcs-uri` 时仍只落本地。

**同行内容契约（2026-09-12 修复）：** 新生成使用 `sermon-companion-v3` prompt 与 notes schema v3，不再生成讨论题、小组指南或回应祷告；可选节按来源证据决定数量，核心信息、摘要和大纲仍必需。来源引用、精确摘录及双 PDF QA 保留。旧 v2 产物沿用原验收规则，不自动重做。[修复与离线验证记录](../prompt-agent-skill-audit-fixes-20260912.zh.md)包含双 PDF 合成样例；真实模型内容质量仍需新运行验收。

### 周六内容如何服务周日

周六英文字幕、候选中文、术语、经文引用和段落顺序可以转换成短期 `weekly-pack.json`：

完整的方案审核、数据契约、fallback 决策和开发步骤见[周六产物到周日实时字幕 Context Pack 计划](../saturday-to-sunday-context-pack-plan.zh.md)。当前已实现 exporter、builder、retriever、capability readiness、Gateway policy 上限和 replay。真实每周内容的质量收益及 ASR phrase bias 仍待验证；English-only 仅辅助对齐，不改变 A0 翻译 prompt。

1. 以稳定 caption segment 为一条 JSONL，保留 `segmentId`、时间、英文、中文状态、术语和经文引用。
2. 按周六演讲顺序生成一张 ordered sermon map。
3. 机器中文只能作为 candidate；只有 reviewed/corrected/approved 内容可以进入 live prompt。
4. 周日先运行 `A0 / none`，再用相同录音回放 `english_alignment_v1`、`weekly_terms_v1` 或 `saturday_alignment_v1`。
5. 每次翻译记录命中的 context ID、policy、cursor、模型和延迟，保证 A/B 可复现。

## B. 周日：MacBook 麦克风到实时中文字幕

### 完整流程图

![周日本地实时字幕完整流程](../diagrams/sunday-live-workflow.svg)

### 运行时 sequence

![实时字幕运行时序](../diagrams/live-runtime-sequence.svg)

### 当前实现状态

| 能力 | 状态 | 说明 |
|---|---|---|
| 麦克风选择、音量、开始/停止 | Working | 已用真实浏览器麦克风验证 |
| 增量录音、events、manifest、SHA | Working | 每次启动建立独立 session 文件夹 |
| MiLMMT A0/Ollama translation | Working | 冻结 prompt，`contextPolicy=none` 基线 |
| 大号中文、英文 sidecar、手机只读页 | Working POC | 前一句完整双语 + 当前可读字幕；LAN 用随机 token + SSE；手机横竖屏适配 |
| 蜂窝网络扫码公网分享 | Working POC | Firebase Hosting + Realtime Database 已实现并有开发部署；MacBook 只出站发布。本地 Wi-Fi 与实际蜂窝设备需分别验收 |
| 本地英文 ASR | Working POC | Qwen3-ASR 0.6B/MLX 优先；Whisper 为启动时备选，不是运行中自动切换；见下方真实模型回放证据 |
| 周六 content pack | POC | exporter、capability readiness、受控 runtime policy 已实现；须独立确认同篇信息，自动导出初始为 `unknown`，真实周日收益尚未通过盲评 |
| 会后 replay/A-B | Working | 同一组 `asr.final` 按 policy 重放；生成盲评 CSV 和 hash provenance |
| ASR Gold gate | Working gate | 六 case 队列已生成；真人未审核前正式 WER fail-closed |
| Session 保留 | Working | 默认只预览；30 天、保留最近 10 个；只有显式 `--apply` 删除 |

## ASR + 翻译总延迟预算

### 当前可读字幕证据

代码与证据基线：9 月 4 日报告提交在 `main beeda82`，真实长测运行身份为 clean `edaa9d1`。此后 POC 已有多次代码变更（2026-09-05 接入 v4.1 翻译、2026-09-12 本地 supervisor、2026-09-25 合入、2026-10-15 legacy web 迁移、2026-10-20 R1 路径迁移）；9 月 4 日指标只对应 `edaa9d1` 冻结身份，不代表当前代码重跑结果。完整 provenance、指标与限制见[2026-09-04 验收报告](../../experiments/local-live-poc/benchmarks/SUNDAY_READINESS_20260904.zh.md)。

- MacBook Pro M1 Max 64 GB，Qwen3-ASR 0.6B 8-bit + MiLMMT 4B Q8，冻结 A0、无 Pack、3 秒窗口、即时翻译。
- 3620.818 秒浏览器 WAV 回放，20 分钟唯一音频循环三轮；真实 MediaRecorder/Worklet、ASR、翻译和操作页显示，不经过物理麦克风。
- 1,287 processing/final/translation/可读首显全部结算；独立浏览器录音副本与 Gateway hash 相同，WebM/WAV 完整解码通过。
- 357 个录音窗口健康样本全部 ready、swap 0；初始缺测 40.439 秒、末尾 6.588 秒。翻译 RSS 仍增长，未证明连续多场上限。

### 延迟拆分：不是承诺的 SLO

| 阶段 / 口径 | P50 | P95 |
|---|---:|---:|
| 音频段结束 → ASR final | 1.259 s | 1.315 s |
| MiLMMT TTFT | 0.129 s | 0.150 s |
| 音频段结束 → 操作页可读首显 | 1.634 s | 1.776 s |
| 音频段结束 → 操作页可读终显 | 1.634 s | 1.777 s |
| 音频段开始 → 操作页可读首显 | 4.627 s | 4.763 s |

可读字幕各 N=1,287；P95 使用排序后的 `round((n-1)*0.95)` 索引。TTFT、完整模型输出、可读首显和手机显示是不同终点，不能互换。VAD 配置为 500 ms silence / 最长 3 秒；段结束指标不包含形成该段的等待。操作页运行状态仍展示模型首字/完整耗时，实际可读显示须查看 `caption_rendered` 与 scorer。这里的覆盖率以已发出的 ASR final 为分母，不是语音召回率或翻译准确率。

### 恢复与默认策略

独立重启回放恢复了同一 session 与观看 token，录音可完整解码；同时留下 1.6 秒 PCM gap、一个未结算在途 ASR 任务，以及 7.234 秒的新字幕更新间隔。`completed` 的保存状态不等于 `captionContinuity=uninterrupted`。停止必须核验最新连接的 worker/storage drain，再完成 manifest 和 hash；失败保留恢复副本并显示故障。

保留 `translationUnitPolicy=legacy` 和 `sourceFragmentPolicy=content_words`。真实 3/6 秒窗口和有界合并比较均出现新语义错误，`bounded_semantic_v1` 不升级默认；孤立虚词门控也不是语音/音乐分类器。Firebase 有界发布器不阻塞本地链路，公网失败可选 LAN；发布确认不等于手机呈现确认。

### ASR benchmark 必须回答的问题

现有 acoustic benchmark 已覆盖五位讲员、正常/低音量、口音、经文、音乐、双人切换等 case，并比较过 Whisper；当前 runtime 基线改为 Qwen3-ASR。正式模型选择仍要记录：

- WER，以及 Scripture/人名/地名/教会术语的 entity accuracy。
- 2 秒、4 秒、8 秒片段的 RTF、p50/p95 inference latency。
- 不同 VAD silence threshold 下的句末到 final latency。
- 噪音、音乐、远场麦克风和讲员停顿时的删除/重复/幻觉。
- 与 MiLMMT 串联后的句末到中文 p50/p95，以及是否丢 chunk。

选择标准不是单独追求最低 WER，而是在术语准确度、稳定性和句末延迟之间取平衡。GPT-transcribe 参考只能算 provisional；`benchmarks/asr-gold-review-queue-20260904.jsonl` 必须由真人逐词校正、签名、记录时间后，正式 WER gate 才会通过。

## 测试与完成标准

### Unit

- audio chunk/event 顺序、session finalize 与 SHA。
- ASR 输出 parser、VAD endpoint、稳定片段去重。
- Gateway request/response、context policy 与翻译失败降级。

### Integration

- 固定音频 fixture → ASR → MiLMMT → caption event → session artifacts。
- 同一音频分别运行 A0 和 content-pack variant，验证输入完全相同。
- 模型失败、Gateway 重启和磁盘写入失败时，录音仍保留或明确进入 browser fallback。

### 真实 E2E

- 当前合并代码已有 60 分钟真实模型浏览器 WAV 回放证据；历史麦克风 soak 保留在原报告中。两者均不替代实际场地输入、实体手机与人工语义验收。
- 音频可解码、chunk/event sequence 连续、manifest completed、SHA 匹配。
- English final 和 Chinese result 均可见，按明确口径测量 p50/p95，单列缺段、策略 skip 和故障；没有事先批准的阈值时不称“达标”。
- 录音可以在家中 replay，并复现相同 ASR/翻译版本的结果。

当前工程路径已经具备，但 production acceptance 尚未闭环：正式教会现场彩排、人工 Gold 校正、真实周六 pack 的每周盲评，以及连续多场运行的资源上限仍需验证。翻译模型后训练是独立 Discovery 项目，不是周日 POC 的上线前置条件。周日路径只有在现场音频路由、Wi-Fi 手机访问和端到端字幕都通过后，才可以称为 production-ready。

## 相关实现

- [本地 live POC](../../experiments/local-live-poc/README.md)
- [POC 设计](../../experiments/local-live-poc/DESIGN.zh.md)
- [实时音频与字幕传输决策](../../experiments/local-live-poc/STREAMING.zh.md)
- [公网手机字幕分享方案](../../experiments/local-live-poc/PUBLIC_SHARING.zh.md)
- [周六产物到周日 Runtime Pack 方案与开发步骤](../saturday-to-sunday-context-pack-plan.zh.md)
- [稳定 post-live PDF 工作流](../stable-post-live-reading-pdf-workflow.zh.md)
- [正式 Layer 3 配音 renderer](../formal-layer3-renderer.zh.md)
- [逐句优先、代理直做的配音生产路线](../sentence-first-agent-production.zh.md)与 [runbook](../../experiments/sentence-first-agent/AGENTS.md)
- [双人播客制作规范](../podcast-dual-speaker-production.zh.md)
- [流程图清单与预览站](../diagrams/README.md)
- [少返工手册](../rework-avoidance.zh.md)：返工／变更／等待的口径与开工前检查
- [本地周末生产 runbook](../codex-local-production-runbook.zh.md)
- [完整文档索引](../README.zh.md)

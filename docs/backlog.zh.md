# Dev 统一 Backlog

更新：2026-12-08。本页是项目 **Dev 开发工作的唯一顶层 backlog**，统一管理四层生产、Firebase Dev、Web／iOS、现场对齐、审核后台、Tracker、CI/CD 和独立 `live_session` 的优先级与依赖。新增开发事项先在这里取得稳定 ID；专项文档只展开接口、实现和验收，不再各自形成互相竞争的顶层排期。

English index: [backlog.md](./backlog.md)

本页不代替：

- [四层接口合同](multilingual-production-interfaces.zh.md)：定义生产包、hash、门禁和失效规则；
- [四层制作 Tracker](four-layer-production-tracker.zh.md)：记录某一篇、某一语言、某一次运行的实际状态、证据与 ETA；
- 发布收据、设备收据和现场收据：分别证明对应环境的事实。

## 维护规则

1. 顶层优先级和跨模块依赖只在本页维护；专项 backlog 用本页 ID 反向引用。
2. `complete` 必须绑定已合并代码及对应测试；涉及发布时还要分别记录 Dev／Production HTTP、设备和现场证据。
3. 当前工作树、PR、单元测试、Dev 页面可播和 Production 可发布是不同状态，不能互相推断。
4. P0 是进入下一次完整周产或修复已观察现场问题所必需；P1 是稳定性、效率和可运营性；P2 是实验、扩展或历史方向。
5. 每周内容运行不在这里逐组打勾；使用 Tracker 的 `L1-01`—`L4-04`。这里管理让这些检查点可重复完成的工程能力。
6. 日期小节记录那一次核对的证据和新增事项；同一事项的状态变化改原行并注明日期，不要在多个日期小节重复叙述。不要用“今天”“明天”这类相对时间做标题。
7. 查某个 ID 或前缀当前在哪几行、状态是什么：`python3 tools/development/backlog_ids.py DEV-R242-011`（或 `DEV-R242`）；文件越靠前的小节越新。

状态枚举：`verified_baseline`、`in_progress`、`pending`、`waiting_evidence`、`blocked`、`complete`。`verified_baseline` 只说明列出的基线已验证，不代表该项所有未来周次完成；只有满足本页第 2 条维护规则和该项验收定义后才能标记 `complete`。

<a id="backlog-title-late-fill-20261215"></a>

## 2026-12-15：讲题不再挡住开工

来源：每周要先到 Mariners 网站查到讲题、定好三语译名并提交进生产分支上的标题表，周六的生产才能顺利走到页面；讲题没登记时开工页拦住提交，或者流程在「页面配置」失败。讲题只有页面需要（页面编号、三语标题、系列名、经文），Layer 1 到 Layer 3 不用它。

| ID | 优先级／状态 | 内容与完成条件 |
|---|---|---|
| `DEV-WK-009` | P1 / `in_progress` | 讲题在发布授权之前补即可：按主日日期的本期标题记录（`artifacts/weekly-auto/titles/<日期>.json`，`weekly_auto.py title show` 和 `title set`，不进 Git）；开工页缺讲题不再拦提交；「页面配置」缺讲题时等待并通知，补上后自动继续；别人或 agent 后补的值在发布授权页单列一项由人批准；授权前改标题则页面重新准备、授权页出新版本。代码与测试见本条的 PR（`tests/test_weekly_auto_title.py`，本机运行；这些测试不在 CI 里）。2026-12-16 已移植到生产分支（本分支的这个提交；生产分支的驱动没有 `waitingOn` 字段，其余行为相同）。**尚未生效**：生产机上的检出要更新到这个提交，托管审核站也要重新部署才有新的开工页，这两步都是单独的步骤。完成条件：部署之后，一次真实周产在没有预先登记讲题的情况下走到发布，运行报告记录讲题是何时由谁补的。[使用说明](weekly-auto-production.zh.md#讲题可以后补) |
| `DEV-WK-010` | P2 / `pending` | 找讲题的 agent：每周定时从教会公开的系列页和播客简介找本周的英文讲题、经文和讲员，按[系列名称表](series-terminology.zh.md)和标题表的既有译法提出三语讲题，用 `title set --by <agent> --source <网址>` 写进本期标题记录，不加 `--approved-by`，由人在开工页或发布授权页批准。依赖 `DEV-WK-009` 部署。完成条件：连续两周的提议在来源文件到达前写入，且人只需确认或改字 |
| `DEV-WK-011` | P2 / `pending` | 手机上补讲题：审核站加一页，显示本期标题记录、缺哪几项和 agent 的提议，人在手机上填或批准，效果等同 `title set --approved-by`。现在只能在生产机上用命令补，或者在开工页提交之前填。依赖 `DEV-WK-009` 部署 |

<a id="backlog-l1-first-principles-order-20261208"></a>

## 2026-12-08：Layer 1 按第一性原理重排（识别准、断句对、时间轴对得上）

来源：对 `build_anchor_manifest → whisperx_timeline（--aligner cohere / --anchor-manifest）→ 听审 → --approve → prepare_clip` 这一步的审核。结论：等文本定了再对齐是对的，但识别准不在流程里，断句在好时间轴出现之前就冻结，听审页听不出边界对错。目标顺序：两遍转写 → 以较准的一路为底合并文本 → 带上下文的强制对齐 → 在新时间轴上拆句 → 机器门 → 一次人审（原声按新边界切，带边界可疑旗标）→ 改字后重新对齐、只把边界移动超阈值的句子送回人审 → 批准包开工。按这个顺序做，前两项先做。

| ID | 优先级／状态 | 内容与完成条件 |
|---|---|---|
| `DEV-L1-003` | P1 / `in_progress` | 对齐窗口带上下文：`source.whisperx_timeline`（生产者 `<aligner>-timeline-v3`，包模式与 `--anchor-manifest` 模式、Cohere 与 WhisperX 两个适配器）与周六 WhisperX 回退路径的 `l1_whisperx.py` 每块连同前后各一个相邻单元／分段一起对齐、只保留本块时间，块交界小重叠取中点并标必听、大重叠失败；WhisperX 适配器返回对齐分数（Cohere 没有分数）；Cohere 适配器对带上下文的块按生产者窗口原样对齐、不再做跨块推移。依据：v1 窗口取父时间轴单元起止，11-08 那期约 27% 的句首不可能早于 `whisper-1`，A/B 精度评估又丢掉了分块边缘 0.75 秒内的词；Cohere 实测 12-02 那期 83/582 个单元的首词贴在 ±0.35 秒窗口起点，而 Cohere 适配器把首词钳在块起点。2026-12-08：PR #1687 已合并（`a0ee530db`）；没有真实素材运行（Cohere 窗口超过 35 秒时模型内部会再切分，带上下文后是否稳定未验证；失败即停，不会静默改时间）。完成条件：一期真实素材上 v2/v3 对照，分块首尾句的位移分布与听审结论写进运行报告；窗口参数（上下文 1 个单元、外垫 1.0 秒、最大间隔 3 秒、交界容差 0.12 秒）有校准证据或据此调整 |
| `DEV-L1-004` | P1 / `in_progress` | 时间轴听审页与批准（包模式与 `--anchor-manifest` 模式相同）：全部单元按新边界精确切片（不垫音），按必听→分数低／移动大→分块交界排序，逐句判断并记录 1 倍速实际播放覆盖，导出 `timeline-listening.json`；`--approve` 只接受该文件，有问题句、必听句没听完或听过并判「对」少于 `--min-listened-units` 都拒绝，收据 `listening.heardUnitIds` 只写真正听过的句子。依据：v1 片段取新旧并集再前垫 0.4 秒、后垫 0.8 秒，只抽位移最大的 20 句，批准却写全部单元已审。2026-12-08：本地 Chromium 走通播放→判断→导出→批准；没有真人在真实素材上用过。完成条件：一期真实听审的收据与听审覆盖写进运行报告；`edge score` 阈值有分布数据 |
| `DEV-L1-005` | P1 / `in_progress` | 文本以较准的一路为底：`gpt-transcribe` 文本为底稿、首轮识别（周六路线是本地 Cohere，回退路线是 `whisper-1`）只作逐句交叉核对（原来相反）；有了能对任意文本强制对齐的工具，识别器自己的词时间不再是底稿的理由。项目里已不再调用 `gpt-4o-transcribe`（OpenAI 已宣布它与 `gpt-4o-mini-transcribe`、`whisper-1` 弃用，2027-02-26 停服），所有转写只用 `gpt-transcribe`。依据：[Cohere 实测](cohere-transcribe2-layer1-ab.zh.md)对人工批准英文的 WER `gpt-transcribe` 0.895%、`whisper-1` 4.765%、Cohere verbatim 7.437%；11-28 “peer research”、12-03 漏掉否定词 “no”。2026-12-08：PR #1687 已合并（`a0ee530db`）；weekly-auto 默认 `transcription.textBase=gpt-transcribe`（`l1_anchor.py base` → 对齐器强制对齐 → `build`），`timing-pass` 可回退；2026-12-08 之前开始的运行只读兼容旧文本遍文件。没有真实音频运行，没有付费调用。完成条件：一期真实周六运行跑通；同一期两种底稿的英文表改字数与人工批准用时对照写进运行报告 |
| `DEV-L1-006` | P1 / `in_progress` | 在新时间轴上拆句：先对齐、再按标点 + 真实停顿 + 时长拆句；缩写与人名缩写（Dr. / U.S. / Rev. / A.D.）不断句；无停顿无逗号的超长句不再盲切中点；不切出 1 个词的单元。依据：`l1_anchor.py` 实测把 “Then Dr. Smith said the U.S. church is in Rev. 21 today.” 切成 4 句，最大停顿靠边时切出 1 词单元。2026-12-08：周六路线（`l1_anchor.py`）已改：称谓／首字母／已知缩写／书卷缩写后不收句，超长句按停顿 + 标点 + 连词 + 均衡打分切、每边至少 2 词、没有中点兜底，回归测试在 `tests/test_l1_text_base.py`；PR #1687 已合并（`a0ee530db`），没有真实英文表对照。**手工路径（`build_anchor_manifest` 先拆句后对齐）没有改**：它的单元策略被冻结身份哈希，改顺序要先冻结新的单元策略，单独排期。完成条件：一期真实英文表的并句／拆句改动数对照；手工路径另立新策略版本后同样改 |
| `DEV-L1-007` | P1 / `in_progress` | 一次人审与改字后重对齐：英文审核页加「边界可疑」旗标（交界重叠、边界词分数低、边界处无停顿）；审核者改字后用改后的文本重新对齐（整篇约 1 分钟），只把边界移动超过阈值的句子送回人审；之后不再另开时间轴审核门。依据：现在改字后词表仍是旧词（改成 “no more suffering” 后词表仍是 4 个旧词、之后无法再拆）。2026-12-08：PR #1687 已合并（`a0ee530db`）：`english-boundaries.json`（`seam`／`low_edge_score` < 0.4／`no_pause` ≤ 0.02 秒）进审核页「边界可疑」；「要求修改」和带改字的「批准」都整篇重对齐，移动超过 `realignReviewSeconds`（默认 0.3 秒）的句子带「重对齐后边界移动」重开审核，其余照常批准；审核页 demo 中英界面在浏览器里看过。三个阈值都没定标，没有真实运行。完成条件：周六流程一期真实运行，改字句的时间来自重对齐，复审句数与用时写进运行报告；阈值有分布数据 |

<a id="backlog-layer1-three-layer-20261207"></a>

## 2026-12-07：Layer 1 三层解耦（文本／断句／时间轴）

决定与证据见[三层解耦](layer1-three-layer-decoupling.zh.md)，实测与三方定标见[Cohere Transcribe 2 实验](../experiments/cohere-transcribe2-ab/README.zh.md)和[运行报告](reports/runs/20261207-cohere-transcribe2-ab/INDEX.md)。本轮只登记工程项，不改任何发布结论。

| ID | 优先级／状态 | 内容与完成条件 |
|---|---|---|
| `DEV-L1-002` | P1 / `in_progress` | S 层（时间轴）可插拔：`tools/ops/cohere_align_runtime.py` + 生产者 `--aligner cohere|whisperx`（默认 cohere）+ 规则模块 `source/timeline_rules.py`（吸附默认关）+ 播客 `--anchor-manifest` 模式 + `tools/ops/cohere_asr_runtime.py`（取代首轮 whisper-1）+ `slice_sentences.py` `--pad` 0.25 秒与左右边距；`tests/test_timeline_rules.py`、`tests/test_timeline_anchor_mode.py` 共 16 项。已实跑：2026-11-08 包模式对 MFA 词中点 P50/P95 0.005/0.045 秒；本周播客锚点模式 582→580 单元、7,544 词不变，两遍全流程 `--check` pass。2026-12-08 补齐生产默认：weekly-auto 的 `transcription.timelineBackend` 默认 `cohere`，`l1.cohere` 阶段走 `l1_cohere.py`（本地 Cohere 转写 + `raw-cohere.json`），付费 whisper-1 timing 遍不再执行；WhisperX/whisper-1 保留为回退。剩余条件：播客本周真实生产一期并人工听审批准（2026-12-08 起批准要交听审页导出的文件，见 `DEV-L1-004`；12-07 前生成的候选没有新听审页，需重新生成候选）；周六自动周更跑一期确认 `l1.cohere` 与英文表审核页的时间来源正确。 |

<a id="backlog-weekly-auto-first-run-20261128"></a>

## 2026-11-29：第一次真实周六自动周产复盘（2026-11-28 运行）

来源：[运行复盘](reports/runs/20261128-weekly-auto/RETROSPECTIVE.md)（PR #1652）。本轮从 Drive 触发到页面发布 3h32m34s；英文表批准到首条音轨可审 48 分钟，三条 2h04；返工 55m41s / 10 次重跑，其中 94% 来自同步门的整条重配（韩语 25m37s、西语 26m25s）。下面 7 条只登记工程改进，不改变本轮已发布页面的结论。

| ID | 优先级／状态 | 内容与完成条件 |
|---|---|---|
| `DEV-REVIEW-002` | P1 / `pending` | 英文表批准页默认展开两次转写的差异：带 `disagree` 标记的行直接显示第二遍文本（数字与人名优先），而不是只给一个「91 句有标记」的计数。依据：本轮 `u0020` 第一遍是 “peer”、第二遍是 “Pew”，该行本来就带 `disagree`，却淹没在标记计数里，发布后才发现。完成条件：一次真实周更里，`disagree` 行在批准前被处理（改字或明确不改），不再出现发布后因上游转写差异返工；`tests/test_review_web_pages.py` 覆盖该展开行为 |
| `DEV-WK-007` | P1 / `pending` | 统计目录随发布自动同步：发布回读通过后重建 `catalog.json`、部署函数并冒烟三语 `/api/session`；检测到旧周 cue 漂移时生成带 before/after 摘要的重绑候选并要求显式批准，不静默改历史来源。依据：本轮手工补做约 3 分钟，且 `2026-11-08`／`2026-11-15` 两周需要人工判断并留回执（`rebind-receipt.json`）。关联 `DEV-SF-005`。完成条件：一次真实周更中统计目录随发布自动完成、三语 `/api/session` 200 且无需手工步骤；漂移场景有一次显式批准记录 |
| `DEV-L3-005` | P1 / `pending` | 同步门的重配代价：整条重配前先用实测语速估算「一次重配能否过关」，能过才重配，否则按批次只重配变化窗口；每次重配记录批次、句数与墙钟。依据：本轮韩语 22m00s、西语 23m08s 的整条重配占总墙钟约 21%，而两次都以 0.71–0.75× 实时跑完，说明重配范围可能大于必要。完成条件：一次真实周更里同步修复只重配变化批次，或有记录说明为何必须整条重配；单语重配墙钟相对本轮基线下降并有账本记录 |
| `DEV-L4-009` | P2 / `pending` | 研读手册绑定前核对：在生成 Hosting 候选之前比较手册经文范围与页面元数据（v5 content 的 `scripture`），冲突时给出双方范围和差异，不等到候选最后一步才失败。依据：本轮在候选构建最后一步才发现手册 `21:9–22:21` 与页面 `21:9–21` 不一致；现已用记录式 `SCRIPTURE_OVERRIDES` 发布（PR #1653）。完成条件：一次真实绑定中，冲突在候选前被预检捕获或以记录式覆盖通过，且预检输出同时列出两段范围 |
| `DEV-REVIEW-003` | P1 / `pending` | 发布授权页显示每语听审的证据方式：`measured`（页面实测覆盖）与 `declared`（声明在别处听完）分开显示；存在 `declared` 时要求显式勾选确认，收据记录依据。依据：本轮三条整轨收据均为 `whole_track / declared`（页面实测 0 秒），但发布授权页没有把这一点摆在授权人面前。完成条件：一次真实发布的授权页数据里含各语 `reviewMode`／`reviewModeBasis`，存在 `declared` 时必须勾选才能提交，授权收据写明该依据 |
| `DEV-NOTIFY-002` | P2 / `pending` | Bark 第二个 Mac 的失效 key：`bark-mbp14` 的 key 被 Bark 以 HTTP 400 拒绝，每条通知白试 3 次（不阻塞送达）。更换 key 或删除该账户，并在安装/状态检查里对每个已配置 key 做一次 test-push，失败的账户不再参与发送。依据：本轮 21 条通知全部送达，但每条都伴随 3 次 400。完成条件：连续 24 小时通知日志没有 400，且 `status`／`test-push` 留下每个 key 的结果。2026-12-01：`bark-mbp14` 的 key 已更换；生产 venv 单 key `test-push --account bark-mbp14` 返回 `{"bark-mbp14": true}`。等 24 小时无 400 后关闭 |
| `DEV-WK-008` | P2 / `pending` | 监督与开发操作避开生产机 TTS 窗口：周产期间在生产机上记录每语 TTS 的实时倍率与同时段的本机负载；TTS 正在跑时不在同一台机器上跑测试、截图、重启审核服务等重负载操作，必要时改用 mbp14。依据：本轮中文配音 1.011× 实时，后两次重配 0.71–0.75×；11-25 无并发操作的演练是 0.83×，同机并发是可信解释。完成条件：连续两次周产在报告中给出每语 TTS 实时倍率与并发操作记录，且 TTS 窗口内没有监督/开发写操作 |

与既有条目的关系：统计目录一项接 `DEV-SF-005`（发布后旁路绑定扫描）；自动导出相关仍走 `DEV-WK-002`／`DEV-WK-005`；本轮运行报告见 `DEV-WK-002` 目标的第一个真实样本（PR #1652）。

<a id="backlog-weekly-iteration-loop-20261115"></a>

## 2026-11-15：每周迭代链路（运行报告、私有证据、周汇总）

来源：[每周迭代链路设计稿](design/weekly-iteration-loop.zh.md)。11-08 与 11-15 两周的复盘改进没有进本页，11-15 主日证道的报告是手写的，运行证据分散在两台机器上。本节登记把「复盘 → 改进 → 验证」接成回路的工程项。代码与单元测试随同一 PR；所有行在一次真实周更走完之前都不标 `complete`。

| ID | 优先级／状态 | 内容与完成条件 |
|---|---|---|
| `DEV-WK-001` | P1 / `waiting_evidence` | 私有证据库：`tools/ops/evidence_store.py` 把运行目录的文本证据（去掉凭据）存到 `gs://sermon-zh-artifacts-ai-for-god/run-evidence/v1/`，上传前复查桶不可公开；2026-11-15 已回填 32 个运行目录（两台机器）和本周三份前端报表，[索引](reports/weekly/private-evidence-index.json)在仓库里。完成条件：下一次周更的报告带 `private-evidence.json` 且库里有对应清单；一次复盘在没有原机器的会话里读到私有证据 |
| `DEV-WK-002` | P1 / `waiting_evidence` | 整次生产自动导出：`sfa_publish.py readback` 通过时经 `tools/development/export_production_report.py` 导出全部同词干运行目录，导出器复制发布门禁与部署记录。承接 `DEV-RUNREPORT-001` 的①和 `DEV-SF-007` 的导出部分。完成条件：一次真实周更的报告由该入口生成，含各语言、发布目录和部署记录，无需手工补时间 |
| `DEV-WK-003` | P1 / `waiting_evidence` | 周汇总与改进项验证：`tools/development/weekly_rollup.py` 生成 `docs/reports/weekly/<周日>/`，审核人的决定经 `finalize` 存入，下一周自动给出生效、无效、退步或本周没走到。[11-08 基线](reports/weekly/20261108/WEEKLY.md)已生成，未经人工审核。完成条件：连续两周的周汇总 PR 经人工审核合并，至少一条接受的改进项在下一周得到非「本周没走到」的结果，且对应 backlog 行已登记 |
| `DEV-WK-004` | P1 / `pending` | 云端定时 agent：每周一生成周汇总草稿 PR。公开版不需要凭据；读私有证据库和导出前端报表需要维护者配置只读服务账号。完成条件：定时 agent 连续两周按时开出只含 `docs/reports/weekly/<周日>/` 的草稿 PR；只读凭据配置后，私有周汇总写入私有库的 `weekly/<周日>/` |
| `DEV-WK-005` | P2 / `pending` | 其余入口的自动导出：原地替换（`published_page_replace`）、现场对齐、研读手册、统计目录同步、海报、正式四层周更。完成条件：这些入口结束时都经同一个导出命令留下报告和私有证据 |
| `DEV-WK-006` | P2 / `pending` | 三项未实现的周指标：人工修正的分类计数（从私有库的审核表与译文修订算出，只公开计数）、来源到达至页面上线的时长、生产期间改动的生产代码。完成条件：三项进 `weekly.json` 并各有一周的数值 |

既有条目的关系：`DEV-SF-007` 里「发布型子命令写 journal」已由提交 `20985126`（`_mark_publish`）实施，导出部分转 `DEV-WK-002`，「`finish_run.py` 发出可审时自动 `waiting`」仍在原行；`DEV-RUNREPORT-001` 保持 `waiting_evidence`，①由 `DEV-WK-002` 补逐句优先线，④由 `DEV-WK-004` 补。11-08 复盘里写「待开 backlog」的改进不在这里逐条取 ID：它们是 [11-08 周汇总](reports/weekly/20261108/WEEKLY.md)的候选改进，审核人接受哪条，就为哪条取 ID 并写验证信号。

<a id="backlog-sentence-first-next-round-20261025"></a>

## 2026-10-25：逐句优先线下一轮迭代（来自 10-24 两轮生产的复盘）

2026-10-24 用逐句优先线两次发布 `revelation-jesus-wins-20261025`：直播抓取版（418 句，裁切到上线 1 h 53 min，[运行报告](reports/runs/20261024-sat400-sermon-zh-ko-es/RETROSPECTIVE.md)）和官方录音重建版（447 句，计算到上线 50 分钟，[运行报告](reports/runs/20261024-sat400-official-rebuild/RETROSPECTIVE.md)）。机器环节可以复用：batch 8 × 8 副本 TTS 4.3–5.9 倍实时，三段式发布加 HTTP／Range 核验与回读，撤回重建用了新身份。下面是下一轮之前要改的工程项，全部未实现；runbook 与路线文档的步骤文字已随本节同步修改，不授权付费或发布。

| ID | 优先级／状态 | 内容与完成条件 |
|---|---|---|
| `DEV-SF-002` | P0 / `pending` | 发布门禁与收据版本化：`assets` 拒绝缺 `l1.preflight`／`l2.consistency`／`l3.asr-triage` journal、收据 `reviewedAt` 晚于当前时间或 `note` 含「未听审」、英文表人审文件缺失的 run；收据文件按版本追加（`human-review-verdict-<n>.json`），发布包绑定过的那份不再改写；收据含 `reviewMode` 与播放器导出的逐句结论。依据：重建版 20:58 PDT 以 `human_reviewed` 上线、用户 22:22 才确认听审，发布包绑定的收据 `e0285487…` 随后被终版覆盖且无副本；重建版运行报告未记录这两点。完成条件：合成 run 测试覆盖四种拒绝；一次真实周更的发布包绑定收据与磁盘文件哈希一致 |
| `DEV-SF-003` | P0 / `pending` | 层序与默认值：`split_sentences.py` 写 `sourceUnitId`；`finish_run.py` 对同步 run 默认 `--gap 0.05`；`preflight.py --english-package` 成为第 6 步 TTS 的前置，`spark_queue.py` 启动前检查 journal。依据：直播抓取版的预检在 Spark 跑完后才暴露 `sourceUnitId` 缺失，默认 gap 让三语各重出一次。完成条件：合成 run 上预检缺失时 TTS 入口退出；一次真实周更零次因对齐重出 |
| `DEV-SF-004` | P1 / `pending` | 发布驱动参数化：一份驱动加每页配置（pageId、语言、run 目录、窗口、标题、类别、来源、日期、环境），路径一律 `resolve()`，撤回重建与原地替换复用 #1367 的 `published_page_replace`。依据：`publish_podcast_page.py`、`publish_clip_page_dev.py`、`publish_sat400_20261025.py`、`publish_sat400_alignment.py`、`publish_sat400_v2.py` 五份按页复制并带本机绝对路径。完成条件：下一期用配置文件发布，旧驱动删除或冻结 |
| `DEV-SF-005` | P1 / `pending` | 发布后旁路绑定扫描：列出引用本页 release／sourceIdentity／音频哈希的全部文件（`weekly-announcements-v1.json`、海报收据、`sermon-feedback-api` 目录、英文对照），哈希变化后输出重绑清单；统计目录同步并入发布清单（与 `DEV-USAGE-001` 共用）。依据：重建版上线后公告与海报收据仍绑直播抓取版哈希，统计目录两次失效共丢约两小时上报。完成条件：一次撤回重建后扫描清单为空或全部重绑并有收据 |
| `DEV-SF-006` | P1 / `pending` | 术语落地的形态检查：`consistency_check.py` 对韩语术语替换后的助词（을／를、이／가、은／는）按词尾校验，西语冠词与性数同理；替换只走 `--rules terms`，禁止全局字符串替换。依据：直播抓取版韩语 13 处 `참소을` 类错误靠 ASR 打分才发现，3 处已入配音。完成条件：合成样例全部报出；一次真实周更韩语术语替换零助词错误 |
| `DEV-SF-007` | P2 / `pending` | 报告完整性：发布型子命令经 `runlog.py` 写 outcome／timings；`finish_run.py` 发出可审时自动 `waiting`，收据写入时自动 `resumed`；导出器把重建、热修、海报、统计目录同步作为独立 run 列出。依据：两轮 journal 等待均为 0，重建版报告里 62 分钟听审等待是从对话时间手工补的。完成条件：一次真实周更的报告无需手工补时间 |

<a id="backlog-sat400-prep-20261024"></a>

## 2026-10-24：周六 4 点场直播的预备用途

每周六有 4:00 和 5:30 两场直播，周日正式播放版来自其中一场。10-17 的 Broadcast Message 文件 18:47 已上传完成，5:30 场当时尚未结束，所以正式版很可能来自 4:00 场（假设 H1，未验证）。[设计文档](design/saturday-first-service-preparation.zh.md)给出结论：按四层合同，4 点场的来源包、锚点、译文缓存和术语收据都绑定媒体哈希或来源包哈希，不能作为正式产物复用；它的价值是把术语／专名／经文决定、审核预热和开工检查彩排挪到正式来源到达之前，针对的是 10-11 周 12.5 小时里约 11 小时的返工与等待，不是算力。本节登记工程事项；全部未实现、未运行，不授权付费或发布。

| ID | 优先级／状态 | 内容与完成条件 |
|---|---|---|
| `DEV-PREP-001` | P0 / `pending` | 验证 H1：一个周六抓取 4 点场链接、本地 ASR、与正式来源转写做对齐 diff，比较时长，导出运行报告并给出判定。完成条件：报告含相同段落比例、差异位置、时长比较与明确判定，零付费调用；连续三周重复后才把 H1 写成默认假设（设计第七节） |
| `DEV-PREP-002` | P1 / `pending` | 术语覆盖预检：英文单元与 policy `seriesNames`/`properNames` 比对，列出出现但未批准的条目并生成 register rule 候选，作为 `rule_preflight` 的零付费步骤；即[Layer 2 定向修复](layer2-targeted-repair-and-resume.zh.md) R4 第 2 项。完成条件：在 `15030286` 来源包上离线运行，列出条目与当时人工补入的 `properNames` 一致；预检失败时无模型调用 |
| `DEV-PREP-003` | P1 / `in_progress` | 预备产物合同：`artifacts/weekend-live/<sunday>/sat400-prep/` 目录与标签字段（`kind=rehearsal`、`service=sat400`、`humanApproval=false`），consumer 预检拒绝 rehearsal 转写（归 `DEV-R242-001`），P5 写 policy `properNames` 的流程，P9 对真实来源重签 policy v4 `termApprovalReceipt`。完成条件：拒绝规则测试通过；一次真实周更里术语收据在正式来源到达后 10 分钟内重签完成。2026-10-24 已实施 P9：`text/term_scope.py`（`tools/ops/run.py text.term_scope`），从决定文件和正式来源包／锚点生成三语 v4 草稿与术语收据，列出未覆盖的扫描名，试冻结并核对插件钉；`tests/test_term_scope.py` 7 项通过；在 4 点场 rehearsal 上三语试冻结通过，ko/es 插件钉过期、zh 所钉插件已不存在（运行报告 `20261024-sat400-prep`）。剩余：rehearsal 拒绝规则、真实周更计时 |
| `DEV-PREP-004` | P1 / `pending` | 审核预热包（4 点场英文转写、术语与经文清单，封面标注 rehearsal）与差异报告生成器（4 点场 vs 正式来源）。完成条件：一次真实周更里审核者在正式来源到达前拿到预热包，全文审核时长与 10-18 周比较并记入运行报告 |
| `DEV-PREP-005` | P2 / `pending` | 开工检查彩排作为周六 17:00 的只读定时步骤：用本周真实输入跑开工检查与预算规划，不派发付费请求。完成条件：连续两周彩排发现的问题在正式开工前修复；任务只读、无付费、无发布 |

<a id="backlog-evidence-audit-20261024"></a>

## 2026-10-24：运行报告证据核对与 pending 处置

对 `docs/reports/runs/` 的 697 份运行报告和 `docs/reports/` 的日期报告做了只读核对，把已有真实运行证据的条目从 `waiting_evidence` 改为 `in_progress`，给 `in_progress` 条目挂上证据，并对 23 条 `pending` 逐条做了处置决定（用户 2026-10-24 同意写回）。没有重新运行任何东西；报告里“用户在对话中批准”按原样引用，不升级为独立验收。各行的状态变化与证据已按维护规则 6 改在原行并注明日期，本节只汇总。

### 状态变化

| 变化 | 条目 | 依据 |
|---|---|---|
| `waiting_evidence` → `in_progress` | `DEV-QC-001`、`DEV-R242-026`、`DEV-R242-028`、`DEV-R242-003`（与 10-11 小节统一）、`DEV-R242-019`、`DEV-R242-020`、`DEV-L3-003`、`DEV-L3-004`、`DEV-L4-008`、`DEV-DIAG-007` | 各行新注记引用的运行报告：按新质检身份三次真实重校准；真实预算结算与拒绝负例；31 份报告的独占会话；fixture 回放与故障拒绝；片段→10 分钟→整篇各级真实运行；声音能力听审；8×8 副本池；海报渲染与上站；整轨人工听审 |
| `pending` → `in_progress` | `DEV-TRK-002` | `20261018-weekly-15030286`：第二周三语 `complete_web_published`，缓存复用、断点恢复、旧资产保留均发生；只剩 ETA 校准 |
| 保持 `waiting_evidence`，补注 | `DEV-R242-015`（缺三语 1× 播放收据）、`DEV-L2-002`（缺人工批准收据）、`DEV-RUNREPORT-001`（③成立，①②部分，④无；51 份复盘仍“待填写”） | 见各行 |
| 零证据，保持 | `DEV-R242-008` 统一 CLI、`DEV-R242-024` Temporal | 只在布局迁移测试报告中出现 |
| 补注不改状态 | `DEV-PROD-001`（两次真实生产发布与“未部署”不一致，门禁是否满足待核对）、`DEV-DIAG-018`（605 秒已被整篇运行覆盖）、`DEV-CICD-002`（CI 关闭后验收失去前提） | 见各行 |

### `in_progress` 条目的证据与差距（摘要）

| 主题 | 证据 | 差距 |
|---|---|---|
| 四层主项与第二周 | `20261018-weekly-15030286`（三语线上、页面 10:00 前）、`20261022-broadcast-koes-l3-l4-published`（ko／es 416/416、用户整轨试听、`human_reviewed`）、10-11 复盘（461 单元、回滚）、`20261021-podcast-layer1-mfa-judge`（709/709） | 不出故障的发布（10-11 外壳、#1317 路径两次事故）；设备刷新与播放收据；新默认后端、显存策略、v4 配置的真实运行 |
| 恢复、调度、对账（R242-009–012、SPD-004） | `20261018-ko-layer2-v7-partial-recovery`、`20261018-layer2-zh-v7-r3-terminal`（804 个角色 `$0 reused`，unknown=0）、`20261022-broadcast-ko-l2-stopped`（三轮后停止，844/844 收据） | 公平／老化、长队列、跨主机无证据 |
| 预检、路由、收据、增量发布（R242-001/005/006/007/014） | `20261018-mixed-source-family-release-v2` 预检抓到三处 legacy 问题并修复；10-11 attempt／回滚收据；10-18 es／ko 先发、zh 后发 | 当前授权目标的回退演练 |
| 疑点裁决与 ASR 规范化（R242-018/030） | 10-11 42 句折叠剩 22 句；10-22 每语 2 条接受例外带人工收据、公开 `textReviewBasis` | 误报／漏报真值统计 |
| 逐组流水线（GRP-002/006/007/008） | `grp002-assembly-15030286(-r2)` 零调用组装、`grp006-merge-local`、`grp-execution-layer`、`grp-l3-package-es-clip`、`es-clip-full-l3` | 一次经授权的真实小规模返修 |
| 句子优先（SF-001） | `20261023-sentence-first-dev-clip`、`20261023-jesus-promises-full-episode`（946 句三语生产，收据绑 SHA） | 设备／浏览器／现场 `not_run` |
| 远场声纹（FIELD-001） | `20261013-field-venue-mid-back`、`20261014-field09-independent-truth-v6`：3248 次负样本 0 命中，正例 iPhone 18/35、23/35、18/35，AirPods 27/27，均在真值 ±0.5 s | iPhone 内置麦未达“9/10”，AirPods 达标 |
| 账本与关键路径（TRACK-001、R242-016/017、SPD-002、DIAG-008） | 正面：10-11 复盘第二节、10-22 分段表、#1200 基线；反面：至少 7 份报告“没有 journal…无法自动计算” | 完整 criticalPath 仍 null |
| 通知与 iOS（NOTIFY-001、IOS-001、CICD-004） | `20261011-beta-weekly-push` 单设备 APNs 200 并经用户验收；`ios-beta61-*`、`ios-prod-build64-*` | 生产推送 0 订阅；三语真机播放收据 |
| 零真实运行证据 | `DEV-EXP-001` Gemini、`DEV-L2-003` 影子候选、`DEV-LIVE-001`、`DEV-COST-001/002`（只有合成页测试）、`DEV-STE-003/004/006`、`DEV-IOS-002/003`、`DEV-LOCALE-001`；`DEV-USAGE-001` 有反证（10-11 当周 `/api/session` 全 400） | — |

### `pending` 处置

| 处置 | 条目 |
|---|---|
| 必做 | `DEV-GOV-002`（P0，下一批第一项）、`DEV-R242-029`（P0，`DEV-CLIP-004` 并入）、`DEV-CLIP-003`、`DEV-CLIP-001`（小） |
| 不做或降 P2 | `DEV-GRP-005`（A/B 否定前提）、`DEV-L2-004`（由 v3／v7 覆盖）、`DEV-R242-027`（fallback 违背预算合同）、`DEV-STE-001`（推迟）、`DEV-CLIP-002`（并入片段工具维护） |
| 合并进别处 | `DEV-CLIP-004`→`DEV-R242-029`；`DEV-CLIP-005`→`DEV-TRACK-001`／`DEV-R242-016`；`DEV-STE-002`→`DEV-PROMPT-004`；`DEV-R242-031` 复用句子优先线审核表工具 |
| 大半已有 | `DEV-PROMPT-002`（#1262 冻结 preview 作缓存证明） |
| 推迟 | `DEV-GOV-003/004`、`DEV-GRP-004`、`DEV-DIAG-020/021`、`DEV-POD-001`、`DEV-PROMPT-001/003/004`、`DEV-REVIEW-001` |

### 顺手发现的欠账

- 51 份运行报告的 `RETROSPECTIVE.md` 仍是“待填写”模板，含 10-11 整周 11 份（`20261011-weekly-layer1`、`-layer2-top`、`-layer2-recovered`、`-layer2-zh-r12`、`-layer3-top/-zh/-ko/-es`、`-layer4`、`-text-qc`、`-audio-qc`）。10-14 收口小节覆盖的是当时的 65 份开放 PR，不含这些；归 `DEV-RUNREPORT-001`。

<a id="backlog-merged-prs-20261024"></a>

## 2026-10-24：10-18 至 10-24 已合并 PR 的状态核对

核对基线为 `dev@4d802968`（#1344 于 2026-10-24 把 dev 晋升 main，#1347 回同步）。本节只核对已合并代码、文档和各 PR 自述的验证范围，没有重新运行模型、Spark、部署、设备或现场测试；这一周所有标题为“运行报告”的 PR（#1143–#1325 之间 90 余份）都已合并，各自保留原运行身份。既有条目的状态变化已按维护规则改在原行并注明日期；下表登记归属、本周证据、剩余边界，以及两条新稳定 ID。CI 仍关闭，各 PR 的测试结果以其正文记录的本地运行为准。

| 归属 | 已合并 PR 与证据 | 剩余验收／边界 |
|---|---|---|
| `DEV-GOV-001` 布局迁移与晋升 | #1184 剩余迁移计划；R1a／R1b #1185／#1186、R2 #1189、R3 #1191、R4 #1187（当时 11 个严格链文件受阻）；N1–N4 #1201／#1203／#1205／#1212（非门面文件 178→133）；D-5 闭包窗口 #1221（删 39 个宿主点名门面，纯 `git mv` 65 个：诊断链进 `workflows/diagnostic/`、严格链进 `text/strict/`、监督链进 `workflows/supervisor/`、Prefect／harness 进 `orchestration/`、mock TTS 进 `compute/`；L1 兼容 v13；只产生一代 W／T／计分／语速身份，[生成记录](reports/20261020-d5-window-implementation-generation.zh.md)）；#1223 修 D-5 回归（`tools/__init__.py` 防 Spark 镜像里第三方 `tools` 包遮蔽，否则所有经 `audio.renderer` 的 Spark 渲染失败）；#1228 阶段 5：22 个文档改指新路径；#1196 worktree 测试导入自身包源。晋升 #1224（10-21）、#1321／#1327（10-22）、#1344（10-24），回同步 #1225／#1322／#1328／#1347 | 当前 `scripts/` 顶层剩 41 个 `.py`，允许清单 89 行；留下的是计划 §3 的 29 个、Temporal、dual_pdf 附属、经文生成器和宿主点名门面。#1223 记录 D-5 后三语文字豁免已签发；D-5 后的音频复验没有仓库内运行报告。宿主按路径加载 `tools/` 的更稳做法会改 W，留给下一个闭包窗口；L2 代码身份从整仓收窄为点名闭包归 `DEV-GOV-002` |
| `DEV-L2-001`、`DEV-SPD-005`、`DEV-R242-011` Layer 2 本机开销 | #1144（Codex CLI 可执行身份按 stat 记忆，250 MB 哈希从每组 4–6 次降到每进程一次）、#1150／#1161（worker 绑定复查与 package view 的 stat 记忆，c2 配置 `current_binding()` CPU 110→31 ms）、#1164（绑定只在准入、付费前后和结束时检查，用户批准的方案 D）、#1174（span 的 UTC／单调时钟配对与 100 ppm 漂移容差，修高负载下的 `utc_clock_discontinuity_between_spans`）、#1193（v6／v7 部分恢复允许 8 组并行，12 组夹具 1 与 8 worker 产物逐字节相同）；#1200 在[周运行 profile](weekly-run-profile.zh.md)写了真实运行的核对项与 10-18 基线 | 全部只对新准入的 job 生效，旧 job 保留冻结 `--expected-code`。预期值（缓存命中组本地 <1 s、v6 恢复约 15–20 min）来自重放与估算，**尚无真实周产核对** |
| `DEV-L2-001`、`DEV-SPD-004`、`DEV-R242-026` 跨运行续跑与派发前预检 | #1242（预算规划器读包产物不受 1 MiB 配置上限，746 组计划可写）、#1244（插件 `SOURCE_PACKAGE_SHA`／`ANCHOR_SHA`／`QUOTE_UNIT` 在付费前预检）、#1245（`layer2Resume.priorRunRoot` 跨运行续跑进配置摘要；high 档 completion cap 低于 2048 拒绝）、#1252／#1269（run root 解析到 round-001，request 从 run root 读）、#1262（缓存键与传输身份解耦，只对 `openai_api`）、#1270–#1272（解耦前旧缓存与原始响应迁移）、#1286（单数包裹行解析）、#1289（prompt 变了的组在续跑下重新付费翻译）。依据 [10-18 播客 L1／L2 复盘](reports/runs/20261021-podcast-layer1-layer2/RETROSPECTIVE.md)（#1243：浪费在 r5–r10 跨运行整轮重启约 $14，自动修复轮只新增 20 次调用） | #1252 时 API 账户 `429 credit_balance_exhausted`，端到端续跑未在真实运行验证；非 `openai_api` 传输仍拒绝跨运行复用 |
| `DEV-R242-025`、`DEV-L2-001` Layer 2 后端 | #1287 DeepSeek Flash 作为新冻结默认（low 初译／high 复核，`compute/transports/deepseek_layer2.py`，真实 smoke 1.7 s）；#1292 启动器从 `~/.config/tongxing/deepseek.env` 注入 key；#1264 13 组 A/B（Sol 微弱第一、DeepSeek 第二、Opus 第三，三臂 0 严重语义错误；DeepSeek high 初译中位 3.8 s/组，Sol 14.5 s，Opus 5.7 s） | 默认变化是速度／成本决定，不是质量晋级；尚无 canonical `deepseek_flash` 真实运行；DeepSeek high 复核可能触发 2048 cap，首轮要按组修复、不自动重发 |
| `DEV-L1-001` Layer 1 | #1233 裁判后端可切换（`gpt-6.1-sol` 或 Claude CLI Opus 5.5，配置 v3）；#1237 锚点拆分规则落到 v2、裁判缓存按批内容、Claude CLI 裁判传输层，10-18 播客 v20 裁判 709/709、人工四项批准、`ready_for_translation`（运行报告 `20261021-podcast-layer1-mfa-judge`）；#1241 第一性原理改造（拆分再收紧后同一对齐零覆盖 709/709；ASR 并发 16 把 32 s 降到 14 s；`reuseBudgetRoots` 回放 ASR 零费用；预算授权 v2；一次确认汇总单；[实验记录](design/layer1-first-principles-experiments.zh.md)，运行报告 #1240）；#1300 v4 配置默认打开、`tools/ops/prepare_source_run.py`、continuation 接受授权 v2 | v4 在真实素材上的端到端运行未做；汇总单流程没有真实运行；Claude 第 1 层裁判没有真实运行证据 |
| `DEV-L2-001`、`DEV-L3-001`、`DEV-L4-004`、`DEV-REVIEW-001` 人工覆盖收据路径 | #1280 Layer 2 人工覆盖工作表与收据 v1（`text.human_override`，`releaseEligible=false`）；#1290 从用户逐组批准的 416 行审核表组装 ES／KO 不可变 candidate，speech job v4 消费 v2 收据并保留机器失败披露；#1324 Spark 渲染人工覆盖 speech job 的四处修复（来源声音授权参数、path map 同文件不同元数据、容器内符号链接准入、`--reuse-from` 内存保留续跑），ko／es 各 416/416 渲染并经用户全文试听批准；#1323 Layer 4 以 v2 覆盖收据作为文字依据发布 `human_reviewed`，v3 release 新增 `textReviewBasis`（机器 `fail`、每语 2 条接受例外公开记录）。2026-10-22 在用户授权下发布 10-18 broadcast ko／es（[运行报告](reports/runs/20261022-broadcast-koes-l3-l4-published/RETROSPECTIVE.md)，#1325） | 覆盖收据只适用于全人工四产物 v3 发布，v2 与机器质检 v4 发布拒绝；`DEV-REVIEW-001` 的审核后台仍 `pending`，这条路径是工作表＋收据 CLI，不是后台 |
| `DEV-L3-001`、`DEV-R242-021`、`DEV-R242-028` Spark 显存与排程 | #1331 每窗口显存遥测、`expandable_segments:True` 加每窗口 `empty_cache`（四臂 48 窗口 A/B：基线第 41 窗口触发 24 GiB 保留，三种策略 48/48，WAV 逐字节相同；排水是分配器碎片不是泄漏）、启动准入 `MemAvailable ≥ 24 + 9×副本 GiB`；#1332 `group_tasks.py lanes` 让一语的渲染与另一语的 CPU 阶段重叠（10-18 ko／es 两 lane 诊断运行 21.0 min GPU 槽 100% 忙，252 s CPU 压缩与另一语渲染重叠），ASR 筛查加载前 6 GiB 准入；#1341 句子优先线同一策略 | 带新策略的 `--spark-production` 完整正式渲染还没跑过，第一次周产要确认 MemAvailable 曲线平直；lanes 只有诊断运行 |
| `DEV-VOICE-001`、`DEV-L3-003` | #1232 John Thomas 音色登记（zh-Hans／ko／es `human_reviewed`，一期 270 s 训练，泛化未证明，运行报告 #1230）；#1334 Eric ko／es `human_reviewed`；#1343 用户 2026-10-24 确认所有讲员配音授权与 ko／es 人工认可，Registry 哈希改绑三个 adapter（同时修了 Eric 登记后漏改绑导致的 53 个失败测试） | 越南语保持 `unverified_poc`；能力认可不代替整轨音频质检或听审 |
| `DEV-L4-001`、`DEV-L4-004`、`DEV-IOS-001` 交付合同 | #1248 Firebase Dev v5 混合来源目录（887 文件基线，24 v5／25 v4／13 v3 页封印，Dev 部署见运行报告 `20261021-firebase-dev-v5-mixed`）；#1218 诊断页允许 1–3 语发布、来源预算 v5 明确失败记账、overlay 等待资产上线（Dev 页 `mockup-dev-clip-20261020-es-solo-v2` 上线；ko 音频 QC 仍败 `translation-chunk-0005-u007`；zh 机器豁免被校准覆盖拒绝；结算 $1.674／授权 $8）；#1317 v2 发布资产固定路径规则进 Python 合同（iOS 生产 App 的规则，播客页曾因 `-r2` 路径三语全被拒）；#1318 `/english-reference/<pageId>.json` 成为必需发布步骤；#1345 Web 阅读器允许已发布播客缺 summary／outline（生产曾只列出 7 页中的 5 页） | #1345 已随晋升进 main，生产 Hosting 部署没有仓库内收据；#1317／#1318 部署后的设备验收未做 |
| `DEV-IOS-001`、`DEV-CICD-004`、`DEV-NOTIFY-001` | #1258 Beta 1.26.20（61）`VALID／IN_BETA_TESTING`，iOS 27.1 三语海报 UI smoke 通过，本地通知 UI 测试仍在系统授权处失败两次；#1301 正式 App opt-in 生产推送（Keychain 身份、Firestore 订阅、受控 APNs 操作者），正式 1.26.21（64）`WAITING_FOR_REVIEW`，`/api/push/**` 经生产 Hosting，合成记录 upsert／delete 通过 | 生产服务器 0 个活跃订阅；真机注册、单设备 APNs 锁屏／点击、退订未验证；审核通过与上架另读回；不排程广播发送 |
| `DEV-CLIP-001`–`005`、`DEV-R242-020`、`DEV-L2-001` 片段 E2E | #1235 7 分钟片段（Revelation 10:8–11，88 组，424.7 s）三语过 Layer 2（预算 profile 按 88/16 缩放至 $11，账本按 locale 分片）；#1215 以新布局移植 #432 五个提交（Opus 后端与订阅账本、QC 预算修订间的 Claude 缓存身份、digest 续跑；`review/seeded_errors.py` 的中文数词校准改动因在 W 内并入 D-5 窗口） | 片段的 Layer 3／4 与三语发布不在本次范围 |
| `DEV-SF-001` 句子优先 agent 配音路线（新） | P1 / `in_progress`。#1268 [设计](design/sentence-first-dubbing-path.zh.md)与实验线；#1315 整期播客 `if-i-had-more-time-jesus-sends-and-resurrects-his-own` 2026-10-22 发布到生产（约 13 h 50 min，无付费 API，约 698k 订阅 token；[复盘](reports/20261022-sentence-first-production-retrospective.zh.md)）；#1316 [路线文档](sentence-first-agent-production.zh.md)，runbook 只留每周重复的步骤 0–11；#1317／#1318 发布修复；#1330 Dev 片段发布路径；#1334 `if-i-had-more-time-jesus-promises` 946 句三语生产发布（SRT 来源英文，用户批准；es batch 8 整体 2.68×）；#1335 [流程评审](reports/20261023-sentence-first-full-episode-flow-review.zh.md)；#1336 P0（SRT 规范化、预检、审核播放器、batch-8 修复）；#1337 P1／P2（双讲员 TTS 池、第二次部署带英文参照、一致性检查、ASR 分类、journal）；#1339 每语完成即产出 review MP3／播放器；#1341 显存策略；2026-10-24 单讲员证道 `revelation-jesus-wins-20261025` 两轮生产（运行报告 `20261024-sat400-sermon-zh-ko-es`／#1360 与 `20261024-sat400-official-rebuild`／#1372），下一轮迭代项见 [`DEV-SF-002`–`007`](#backlog-sentence-first-next-round-20261025) | 完成条件：一期新节目按 runbook 步骤 0–11 跑完，每语 review 产物、英文参照、人工试听收据齐全并导出运行报告。8 副本 GPU 基准、stage2 `--with-english` 的 Dev 验证、Spark 上的内存日志都还没运行；设备／浏览器／现场验收 `not_run`；人审后发布，每次生产部署须用户在对话中授权 |
| `DEV-POD-001` 双人播客制作（新） | P1 / `pending`。#1227 [规范](podcast-dual-speaker-production.zh.md)（说话人区分产物、映射收据、逐单元讲员路由、双 voice 音频包）；#1231 系列 `if-i-had-more-time` 登记并重新冻结三语政策（#1234 测试固定对照 09-12 快照）；#1232 John Thomas 音色；VibeVoice-ASR 说话人区分试跑见运行报告 #1226 | dev 正式路径缺口：说话人路由、多讲员 speech job、双 worker 渲染、播客音频包，renderer 与 8×8 路径拒绝多讲员；句子优先线已有 `assign_speakers.py` 与 `tts_pool.py`（归 `DEV-SF-001`）。待决定：说话人区分默认主机、附和声配音、翻译是否带讲员标签。2026-10-24 评估：推迟；句子优先线已交付两期双人播客，若其成为播客常规路线则正式 8×8 多讲员支持可砍（[证据核对](#backlog-evidence-audit-20261024)）。2026-12-01：讲员确认已接审核页（`tools/ops/sfa_review.py`，决定 → 哈希核对 → 逐语句表 → `sentence-first-speaker-mapping-v1` 收据，本机演练通过）；播客的英文表、整轨和发布授权仍未接 |
| `DEV-WEEK-001`、术语（不变量 7） | #1340 启示录 1–12 周三语[标题表](series-sermon-titles.zh.md)（英文标题与来源一致时免单独标题批准；哈希的术语表未变）；#1326 架构与流程图同步；#1320 README 两段 60 秒演示 | 已发布 3–6 周的中文标题与表不同，改动是单独的发布决定；没有生产代码读取标题表 |

<a id="backlog-complexity-20261024"></a>

## 2026-10-24：代码量、复杂度与身份闭包范围

2026-10-24 对 `7d3c2ce2` 做了全仓库代码量与复杂度度量（[设计稿](design/codebase-complexity-and-identity-scope.zh.md)）：业务代码约 23.1 万行，`text/`、`observability/` 两个子包和 `text/models.py` `_run_prepared_groups`（CC 298）等九个函数是复杂度热点；三对子包双向依赖；Layer 2 `code_identity()` 哈希全部 `scripts/` 与包内 `.py` 加 `schemas/`，是整篇重跑、合并等待和闭包窗口的共同根因。用户同日同意把该身份从整仓范围降为点名闭包（设计稿 §3.1）。本节只登记工程事项，均未实施。

| ID | 优先级／状态 | 内容与完成条件 |
|---|---|---|
| `DEV-GOV-002` | P0 / `in_progress` | 2026-10-24 实现于 PR #1349（清单 `config/layer2-code-closure.json`，251 个文件；新旧 `code_identity()` 记在 PR 里；已合并 dev `633e3064`）。后续 PR #1353 新增 `audio/identity.py` 承载渲染器声音身份常量，`group_plan`／`group_pipeline` 不再导入 `audio.renderer`，清单 251→241 个文件（TTS 渲染栈移出；`renderer.py`／`screening.py` 在豁免冻结闭包内故未改，`machineQcImplementationSha256` 等已记录身份不变）；新旧 `code_identity()` 记在 PR 里，待无进行中 L2 run、无冻结未终结统一 CLI 运行时由用户合并。剩余过包含：`audio/screening.py` 经宿主模块级 `delivery/inspect_canonical_packages` → `audio/inspect` → `audio/package` 进入闭包。Layer 2 代码身份 C→B（设计稿 §3.1）：从 L2 入口静态求导入图生成点名闭包清单进 Git，`code_identity()` 与统一 CLI `required_modules()` 只哈希清单文件，run plan 默认记录逐文件 SHA。完成条件：清单测试（文件存在、导入图新增模块必须入清单）通过；改一个不在清单内的文件（如 `delivery/`、`observability/`、`apps/`）不改变 `code_identity()`；`implementation_freeze.mismatch` 能列出变化文件；按设计稿 §3.5 在无进行中 L2 run 时合并，PR 记新旧身份值。解锁 `DEV-GOV-001` 剩余的 23 个"必须保留"门面中不在 L2 导入图内的部分。2026-10-24 评估：必做，下一批第一项（[证据核对](#backlog-evidence-audit-20261024)） |
| `DEV-GOV-003` | P1 / `pending` | 热点拆分与依赖方向（设计稿 §4.1–§4.4、§5 第 3–4 步）：`text/models.py` 拆为 cache／briefs／group_runner 并把 `_run_prepared_groups` 拆为状态机；`observability` 四个投影函数改事件分派表、`accounting.py` 拆写入与汇总；`audio/renderer.py` 拆出容器命令、显存准入、lanes；断 `text→workflows`、`observability→orchestration`、`delivery↔orchestration`，类型抽到 `contracts/`。完成条件：现有测试与产物字节不变；跨子包导入图无双向对；在 `DEV-GOV-002` 之后进行。2026-10-24 评估：保留，在 `DEV-GOV-002` 之后、无 L2 运行时分批做（[证据核对](#backlog-evidence-audit-20261024)） |
| `DEV-GOV-004` | P1 / `pending` | 文档与 agent 入口瘦身（设计稿 §4.8）：`docs/reports/runs` 正文移出 Git 只留索引、生成 `docs/STATUS.zh.md` 与 `tools/ops` 索引并由测试守一致。完成条件：仓库内 `docs/reports` 体积下降一个量级；运行报告导出义务与 PR 流程不变；索引测试通过。2026-10-24 评估：先做索引与归档策略；正文移出 Git 与 `DEV-RUNREPORT-001` 的云端复盘路径相冲，待决定（[证据核对](#backlog-evidence-audit-20261024)） |

<a id="backlog-per-group-20261018"></a>

## 2026-10-18：逐组独立任务（Layer 2 至 Layer 3）

2026-10-18 周产（来源 `15030286`，402 组）每语言批准 7–14 组修订，却因整仓代码身份、串行部分恢复、按首轮计算的返修额度和只收整篇的门禁而整篇重跑。[逐组独立任务设计](design/per-group-independent-pipeline.zh.md)把每个 Layer 1 组从翻译到单句音频 QC 作为独立任务，只在 Layer 4 之前每语言合并一次；操作者只给组 ID。本节登记工程事项；除标为 `done` 的行外均未实现、未运行。

| ID | 优先级／状态 | 内容与完成条件 |
|---|---|---|
| `DEV-GRP-001` | P0 / `done` | 逐组记录 schema、输入键函数和只读 `plan`。完成条件：设计第十一节的过期判定金样通过，在 `15030286` 已有产物上离线 `plan` 零调用。2026-10-18 已实施：`orchestration/group_records.py`（schema `sermon-group-stage-record-v1`、输入键、只追加记录目录）、`group_legacy.py`（从整篇运行产物读出逐组记录）、`group_plan.py` 与 `tools/ops/group_tasks.py plan`；18 个金样测试通过；`15030286` 三语 402 组离线 `plan` 零调用、不写产物，结果与限制见设计第十一节“DEV-GRP-001 实施说明” |
| `DEV-GRP-002` | P0 / `in_progress` | Layer 2 逐组翻译、复核、插件与按组 ID 返修（revise-by-group-ID 分支实现），从逐组记录组装 candidate、并行 worker。完成条件：组装结果与整篇路径逐字节相同，未知结果停止同一 provider 路由的新付费派发（设计第十二节决定 3）。2026-10-19 已实施组装：`orchestration/group_assembly.py`。每组的复核证据行与插件结果按保序 JSON 哈希存入记录旁的 `_payloads`，由 R、P 记录引用。合并时按当前输入（与 `plan` 的比较相同：英文、英文上下文、面向模型的 policy、模型设置、runner；P 另加插件、语言审核 policy 与译文）逐组选出唯一通过的 T、R、P，要求 R 接得上 T 的草稿，再原样调用 `admit_evidence`。缺失、失败、冲突、未记全输入、从旧产物读出的记录，以及当前输入下未结清的 `unknown`，都拒绝组装并列出组 ID；对账结果另存为 resolution，不覆盖原记录。合并清单记下每条所用记录的完整哈希。在 `15030286` 的 ko、es、zh-Hans 上离线验证：402 组全部组装，candidate、插件收据、evidence 与整篇路径逐字节相同，零调用（见运行报告 `20261019-grp002-assembly-15030286`）。剩余：并行 worker、按 provider 路由停止。2026-10-20 已实施逐组 T/R/P worker：`orchestration/group_worker.py` 与 `tools/ops/group_tasks.py run`（一组一次 `run_accounted`，上下文仍按完整 Layer 1 计划计算，写 `per_group_pipeline` 记录、单飞锁、未派发/未知/内容失败分类）。既有归属 `DEV-L2-001` |
| `DEV-GRP-003` | P0 / `done` | 返修额度按所选组的剩余次数与每次上界计算，预算授权加逐组明细。完成条件：全缓存重放后仍可修授权组。既有归属 `DEV-R242-026`、`DEV-COST-002`。2026-10-19 已实施：`orchestration/group_budget.py` 与 `plan --budget-profile`，输出 `sermon-group-budget-v1` 逐组明细，`admit` 供派发前检查；现行 Layer 2/QC 授权格式不变。派发接线随 `DEV-GRP-006`/`007`。详见设计第十一节“DEV-GRP-003 实施说明” |
| `DEV-GRP-004` | P1 / `pending` | 文字 QC 逐组判定，长度离群移到合并；校准 v4 稳定选组与试验缓存（2026-10-19 用户同意，每类注错保留最少新组数）。完成条件：改 k 组只为 k 组的试验付费，另加为满足每类最少新组数而补选的未变组（有上限，计入预算）；检出率与误报率与 v3 同夹具一致。既有归属 `DEV-QC-001`。2026-10-24 评估：必要但不急，等 `DEV-GRP-007` 真实返修跑过再做（[证据核对](#backlog-evidence-audit-20261024)） |
| `DEV-GRP-005` | P2 / `pending` | TTS、ASR 回查、单句音频 QC 逐组；preview 接受逐组记录，声音身份去掉位置与 batch 成员（2026-10-19 用户同意，以真实 A/B 通过为生效条件）。完成条件：A/B 通过后改一组只重合成该组；A/B 未通过则 batch 成员留在键内；A/B 绑定测过的合成身份，身份一变须重做；preview 不进入音频包。**2026-10-19 A/B 未通过**（盲听 ko 10 对中 5 对、es 10 对中 4 对有差别，[运行报告](reports/runs/20261019-grp005-ab-listening/RETROSPECTIVE.md)）：batch 成员（含窗口位置）留在声音身份内，改一组要重合成它所在的批窗口。既有归属 `DEV-L3-001`。2026-10-24 处置：A/B 已否定前提，降 P2；只保留“改一组重合成所在批窗口”（句子优先线 #1336 已实现同思路）（[证据核对](#backlog-evidence-audit-20261024)） |
| `DEV-GRP-006` | P0 / `in_progress` | 合并：组装 candidate 与音频包、排程与 8 秒检查、字幕、整轨核对、筛查与豁免、合并清单；失败映射回组 ID。完成条件：产物通过未修改的 L3 验证器与 L4 builder。2026-10-20 已实施第 1–3 步与合并清单：`orchestration/group_pipeline.py merge` 调用未修改的 `admit_evidence` 组装 candidate、做长度离群检查、用 L3 验证器做形状预检，写 `sermon-group-merge-manifest-v1` 并把第 4–10 步列为 `pendingSteps`。同日实施第 5–6 步：`prepare-l3` 调用现有 `audio.speech_job.prepare_job` 写不可变 speech job 与 `l3-preparation.json`。同日实施第 7–9 步的阶段执行器：`group_tasks.py stages` 按配置顺序运行现有 producer 命令，逐 stage 记命令哈希、退出码与耗时，失败或缺少 `produces` 即停止；stage 声明 `failures` 时把 producer 的失败组 ID 映射进 `nextActions`。剩余：第 4 步校准、第 7–9 步的真实 Spark 命令接线与运行、第 10 步清单的 L4 实测 |
| `DEV-GRP-008` | P0 / `in_progress` | 出错只修这一组（操作者硬性要求）：失败只送回受影响组的失败步骤，其他组记录原样复用；达到返修上限的组按豁免规则改显英文或只显字幕，5% 门限按 locale 判定。完成条件：一组失败时其他组记录哈希不变、合并清单多出变化组即拒绝；降级接通豁免、L3、L4（豁免文档“还没有接上”第 3 项）。2026-10-20 已实施合并比较：再次 `merge` 与上一份合并清单逐组比较记录哈希，变化组必须恰好等于 `--affected`；多一组或少一组都拒绝并列出组 ID。剩余：失败路由表、逐组降级、5% 门限与 L3/L4 支持 |
| `DEV-GRP-007` | P1 / `in_progress` | 操作者命令 `plan`／`redo`／`status`／`merge` 与 runbook。完成条件：零付费演练后，经授权做一次小规模真实返修并导出运行报告。2026-10-20 已实施 `plan`／`status`／`run`／`merge`／`redo`：`redo` 写 `sermon-group-directive-v1` 指令，`operatorRevision` 进入 T/R prompt 与 `revisionSha256` 记录键，旧记录变 `stale`；每次运行独立 `attempt-NNNN` 目录，合并输出按 candidate SHA-256 存放并用 `current.json` 指针切换。剩余：真实小规模返修运行。2026-10-20 runbook 已加“逐组（DEV-GRP）操作入口”一节，记录六个命令与边界 |

<a id="backlog-clip-e2e-20261014"></a>

## 2026-10-14：真实片段三语 E2E 后续

[D 轮最终脱敏报告](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/427)记录了约 96 秒片段最终在隔离 Dev 页完成三语机器质检和四层发布，A／B／C 失败分别见报告 [#409](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/409)、[#414](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/414)、[#417](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/417)；累计结算 $6.759385。下列是可重复交付所需的工程后续，属于表中既有能力的子任务，不将本次 Dev 页、PR 或机器豁免提升为正式人审、设备或生产验收。

| ID | 优先级／状态 | 既有归属、本次证据与完成条件 |
|---|---|---|
| `DEV-L2-001`、`DEV-R242-026`、`DEV-R242-005` | P0 / `in_progress` | A 轮修订命中旧 API 缓存指纹而阻断，C 轮修订遇 `budget_authority_changed`；D 轮韩语音频失败后需要隔离种子、同一总预算下续跑，发布成功后浏览器重查不能重复部署。[代码 PR #410](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/410) 已以 `f0504820a8dc192c5b1b7693ff12085b3315a00d` 合入 Dev：实现稳定缓存身份、按修订隔离预算根、Spark mirror 父目录建立、受控的新 seed 定向音频修复和已发布续跑保护；`tests/test_canonical_layer2_runtime_authorization.py` 与 `tests/test_clip_real_e2e.py` 新增的 5 项针对性回归及最终 PR checks 通过。D 轮真实成功只证明其冻结分支和输入；上述合并只完成本行列出的实现缺口，三个父 ID 的其余正式运行、预算与生产范围仍按原条目保持 `in_progress`。2026-10-24：#1215 已以新布局移植 #432 的五个提交（Opus 后端与订阅账本、QC 预算修订间的 Claude 缓存身份、digest 续跑），`review/seeded_errors.py` 的数词校准改动并入 D-5 窗口；跨运行续跑与缓存键解耦见 [10-24 核对](#backlog-merged-prs-20261024)。 |
| `DEV-CLIP-001` | P1 / `pending` | 既有归属：`DEV-L3-001`、`DEV-R242-012`。D 轮三语和韩语修复的远端 `render` 在已生成单元后因容器缺少 `ffmpeg` 退出 1，随后 `compact` 才完成组装。让正式渲染容器具备受控编码依赖，或把原始合成与组装明确拆成两个成功阶段；同一冻结 16 单元真实路径的渲染／组装均返回正确终态，WAV 和轨道哈希可验，恢复不重新合成已成功单元。2026-10-24 评估：必做、小：补容器依赖或把 render→compact 写成两阶段合同（10-22 broadcast 仍两段）（[证据核对](#backlog-evidence-audit-20261024)） |
| `DEV-CLIP-002` | P2 / `pending` | 既有归属：`DEV-SPD-003`、`DEV-R242-004`。B 轮西语计划末尾 81.25 秒超出 75.04 秒片段，D 轮改用完整句及约 20 秒尾部余量。片段计划在派发前写明源句末端、允许的尾部窗口和新 clip 身份；得到真实音频后在组装前校验排程。超界时保留旧失败产物，要求新的来源／时间线绑定，不静默扩大已批准窗口或放宽音频阈值。2026-10-24 处置：并入片段测试工具维护，不单列；#1218 `remoteSuffix` 与 timeline prep 已覆盖一部分（[证据核对](#backlog-evidence-audit-20261024)） |
| `DEV-CLIP-003` | P1 / `pending` | 既有归属：`DEV-STE-005`、`DEV-R242-030`、`DEV-L3-001`。D 轮韩语 `8장` 首轮与 seed 43 均读错，seed 44 的冻结单元读法提示通过；单例通过不证明通用规则。用真实失败句和相邻章／节号夹具评估最小口播规范或有界单元提示，保持译文、speaker、音色与音频质检身份绑定；不得把章节读法差异折叠成 ASR 通过，修改规则后按新实现重新校准。2026-10-24 评估：必做；10-11 ko 5 句章号、D 轮 `8장`、10-19／10-20 ko `u007` 持续失败，是 ko 音频 QC 长期卡点（[证据核对](#backlog-evidence-audit-20261024)） |
| `DEV-CLIP-004` | P2 / `pending` | 既有归属：`DEV-L4-004/005`、`DEV-R242-029`。首次发布后 4 秒浏览器读到旧页，延长等待后仍曾出现一次中文切换回韩语，最终完整三语检查通过。发布后冒烟绑定 pageId、locale、部署版本和当前内容 hash，在有界传播等待内重复读取并保存每次旧页／语言回退；只有三语稳定命中本次身份才通过，超时保持未确认；已有有效发布收据时不重部署。2026-10-24 处置：合并进 `DEV-R242-029`；#1215 冒烟收据绑定、#1218 overlay 等待已做一部分（[证据核对](#backlog-evidence-audit-20261024)） |
| `DEV-CLIP-005` | P2 / `pending` | 既有归属：`DEV-TRACK-001`、`DEV-SPD-002`。本次 GPT 请求只量到含传输延迟，Qwen TTS 每语冷加载约 50 秒，ASR 筛查和音频质检只有阶段墙钟；不能把阶段耗时当模型推理速度。按模型／locale／冻结输入记录请求排队与首 token、加载、推理、音频秒数、编码、传输、缓存命中、校准和发布等待；区分首轮、修复、累计及并发关键路径。先用本次收据验证字段缺测呈 unknown；同输入跨模型测速另按预算和质量门禁执行。2026-10-24 处置：归入 `DEV-TRACK-001`／`DEV-R242-016`，不单做；多份报告“没有 journal 无法拆分”正是此缺口（[证据核对](#backlog-evidence-audit-20261024)） |

<a id="backlog-session-budget-20261013"></a>

## 2026-10-13：发布回读、API 会话与预算复用

#379、#380、#381 已由[联合修复 #383](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/383) 合入 Dev（`64f1b58d8ee908cb53ce457625e590a10a3c5ec6`，最终 CI 通过）。#382 的预算规划与启动预检已满足 #381 先进入 Dev 的依赖顺序。此处登记代码合同与剩余运行验收，最终合并状态以远端 PR 收据为准；离线夹具不构成真实 API、Spark、部署或正式放行证明。

| 归属 | 本次约束／实现 | 剩余验收 |
|---|---|---|
| `DEV-R242-029`、`DEV-L4-004` | #379：Hosting 将本次部署命令返回的版本先持久化绑定，再在有界期限内核对回读传播；竞争版本、版本漂移或超时仍为未确认，不重复部署来处理传播等待 | 按最终代码分别保存真实发布、HTTP 回读、设备与现场收据；不以部署命令成功替代发布判定 |
| `DEV-R242-026`、`DEV-COST-002` | #380：纯 API／CLI 阶段不占 Spark 排他会话，GPU 阶段保持原门禁；付费请求未知结果须先对账。#381：只在明确批准的预算根及完全一致请求／身份下复用已返回响应，保留原成本归属，不将旧响应计为新付费调用 | 真实批准预算下验证停止／恢复及费用归属；本次不调用模型、不新增预算授权 |
| `DEV-R242-026` | #382：计划 v3 将总额、已结算费用、阶段与授权哈希冻结到独立批准收据，将实际 source／anchor／policy、环境、完整 OpenAI 路由与凭据指纹、语言与质检实现绑定进 QC 授权 v4；第二路 ASR 与 judge 共用硬预算。整周 Layer 2 使用 locale 分片账本与路由／凭据绑定的授权 v3，按实际组数预检完整初始轮的请求、输入、输出、费用与时间上界；启动、缓存读取与派发前核对身份，预检拒绝跨 Spark 主机拼接证据及未恢复的调用标记，QC／Layer 2 计划必须核对显式 launcher，页面检查必须指定目标 Hosting origin。二级 ASR 仅接受绑定当前上下文的 v4 授权；跨预算复用保持只读 replay-only，部分运行在原批准身份与额度内继续，不因缓存缺失自动另行付费。复用规划／预检核对来源计划、授权、账本与响应结算；二级 ASR 的同根同操作在进程内合并，完成后读回耐久收据；路由模块纳入质检实现哈希。恢复支付计划在启动预检实时重算请求／时间／费用余额，耗尽即拒绝。新片段 profile 每语 2 美元覆盖 16 组初始最坏预留 1.96608 美元；不提高既有授权或全篇旧上限。序列建议不授权累计超限阶段。旧计划保留原版本，须明确重新规划 | 461 组的 922 次初始译审请求及输出 token 最坏预留不能由旧每语 $5 配置覆盖；预算不足应在写授权前拒绝，另行批准配置／总额，不能自动提额。真实运行需绑定最终代码及输入 |
| `DEV-QC-001` | #380 改变质检／会话身份，#382 继续改变质检实现闭包 | **合并后的第一次运行使用全新 QC 状态与响应缓存，不传旧 `--reuse-from`／`reuseBudgetRoots`。正式运行须按最终 Dev commit、质检实现哈希、模型／运行设置、来源、候选和音频重新校准并生成新的放行证明。**旧缓存、校准与收据保留原冻结身份，不能改标签或替换哈希充作新证据；后续复用仍需满足 #381 的显式批准及完整身份匹配 |

<a id="backlog-qc-merge-20261013"></a>

## 2026-10-13：五项质检与 Dev 交付合并

[合并验证 #374](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/374) 保留并整合 #366、#367、#369、#370、#371 的原提交：听众指向话语标记的文字质检；按收据的冻结身份重评音频；韩语裸章／节号口播及旧 v2 策略兼容；中文极短句的截短校准排除、有效样本额度与提前预检；隔离的机器质检 Dev 页面交付。分别归既有 `DEV-L2-001`、`DEV-L3-001`／`DEV-R242-030` 和 `DEV-L4-005`，不以代码合并关闭整层验收。

用户此前的真实模型测试使用五项改动的**未推送本地合并版**，不能视为最终 Dev 代码的放行证明。本次合并验证另有代码／离线测试和 CI 身份；本次没有执行正式内容生成、部署、设备播放或现场验收。既有测试页面的 HTTP 结果保留原运行身份。

| 新增验收项／归属 | 优先级／状态 | 完成条件 |
|---|---|---|
| `DEV-QC-001` 最终 Dev 代码的重新校准与放行；归 `DEV-L2-001`、`DEV-L3-001`、`DEV-R242-018` | P0 / `in_progress`（2026-10-24 起） | 正式运行前冻结最终 Dev commit、质检实现哈希、模型／运行设置、来源、候选和音频；按该身份重新执行所需文字与音频校准、质检，重新生成对应放行／waiver 收据并通过正式消费者校验。#366、#369、#370 改变质检实现哈希，本轮旧校准与放行证明不能直接复用、改标签或替换哈希冒充新证明。旧任务保留原冻结身份；新策略使用新任务／revision。发布 HTTP、设备与现场状态另行验收。2026-10-24：按新身份重校准已三次真实完成：G1 后 `20261018-es/ko-post-g1-text-qc-paid`（`dev@974862e6`、W `df299eca`，`text_waiver_issued`）；D 窗口后 `20261019-{es,ko,zh-Hans}-post-d-window-text-qc-paid`（`dev@e8b197be`、W `1c28f4aa`）与同日音频 es `audio_waiver_issued`、zh-Hans `waiver_refused`（校准覆盖不足）、ko `requires_repair`（`u007`）；`20261013-weekly-profile-test` 三语文本 90／92／95 组、音频 176/177、177、179 签发；`20261011-weekly-layer3-top` 记录门禁拒绝旧身份豁免。缺口：D-5 后（W `1bb748bc`）只有文字豁免，音频无运行报告（[证据核对](#backlog-evidence-audit-20261024)） |

<a id="backlog-run-report-closeout-20261014"></a>

## 2026-10-14：运行报告 PR 从旧到新收口

本节归 `DEV-RUNREPORT-001`。2026-10-14 先对当时全部 63 个标题以“运行报告”开头的开放 PR 做了逐份核对；收口期间新增的 #431、#433 也按相同规则纳入，最终共 65 份。每个 PR 正文已前置高置信结论、证据边界和处置建议，原始摘要保留。没有发现可按同一运行精确重复而普通关闭的报告：连续重跑分别保存失败、修复、费用或发布收据，须各自入库。复盘、报告自身 CI、同步、合并和失败运行的产品修复是分开的状态，不以较新的成功报告覆盖较早失败。

| 工作 | 优先级／状态 | 从旧到新的 PR 队列 | 完成条件 |
|---|---|---|---|
| `DEV-RUNREPORT-001`／补齐复盘 | P0 / `complete` | #288、#302、#303、#312、#313、#319、#320、#348、#365、#368、#372、#373、#378、#406、#418、#421、#431、#433 | 已按[运行报告复盘八项](test-run-retrospective.zh.md#复盘检查清单)填写真实覆盖、结束信号、耗时、错误、资源后错误、遗留状态、外部变化和后续；保留失败与 `not_run`，没有把机器检查改写成人工或生产验收。 |
| `DEV-RUNREPORT-001`／修复报告自身红 CI | P0 / `complete` | #286、#304、#319、#320、#338、#368、#372、#389、#394、#399 | 已修复报告自身的行尾、manifest 导出副本登记或链接问题；#319、#320、#368、#372 同时属于“补齐复盘”。修复没有改写原始 outcome，相关报告重新通过脱敏导出、diff 范围和 CI 检查。 |
| `DEV-RUNREPORT-001`／依次同步并合并 | P0 / `complete` | #286、#288、#289、#290、#300、#302、#303、#304、#305、#306、#307、#312、#313、#319、#320、#328、#333、#338、#339、#340、#341、#348、#354、#358、#364、#365、#368、#372、#373、#375、#378、#384、#385、#386、#387、#389、#392、#394、#396、#399、#400、#404、#406、#407、#408、#409、#411、#412、#413、#414、#415、#416、#417、#418、#419、#420、#421、#422、#423、#424、#425、#426、#427、#431、#433 | 65 份均先同步当时最新 `origin/dev`，确认差异只含各自报告目录，通过 `export_run_digest.py --verify`、`git diff --check` 和新 head CI 后再从 Draft 转 Ready 并合并；每份均回读远端 merge commit，没有用普通 Close 代替入库。 |
| `DEV-L3-001`、`DEV-QC-001`、`DEV-EXP-006`／#431 失败运行后续 | P0 / `in_progress` | [报告 #431](reports/runs/20261014-opus-clip-e-failed/RETROSPECTIVE.md)；实现草稿 #432，2026-10-20 由 #1215 移植合入 | 韩语 `u007` 用新 seed 定向重合成并重跑受影响的 Layer 3 门禁；中文 `audio.dropped_key_word` 的 `u012` 漏检先补边界有效性回归，再以新实现哈希重跑校准。两语门禁有新通过证据前不进入 Layer 4；不修改本轮失败收据。2026-10-20 的 es／zh 单语会话（#1218）里 ko 音频 QC 仍败 `translation-chunk-0005-u007`，zh 机器豁免被校准覆盖拒绝、只记人工音频审核收据；两语门禁仍无新通过证据。 |
| `DEV-L2-001`、`DEV-EXP-006`／#433 失败运行后续 | P0 / `in_progress` | [报告 #433](reports/runs/20261014-opus-clip-f-failed/RETROSPECTIVE.md)；报告引用的草稿 #432（#1215 移植合入） | 离线复现 `prior model payload does not match cached response` 的身份差异，在 durable job 启动前修复缓存复用预检，再以新运行身份重跑中文修订、文字 QC 和后续层；本轮返修 `dispatched=false`、0 API attempt 的失败证据保持冻结。2026-10-22：#1262 把缓存键与传输身份解耦，#1245／#1252／#1269–#1272 接通跨运行续跑（只限 `openai_api`），针对的正是此类身份差异；真实运行里的续跑尚未验证（#1252 时 API 账户 429）。 |

最终互斥分类为：41 份只需按序同步并取得绿色；18 份需先补复盘（含收口期间新增的 #431、#433）；6 份复盘已完整但需先修红 CI，共 65 份。四份同时有复盘和 CI 缺口的报告只在“补齐复盘”计数，避免重复统计。上述报告收口已完成，但 `DEV-RUNREPORT-001` 总体仍保持 `waiting_evidence`：本次是手工审计、同步和合并，不证明各驱动结束后自动导出，也不证明失败运行已修复、生产发布或设备验收。

<a id="backlog-w42-plan-20261011"></a>

## 2026-10-11：周产复盘证据与 W42 开发计划

来源：[2026-10-11 周发布复盘](reports/20261011-weekly-release-resi-54475d42-retrospective.zh.md)（第十四节设计与测试计划、第十六节配置与分支）。本节只做三件事：把本周真实运行的证据挂到既有 ID，为复盘新增的三项工作取稳定 ID，并写明按复盘减法这个月不动的条目。不把任何行改为 `complete`；涉及发布状态的行待对照脱敏摘要核对后再改。开发分支、合并顺序和冻结时间线以复盘第十六节为准，PR 正文引用本节 ID。

### 本周真实运行推进的既有条目

| ID | 本周证据 | 状态处理 |
|---|---|---|
| `DEV-L1-001`、`DEV-L2-001`、`DEV-L3-001` | 一篇真实整篇（461 单元、2131 s）走完四层：三语 Sol 6.1 高/中 译审、整篇音频包、v3 试听豁免与人工接受收据；证据见复盘第一、二、十节 | 保持 `in_progress`；L3 的试听豁免首次有真实运行 |
| `DEV-L4-004`、`DEV-R242-007`、`DEV-R242-014` | 正式 v3 周更新真实发布；外壳不完整导致线上故障；回滚到 7089e037 后重新发布；attempt/回滚收据齐全 | 回滚演练首次有真实证据；保持 `in_progress`，剩余目标是不出故障的发布（见 `DEV-R242-029`） |
| `DEV-R242-003` | ko 不重合成、沿用既有读音，L3 收据上下文真实复用 | `waiting_evidence` → `in_progress`，引用复盘第四节 |
| `DEV-TRK-002` | 第二周真实全流程：缓存复用、断点续跑、上游失效、旧资产保留均在本周发生 | `pending` → `in_progress` |
| `DEV-WEEK-001`、`DEV-R242-004`、`DEV-R242-020` | 发布落在凌晨，窗口未守住；同步用了用户批准的 120 s 滞后 + 1 s 片尾容差；各环节耗时首次成表（复盘第二节） | 120 s 与 62 s 一样记为本次绑定版本的例外，8 s 仍是目标；排程策略由运行计划提供，不自动扩大 |
| `DEV-RUNREPORT-001` | 11 份脱敏摘要与报告 PR 均为手动导出 | 保持 `waiting_evidence`，缺①驱动结束自动导出、④云端填写复盘 |
| `DEV-PROD-001` | 正式发布收据在 `publication` 摘要 | 五项证据是否各自带 sha256 待核对，本节不改状态 |
| `DEV-R242-013` | Study v2 生成器 `provider_input_bound_exceeded`（batchGroups=3 仍超），改走 v1 冻结路径 | 加入剩余交付：分批上限修复排 W43 |

### 新增稳定 ID（W42）

| 子任务／归属 | 优先级／状态 | 交付与验收 | 依赖 |
|---|---|---|---|
| `DEV-R242-029` 发布入口四道门；归 `DEV-L4-004`、`DEV-CICD-003`、`DEV-R242-006/007/014` | P0 / `pending` | 外壳闭包从 `index.html` 解析并冻结进 `runtimeAssets`，`seal` 断言与 web 目录同哈希；`fetch_live_baseline.py` 从 Hosting API 重建线上基线并出 `seal-report.json`；Playwright 冒烟 `smoke_published_page.mjs` 三语各一次（标题、字幕非空、零 `console.error`、`/api/session` 200），发 Dev 与发生产后必跑；反馈目录生成与反馈 API 部署进生产步骤。验收：删掉 `icons.svg` 时 seal 失败；本周 156 文件基线逐一哈希相等；Dev 站本周页三语冒烟通过。2026-10-24 评估：必做 P0；事故证据 10-11 外壳故障回滚、D 轮旧页、`20261018-mixed-source-family-release-v2` 预检抓到三处 legacy 问题、#1317 三语被拒、10-11 反馈目录漏部署致 `/api/session` 全 400。已部分完成（#1317 快照校验、#1215 冒烟收据、#1218 overlay 等待、#1248 887 文件基线）；剩外壳闭包 seal、三语 Playwright 冒烟进必跑、反馈目录随周更部署；`DEV-CLIP-004` 并入（[证据核对](#backlog-evidence-audit-20261024)） | PR #335 合并；夹具 `publication/` |
| `DEV-R242-030` ASR 评分规范化与二级 ASR 条件触发；归 `DEV-L3-001`、`DEV-R242-018` | P0 / `in_progress` | `transcript_similarity/transcript_agrees` 前按语言折叠：韩语数词/阿拉伯数字互折但章节读法不折、空格；中文仅同音同调字对；西语 `un/una/1`、重音、标点。二级 ASR 只在一级相似度 < 0.6 或差异涉及否定词/数字时调用。实测（PR #342，2026-10-11 夹具）：试听链判失败的 42 句折叠后剩 22 句真实差异（zh 2、ko 14、es 6），一级筛查 101 个标记降到 66；ko 5 句章号、`참혹합니다`、`义人/一人`、`合宜/合一` 全部仍被标记。原估的“≤ 6”过于乐观，剩余多为人名／固有词的 ASR 听错。二级 ASR 条件触发复核后不做：每次调用成本可忽略，改收据合同不值。2026-10-13：#367/#369 由 #374 整合评分身份校验、冻结 v2 兼容与裸章／节规则；新实现的正式校准及放行仍待 `DEV-QC-001`，旧实测不能外推 | PR #335 合并；夹具 `audio-qc/`；[合并验证 #374](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/374) |
| `DEV-R242-031` 发布后抽样听审表；归 `DEV-R242-018`，替代 `DEV-REVIEW-001` 近期范围 | P1 / `pending` | `build_listening_sample.py` 每语随机 10 句 + 全部 ASR 标记句生成 Markdown（译文、英文、单句音频路径、勾选框）；填完由 `record_decision.py` 写回 `decisions.ndjson`。周一执行，不阻塞发布。验收：10 分钟内填完，结果可被 `export_run_digest.py` 收录。2026-10-24 评估：低成本做，复用句子优先线 `review_sheets.py`／`review_player.py`（#1336、#1339）到正式线（[证据核对](#backlog-evidence-audit-20261024)） | `DEV-R242-016` 的决定记录 |

复盘其余计划不另取 ID：冻结守卫归 `DEV-R242-001`，周预算一份授权归 `DEV-R242-026`，Spark 定时器冻结与派发器等待重试归 `DEV-R242-028`；运行日志 `run_journal.py`、决定记录 `record_decision.py` 归 `DEV-R242-016`，账本 `costMicrousd` 折算归 `DEV-R242-010/017`，摘要收录归 `DEV-RUNREPORT-001`；渲染器直接吃运行计划策略并入 PR #335 的 CI 修复并记在 `DEV-R242-004`；12 条修复记录量化归 `DEV-R242-022`，`fix` 单句修正命令设计归 `DEV-R242-005`／`DEV-SPD-004`。

### 按复盘减法这个月不动的条目

- `DEV-REVIEW-001`：抽样表（031）先替代，保持 `pending`。
- `DEV-R242-021/024/027`：容量实验、Temporal、额度 fallback 保持 P2，W42 不排。
- `SPD6-ARCH-01—04`：复盘第九、十二节的无人值守方向与之重叠，不另开条目；W42 只做确定性部分（029/030/031 与上述归属项），Decision Agent 等下周数据。
- 收据 schema 收敛、校准按模型版本、Spark 常驻 worker、TTS 口播规则、漏词检测器：复盘第十四节「明确不做」。

<a id="backlog-status-refresh-20261010"></a>

## 2026-10-10：非报告 PR 合并后的当前状态

核对基线为远端 `dev@704d257235d59df5d6da21262361a912bccc7481`：[整合 PR #332](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/332) 的最终提交 `56514935` 全部 CI 通过，13 个原非运行报告 PR 已合并。本文仅核对已合并代码、合同与既有验收记录，未重新运行模型、部署、设备或现场测试。下面及更新后的当前表行优先于日期章节的旧快照；历史失败和运行身份保留，不重标为当前失败或当前成功。

| 归属／稳定 ID | 当前实现与状态 | 下一可验收结果／边界 |
|---|---|---|
| `DEV-L1-001`、`DEV-SPD-004` | 保持 `in_progress`；#331 的 MFA 容差只接受末端距切块结束不超过 25 ms 的最后一个 phone 的至多 20 ms 重叠，word tier 仍严格；#311 的 repair/reopen 绑定完整 meaning-notes canonical hash | 当前来源的完整 Source Package 与 source review 仍须独立验收；不扩大所有 tier 容差，不以字段局部一致复用旧批准。见 [MFA producer](../packages/production/src/tongxing_production/source/mfa_alignment.py)、[meaning-notes](../packages/production/src/tongxing_production/review/source_meaning.py) |
| `DEV-L2-003` 术语影子候选闭环（归 `DEV-L2-001/002`） | P1 / `in_progress`；#329/#332 已合并 execution-v4、request/evidence-v2、terms-only 预检及模式透传脚手架；执行在 transport 前拒绝 | 补影子 candidate schema、pending-term plugin admission、worksheet→人工术语收据→freeze 闭环及离线恢复/下游隔离验收，之后才评估独立预算下的真实调用。当前不能产出可用影子候选。见 [设计与剩余验收](layer2-shadow-candidate-mode.zh.md) |
| `DEV-L2-004` 默认插件路径的组并行及停止收据（归 `DEV-R242-011`、`DEV-SPD-001`） | P2 / `pending`；#330 交付设计；默认 v1/v2 带插件路径仍串行，v3 failure collector 已有组并行收集，不重复开发 | 若实施新的首拒绝停止语义，须独立执行/停止收据版本，冻结实际派发/在途/未派发集合；API 24 槽仅同一 job root，非账号总上限。真实容量/恢复另验。见 [组并行设计](layer2-plugin-concurrency-design.zh.md)。2026-10-24 处置：不另做，由 v3 failure collector、#1193 v7 并行恢复和 10-22 ko 三轮停止语义覆盖（[证据核对](#backlog-evidence-audit-20261024)） |
| `DEV-L4-001/005`、`DEV-CICD-001` | 保持 `in_progress`；#314/#323/#332 已合并 Dev app-shell 计划、changedPaths/commit/输入输出字节绑定与独占结果回执；bucket verifier 收据随 staging 复制，并绑定精确 redirect、CSP 和 HTTP 视频字节 | 对当前授权目标分别做 shell-only 与内容更新的实际部署/HTTP/回退验收；软件合并不证明线上已更新。见 [shell updater](../tools/ops/firebase_dev_app_shell_update.py)、[Dev alignment](../tools/ops/align_firebase_dev_v3.py) |
| `DEV-L4-008` 多语言宣传页头来源及渲染验收（归 `DEV-L4-005`） | P2 / `in_progress`（2026-10-24 起）；#266/#332 的 renderer 已合并 release/content/source/locale/candidate 绑定和全语言写入前预检；截图须 manifest revision 与 SHA256 绑定，缺 hash 的旧清单拒绝 | 用来源绑定完整的新输入验收渲染及视觉效果，再按实际目标单独授权上传；不提升 iOS 二进制、Store 或页面发布状态。见 [renderer](../tools/ops/render_tongxing_page_header.py)、[历史页头记录](reports/20261006-tongxing-page-header-animation.zh.md)。2026-10-24：`20261014-weekly-poster-template-v2`（6 张与预览哈希一致）、`20261014-historical-editorial-poster-ui`（三周 9 张由正式站源哈希校验生成）、`20261011-weekly-posters-production`（6 张上站、9 个公开资源 SHA 通过）、`20261021-ios-formal-duo-poster-screenshots`；海报部分可按验收收口（[证据核对](#backlog-evidence-audit-20261024)） |
| `DEV-EXP-005` Agents／Decisions 隔离实验（归 `DEV-SPD-006`、`DEV-R242-022/023`） | P2 / `in_progress`；#259/#285/#332 已合并 runner、失败样例库、评分/计时身份守卫、未知结果停止与预算对账保护 | Agents trials 的 `--backend live` 因缺 canonical budget adapter 关闭；Decisions 实验沿自己的冻结预算与审批合同。E01 完整英文裁判职责、独立 gold、弃权/回退及收益仍需验收；标签分数不等于完整产物质量，不接管生产。见 [Agents trials](agent-api-trials.zh.md)、[Decisions A/B](decision-api-weekly-ab-design.zh.md)、[既有研究结论](reports/20261006-decision-api-weekly-ab-findings.zh.md) |
| `DEV-EXP-006` Claude CLI 独立语言 A/B（归 `DEV-R242-022/025`） | P2 / `in_progress`；#299/#323/#332 已合并固定模型、单次尝试、输出 cap、preview/cache/transport 指纹、未知 usage 与持久调用标记守卫 | canonical 新 dev/formal 仍用 Sol API；新 Claude production policy freeze 拒绝，旧冻结身份不重标。实验 v3 的同输入质量/速度比较、独立盲评与独立实验政策仍待完成；旧 cache-only 离线兼容不证明真实历史恢复。见 [实验范围](claude-cli-language-backend.zh.md)、[A/B runner](../experiments/layer2-translation-ab/claude_translation_ab.py) |
| `DEV-SPD-001/005/006` | 保持 `in_progress`；#280 的云资源/整后端设计与 #321 的模型输出速度索引已合并 | 云 worker/存储/lease/预算适配与真实并发未交付；固定 L1 revision/fenced pointer 和插件派发门禁是设计要求。测速保留 API/CLI、总输出/可见输出、turn/process 等不同口径，不声称整周提速。见 [云设计](reports/20261008-full-cloud-backend-orchestration-and-storage.zh.md)、[资源估算](reports/20261007-cloud-gpu-resources-and-concurrency.zh.md)、[速度索引](model-output-speed-index.zh.md) |
| `DEV-GOV-001` | 保持 `verified_baseline`；#215 的目录布局提案已合并，2026-10-15 用户确认分批实施；2026-10-19 用户关闭仓库 CI，布局迁移 PR 直接合并。2026-10-19 收尾：门面 A+B #1138、D 窗口 #1140／#1151、C1–C8（#1155、#1165、#1160、#1170、#1157、#1167、#1177、#1175）、E #1179 已合并，`scripts/` 剩 42 个门面，阻塞原因和解锁条件见[门面退出计划](design/facade-removal-plan.zh.md) §7。#1183 加了新文件放置规则和 `scripts/` 防护测试；剩余约 220 个非门面文件的分批计划见[剩余代码迁移计划](design/scripts-remaining-migration-plan.zh.md)。2026-10-24：R1–R4、N1–N4、D-5 闭包窗口（#1221）、#1223 回归修复与阶段 5 文档改指（#1228）已合并，`scripts/` 顶层剩 41 个 `.py`，明细见 [10-24 核对](#backlog-merged-prs-20261024) | 盘点：[现状地图](design/repository-current-map.zh.md)（#473）与 [`scripts/` 清单](design/scripts-inventory.zh.md)（#527，文首有当前计数）。已合并：阶段 1 #476；阶段 2 #477、#478、#480–#482、#488、#494；L1 S0–S4、L2 T0–T4、L3 A0–A2、L4 D0–D9（D6 首轮不搬）、review R0–R2、基础设施 I0–I4、compute C0–C4、workflows W0–W3，各批范围与身份代见各层设计文档，压缩前的逐批记录见 `git show 06d65999:docs/backlog.zh.md`。闭包窗口 G1 于 2026-10-18 一起合并：[#568](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/568) `machine_qc_audio_transports` 进 `compute/`、[#569](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/569) jobs 拆为 storage 与 orchestration、[#570](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/570) L3 A3、[#579](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/579) review R3；其后 [#582](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/582) R4、[#588](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/588) A4。整个窗口只形成一个实现身份代，尚未重新校准或签发（[G1 身份代记录](reports/20261017-g1-implementation-generation.zh.md)）。2026-10-19 叶子迁移：[#1012](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/1012) MiLMMT 审计、[#1019](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/1019) 场馆独立真值、[#1023](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/1023) 声音 demo 打包进 `experiments/`，[#1036](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/1036) 严格 L2 门禁进 `text/strict_review_gate.py`；其余 tools 与实验叶子按[工具与实验迁移清单](design/tools-and-experiments-migration.zh.md)继续。CI 关闭期间 PR 检查绿不证明任何事，批次在本地跑受影响测试并在 PR 写明。剩余：阶段 5 文档与命令改指新路径；阶段 6 门面退出按[门面退出计划](design/repository-layout-proposal.zh.md#81-门面退出计划)，被冻结身份哈希或恢复需要的门面保留；Tracker 投影仍经 `scripts/tracker_projection_host.py` 绑定旧报表模块；2d 后操作者须改 LaunchAgent 的 `publish.mjs` 路径。`check_tongxing_icon_alignment.py` 缺 4 个 SVG 与迁移无关 |
| `DEV-RUNREPORT-001` | 保持 `waiting_evidence`；脱敏导出与 docs-only 草稿报告流程已有本次手动证据，[报告 #333](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/333) 留在 PR；#285/#332 已扩展实验摘要导出 | 仍需原四项完整验收，手动导出不证明所有驱动自动导出。报告先留草稿，复盘完成后再合并；重复或被替代的旧报告关闭并链接最终报告，不为清空列表批量合并 |

<a id="backlog-run-report-20261008"></a>

## 2026-10-08：运行报告

| ID | 优先级／状态 | 验收 | 依赖／证据 |
|---|---|---|---|
| `DEV-RUNREPORT-001` 每次运行后的脱敏报告与报告 PR | P1 / `waiting_evidence` | 代码与单元测试见 PR #284。下一次 dev 测试必须核对：①运行结束（含失败）后 `artifacts/run-reports/` 下自动出现报告，三分钟 e2e 和机器质检文字／音频驱动不需要手动导出；②`INDEX.md` 有结束状态与阶段耗时，`--verify` 通过；③`publish_run_report.sh` 推出 `run-report/<name>` 并开出只含 `docs/reports/runs/<name>/` 的草稿 PR，CI 走文档快速路径；④云端会话能从该 PR 读到报告并填写 `RETROSPECTIVE.md`。四项都有证据后才标 `complete`，缺哪项就在该次报告里写明。2026-10-24 核对：③成立（697 份报告基本都经 `publish_run_report.sh`）；①只有 1 份报告提到自动导出，10-11 复盘第六节确认驱动在 `artifacts/run-reports/` 自动生成；②部分，多份报告“没有 journal、outcome 起止时间或 timings.tsv，无法自动计算”；④无，`20261011-beta-weekly-push` 明写云端未读取。另有 51 份 RETROSPECTIVE 仍为“待填写”模板（含 10-11 整周 11 份）（[证据核对](#backlog-evidence-audit-20261024)） | [运行报告与复盘](test-run-retrospective.zh.md) |

<a id="backlog-status-audit-20261005"></a>

## 2026-10-05：状态核对与遗漏补齐

本轮对照38项当前顶层表、R242-001—024、PROMPT-001—004及近期STE／DIAG／交付项，证据见[审计记录](reports/20261005-backlog-status-audit.zh.md)。#231、#232、#242、#245等软件已合并；#248审计head为`2373bfff`、仍开放，当前Spark独占入口/测试增改是其他任务未提交WIP。本次只更新文档，不修改这些实现、不启动测试/模型或生产动作。日期章节保留历史证据；涉及本次已核对条目，以更新后的行及本审计为准，未核对的历史快照不自动提升为当前状态。

| 分类 | 已确认范围 | 当前处理 |
|---|---|---|
| 已完成的软件／有限验收 | #242统一CLI/owner/审核ingest/Study v2/发布器；真实474句cache校验、100转移、Temporal本机验收；#231候选隔离、#232 Beta状态及本机通知 | 不重新列为从零开发；相关当前能力待新模型/新profile/正式内容或设备证据，003/008/019/024改`waiting_evidence` |
| 正在做 | 新模型CLI接线、共享23业务+1监督/4分支/三locale/source4/judge8/CPU4；Spark整轮独占未提交接线；真实交付与费用归因 | 保持`in_progress`，区分已合并、开放PR及WIP；#248当前root-1 CI失败沿CICD-002修复 |
| 尚未实施 | 全环节prompt registry、Review准入/有界迭代、quota fallback；公平/老化及角色队列、GPU跨job驻留/乱序补窗等 | PROMPT四项仍`pending`；设计/离线原语已有不等于闭环已实现 |
| 阻断／缺实际证据 | CLI严格输出/最坏费用边界、Spark exclusive_ready、605秒真实三语、听审/同步/双端人工批准/设备验收 | 记录准确阻断对象；不把mock、HTTP或历史Beta上传当相应验收 |

软件状态与实际验收分开：一个大项可以`in_progress`同时有已完成组件；`waiting_evidence`指指定当前范围尚缺证据，保留已完成原范围收据，不能为整理状态而重复付费或要求未变批准重签。本次没有新整项满足全部关闭标准，不将其误标`complete`。

### 本轮补入的稳定子任务

沿现有顶层归属扩展R242子任务到028；001—024原实现报告保持其原范围，不把新增任务回填为#242已经交付。

| 子任务／归属 | 优先级／状态 | 已有工作与下一验收 | 依赖 |
|---|---|---|---|
| `DEV-R242-025` 模型及调用后端迁移验收；`DEV-L1-001/L2-001/SPD-006` | P1 / `in_progress` | 截至2026-10-10，#248已合并，彼时 Layer 2 默认 Sol 6.1 high 初译→medium 独立审核／OpenAI API。2026-10-21 默认更新为 DeepSeek Flash low／high，Sol 6.1 high／medium 与 Opus 5.5 high／medium 为显式后端，不自动回退；Supervisor 保持 Luna medium fast Codex CLI。旧CLI迁移/487项测试及旧运行保留历史身份。Luna API/CLI测速已有独立索引，不外推整链；其余文字producer按实际接线核对，Study迁移、新身份完整四层及 canonical DeepSeek 真实运行仍待验收，Claude 实验结果也不代替正式后端验收。2026-10-24 补 PR：#1287／#1292 DeepSeek 默认与 key 接线、#1233 第 1 层裁判后端可切换、#1264 A/B 与测速报告，均无 canonical 真实运行 | [当前策略](production-model-runtime-policy.zh.md)、[测速索引](model-output-speed-index.zh.md)、R242-013/020/022 |
| `DEV-R242-026` CLI严格预算能力；`R242-011/012/022`、`DEV-COST-001` | P0 / `in_progress`（2026-10-24 起） | 2026-10-05本地复盘后，standalone transport 与旧文字 Chat 也在 json_request 前拒绝无上限载荷。canonical／Study／来源机审仍须 default 档完成 token 上限。Codex CLI 不能充当带预算 worker。fast 档预算授权、笔记 Responses API 和真实 debit 仍缺，不标 complete。2026-10-24：API 路线预算执行与结算有多次真实证据：`20261014-clip-e2e-dev216-d-final` 累计 $6.759385、`20261020-es-zh-single-locale` $1.674／$8、`20261018-ko-layer2-v7-partial-recovery` 10 次新请求全部结算、`20261022-broadcast-ko-l2-stopped` 844/844 收据 0 失败；拒绝负例 `20261012-weekly-clip-refused-attempts`、`20261014-clip-e2e-dev216-budget-root-blocked`。仍缺 Costs 账单真实对账（只有 `20261017-ops-openai-costs-move` 合成页测试）与 fast 档授权（[证据核对](#backlog-evidence-audit-20261024)） | [验收](reports/20261005-p0-gate-acceptance.zh.md)、[严格预算](canonical-layer2-budget-and-migration.zh.md) |
| `DEV-R242-027` Quota-gated API认证CLI fallback；`DEV-SPD-006`、`DEV-COST-001/002` | P2 / `pending` | f7afa0a5仅交付设计。剩真实额度拒绝分类、共享route/run准入、claim/fencing、授权费用/ASR预留、隔离认证、混合身份接续、额度恢复及小额真实验收；默认关闭，设计批准不授予金额。2026-10-24 处置：不做；#1252 时 API 真发生 `429 credit_balance_exhausted`，但 CLI 不能当带预算 worker，fallback 违背预算合同，保持“429 停止并通知”（[证据核对](#backlog-evidence-audit-20261024)） | 026和明确预算授权；[设计验收矩阵](codex-quota-api-fallback-design.zh.md#实现顺序与验收) |
| `DEV-R242-028` Spark整轮独占及服务恢复；`R242-012/017/021`、`DEV-DIAG-018` | P0 / `in_progress`（2026-10-24 起） | 2026-10-05只读验收：活动session.json为closed，controller SHA与当前spark_exclusive_session.py一致，四unit active，原模型健康，job均terminal且unknown=0。回归确认migration快照不是活动账本，closed后不能开工。下一次真实模型测试仍须新建exclusive_ready。2026-10-24：31 份运行报告使用独占会话（10-14 clip E2E 系列、`20261017-g1-opening-preflight`、`20261019-spark-zh-flow-test`、`20261019-grp005-ab-spark-run2`、10-22 broadcast `sfa-3min-dev`、#1331 `tts-mem-ab-20261023`、#1223 `d5-window-audio-20261021`）；`spark-zh-flow-test` 记 66 分 57 秒会话中约 31 分钟花在两次可预检失败。服务恢复仍无专门演练（[证据核对](#backlog-evidence-audit-20261024)） | [验收](reports/20261005-p0-gate-acceptance.zh.md)、[独占设计](spark-exclusive-development-session.zh.md) |

遗漏的公平/老化、180秒busy长队列、角色译审拆队列分别补入009/011/021；GPU乱序补窗、跨job热驻留、ASR迁移分别归012/021；replica generation/父等待/wall分账归017；新并行profile的Temporal native验收归024。不为这些已有父项再次创建竞争backlog。

<a id="prompt-library-review-iteration"></a>

## 2026-10-05：各环节 Prompt Library、Review 与 Iteration

用户要求将每个模型环节的 prompt 纳入提示词库，并设立 prompt review／iteration 环节，优先覆盖翻译与审核。本节是新增开发要求及当前源码入口清单；**提示词库、review 工作流和迭代接线仍待实现，本轮没有修改生产 prompt 或执行新模型评估。** 顶层排期仍在本页，沿用 `DEV-R242-005/023`、`DEV-STE-001/002/006` 的实际输入冻结与实验归属，新增以下稳定交付 ID，不重复关闭旧任务。

| ID | 优先级／状态 | 交付与验收 | 依赖 |
|---|---|---|---|
| `DEV-PROMPT-001` 全环节提示词库 | P1 / `pending` | 建立有稳定 prompt ID、角色和版本的 registry；先覆盖 canonical 初译／审核，再补下面全部环节及修订分支。登记原始模板全文、代码 builder、参数、动态规则、输入／输出 schema、适用 producer 与实际消费者。每个受管模型调用都能映射库条目；不支持／无 prompt／待接入明确标记。离线提取须保持原请求字节与身份，不通过复制一份文本制造双源。2026-10-24 评估：做轻量版清单文档，不建 registry 系统（[证据核对](#backlog-evidence-audit-20261024)） | `DEV-R242-005`；当前模型策略与代码调用清单 |
| `DEV-PROMPT-002` 实际请求预览与版本绑定 | P1 / `pending` | 从真正 dispatch 使用的 builder 导出完整渲染请求：system／user、JSON 指令、规则、CLI wrapper、schema／图片或音频输入引用；记录 template、rendered input、policy／terminology、schema、adapter 与参数 hashes。plan／export 零模型调用；实际派发收据引用相同快照。覆盖初译、修订、审核、strict／legacy差异、条目缺失和漂移拒绝，缓存不能只依赖人工版本名。2026-10-24 评估：大半已有，#1262 以冻结 `policy-preview.json` 作缓存证明、#1241 Layer 1 汇总单；补文档后可收口（[证据核对](#backlog-evidence-audit-20261024)） | `DEV-PROMPT-001`、`DEV-R242-005/017`；既有 policy preview 与 cache 身份 |
| `DEV-PROMPT-003` Prompt Review 环节 | P1 / `pending` | 增加可评审包和 review 记录：明确角色职责、证据优先级、source/context 边界、规则冲突、输出合同、完整经文、术语、口播、注入风险及未解决事项。初译与审核模板分别评审，并成对检查；审核可改写与只读 verifier 分开。记录 reviewed prompt/hash、reviewer、日期、问题／严重度、处置及决定；生产晋级依赖当前有效记录，不能用机器建议或原版本通过代替新版本批准。2026-10-24 评估：推迟（[证据核对](#backlog-evidence-audit-20261024)） | `DEV-PROMPT-001/002`；`DEV-STE-001/002`、语言策略与人工批准边界 |
| `DEV-PROMPT-004` 有界迭代与评估晋级 | P1 / `pending` | 以冻结 baseline→问题→候选 diff→prompt review→离线回归→有预算 paired A/B／盲评→接受或退回→新版本晋级／回滚形成闭环。保留候选与失败证据，预注册质量／审核准确率／速度／token／费用阈值及最大轮次；无阈值或预算不发模型。dev 验收版本和正式新 run 使用同一已晋级快照；不原地改旧运行、复写旧缓存或自动无限优化。2026-10-24 评估：推迟；与 `DEV-STE-002` 合并为一次有预算 A/B（[证据核对](#backlog-evidence-audit-20261024)） | `DEV-PROMPT-003`；`DEV-STE-006`、`DEV-R242-023`、`DEV-COST-001`；源样本与实验预算 |

### 当前入口清单：库必须覆盖的模型环节

以下来源按当前源码核对，是库实现的起始索引，不声称已经覆盖所有历史实验／临时脚本。`DEV-PROMPT-001` 完成前须对真正调用点做覆盖审计，新增调用没有库映射时在 dispatch 前拒绝；暂不纳管的历史入口单列，不能宣称受此门禁保护。

新文字角色参数以[模型策略](production-model-runtime-policy.zh.md)及各入口实际接线为准：canonical Layer 2 默认 DeepSeek Flash low／high，Sol 6.1 high／medium 与 Opus 5.5 high／medium 显式选择；Supervisor 为 Luna medium fast Codex CLI。双 PDF 与配音精简等入口保留自身 Sol／CLI 设置，不据 Layer 2 默认变更迁移。库同时记录 declared 与 observed 配置；源码旧默认、POC 分支与历史模板版本名不可冒充当前实际参数，不在本次登记中静默改动。

| 环节／库条目范围 | 当前模板及真实拼接入口 | Prompt review 重点 |
|---|---|---|
| L1 来源 Transcribe | [pipeline.py](../packages/production/src/tongxing_production/workflows/dual_pdf/pipeline.py)：`reference_transcription_prompt`、`reference_transcription_keywords`、`transcription_request_fields` | 音频与术语提示的关系，保留原话／不补听不清内容；记录实际发送的 prompt／keywords 与媒体身份，ASR 仍使用 API |
| L1 英文纠错 | [review_prompts.py](../packages/production/src/tongxing_production/source/review_prompts.py)：`ENGLISH_CORRECTION_SYSTEM_PROMPT`；[pipeline.py](../packages/production/src/tongxing_production/workflows/dual_pdf/pipeline.py)：`correct_english` | 最小证据修正、ID／时间分段不变、reference 限 matching window，不润色或猜词；原 ASR 保留 |
| L1 冻结英文源机器审核 | [english_source_judge.py](../packages/production/src/tongxing_production/source/english_source_judge.py)：`SYSTEM_PROMPT`、`_payload`、`_response_schema` | 当前 scope 是 text/timing metadata，不能声称模型听过音频；anchor policy、required checks、疑点和准入一致 |
| L1 来源纠正证据 | [text_review.py](../packages/production/src/tongxing_production/source/text_review.py)：`apply_review` 消费已有 review；[source_meaning_machine_adjudication.py](../packages/production/src/tongxing_production/review/source_meaning.py)：`SYSTEM_PROMPT`、`adjudicate`、`source_text_review` 从绑定音频生成机器裁定（见 [机器源文裁定](source-meaning-machine-adjudication.zh.md)） | 对话式 review 仍不生成 prompt 或听音频；机器裁定只能在冻结文本和复听结果之间选，不得编造措辞；两种来源的 `authority` 分开记录，都不是人工批准 |
| **L2 canonical 多语初译** | [models.py](../packages/production/src/tongxing_production/text/models.py)：`_run_prepared_groups` 构造 translator、`model_payload`；三语 [zh-Hans](../config/target-language-policies/zh-Hans.json)／[ko](../config/target-language-policies/ko.json)／[es](../config/target-language-policies/es.json) policy | 同冻结英文 units；术语、经文／register、邻近上下文、coverage、口播完整含义，禁止为时长删意义；区分初译和 revision／partial repair |
| **L2 canonical 独立复核及编辑** | [models.py](../packages/production/src/tongxing_production/text/models.py)：`_run_prepared_groups` 构造 reviewer、`normalize_semantic_review`、`model_payload` | 实际允许修正最终 `targetUtterances/coverage`，同时产生 `semanticReview`；保留未解决 issues／uncertainty，不能把此角色写成只读审核；评估修改后文本的验收及是否仍需独立验证 |
| **L2 strict 初译／修订与只读 verifier** | [sermon_strict_layer2.py](../packages/production/src/tongxing_production/text/strict/layer2.py)：`prompt`、`generation_prompt`、`response_contract`、`_payload` | verifier 禁止改写；修复走新 revision。与 canonical 分条登记，不把实验／strict 支持状态冒充正式能力 |
| L2 中文逐句口播译审 | [sermon_sentence_interpretation.py](../packages/production/src/tongxing_production/source/sentence_interpretation.py)：`TRANSLATION_SYSTEM_PROMPT`／`REVIEW_SYSTEM_PROMPT`；[sentence_interpretation_models.py](../packages/production/src/tongxing_production/source/sentence_interpretation_models.py)：`_translation_payload`／`_review_payload` | sourceUnit coverage、中文子串证据、否定／数字／引语归属；复核含修订职责，不能以机器 pass 代替人审或实测 timing fit |
| Legacy 中文字幕翻译及最终双语审核 | [review_prompts.py](../packages/production/src/tongxing_production/source/review_prompts.py)：`CHINESE_TRANSLATION_SYSTEM_PROMPT`；[pipeline.py](../packages/production/src/tongxing_production/workflows/dual_pdf/pipeline.py)：`translate_chinese`；[review_sermon_subtitles_with_openai.py](../scripts/review_sermon_subtitles_with_openai.py)：`SYSTEM_PROMPT`、`batch_payload` | 单段与完整句 producer 的边界不同；当前最终字幕审核脚本默认 `gpt-6.1-sol` medium，见[实际工具命令](subtitle-review-tool.zh.md)。完整模板／系列规则／wrapper 变化必须进入缓存身份，不能只看 promptVersion |
| 经文发现／选句／翻译／独立引用审计／修复 | [cuv_translation.py](../packages/production/src/tongxing_production/text/cuv_translation.py)：`SYSTEM`、`DISCOVER`、`SELECT`、`AUDIT_QUOTES` 与各阶段 instruction／payload | 分别登记每个阶段；原音／经文版次／引用权威、完整句与引用 offsets、不可凭模型补经文或扩大引用；timing repair 不删原义 |
| 阅读稿编辑与 QA | [build_sermon_reading_edition_with_openai.py](../scripts/build_sermon_reading_edition_with_openai.py)：`READING_SYSTEM_PROMPT`、`QA_SYSTEM_PROMPT`、`request_payload` | 书面稿与口播规则分离，整块覆盖／禁省略／神学与引语忠实；QA 实际返回修订后的段落，应单列 reviewer-editor |
| 大纲／讲道解读／引用／学习产物 | [review_prompts.py](../packages/production/src/tongxing_production/source/review_prompts.py)：`NOTES_SYSTEM_PROMPT`；[generate_notes_with_openai.py](../scripts/generate_notes_with_openai.py)：`build_openai_request` | 每项有 sourceSliceIndexes，引用必须逐字；当前 notes prompt 明确不生成讨论／默想问题，不能据此宣称已覆盖独立默想 producer。库条目须补已合并的[Study v2 builder](../packages/production/src/tongxing_production/workflows/prepared/study_generation.py)（`PROMPT`、kind=outline/meditation、payload）与[独立审核ingest](../packages/production/src/tongxing_production/review/unified_reviews.py)；R242-013待新篇生成/两份人审，不能写成producer尚不存在 |
| L3 Qwen TTS 及单元口播修复 | [render_formal_target_language_speech.py](../packages/production/src/tongxing_production/audio/renderer.py)：`QwenSynthesizer`、`unit_instructions`、`build_expected_intents` | `text/spokenText`、`instruct`、语言／speaker／seed 是不同输入；默认与 per-unit override 均绑定身份；声音指令不能偷改译文或合并说话人 |
| L3 回转写 ASR 与质量筛查 | [benchmark_back_asr.py](../tools/benchmarks/benchmark_back_asr.py)、[audio_screening.py](../packages/production/src/tongxing_production/review/audio_screening.py)、[review_target_language_audio.py](../packages/production/src/tongxing_production/audio/human_review.py) | 已核对的 benchmark 调用为 audio＋language，无自由文本 prompt；正式 adapter 仍须逐入口核对。预期译文不是 ASR 提示词真值，避免把送入 expected text 后的回转写当独立检查；确定性筛查无 LLM prompt |
| Supervisor 结构化决定 | [run_sermon_production_supervisor_agent.py](../packages/production/src/tongxing_production/workflows/supervisor/agent.py)：`supervisor_instructions`；[sermon_codex_supervisor.py](../packages/production/src/tongxing_production/workflows/supervisor/codex.py)：`session_report` | instructions＋最小状态＋tools schema＋attemptedStages＋CLI 包装；host 已 inspect 与旧工具式 instructions 是否一致；不能创造批准、越权发付费任务或重试 unknown |
| 通用 CLI 包装和 L2 transport | [sermon_codex_transport.py](../packages/production/src/tongxing_production/compute/transports/codex_cli.py)：`chat_json`、`call_json`、`_call_unlocked`；[codex_layer2_transport.py](../packages/production/src/tongxing_production/compute/transports/codex_layer2.py) | role 转文本、JSON-only、禁工具、source-as-data 前后缀与实际 stdin／schema 一同 review；API fallback 若实现也绑定其真实 adapter，不能只审 system 常量 |
| 共用术语／动态规则 | [series_terminology.py](../scripts/series_terminology.py)、[rule_preflight.py](../packages/production/src/tongxing_production/text/rule_preflight.py)、[policy.py](../packages/production/src/tongxing_production/text/policy.py)、[policy_preview.py](../packages/production/src/tongxing_production/text/policy_preview.py) | 术语表、完整经文、语言策略与 modelRules 必须同版；审查最终注入顺序和冲突，库登记不证明真实 producer 已消费 |

独立 live_session、POC／benchmark 的额外 prompt，以及周海报 ImageGen 分别标记作用域并补库映射；例如 [fragment POC](../experiments/multilingual-fragment-poc/generate_multilingual_fragment_poc.py) 的译审版本不能成为 canonical 生产模板。MFA／同步排程／语言插件／打包发布／HTTP 校验若没有生成模型 prompt，标 `not_applicable`，不凭“每环节”要求额外添加模型调用。

可复用能力与首批缺口：

- [benchmark_layer2_bounded.py](../experiments/layer2-translation-ab/benchmark_layer2_bounded.py) 的 `capture_prompts` 已能从真实 group closure 捕获译审请求并在调用前停止；`target_language_policy_preview.freeze_payload_preview` 已保存 payload／policy hashes。002 扩展这些入口到完整 CLI 输入和全环节，避免重建第二套 prompt builder。
- 正式 `run()` 与 `run_accounted()` 在派发前要求冻结语言插件并消费 modelRules。strict locale 消费同一份冻结收据。非诊断的 strict 新调用没有 `rulePreflight` 时在派发前拒绝；诊断上下文和只读历史缓存仍可沿用原 prompt。内部 `_run_prepared_groups` 仍可省略插件，只用于模拟和复现没有规则收据的旧缓存。库和 review 须分别展示 `consumed/not_run/unsupported` 及原因。
- canonical `partialRepair.instruction` 会拼入 system；strict 的 issue evidence 则按解释数据处理。优先审查自由文本修订指令的信任边界、来源和允许范围，禁止来源／模型证据越权覆盖冻结政策。
- legacy 分段缓存缺完整 system literal、系列规则与 wrapper／schema 身份；先补漂移检测及兼容迁移设计，迭代不能只改常量而继续复用旧结果。现有请求已带的 hash 和 version 应复用，历史缓存不删除或改写。

### 库条目与 Prompt Review 的交付形态

库条目至少包含 `promptId`、语义版本、stage／role／producer／locale、owner、purpose、适用 source scope、原始 system／user 模板、动态输入合同、规则引用、输出 schema、源码 builder／调用点、requested model／reasoning／tier、template／rendered／rules／schema／wrapper hashes、baseline／candidate 状态及 review／评估／晋级记录。模板版本与模型版本分开；`gpt56` 等历史版本名不等于当前请求模型。缺真实 prompt、权限或模型返回值时保留 unknown。

Git 保存非敏感模板、registry、最小合成 fixture 与评审记录；完整讲道／音频／真实渲染请求在 ignored artifacts 留存，以受控引用和 hash 绑定。库需要单一代码来源或经验证的生成导出；禁止维护与 runtime 不同步的手抄“标准 prompt”。提取／重构和行为迭代分开：纯整理先证明原请求等价，任何 wrapper、JSON 指令、规则顺序或 schema 变化也视为行为候选。

**Prompt Review 是开发和版本发布环节，内容审核是生产运行环节。** 每个新 prompt 版本需完成前者；冻结版本的每组译文仍按已有 translator→reviewer→plugin→candidate 链执行，不为每组加一轮常驻 Astra／Gemini“prompt 审核”。同版本 review 可按绑定复用；模型／role、有效 prompt／schema／规则或 wrapper 改变时评估其 changed set，不能照搬旧批准。

翻译／审核 review 优先检查：完整含义及整句经文、否定／数字／专名／神学／引语归属、上下文不串入目标、术语与多语 register、subtitle／reading／spokenText 职责分离、覆盖顺序和 JSON 合同、剩余 issues／uncertainty、不虚构人审或时长通过。审核 prompt 还需明确可以修订什么、修订证据、最终判定对象、问题是否真正解决；独立复核不继承译者自评／推理作为通过依据。发现角色冲突时先记录并提出候选，不擅自改变当前 reviewer-editor／verifier 合同。

### Iteration 顺序与关闭标准

1. **冻结 baseline**：保存当前真实 builder 渲染结果、模型／参数、源码／规则 hashes 和已有有效收据；prompt-only 对比保持模型和 transport 相同。旧模型对比不能同时当新 prompt 的因果证据。
2. **问题与候选**：每项有具体失败单元、预期行为、严重度和候选 diff，说明译者／审核员分别改什么。修一项不删其他未决问题；不在生产途中改模板。
3. **Prompt Review＋离线回归**：检查上述合同；用合成正／负例验证完整覆盖、经文与上下文、schema 枚举、遗漏／新增、部分修复／残留疑点、role 边界、prompt 注入及缓存漂移。静态通过只准入实验，不宣称翻译质量提升。
4. **冻结评估协议**：沿 `DEV-STE-006` 固定授权 source、语言／全文和口播分层、A/B hashes、预算、盲评身份与阈值。复用已有 180 秒样本；补直接经文、术语歧义、说话人、长上下文和 ko/es。605 秒含经文样本须先解决已知 preflight／版次绑定问题，不能绕过拒绝直接付费。保留独立 holdout，避免只对少数已知例子调词。
5. **真实 paired A/B 与裁决**：在同输入同模型下比较忠实度、完整性、自然度、术语／经文、输出合同通过率；分别记录原 draft 和审核修订后的质量。审核另测有人工逐项裁定的漏报／误报、修订质量和 unresolved issue 保留。记录整体／逐 locale 差异、token、会话耗时／长尾、费用估算及 unknown；不以通过率高、输出短或重试少替代质量，也不把墙钟 token/s 称纯生成速度。
6. **有限迭代与晋级**：按预注册最大轮次和费用边界停止，保留 rejected／needs_revision 及原因；达到质量非劣与改进目标后绑定 review／评估收据、晋级版本和 rollback 目标。dev／正式的新 run 消费相同晋级 snapshot；已有冻结运行继续原身份，新版本改变的源／文本／音频依赖按四层合同失效，不自动重跑已完成阶段或重新索要未变批准。

关闭分别取证：001 要全受管调用覆盖清单及已合并库代码；002 要真实 builder 与 dispatch 输入一致、零调用 preview 和缓存漂移回归；003 要评审记录实际被版本准入消费；004 要预算／停止条件／晋级回滚代码及独立质量评估收据。只完成文档、抽取、mock 或一次机器评分均不标 `complete`。正式四层发布、听审、设备和现场验收继续按各自任务记录。

<a id="pr248-test-audit"></a>

## 2026-10-05：PR #248 测试证据与剩余验收

[多轮测试对照审计](reports/20261005-pr248-test-coverage-backlog-audit.zh.md)核对 `b8549928`、实际运行收据和远端 CI。最近 P0 的异常留存、逐组 recovery plan、canonical modelRules 前检已实现并通过 230 项离线回归；不是新一次在线全流程。下表复用已有 ID，保留 `in_progress` / `waiting_evidence`，其中#242软件已合并，#248新增代码仍在开放PR；不因mock或历史成功关闭当前实际验收。

| 既有 ID | 本次确认的实现／证据 | 下一项仍缺的验收 |
|---|---|---|
| R242-001/005/011 | 新冻结诊断链已接实际CLI/plugin/候选准入；首轮26调用plugin拦截1个pending书名不匹配；新策略保留原书名后26调用/plugin13组/诊断候选通过，0调用恢复。runner 在单组复核后执行同版 plugin，失败则不再派发后续组。完整直引绑定同一翻译组和版次全文。plugin 早停后的局部修订只重跑被拒组，已完成组复用缓存，并核对被拒译文 hash。正式 run/run_accounted 派发前要求冻结语言插件。非诊断 strict 新调用必须带 rulePreflight | 正式术语人审。诊断上下文和只读历史缓存仍可不带 rulePreflight。已在途的并行组不中止 |
| R242-003/017 | receipt快照复用已合并；474句完整解码800.787065→48.098803秒已实测 | 新并行修订的保护不变量与新生产验证；不重做原474基线 |
| R242-004/010/012/018 | 异常留存、恢复计划及producer只读intent/settings exporter已实现；真实474导出16.573s/规划42.150s，revalidate474、0推理，原1910文件不变；owner软件已合并 | owner执行实际恢复批次仍缺；planner未比较assembly设置；同步仍fail，需局部裁定/修复及下游重建 |
| R242-009/019/021 | 100 步真实进程＋mock provider；24 路短 CLI；419 单元离线规模回归由 CI 执行 | 新译→审核长队列、跨主机 broker/DAG、session GPU 许可/真冷暖、当前代码真实 8×8 压力 |
| R242-016/017/022；DEV-COST-001/002 | token/时间/credit 估算日志、历史投影和同价卡比较 | fresh writer 对账、交互监督完整计量、实际 debit、credit 预算单位与长期日志索引 |
| R242-005/018/023；DEV-STE-001/002/006 | 中文固定样本机器 A/B、只读最终稿对照 | 直接/部分经文、ko/es、长上下文的具名盲评、Gold/阈值与音频听审 |
| R242-006/007/013–015/020 | 历史 Dev 页面 HTTP/native repository 读回；近期译审/TTS 组件成功 | 同一新身份的完整四层收据；同步、独立人审、Dev/Beta/正式晋级和真机播放分别留证 |

后续[新规则与扩大样本复测](reports/20261005-cli-rule-chain-expanded-sample-retest.zh.md)已完成本轮接线：同源605.500007秒、136单元/46组样本完成直接经文负例前检，0调用拒绝；31分32秒420单元整篇源和32分22秒474单元旧缓存可用。诊断pending书名约定已同版冻结。逐组 plugin 早停、直接经文版次/分组 adapter，以及早停后只重跑受拒组的局部修订已在本分支接线；10分钟实际线上对比仍未跑，同步、owner 和正式 CLI 仍独立处理。原审计未调用模型或部署；本轮52次CLI未发布，原正式模型策略、8 秒同步门槛、已绑定批准及 unknown 占槽规则保持原范围。旧日期章节按其历史证据解释，不据旧“pending”文字重复开发已存在模块。

<a id="pr242-remaining-backlog"></a>

## 2026-10-04：PR #242 剩余工作与执行顺序

本节将 [PR #242](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/242) 的设计、完整复盘、运行演进及周对比转成待执行子任务，沿用本页顶层归属。`DEV-R242-*` 是可单独交付的稳定子任务 ID，不建立第二套顶层 backlog。2026-10-05核对：#242已合并（5a67c81d）；001—024的软件入口及对应验证见[实现与验收](reports/20261004-pr242-implementation-and-acceptance.zh.md)。软件已合并的条目不再统一写待合并；`in_progress`保留仍需开发/接线，`waiting_evidence`标已有能力但缺当前范围实际验收。不把#248工作分支代码当作已合并完成。旧章节的日期快照和其他 PR 的状态保留，未逐项实时审计的历史项目不据此关闭或重开。

**目标**：正常窗口为 America/Los_Angeles 周六19:00至周日10:00。完整范围仍包括译文、配音、大纲、默想，以及 Beta／Dev 审核后的 iOS 正式与 Firebase 正式内容发布和读回。三语 Web 按时可用、原8秒同步目标及三语实际播放／字幕验证，是应恢复的已有交付水平，不能替代完整双端范围。62秒仅是本次绑定版本的例外，不成为下周默认质量目标。设备、现场、PDF和海报各自记状态。

### 已有基础，不重新列为从零开发

- 已有局部修复、spoken revision、plugin-only迁移和音频缓存恢复能力；本次三次插件迁移各复用948角色结果、0新API。尚缺统一入口与跨阶段闭环。
- 正式TTS已有8×8运行证据；L2初始已有16组worker及共享根24槽策略。新增任务是准入、计量和验证，不是把参数改大。
- PR已有locale子集、源窗口offset及相关消费者补丁；尚缺可重复的通用增量发布和运行时全消费者验收。
- 统一CLI的四份schema与fixture已入库并有定向测试；本次已接通v2生产命令与owner，原v1协议/fixture保留；真实内容验收另记。
- 本周人审批准按原绑定有效；HTTP收据仅证明其已核验环境与版本，旧绑定缺口仍按007修复。本节不要求重审未变化产物；新增实际验收不得回填历史时间或把旧失败改成成功。

### P0：下一次完整周产前优先完成

| 子任务 / 顶层归属 | 状态 | 剩余交付与验收 | 依赖 |
|---|---|---|---|
| `DEV-R242-001` 全消费者预检与运行时冻结；`DEV-WEEK-001`、`DEV-L1-001`、`DEV-DIAG-016/017` | `in_progress` | 在付费前验证Source→L2→L3→发布全部消费者；覆盖非零窗口、声音授权、locale子集、人审例外版本、双环境和decoder/encoder能力。固定PCM采样、工具/runtime/代码闭包；错源、旧批准、不兼容schema均0新请求拒绝。fixture与真实输入admission分别留证 | 已有四层合同；不靠放宽±1 sample门槛解阻 |
| `DEV-R242-002` L1唯一缓存与有界并行入口；`DEV-L1-001`、`DEV-SPD-004` | `in_progress` | L1 judge 共用不可变 cache、single-flight、started/unknown 与1–8 workers 已由#242合并；ae7a7fef新增source4/judge8及共享业务池。剩新来源真实执行、所有正式入口覆盖及跨修订精确迁移；不重新开发已有锁/cache | 001执行身份；已有request cache |
| `DEV-R242-003` L3收据上下文复用；`DEV-L3-001`、`DEV-DIAG-015` | `in_progress`（2026-10-24 起） | receipt上下文复用及依赖漂移拒绝已合并；同474句真实cache完整解码对照已完成800.787065→48.098803秒（仅校验阶段）。下一项是新并行修订的保护不变量及新生产验证，planner/assembly比较仍独立归004。2026-10-24：与 10-11 小节统一为 `in_progress`；证据 10-11 复盘第四节 ko 不重合成、`20261018-es-same-job-direct-reuse`、10-22 broadcast ko 216/416 内存保护后复用已提交单元续跑（#1324）（[证据核对](#backlog-evidence-audit-20261024)） | 001；输入快照不变量 |
| `DEV-R242-004` 单句异常隔离与同步恢复；`DEV-L3-001/002`、`DEV-SPD-004` | `in_progress` | 保存异常旧WAV，输出duration/source比、局部lag跳升和后续传播；生成早期检测高风险连续段，预测与实测分开。先判断TTS单句修复或L2修订，再独立重算排程；验证未变单元0重合成和原8秒目标。不得自动扩大容差；u172旧WAV缺失保留根因未知 | 001；复用既有单元恢复 |
| `DEV-R242-005` 模型实际输入政策预览；`DEV-L2-001/002`、`DEV-STE-001/002` | `in_progress` | payload/policy预览、changed set、精确零调用迁移、canonical/strict 规则消费和逐组 plugin 早停已实现。完整直引可以跨同一翻译组内的连续英文单元，拼接后必须等于版次全文；拆组或缩短在派发前拒绝。plugin 早停必须带同一 plugin，并且只对受拒组做 reviewer 局部修订；已完成组复用缓存，未派发的后续组仍会继续。正式 `run()` 与 `run_accounted()` 在派发前要求冻结语言插件。plugin 早停修订还必须对上被拒译文的 hash。非诊断的 strict 新调用也必须带 `rulePreflight`；诊断上下文和只读历史缓存仍可沿用原 prompt。内部 `_run_prepared_groups` 仍可省略插件，只用于模拟和复现旧缓存。prompt-only实验归023/PROMPT | 001；既有partial repair与迁移 |
| `DEV-R242-006` 元数据与双环境路由门禁；`DEV-WEEK-001`、`DEV-L4-004/007` | `in_progress` | 元数据/环境路由/来源与page绑定代码已由#242合并；已存在占位和错版本拒绝。剩新身份Hosting发布后的catalog/content、Beta/正式双端读回；元数据修复不重生成音频 | 001；现有Dev/prod路由 |
| `DEV-R242-007` 发布收据版本闭合；`DEV-CICD-001`、`DEV-L4-003` | `in_progress` | 发布attempt、live版本、资产/HTTP及上游绑定软件已由#242合并；旧副本和错误绑定负例已有。剩当前授权目标真实部署、失败HTTP及回退收据，缺历史时间仍unknown | 006；真实publisher返回值 |
| `DEV-R242-008` 统一CLI计划、查询与审核入口；`DEV-SPD-006`、`DEV-DIAG-017` | `waiting_evidence` | v2 CLI计划/只读查询/review ingest及CAS continuation已合并，真实CLI/后台owner离线验收通过；不是只有schema/fixture。剩新模型新身份正式整链和当前并行路径的实际运行证据。2026-10-24 核对：697 份运行报告无该协议的真实运行，只在布局迁移测试报告中出现（[证据核对](#backlog-evidence-audit-20261024)） | 001；[协议](unified-cli-protocol.zh.md) |
| `DEV-R242-009` 单owner持久化调度；`DEV-SPD-006`、`DEV-SPD-001` | `in_progress` | 单owner/CAS/durable派发/重启与100转移离线验收已完成；ae7a7fef新增同run最多4 ready分支、owner顺序提交、unknown停止新派发和成功邻居保留。剩公平/老化、跨主机协调及真实长队列/重启验收 | 008 |
| `DEV-R242-010` 事务恢复与付费对账；`DEV-SPD-004/006`、`DEV-DIAG-006/013` | `in_progress` | intent/reservation、响应持久化、reconcile、unknown占槽已有；ae7a7fef接source4并发账本及共享23业务+1监督池。剩严格CLI费用边界、fresh writer/实际账单对账及跨版本缓存迁移；unknown不自动重试/退款 | 009；既有保守账本 |

P0内部可并行准备：001/005/006与002/003/004；008→009→010是运行框架依赖链。所有行只关闭自身验收范围；正式完整闭环还需下列P1交付，不能以P0完成宣称下一周必然达标。

### P1：接通完整交付和可重复恢复

| 子任务 / 顶层归属 | 状态 | 剩余交付与验收 | 依赖 |
|---|---|---|---|
| `DEV-R242-011` L2正式入口与并发所有权；`DEV-L2-001`、`DEV-SPD-001` | `in_progress` | 截至2026-10-10，canonical及授权standalone使用绑定预算的Sol OpenAI API；旧非预算CLI接线只作历史/实验身份。v1单locale、显式v2最多3 active locale保持冻结容量；v3 failure collector已有组并行。默认插件首拒绝停止并行设计归DEV-L2-004，shadow闭环归DEV-L2-003。新完整三语真实译审/恢复与全流程验收仍缺 | 005、009、010；[controller合同](canonical-layer2-controller.zh.md) |
| `DEV-R242-012` L1/L3 adapter与阶段恢复；`DEV-L1-001`、`DEV-L3-001`、`DEV-DIAG-018` | `in_progress` | Source/L3 adapter、assembly-only、稀疏恢复及配方/输出闭包已合并；ae7a7fef新增Spark诊断受控SSH、8×8 TTS、单ASR batch8、CPU4，551项远端hash仅CPU readiness。剩真实执行、跨job热驻留、ASR精确迁移及GPU乱序补窗；新增独占前置见028 | 003、004、010、011 |
| `DEV-R242-013` 大纲／默想独立审核与四产物汇合；`DEV-L4-006`、`DEV-REVIEW-001` | `in_progress` | Study v2独立大纲/默想生成、独立人审schema/ingest、source引用和四产物汇合已由#242合并，原生/网页消费亦有离线证据。当前producer仍读取API key直发bounded API，policy只接受旧Astra/Sol及default tier；Sol6.1 fast参数/schema/CLI adapter与严格预算适配未做。另缺新篇真实生成、两份独立人工审核；不用旧音轨outline批准替代 | 008、011、025/026；缺当前独立人审收据保持rejected |
| `DEV-R242-014` 通用locale增量发布与回滚；`DEV-L4-001/002/004`、`DEV-DIAG-019` | `in_progress` | 增量locale/siblings保护、rollback、远端lease与baseline版本检查已由#242合并。剩授权目标实际发布/竞争/回滚演练；按release plan保持单locale或多语join，旧媒体/catalog保留 | 006、007、012；实际发布授权与目标绑定 |
| `DEV-R242-015` 双端晋级与最终播放验收；`DEV-L4-006`、`DEV-IOS-001`、`DEV-CICD-003/004` | `waiting_evidence` | 四端读回、locale×endpoint覆盖和实际播放证据验证器已合并。剩同一新候选Beta+Dev人工查看/批准、正式双端发布与三语真机1×播放；复用旧内容的HTTP/mock人审不补这些收据。2026-10-24：`20261021-ios-beta61-owner-acceptance` 用户报告实体 iPhone／iOS 27.0.1 韩、西海报与麦克风定位通过（Agent 未独立观察）；`20261022-ios-prod-build64-review-submit` build 64 真机“正常”并提交审核。仍缺三语 1× 播放收据与同一候选的 Beta+Dev 对照（[证据核对](#backlog-evidence-audit-20261024)） | 007、013、014；当前候选批准与可用设备 |
| `DEV-R242-016` 因果日志、交接与15小时看板；`DEV-TRACK-001`、`DEV-DIAG-008/020`、`DEV-SPD-002` | `in_progress` | 实现设计H并从001起接入：ready/approved/enqueued/started/finished分列，UTC与monotonic、真实provider叶/跨进程边、run/revision/attempt齐全；增量事件与安全公共状态代替重复全文读取。关键路径缺边为incomplete；按冻结scope显示剩余项/ETA范围/截止余量，缺测不补零 | 从001起贯穿008–015，不等最后才埋点 |
| `DEV-R242-017` 代码闭包、资源与缓存账本；`DEV-TRACK-001`、`DEV-SPD-002` | `in_progress` | 代码闭包/资源/cache账本已有；ae7a7fef接共享槽、CPU4/队列16以及replica generation、父取回等待、进程wall分账。剩真实负载峰值/队列/GPU/actual debit；迁移测试最多4个worker实际调用/用量unknown，不补0或重跑求证 | 001、016；保持reserve24GiB |
| `DEV-R242-018` 审核疑点与精确证据复用；`DEV-REVIEW-001`、`DEV-L3-001` | `in_progress` | 当前WAV/track/text绑定的逐项裁决、旧整体批准兼容和逐项真值统计软件已由#242合并。剩实际疑点裁决及误报/漏报真值；未变批准复用，文字或音频hash变化才重算受影响门禁 | 004、008、012 |
| `DEV-R242-019` 三分钟fixture与故障演练；`DEV-E2E-001`、`DEV-SPD-003` | `in_progress`（2026-10-24 起） | 真实CLI+detached owner100转移已通过，99交接p95=0.224645秒，0新付费/0runtime模型turn；离线故障回归已有。剩新并行profile和正式内容验收，不能把已做命令实跑写回只有fixture形状测试。2026-10-24：fixture 回放反复真跑：`20261014-dev-180s-e2e-20261014T032153Z`、`20261020-dev-180s-e2e-20261020T161828Z`（0 模型调用，Dev 三语 HTTP 通过）、`20261012-dev-180s-rehearsal-w42`；故障拒绝 `clip-e2e-dev101-gate4-blocked`、`clip-e2e-dev216-budget-root-blocked`。缺新并行 profile 验收（[证据核对](#backlog-evidence-audit-20261024)） | 008–012、016；未实现命令不改走旧DAG冒充 |
| `DEV-R242-020` 短片canary与整周验收；`DEV-TRK-002`、`DEV-SPD-003`、`DEV-WEEK-001` | `in_progress`（2026-10-24 起） | 先完成既有SPD-OPT待决TTS样本听审，再按获批短片scope冷/热→10分钟→完整篇幅与重复运行验收；记录同质量下总耗时、人工等待、成本及截止前完整scope完成情况。质量、三语Web播放、双端读回分别验；缩语言或豁免质量不算性能提升。2026-10-24：阶梯各级都有真实运行：96 s 片段三语四层（`20261014-clip-e2e-dev216-d-final`）、7 分钟片段过 L2（#1235）、10.3 分钟句子优先片段 Dev 发布（`20261023-sentence-first-dev-clip`）、整篇两周与两期播客；耗时表见 10-11 复盘第二节、`20261022-broadcast-koes-l3-l4-published`、句子优先复盘。尚未做同 scope 冷／热重复对比（[证据核对](#backlog-evidence-audit-20261024)） | 013–019；source/locale/voice/预算/硬件/窗口及审核人明确后执行 |

### P2：基线稳定之后的实验与扩展

| 子任务 / 顶层归属 | 状态 | 剩余交付与验收 | 依赖 |
|---|---|---|---|
| `DEV-R242-021` 容量与跨层重叠实验；`DEV-SPD-001`、`DEV-L3-004` | `in_progress` | ae7a7fef已提交23业务+1监督、4分支、source4/judge8、3locale、双学习分支、ASR batch8、CPU4能力；138组三语mock峰值23/held0/恢复0新增。真实605.5秒未执行，需exclusive_ready；公平/老化、跨主机broker、GPU热驻留/乱序补窗与生产长队列仍缺；2026-10-23 #1332 lanes 诊断运行：10-18 ko／es 两 lane 共用一个 GPU 槽 21.0 min 满载，CPU 压缩与另一语渲染重叠，仍非正式运行 | 017、020；独立预算与容量授权 |
| `DEV-R242-022` 同口径成本和Agent上下文实验；`DEV-SPD-005/006`、`DEV-COST-001` | `in_progress` | 同源/政策/质量比较持久化工作流、bounded state packet与原流程；分别计生产API、非缓存/缓存输入、输出、GPU与全链wall，保留unknown；短上下文Agent只接最小证据，不默认继承全文。真实费用对账沿用DEV-COST-001/002，不凭token推账单 | 016、017、020；真实账户配置仍按既有授权范围 |
| `DEV-R242-023` 提示词与筛查质量实验；`DEV-STE-001/002/006` | `in_progress` | paired协议/hash/独立批准/预算/盲评准入及未解concern离线检查已合并；模型四臂与中文固定样本不能当prompt-only因果证据。剩获批候选真实paired/具名人工Gold、经文/ko/es/长上下文和听审；与PROMPT-003/004同链 | 005、018；既有STE候选审批和实验预算 |
| `DEV-R242-024` Temporal接入；`DEV-SPD-006` | `waiting_evidence` | 同pump/同账本Temporal及一次activity尝试已合并；本机native server/SDK人工signal恢复、canonical转交已通过，0模型/无重复派发。剩新并行profile的native集成和生产owner迁移；单机SQLite不称高可用。2026-10-24 核对：无真实运行报告，只在布局迁移报告中提及（[证据核对](#backlog-evidence-audit-20261024)） | 009–022稳定后，按设计C–I完成情况准入 |

### 历史剩余事项保留在原ID

下列项目没有因为本次复盘而完成，也不复制为新任务：

- 原生端与交付：`DEV-IOS-001/002/003`、`DEV-LOCALE-001`、`DEV-USAGE-001`、`DEV-NOTIFY-001`；真机播放、ActivityKit/系统兼容、语言界面与统计、真实推送仍按各自收据验收，现存实现状态以原条目和后续PR为准。
- 独立现场与直播：`DEV-FIELD-001`、`DEV-LIVE-001`；不以离线内容发布关闭现场验收，也不无条件阻塞网页发布。
- 工程发布：`DEV-GOV-001`、`DEV-PROD-001`、`DEV-CICD-001`—`005`；当前PR提交、合并、Dev部署、正式晋级和设备验收分别记录。
- 提速组件：[`SPD-OPT-01`—`04`](local-production-speed-backlog.zh.md)已有组件或小样本证据，待决TTS听审、10分钟/整周性能与rollout归020/021继续验收；历史profile不自动替换本周冻结8×8身份。
- 声音与实验：`DEV-VOICE-001`、`DEV-L2-002`、`DEV-L3-003/004`、`DEV-EXP-001`—`004`及`DEV-COST-002`；本周已绑定的语言/声音批准不外推到新来源、实验或账号配置。已有运行证据可用于后续核销，不能按10/3旧快照重新索要同一授权。

### 证据来源与关闭规则

| 依据 | 对应任务 |
|---|---|
| [统一CLI设计](unified-cli-pipeline.zh.md)与[协议](unified-cli-protocol.zh.md) | 001、008–017、019–024；设计A–J全部映射 |
| [完整制作复盘](reports/20261004-full-production-retrospective.zh.md) | 004–007、010、016–018、022–023 |
| [运行演进复盘](reports/20261004-runtime-evolution-retrospective.zh.md) | 001–004、011–012、014、017、021 |
| [周对比](reports/20261004-week-over-week-retrospective.zh.md) | 004、006–007、015、020；恢复8秒同步、实际播放与按时交付 |
| [生产日志复盘](reports/20261004-production-log-retrospective.zh.md)、[生产计量](reports/20261004-production-time-tokens.zh.md)、[Codex计量](reports/20261004-codex-dialogue-usage.zh.md) | 004–007、016–018、022 |

每个子任务关闭时附实现PR/合并commit、定向验证及对应真实证据；只完成软件部分时保留实际验收待办。#242软件已合并，原验证使用离线/真实媒体但未启动本视频付费模型、修改生产参数、部署或补做听审；逐项实现和未完成实际证据见上述报告。

<a id="dev-180s-diagnostic-followup"></a>

## 2026-09-30 三分钟诊断问题与修复状态（2026-10-01 更新）

以下首轮结果保留为2026-09-30历史快照；旧 v7/v8 验收见末尾历史对账。当前状态已纳入最新 dev 全新重跑：008重新打开，新增016–021；见[本轮完整重跑](#dev-full-fresh-rerun-20261001)。

证据：[续跑与交付报告](reports/20260930-dev-180s-continuation.zh.md)；[首次阻断快照](reports/20260930-dev-180s-dag-log-agent-api-test.zh.md)保留原失败。测试代码为 `dev@63c0a18040b7f7744b334cebdb31778de228b064`。用户授权放宽额度后，三语 39 组 Astra→Sol→真实插件核验通过，独立 preview renderer 新合成 39 段 WAV 并完整解码；Dev 298 文件核验和 App 内三语超过 20 秒的短时播放通过。原生 TTS worker 三语仍在依赖导入阶段失败。合并日志为 3,409 events / 963 spans / 26 traces，全部 span 闭合，但 API 终态、依赖和跨时钟缺口使关键路径仍为 partial；live Agent 自动诊断未执行。**已交付真实三语 Dev preview，未完成统一 live DAG、原生 worker 验收或正式四层发布。**

以下稳定 ID 是既有顶层工程项的具体 follow-up，不新增竞品排期或替换旧项。`pending`表示尚未实施；`in_progress`表示还在实现/验收；`done`表示指定历史诊断范围的实现及验收完成；相关八个PR现已由#205合入dev@7e534bb，仍不表示新增分支问题通过、正式发布或所有顶层项目完成。测试暴露失败不等于代码已修复。人工 default-pass 仅属本次测试，不能补出缺失内容或关闭正式人工门禁。

| ID | 优先级／状态 | 既有归属／问题证据 | 待交付与验收条件 | 依赖 |
|---|---|---|---|---|
| `DEV-DIAG-001` | P0 / `done` | `DEV-L2-001`；F01 | 定位并修复 Astra 生成请求的 HTTP 400。先在同一冻结输入上验证单组最小请求和安全错误摘要，再跑三语 Astra→Sol→语言插件→候选 admission；记录 actual model、参数身份、请求与候选 hash。不得未经证据指定根因或以换模型绕过既定策略 | `DEV-DIAG-002` |
| `DEV-DIAG-002` | P0 / `done` | `DEV-TRACK-001`、`SPD6-LOG-03`；F02 | HTTP 拒绝收据保留可定位的结构化 error code/param 和限长脱敏摘要，绑定 call/attempt/HTTP status；固定错误夹具验证可诊断且无 key、正文或私人路径泄露。拒绝请求的 usage/billing 缺测保持 unknown | 无 |
| `DEV-DIAG-003` | P0 / `done` | `DEV-SPD-004`、`SPD6-ARCH-02`、`RQC-03`；F03 | 区分同配置系统性请求错误与局部可恢复失败；确认系统性错误后停止受影响配置的后续派发，保留已完成/在途收据及未启动单元的原因。只阻断受影响范围，其他有效 locale 不被拖停；恢复不重付成功单元、不静默重置账本 | `DEV-DIAG-002` |
| `DEV-DIAG-004` | P1 / `done` | `DEV-SPD-006`、`SPD6-READY-07`；F04 | 接通受授权和独立预算约束的 Agents live 只读诊断；用本次脱敏 trace 产生绑定 session/turn、evidence IDs、confidence 的诊断，验证 stale/越权输出拒绝。opaque call ID、required_actions绑定及期限重读已修复；第四真实phase已完成工具提交与final合同核验，root completed，diagnosisStatus=needs_more_evidence。旧阶段cancelled/usage照实保留且不双算。会话 GET 成功不作为诊断通过；Agent 无修订、重试、生成、人审或发布权限 | `DEV-DIAG-002`、`DEV-DIAG-008`；真实调用前冻结模型与预算 |
| `DEV-DIAG-005` | P0 / `done` | `DEV-SPD-006`、`DEV-E2E-001`、`DEV-L4-001/005`；F05 | 固定fresh入口已覆盖真实ASR/Source/MFA与可恢复三语Text/native/Dev，测试与正式门禁分别记录。v3真实Source与v7/v8真实三语原生通过，v8发布301文件HTTP/Range及三语/源视频完整Chrome1x通过。首次全ready汇合发现legacy Source目录不兼容，新增版本化Fresh专用检查并在闭父独立只读恢复通过，0新生成/0账本写；原incomplete/DAG失败不回填，未重新发布恢复badge。不是新代码全阶段冷启动性能证明；最新dev全新MFA重跑又暴露独立runtime seed比较问题，转016，规范全程入口转017 | 诊断scope通过；正式Audio/Release/device/venue仍007，完整性能仍DEV-TRACK-001 |
| `DEV-DIAG-006` | P1 / `done` | `DEV-SPD-004`、`SPD6-ARCH-02`；F06 | 为期限已过的暂停运行设计显式续期或新 attempt 恢复协议，绑定新授权/期限/预算及旧 run 的结果和身份。保留过期守卫和旧账本；测试暂停超时、未知结果与重启，确保不会自动重发付费请求或重复成功阶段 | 沿用 durable receipt / outcome reconciliation |
| `DEV-DIAG-007` | P0 / `in_progress`（2026-10-24 起） | `DEV-L3-001`、`DEV-SPD-003`、`RQC-06`；F07、续跑音频收据 | 三语39组机器候选、原生worker39单元及完整解码、Dev301文件HTTP/Range均已核验；原生依赖问题已修复并真实验收，见 `014`。正式 Audio/Release 包、逐单元回转写筛查/疑点裁决、时间轴/同步、整轨1倍速人工听审和设备/现场仍待各自真实证据，分开记录事实。默认人审仅测试授权；独立 renderer 成功不关闭原生 worker 或正式发布门禁。2026-10-24：正式音频包、回转写筛查、整轨 1× 人工听审已有两次真实证据：10-11（461 句、人工试听收据 v2）与 10-22 broadcast（ko／es 416/416，用户整轨听完并对照视频）；设备／现场仍缺（[证据核对](#backlog-evidence-audit-20261024)） | `DEV-DIAG-014`；统一端到端验收还依赖 `DEV-DIAG-005` |
| `DEV-DIAG-008` | P0 / `in_progress` | `DEV-TRACK-001`、`DEV-SPD-002`、`SPD6-LOG-01`；F08及最新fresh重跑 | 旧v8的1819 events/311叶依赖与25跨进程边通过范围保留。最新dev新ASR/MFA路径暴露transcription/source_model两实际provider leaf缺dependsOn、alignment引用source-check container；2469 events/479 spans全部终态，但完整criticalPath=null。补typed completion leaf传递及新Source真实因果边，验证完整图/OTLP；UTCwall与资源/provider queue缺测保持unknown，不按容器依赖补造通过。确定性收尾仍015；字段与机制验收见[日志清单](#log-contract-followup-20261001) | [最新重跑](reports/20261001-dev-full-180s-fresh-rerun.zh.md)；原日志/预算不改 |
| `DEV-DIAG-009` | P1 / `done` | `DEV-L4-005`、`DEV-TRACK-001`；F09 | Dev App 区分 failed / blocked / pending / ready：机器候选缺失时不得显示“大纲已就绪”或暗示配音仍在生成；保留准确失败原因和禁用播放。失败/blocked/pending夹具和真实blocked页均禁用音频；v8三语ready绑定当前candidate/context，正式人审仍pending。三语切换及既有周次浏览器行为分别留证，不混淆内容语言与界面语言 | 实际业务状态/原因绑定；不要求为诊断展示重新生成内容 |
| `DEV-DIAG-010` | P1 / `done` | `DEV-SPD-006`、`SPD6-ARCH-01/02`；H02 | 定义跨阶段模块加载时 executionIdentity 的冻结/扩展收据协议；正常进入新阶段不需临时绕过 exact identity 校验，原模块/hash、输入和预算绑定仍严格有效。验证合法扩展、源码变化、旧输入及恢复时身份不一致均被正确处理 | 保留当前原身份及扩展收据，不放宽原 hash 守卫 |
| `DEV-DIAG-011` | P0／`done` | `DEV-L2-001`、`RQC-03`；衔接 `DEV-DIAG-001`。`sermon_strict_layer2.py:122–145,339–350`；`run_target_language_models.py:168–173`；`sermon_review_contracts.py:194–211`；`sermon-review-receipt-v1.schema.json:209–230` | role prompt 与真实 API／响应 schema 一致：JSON-mode 明确 JSON；coverage 指定有序数组和精确字段；verifier 仅四个 requiredChecks，插件另审；声明 check／issue 的合法枚举。合法普通 registerRules 无须私有格式补丁即可通过预检及单组真实 Astra→Sol。保留无效响应证据，不能将其提升为机器通过。原 39 次 HTTP400 的精确错误 body 未保留，JSON 声明缺失是代码观察及解阻探针支持的定位，不能补写供应商原 error code。 | `DEV-DIAG-002/013`；保留 API 与 schema 身份 |
| `DEV-DIAG-012` | P0／`done` | `DEV-L2-001`、`RQC-03`；衔接 `DEV-DIAG-001`。`target_language_policy.py:65–82,98–118`；`language_review_plugins/diagnostic_structural.py:84–96` | 解决全表 terminology coverage 与未使用 pending target=None 的合同冲突：明确 source scope、未使用项及使用项的验证规则，保留术语表来源 SHA 和有效术语约束；未使用项不应仅因空 target 使所有组失败。用零命中系列／确实使用系列／源码变化矩阵及真实插件收据验收。临时 English passthrough 仍 pending，不能称译名或审核通过；禁止全面放宽术语插件。 | `DEV-DIAG-011`；保留术语表 SHA 与有效约束 |
| `DEV-DIAG-013` | P0／`done` | `DEV-TRACK-001`、`SPD6-LOG-03`、`RQC-03`；衔接 `DEV-DIAG-002/003/008`。`sermon_strict_budget_adapter.py:166–205`；`sermon_strict_controller.py:147–158`；`sermon_strict_candidate_bridge.py:121–145`；`sermon_strict_locale.py:102–123` | 分别表达 known returned／known rejected／transport unknown／artifact validation failed／plugin failed；具体 reason、受影响组、call／revision／artifact hash 关联并持久化。provider 已返回不能仅显示泛化执行未知；插件失败需保存原始结构化回执后返回 failed locale。保持保守预算与 outcome reconciliation，不能退款、清账或猜测未执行。以真实无效 coverage、HTTP 拒绝、插件拒绝和未知运输夹具验收恢复与日志；其他成功 locale 独立保留；派发前预算拒绝也写具体 API 终态并标 dispatched=false，不能把未进网络的请求误称在途或靠猜测补账。 | `DEV-DIAG-002/003/008`；保守账本与 outcome reconciliation |
| `DEV-DIAG-014` | P0／`done` | `DEV-L3-001`、`DEV-SPD-003`、`RQC-06`；衔接 `DEV-DIAG-007/010`。`sermon_diagnostic_preview_worker.py:362–379,382–397`；`render_formal_target_language_speech.py:195–206` | 验收 native worker 的真实依赖导入、模型加载与安全 guard 兼容性。实际 qwen_tts→sox 导入通过 os.popen(sox -h) 触发 shell，被守卫正确拒绝；应提供明确、受控的依赖探测／导入路径，或移除该 import-time shell 需求，并冻结依赖与命令身份。不可全面开放 shell／任意子进程／网络。v7韩/中文26个真实native推理及v8西语13个真实native推理全部完成；v8韩/中文真实worker另以cacheHit准入26单元、0模型加载/合成，39个当前WAV完整解码/声音身份/runtime/checkpoint/原绝对期限/四事实clock核验通过。fixture或独立renderer不充当该实际证据。 | `DEV-DIAG-010`；完整验收关联 `DEV-DIAG-007` |
| `DEV-DIAG-015` | P1 / `todo` | `DEV-DIAG-008`、`DEV-TRACK-001`；v8真实收尾观测 | 给原生worker完成后的确定性收尾/历史绑定/文件核验增加独立monotonic执行叶子及限频安全进度。KO/ZH实际容器尾空档108.443/105.117秒；没有profiler不能指定hash/模型/排队根因。四个跨PID入口ready未观测，资源/provider队列没有真实仪表，保持unknown；全DAG active CP不充当总wall/ETA。验证进度、异常/未知结果、无重复生成和旧音频收据兼容；测量与优化分开；字段与机制验收见[日志清单](#log-contract-followup-20261001) | 现有worker/helper/runtime身份不放宽；真实资源队列验收仍归原`DEV-TRACK-001` |

监督记录及每次原失败见[2026-10-01修复与真实验收](reports/20261001-dev-diagnostic-supervised-plan.zh.md)。启动预加载、opaque IDs/required_actions、aggregate读取、Source-cache与修订恢复、原生runtime/checkpoint、MFA期限和日志终态均在对应诊断项留证；旧账本、unknown和耗时不回填。最新真实三语/HTTP/Chrome和闭父只读恢复结果见最终对账，015与正式007仍独立待验。

上述为旧v7/v8计划范围的完成记录。最新Dev全新重跑已暴露新分支问题：008重新打开、016–021待开发；007正式内容/设备/现场与015收尾观测继续待验。资源排队、Prefect真实生产引擎和完整性能使用既有归属；该状态不自动授权Production发布或代替正式人工审核。

累计 provider 请求 293（254 returned / 39 rejected），终态 unknown/reserved 均为 0。最坏情况预算保留 $51.582263；已知 returned usage 估算 $5.140327，非供应商账单，39 次 rejected 的 usage/billing 未知。旧 A/B 账本未清空，新的预算/期限/输入 lineage 显式冻结。

H01（测试脚本插件哈希）、H03（首次 deploy 选错 Dev project，CLI 拒绝且未发布）、H04（World War pending target 输入）和 H05（helper 冻结次序）已在测试中纠正并留证，**不新增未修复产品缺陷**。H02后续已由010的严格身份冻结/扩展及006恢复合同覆盖，见最终监督证据。私有 v6 driver 的异常漏写与过长 registerRules 被正确上限拒绝，分别作为测试准备问题；错误原因泛化归 `013`。原报告 F01—F09/H01—H03 保留；媒体、日志、输入版本和账本留在 ignored artifacts。上述首轮历史诊断当时未实施源码修复；下表保留开始开发前的复盘快照，当前进度见最终对账，不关闭既有 `DEV-SPD-*`、Layer 2/3 或 Prefect/Agents 验收。


<a id="dev-full-fresh-rerun-20261001"></a>

### 2026-10-01 最新 Dev 全新三分钟重跑与新增待办

[完整报告](reports/20261001-dev-full-180s-fresh-rerun.zh.md)：`dev@7e534bb`，相同180.013秒片段，新ASR/source check/本地MFA、三语39组、39新native WAV、Dev发布344用户文件/346线上完整map、Chrome三语及源片段1×完整播放、真实只读Agent均已执行。原业务仍`incomplete`：delivery.readonly被`fresh_delivery_source_mfa_changed`阻断；HTTP与播放成功独立记录。正式人审/回转写/同步/Audio/Release/device/venue不提升。

| ID | 优先级／状态 | 既有归属／真实问题 | 待交付与验收条件 | 依赖 |
|---|---|---|---|---|
| `DEV-DIAG-016` | P0 / `in_progress` | `DEV-DIAG-005/010/013`、`DEV-L1-001`；新MFA runtime整体比较拒绝当前冻结adapter及新executionHost | 分离稳定依赖身份、当前冻结producer和本次execution provenance；付费前校验recipe/consumer兼容。新MFA与cache路径均验证；篡改依赖/未知runtime/非冻结adapter仍拒绝，逐文件健康核验保留；不可删除守卫或回填旧失败；字段与机制验收见[日志清单](#log-contract-followup-20261001) | 最新重跑MFA失败与当前plan |
| `DEV-DIAG-017` | P1 / `in_progress` | `DEV-DIAG-005/006/010`、`DEV-E2E-001`、`DEV-L1-001`；全程仍依赖私有driver/bootstrap/input/observer/browser桥接 | 提供规范化可重复入口：链接或明确本地clip来源绑定、预检/冻结/预算/真正fresh执行/断点/闭父/Dev核验/Agent与浏览器验收。提前核实124requests/5400s等当前hard cap、runtime/checkpoint/Source consumer；default-pass scope独立，旧有效素材/模型可复用、要重测的Source/L2/audio不复用；不依赖私有prompt补丁；下一轮[隔离 mock TTS worker 流程控制验收](#log-contract-followup-20261001)见日志清单 | `016`、`008`；保留durable receipts与未知结果 |
| `DEV-DIAG-018` | P1 / `in_progress` | `DEV-SPD-003`、`DEV-L3-001`、`DEV-DIAG-007/014`；旧Mac诊断已补受控Spark adapter，实际605秒尚未验 | Linux/NGC/Spark受控远端host adapter已在ae7a7fef提交，并有CPU-only readiness/权重与镜像核对，不能继续写无远程adapter。剩605秒真实端到端、mini/MacBook路径、跨机unknown与故障恢复及正式profile；整轮独占接线当前WIP未交付。2026-10-24：605 秒真实端到端已被两周整篇 Spark 运行（2131 s、1985 s）覆盖，可据此收口该子项（[证据核对](#backlog-evidence-audit-20261024)） | `DEV-DIAG-007/010`；实际模型/资源/授权 |
| `DEV-DIAG-019` | P1 / `in_progress` | `DEV-L4-001/005`、`DEV-CICD-001`；旧301快照遗漏近期资产，需私有完整线上基线重构；发布前GET非原子 | 规范guarded publisher、完整baseline/lease/版本检查已由#242实现。剩当前授权目标真实竞争发布/拒绝/重建/恢复及HTTP读回；历史私有301快照不作为新基线，管理路径合同独立 | `DEV-DIAG-017`；完整baseline及独立发布/HTTP收据 |
| `DEV-DIAG-020` | P1 / `pending` | `DEV-TRACK-001`、`DEV-L4-005`；页面没有展示真实delivery.readonly blocked原因 | 公共安全状态绑定当前run/版本，整体incomplete及具体安全原因与音轨ready/HTTP成功/人审pending分别展示；stale/cross-run/失败或缺测fixture验证，不把可播提升成全流程完成；字段与机制验收见[日志清单](#log-contract-followup-20261001)。2026-10-24 评估：推迟，无事故驱动（[证据核对](#backlog-evidence-audit-20261024)） | `016`、`DEV-DIAG-013`；当前final/public snapshot合同 |
| `DEV-DIAG-021` | P1 / `pending` | `DEV-DIAG-004/013`、`DEV-SPD-006`；真实Agent完成6工具提交但证据不足，needs_more_evidence | 版本化安全白名单提供比较字段名、expected/observed hash及语义、真实事件时间/monotonic关系、receipt接纳与确定性复现；不发host/私人path/正文/key。以本次MFA比较及依赖漂移负例验根因定位；证据不足仍未知，readonly无修复执行权限。actualModel/usage/cost缺测不估成已知；字段与机制验收见[日志清单](#log-contract-followup-20261001)。2026-10-24 评估：推迟，随 `DEV-EXP-005` 一起评估是否继续（[证据核对](#backlog-evidence-audit-20261024)） | `008`、`016`；frozen snapshot/stale/预算/工具身份守卫 |

已有项同步：008改为in_progress补新Source叶因果；015保持todo（确定性收尾与安全进度），007保持waiting_evidence（正式人审/回转写/同步/设备/现场）。source URL hash缺失及规范intake继续归DEV-L1-001/017，不另建重复事项。中文g12的meaning_addition经局部Astra→Sol新revision修复、插件/admission绑定通过，是003/013/RQC的本轮实际证据，不新增未修复缺陷。

82业务请求全部returned、终态unknown=0；保守预留14,202,634microUSD非账单，ASR token缺测。Agents独立2M观察预留保留，66transport均returned但actualModel/usage/cost仍unknown；业务父已永久闭合，observer未改业务账本。私有额度/manifest路径/监督工具准备错误已纠正并保留原版本，不混入未修复产品问题。新发现优先修016与008，再验证状态/Agent证据，再逐步收敛规范全程入口与默认compute/发布路径；不因本次可播关闭整个backlog。


<a id="log-contract-followup-20261001"></a>

云端实施补充（2026-10-02）：`016/008` 的第一批代码与离线验收见 [Fresh Source 合同修复](reports/20261002-cloud-fresh-source-contracts.zh.md)。本次不改写最新重跑的失败、预算及真实验收状态；待 PR 合入与新真实路径证据分别核验。

### 日志字段、生成机制与可核验验收清单（2026-10-01，仅文档）

本清单细化既有 `DEV-DIAG-008/015/016/020/021` 与 `DEV-TRACK-001`，不新增顶层 ID，不改变它们的状态。用户已授权完善日志信息及思考 schema／生成机制；**以下是待实施设计和验收要求，文档完成不表示修复、真实重跑、模型调用、发布或正式验收完成。** 历史事实以[最新复跑报告](reports/20261001-dev-full-180s-fresh-rerun.zh.md)为准；未观测的旧数据不得补写为事实。

#### 当前代码基线与调整位置

独立核对 PR #207 编辑前 head `1a7b4a54df22f836c09cf30238642d22cc62d7a8`（报告运行基线为 `dev@7e534bb6eaf2a414def5bbd99167d6898a07b5b5`）。[schema](../schemas/sermon-accounting-log-contract-v1.schema.json) 已有 `dependsOn/blockedBy/clockDomainId`、monotonic、`usageStatus/missingReasons`、`segment_reviewed` 与 RQC evidence；[validator](../packages/production/src/tongxing_production/observability/log_contract.py) 已校验单调区间、状态和重放身份；[accounting](../packages/production/src/tongxing_production/observability/accounting.py) 的 `stage` 已接受依赖并返回 span ID，区分 inline dispatch 观测与资源队列。不能把这些能力描述成尚不存在；旧[日志合同](workflow-accounting-log-contract.zh.md)的待实现措辞属于其冻结时点，不作为当前源码缺失证明。

| 归属 | 当前可核对行为 | 待调整的生成／消费机制 |
|---|---|---|
| `008`、`DEV-TRACK-001` | `stage` 返回 span；schema 合法不证明 fresh 必需前驱已接通；报告明确实际 transcription/source_model 叶缺边、alignment 指容器 | producer 返回 typed completion leaf handle（绑定 run/workUnit/attempt/span、真实终态及 artifact）；下游显式消费实际 provider 完成叶，容器仅表示包含关系。语义 validator 按冻结 fresh recipe 检查必需前驱、可达性和输入收据；必需前驱不得以 schema 合法的 `[]` 通过。`blockedBy` 必须对应真实阻断证据 |
| `015`、`008` | [profile `_build`](../packages/production/src/tongxing_production/observability/profile.py) 将 `stage_finished.completedAt` 设为 `recordedAt`；`stage` 的 monotonic end 在最终写入之前采集 | 复核延迟写入／收尾语义：在事实发生处冻结 occurredAt/end，再记录 recordedAt，导出另记 snapshot/export time。这是待验证的延迟风险，未据源码断言本轮延迟根因；不把 cutoff 或投递时刻替换原事件时间。缺测原因由观测来源提供，禁止仅因 parent/decision 为空就猜 `not_applicable` |
| `016`、`021` | 当前失败报告有整体 runtime 比较，Agent 缺比较操作数及接纳关系 | 在比较／receipt acceptance 处生成版本化 `identity_comparison` 结构，按稳定依赖兼容、冻结 producer、执行 provenance 分类别；consumer 验证安全字段、hash 语义、证据引用及拒绝原因，不能仅增加通用 error 文案 |
| `DEV-TRACK-001`、`021` | `_build` 对 `api_attempt*` 固定 `provider=openai` 和 OpenAI usage semantics；accounting 已区分 requested/actual model、usage 与 estimated cost | 固定值只可用于确实调用 OpenAI 的 adapter；其他远程／本地 adapter 必须传入实际观测 provider/model/config 和用量来源。SDK aggregate 与 direct response 保持显式覆盖关系，不能双加；缺实际 model 不用 requestedModel 冒充 |
| `008/020/021`、`DEV-TRACK-001` | [outbox](../packages/production/src/tongxing_production/observability/outbox.py) 已冻结事件、append/fsync、同 eventId pending replay；profile 已防止同 run 静默降级 | 协调 schema/profile/writer/validator/replay/report/trace/export/Agent 白名单及公共状态投影。保持同 eventId、原始时间和原事实，重复投递由等价去重处理，冲突隔离；日志修复／重放不得重新调用模型或改变原账本 |

#### 字段合同：每个事实都能追溯来源

下列为新增版本的拟定字段／语义清单，映射现有字段时沿用名称；新增名须经版本化 schema 定义，不声称当前 writer 已输出。

| 归属 | 必需字段与绑定 | 缺测／安全约束 |
|---|---|---|
| `008`、`DEV-TRACK-001` | runId、stage、segmentId/targetLocale、workUnitId、attemptId/attemptNumber、traceId/spanId、typed completion handle、dependsOn/blockedBy；executorType 与实际 executor identity（producer/code/config/runtime/checkpoint hash 及不含私密名称的 host/clock opaque ID） | 真正无前驱／不适用与未知分别表达；executor 分类不能替代实际身份。依赖绑定实际 provider 叶、输入 artifact 与终态，不能从父容器或时间相邻推断 |
| `015`、`008` | observed enqueue/start/end（queuedAt/startedAt/completedAt 或版本化别名）、occurredAt、recordedAt、export snapshot time、clockDomainId、monotonic start/end/duration；跨 host clock relation 的测量方法、偏差／不确定度、有效区间和证据引用 | resource queue 与 provider queue 各自有观测起止／来源；inline dispatch 不冒充二者。缺失为 null/unknown + reason；无可信跨域关系不能相减。criticalPath/ETA 仅在真实完整依赖、时钟／资源／工作量证据支持时计算；只报已知局部及缺口 |
| `016`、`021` | identity_comparison：安全 field enum、category、expected/observed hash、hash 算法／规范化版本、match semantics、match result、rejectionReason、evidence refs、receipt hash/acceptance relation、原事件时间 | 三类身份分别判定，合法 producer/host 变化不豁免依赖健康和冻结 producer 校验；缺操作数不得猜根因。公开／Agent 包只发白名单安全 hash/opaque ID；禁止私人 host 名称、路径、key、原文、原始响应和任意异常字段 |
| `DEV-TRACK-001`、`021` | actual provider/model/config identity、logicalCall/modelCall/response/billing identity、input/output/cache tokens、usage source/scope/status、SDK coverage；estimated/reserved/actual/billed 独立值和来源、currency、pricingVersion／生效时间 | 缺测分别 null + reason；reserve 不等于 actual/billed，returned 不等于有 usage；缓存旧消耗与本轮新消耗分开。unknown request reconciliation 绑定原 intent/attempt、幂等键、查询／结算 evidence；无证据不重发、不退款、不双收费、不以估价补账单 |
| `020`、`DEV-TRACK-001` | input/artifact hash、revisionId/parentRevisionId 与返工来源；execution result、reviewVerdict/reason/requiredChecks、plugin/admission 独立；local rework/cache reuse 引用被复用产物／原响应及本次验证 | machine/human/delivery/publication 资格独立绑定同 run/version/artifact；succeeded + needs_rework 合法且不能投影为机器通过。原 revision、失败、用量和历史批准不可覆盖；新 hash 仅失效其受影响下游 |

#### 验收矩阵与交付证据

每个用例交付冻结输入／recipe／实现 SHA、原事件及 receipt hash、validator/replay/export/public/Agent 输出与判定；真实路径证据和 synthetic fixture 分列。以下仍待实现与执行，mock 验证不能充当真机、生产、真人听审或现场验收。

| 归属／用例 | 可验证的通过条件与负例 |
|---|---|
| `016/021`：合法 MFA 变化与篡改 | 新执行 host 变化、当前冻结 adapter 更新在稳定依赖兼容及逐文件健康通过后按各自规则接纳；fresh/cache 两路径均验。改变依赖 hash、非冻结 producer、篡改／过期 receipt、错 run/input、缺比较证据必须拒绝或明确 unknown；安全包可说明实际比较类别、hash 及 receipt 接纳／拒绝关系，不泄漏名称或原内容 |
| `008`：fresh Source 实际叶因果 | 新 ASR→source_model→alignment 的 typed 实际完成叶及必要输入可重建；测试漏边、空 `[]`、container 替代、错 attempt、跨 run、冲突终态均不得通过完整图。报告/OTLP 保持因果一致；CP 仍缺时钟／队列证据时保持 partial，闭合 spans 不能提升为完整 ETA |
| `020`、`DEV-TRACK-001`：中文 g12 返工历史 | 用本轮 fresh-g012 的 execution succeeded + needs_rework/meaning_addition→新 revision Astra→Sol pass→plugin/admission 链验证；旧 revision/请求/失败仍可查询，新产物绑定 requiredChecks，其他组有效 cache/local reuse 不重付。机器通过、人工 pending、delivery blocked、HTTP verified 分别保留 |
| `015/008`：延迟与缺测 | 延迟 writer/outbox replay 保持原 occurredAt/end 和 eventId；recordedAt/export cutoff 独立。无 usage、cache token 缺失、SDK coverage 未知、clock relation 缺失／失效、resource/provider queue 缺测分别产生 null + 正确 reason，无假零、无猜 not_applicable、无负时长或虚假 CP/ETA |
| `DEV-TRACK-001`：未知请求与成本 | dispatch 后未知结果、返回后落盘失败、重复 response、相同 eventId 重投、冲突 receipt、跨 provider scope 用例保持保守 reserve 和 reconciliation；日志 repair/replay 为 0 新模型请求，等价响应只计一次，actual/billed 缺证据仍未知，原账本字节不被改写 |
| `020/021`：消费者安全负例 | 同 run/version 的整体 incomplete 与音轨 ready/HTTP 成功/人工 pending 独立展示；stale snapshot、cross-run/version/artifact、越权资格、白名单外字段、private host/path/key/raw content 注入必须拒绝／隔离，不进入公共或 Agent 包。Agent 缺证据返回 needs_more_evidence，不取得修复、重试、人审或发布权限 |

#### DAG 的三种证据与调度验收（既有 `008/017`、`DEV-SPD-002/006`）

**observed graph** 是实际日志／receipt 重建的发生关系；**executable plan** 是冻结 recipe 的任务、依赖、join、权限及恢复规则；**real scheduler behavior** 是真实引擎派发、阻断、恢复和持久化的执行证据。非空图、schema-valid 或导出成功不能互相证明这三者。最新复跑依赖私有 driver 与实际 dependency/delivery 检查，直接阻断是 MFA identity guard；不把它描述为统一 DAG scheduler 已接管端到端，也不把 mock／旧 Prefect CI 结果归于这次运行。

`008` 须把 transcription/source_model 的实际 provider completion leaf，以及 alignment→实际 source_model leaf 接通，handle 必须绑定 artifact/attempt/run/version；容器关系及时间相邻不算依赖。`017` 的规范入口应验证 executable plan 与 observed graph 一致；真实 Prefect engine／scheduler takeover 沿既有 `DEV-SPD-006` 的 Prefect 接线单独留证，不因入口可运行便宣布引擎验收。

验收除完整因果图外，必须覆盖：上游 incomplete/failed 阻断其下游；正确的同版本 join 不提前 ready；局部修订仅恢复受影响 descendants，已成功单元有效 cache 不重付；unknown outcome 在 retry 前先 reconciliation；真实跨进程传递依赖身份与产物绑定，错 run/attempt/version 或漏边必须拒绝。记录实际引擎／版本、冻结计划、各派发与终态收据、重启／join／恢复证据及新增 provider 请求数。缺边、跨域 clock、resource/provider queue 未观测时，图／CP 保持 partial，完整 CP/ETA 为 unknown/null + reason。fixture 只能验证合同，真实 scheduler、物理设备及生产资格分别要求独立真实证据；本次不执行这些验收。

#### 隔离 mock TTS worker 流程控制验收（既有 `008/015/017`、`DEV-TRACK-001`）

用户要求下一次先用 mock 配音结果验证 log／DAG 流程控制；本次只记录计划，不执行或实现。保留真实 orchestrator、请求提交、状态机、日志 writer/outbox、DAG 和 gates，只以同一 worker 合同替换 TTS worker。必须真实发送 mock 请求并观察 mock received→queued→running→artifact returned／失败事件及对应 receipt，不能直接把 stage 标成功或只生成 mock summary。

待开发：受控 opt-in mock adapter、固定有效 WAV fixture（绑定 hash、实际 duration、输入／revision 和返回 receipt）、mock lifecycle 注入点与故障矩阵、隔离入口及各消费者校验。使用独立 synthetic identity、测试目录和 artifact namespace；`evidenceMode=synthetic` 端到端传播至完成叶、report/trace/public test projection，不能混入真实生产 run 或正式 human pass。fixture 的 duration 是媒体长度，模拟等待时间另列，不作为实际推理时长。0 provider／GPU 调用、0 production writes；provider tokens/cost 为 null + `not_applicable`（明确 mock 无 provider），mock 实际进程／排队耗时仍照实观测，不伪造 provider queue 或费用。

验收交付实际请求／收据／outbox／重建 DAG 和 gates 输出，分别覆盖：成功；timeout/outcome_unknown 且 reconciliation 在任何 retry 前；worker failure；产物缺失、无效 WAV、hash mismatch；replay duplicate 与冲突 receipt；restart/outbox pending replay；上游 failed/incomplete 阻断；正确 join；局部 resume 仅派发受影响单元且不重复 dispatch 已成功单元；typed completion leaf 绑定实际 mock worker 完成、artifact/attempt/run/version，漏边或 container 替代仍拒绝。对同 eventId 重投／replay 的幂等去重和冲突隔离逐项核验，原事件时间不变，日志修复不重发工作。超时仅表示控制器观察到超时，不能猜 worker 未执行；未知结果维持保守状态直到真实 mock receipt 对账。

分别报告实际提交／控制器／mock worker／日志耗时与人为模拟等待；本测试只能证明隔离 synthetic 路径的流程合同，不证明真实 TTS 质量、推理性能、Spark 部署、正式音频、人审、设备或生产资格。真实 TTS／scheduler 验收仍按原 ID 单独执行；mock 通过不关闭相关真实验收项。

#### 下一轮 Spark 优先／MacBook fallback 全程往返与 batch 验收（既有 `018`、`008/015/017`）

本项是用户新授权的**独立下一轮测试设计，仅文档，尚未运行**；在前述 mock TTS 控制测试之外，验证 submit→Spark receive/execute→日志与产物 bytes/hash 返回的完整链。CPU smoke 成功只说明其对应 CPU 合同，不证明 speech runtime、checkpoint、GPU 或正式配音就绪；不扩张 write gate、模型、人工或发布授权。

代码路由核对基线为 `6a71ba14f411d9e599957aaee70fb33ecc43795a`：legacy TTS [spark_transport.dispatch](../experiments/sermon-dubbing-poc/spark_transport.py) 与 [run_weekly_dubbing](../experiments/sermon-dubbing-poc/run_weekly_dubbing.py) 使用 `SERMON_SPARK_BRIDGE` 默认 Mac mini 二段 SSH/SCP；[spark_speech.remote_command](../experiments/sermon-dubbing-poc/spark_speech.py) 的 ASR/aligner 同样默认经 mini，显式空 bridge 才直连 Spark。[mfa_spark](../packages/production/src/tongxing_production/source/mfa_spark.py) 默认 relay/proxy_jump 为空，支持直接 SSH、显式 relay 或 `-J`，relay 与 ProxyJump 互斥。relay 在 mini 使用第二段 SSH 凭据，ProxyJump 仅转发连接；mini transport 不等于 Hub 全局队列或统一 scheduler 已调度业务；最新 canonical diagnostic 仍为报告记录的本地 Mac 路径。canonical producer 仍需显式跨机 dispatch，见[计算策略](local-production-compute-policy.zh.md)。云端任务→mini→Spark 与 MacBook→mini→Spark 是不同入口；本次仅在当前任务只读源码，没有读取 MacBook runtime/env/SSH 配置或执行远端探针，**MacBook 实际路由仍 waiting_evidence**。下一轮必须记录调用端身份、选择路径与安全路由收据；不将源码默认值冒充其实际配置，也不公开私人 host/address/path/key。

待实现／验收的边界：

- 同一冻结输入下记录 requested/selected/actual executor、route reason、jobId、idempotency key、run/workUnit/attempt、profile hash，以及实际 transport/worker/runtime/checkpoint/code 身份和 completion leaf；Spark 接收、排队、执行、返回与本地接纳分别有真实收据，核对实际返回 artifact bytes/hash，不以 SSH exit 0 或摘要代替产物验收。
- 单独测 load、inference、save/validate、transfer/return、wait/queue 的实际 stage timing 和时钟证据；缺资源/provider queue 或跨 host clock relation 保持 null + reason，不把 SSH wall 当 GPU inference，也不把 mock simulated time 当真实性能。
- batch 请求绑定有序 unit list、请求与实际 batch size、每单元 input/output hash、revision/attempt、状态与返回 receipt；正确 fan-out/join。部分失败只重试已确认失败且获授权的单元，已成功单元复用真实结果不重复 dispatch/收费。duplicate、conflict、missing/invalid/hash-mismatch artifact、重启／outbox replay、过期或 cross-run identity 必须分项验收。
- dispatch 后 timeout/disconnect/outcome_unknown 先与原 job/intent/idempotency 对账，取得终态／产物证据前不得 fallback 或 reinference；仅确认基础设施／运行故障才可按计算策略进入已配置 MacBook fallback。内容／审核／输入／身份失败不切机；fallback 保持输入与声音授权，新的 executor/profile/精度有新 execution identity 和独立产物，不能拼接 CUDA/MPS 成同一正式 render。两端不可用则保留证据停止。
- mock batch 验控制／状态／日志／DAG，0真实模型调用；真实模型 batch 性能需另获授权、独立运行和真实 GPU/产物／质量证据，分别记录 TTS batch 与 back-ASR batch、实际样本、冷／热加载、并发、缓存及逐单元结果。已有 batching 源码／fixture 不等于本轮 Spark speech performance 或 canonical takeover 通过。

用户报告“三分钟视频 TTS 约55分钟”目前为**未经核验的用户测量描述**；只有假定相同配置和线性扩展，才可粗算一小时视频约 `55 × (60/3) = 1100` 分钟，即18小时20分钟。它不是实测容量、吞吐承诺或 ETA，不能与既有组件 A/B 样本直接混算。下一轮须绑定实际 source/audio duration、语言与单元数量、配置、batch、executor、冷／热模型加载、失败／重试／等待、阶段 wall/monotonic 和产物证据，分别报首轮／局部恢复／累计耗时后才能讨论容量与优化。

交付分别列 mock batch、真实 remote roundtrip、真实模型 batch、fallback 和真实 scheduler 的实现 SHA／测试结果／收据／未测项；某一通过不提升其余资格。原 `018` 与 `007`、`DEV-TRACK-001` 等状态不变，本次不实现、不跑模型／远端任务、不部署。

##### 2026-10-02：统一日志已合入，Stage2 真实 preload／batch 仍被前置条件阻塞

统一日志 [PR #213](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/213) 已正常合入 Dev，merge SHA `8a645e9f2572baaf98e22aaf0efc149be60e9958`。Stage1 已将该 merged source 构建的日志 release `9741a72b544567d0` 安装到 Mac mini／Spark；Hub 实际 source 为 `10392408e046e9daa5aad8a44375b3b6f0201efd`，Spark 为 `d455e4e39dd966140ebd92dffcac89f8a33bde5c`。这些 stack merge／部署结果不等于全部源码已进入各仓库 main，也不证明语音性能。已完成 Hub 278 项测试及 Spark 原部署 venv 的 199 项 CPU 测试；真实 GPU trial 为 0，未在线演练回滚。云端 `016/008` 与 mock DAG 工作保持独立。

2026-10-02 13:44 UTC 的只读核验：Hub 健康，outstanding=0、running=null、queue=0，Spark 可用内存约39.45 GiB、GPU utilization=0，既有三个 resident compute PID 保持。`cpu_smoke.available=true`、`tts_experiment.available=false`；guardian／controller／native proxy service 和 socket 均未安装、未启用。全局写入保持关闭，CPU gate 不扩张。

已冻结源窗0..180秒的41个完整语音单元／1171字符，末单元上下文显式延长至182.600006秒；本地私有样本 byte SHA `cbeae5eb16228ea264606d152a241bbb2a93d63df87f1b9fec99108b596c9b68`，selection SHA `e23ca743106e4c291f43563221f94fc42549e9053d113db351b56be69a34f9d4`。原7份输入的完整 byte hash 均匹配；checkpoint 13文件／4,520,218,514 bytes、venv site 4,924文件／166,214,042 bytes 已完整只读核验。样本正文、模型及私人 runtime 清单不进入 Git 或统一日志。

**真实输入与控制边界尚有代码阻塞，先修复并重新审查／CI，不能据已有 CPU PASS 请求启用：**

- 真实 sourceUnitIds 是字符串（例如 `0-u001`），而已部署 `tts_experiment_contract.validate_sample` 只接受非负整数。保持原 source identity 和 selection hash 的样本被实际验证器拒绝（`source unit identity required`）。需要版本化合同修复及真实形状的脱敏 fixture；不得改写原 ID、伪造 selection hash 或更换未授权样本来通过。
- guardian 的 `InstalledVerifier.job` 调用 `admitted_bundle`，后者会以 guardian 身份查询 admission live window；`GuardianDispatch.get_lease` 的 admission allowlist 仅接受 Spark API／agent cgroup。CPU 边界复现证实 guardian 被拒绝，Docker launch 前无法通过。需要分离私有 bundle 校验与 guardian 自有 ledger／epoch／lease 验证，保留 API／worker 的真实 peer 检查；不能简单放宽公共 admission 身份。已有测试 mock 掉了该调用，因此199 CPU PASS 未覆盖此启动边界。
- kernel/systemd 具备 namespace 编译支持，但 `apparmor_restrict_unprivileged_userns=1` 且既有 journal 有 namespace capability 拒绝。实际 llama 仍 `PrivateNetwork=no`；未创建 namespace 或 transient unit，未证明 user-systemd `PrivateNetwork`／`JoinsNamespaceOf` 可用。先准备独立 CPU 可行性探针和精确隔离方案，再单独授权执行；不得禁用全局 AppArmor 或扩大持续访问来绕过。

固定离线镜像已存在；镜像与宿主解释器均为 Python3.12.3。venv 的宿主 `bin/python` 链接失效，但设计使用镜像解释器＋venv site overlay，不能仅凭该链接宣布 runtime 不可用或修改 live venv。依赖 metadata 核对不等于 CUDA／模型 ABI／实际加载通过。

后续审批包仍需具体冻结：四生产者 source/hooks 与只读 SDK mounts、实际 container/PID identity、namespace drop-in、三项新常驻 service＋一项 socket、matching flags／manifest／UTC expiry、必要维护重启及可能 container recreate／模型重载、private settings 和 source locks、故障影响与回滚。保持 Hub3456／Spark7070／ImageLab7862／Comfy8188；native guarded ingress 仍宿主loopback8000，backend18000只在私有 namespace，不新增宿主18000入口。准入窗口最多2小时；unknown cleanup 会继续保持 intake hold，不能承诺到时自动恢复生产。

首轮矩阵保持 cold batch1/2/4各3次（9个新进程）＋warm三个 session 的顺序124／241／412（每session加载一次，共9个trial），合计18trial／12顺序session；冻结bf16、sdpa、temperature0.7、repetition_penalty1.05、max_new_tokens768、seed42+offset，关闭输出缓存和 dummy warmup。先验证 preload／batch 参数，不训练 checkpoint。没有正式 warm/preload 公共 API；唯一 task 参数是 manifest SHA，batch 由冻结矩阵确定，runtime 按 batch 切单元后将文本列表真正传给模型。

job.v1 仍只返回 artifact manifest，没有音频字节 HTTP endpoint。必须先实现并 CPU 验证固定 job／attempt／session／trial 的有界产物 collector：真实终态、owned CID 退出证据、41单元逐trial的 WAV bytes／SHA／大小／24kHz mono PCM16／frame count／重复缺失与路径逃逸拒绝、传输后本地重新验收及 unified-log receipt。SSH/SCP 仅能作为受控内部字节回传，不能作为绕过 admission 的 inference dispatch。独立截断／完整性／试听验收仍待执行；CPU smoke／健康检查／非空 WAV 均不能提升为 speech 或 release acceptance。MacBook 平台访问仍未开放，不宣称该客户端已贯通。

##### 2026-10-02 14:26 UTC：代码阻塞关闭，部署／真实语音验收仍待前置条件

以上13:44观察保留为历史。backlog [PR #219](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/219) 已正常合入 Dev（`c4035e05dfaeffe58e80a964437c8cb73c93b2f3`）；Spark [PR #11](https://github.com/JonathanJing/spark-agent/pull/11) 的 exact head `10f01cdc87765393ba76d00fdf0e7a78a6aa5727` 通过独立复审及全部 CI，正常 merge SHA `abf9531287ace338711b76261a1fdbaf7491ff64`，目标为既有 `codex/bounded-tts-on-cpu-candidate` stack branch，不能写成已入 main 或已部署。

- **源码合同修复完成：** manifest／sample v2 保留 opaque sourceUnitIds 原身份、顺序及 selection hash；41单元真实私有样本已通过新验证器，没有强制转整数。guardian 使用严格私有 bundle 验证及自身当前 ledger／lease／epoch／digest／expiry 绑定；外部 API／worker 的 live peer admission 不放宽。
- **collector 代码／CPU 验收完成：** 默认关闭、operator 内部入口，读取固定 shared Job DB；只有 exact succeeded job／attempt1 和12个已完成、退出已确认的 owned session 才可导出。固定819个注册文件含738个 WAV，双端核验 artifact ID／job／hash／大小、完整24kHz mono PCM16帧、矩阵／单元身份和文件／总字节上限；拒绝未知状态、链接、越界、重复、缺失和覆盖。接收端最终原子发布字节收据，传输／校验失败不触发 inference retry；原执行日志保留，独立接收观察经冻结统一日志 bridge 验证。没有新增 HTTP／MCP binary endpoint。
- **验证边界：** exact-head CI 为226项 CPU＋2项 schema；Mac mini 测试 venv 与 Spark 既有 Python3.12.3 venv 均228项通过、无跳过。Spark 测试源码仅放隔离 `/tmp`，无线上 release／状态／配置变更。历史 profiles、Stage1 基线、generation／checkpoint／resource policy 和新增 source locks 检查通过。完整往返使用 synthetic PCM，不能当作真实模型 ABI、音频内容、截断或性能验收。

**仍阻塞启用：**三项常驻 service＋socket、native隔离／producer hooks／mounts 的具体部署包及必要维护影响；matching source／manifest／caller context／真实 CID／PID／UTC 窗口；线上 `/proc` 身份证明所需的最小权限方案；MacBook 的授权接入和完整 artifact transport。全局 writes 关闭、CPU gate 和 TTS unavailable 保持。真实 GPU trial仍0，正式 speech／release acceptance不提升；collector收据继续 `speech_acceptance=not_evaluated`、`release_eligible=false`。user-systemd `PrivateNetwork` 已证明会在缺权限时退回宿主网络。同一已有镜像的 `docker run --network=none` 得到了不同网络命名空间、无外部网卡且无路由，详见[2026-10-02 namespace 探针](reports/20261002-stage2-namespace-probe.zh.md)。当前账号不能无密码 sudo，故不能安装 system unit 或迁移宿主 llama。checkpoint 的 13 文件与授权权重／config 哈希已于同日重核；venv site 文件数已与 13:44 清单不同，样本 JSON 本次未重新定位。启用对象、影响和回退见[启用包](reports/20261002-stage2-activation-packet.zh.md)。第一份准入必须是另一份单 trial manifest；提交本段的 18-trial SHA 会跑完整个矩阵，不能当作先做一个 trial 的闸门。不得为此关闭 AppArmor 或改用 legacy SSH 启动 18-trial 矩阵。云端016／008与mock DAG保持独立，本项及完整 `DEV-SPD-006` 不关闭。

#### 云端／MacBook 共用 Mac mini 接口与稳定性（既有 `018/017`、`DEV-SPD-006`）

用户要求两类客户端都经同一 Mac mini 接口，并考虑稳定性与后续通用性。**这是目标设计和待实现验收，不是现有部署事实。** 以用户指定的既有外部 Hub/job contract 为接入与调度合同承载；本仓库尚未提供该统一接入的 contract 名称／版本及 speech 映射证据，标为 waiting_evidence，实施前须冻结其版本／支持任务类型及 adapter 映射，复用本项目 durable job/receipt 机制；不新建第二条绕过鉴权、队列、日志或门禁的客户端 speech launch 接口。云端与 MacBook 都提交任务、按 jobId 查询／对账并取结果，SSH 仅作为内部 transport；legacy direct/relay 客户端在迁移时保留独立版本边界，不能声称已切换。

统一语义／schema／auth／log／DAG 合同须覆盖 submit、jobId/idempotency、status/events、artifact bytes/hash、requested/selected/actual executor 与 route reason、run/workUnit/attempt/profile 身份、授权 task allowlist、durable queue/state、receipt acceptance、reconcile/replay duplicate/conflict。可以有不同传输，但两端消费同一版本及状态机，不能一端只看 SSH exit、另一端只看 HTTP success；客户端身份及任务／结果读取隔离，未知 job、越权任务／artifact、stale/cross-client/cross-run 访问拒绝。新任务类型以版本化 adapter 和能力声明接入，不通过任意 shell／环境透传扩大权限。

SSH／Tailscale 可作为受授权的传输／网络路径，本身不提供 scheduler 语义。云端与 MacBook 均使用同一固定、受限的 submit/status/log/artifact client，任务持久化及按 jobId 对账不依赖 SSH 会话存活；断开会话不能当作取消、失败或允许重新派发的证明。实际选路和连接证据单独记录；本次不安装／启用 SSH 或 Tailscale、不新增端口／凭据、不修改网络或安全设置。实际 MacBook 配置核验须使用受支持且已授权的只读路径；平台任务权限未开放时，不通过替代 SSH／Tailscale 绕过限制。

稳定性验收分客户端云端／MacBook 断线、mini 重启、Spark 断线／重启，要求提交 intent/job 状态持久化、按原 jobId 恢复观察与对账、未决结果不重复执行、不自动 fallback/reinference；已返回产物仍核验 bytes/hash，outbox/replay 等价去重、冲突隔离，部分 batch 只恢复确实受影响单元，成功单元不重复派发。记录真实服务版本、授权路径、重启窗口、queue/state/worker receipts 与新增请求数；mock 故障测试和真实服务恢复测试分别列证，不把进程存活当业务继续成功。

现有云端→mini 任务 delegation 不证明云端可直接到达 Hub 网络 API。两类客户端的实际接入各需独立验证**获授权的网络路径**、认证／task scope 与结果读取；本次文档工作不创建凭据、不开放端口、不改变网络／安全配置，也不实际核验 MacBook 路径。CPU smoke 通过不证明 speech production 就绪，统一接口不得放宽声音授权、review/human/delivery/publication gates。下一步先实施同合同 adapter／客户端与稳定性验证，再在独立授权下验真实模型；本次仅写 backlog，实际路由核验在文档完成之后单独进行。

#### 下一轮主验收：真实 DAG 执行器与状态机完整监管（既有 `008/017/018`、`DEV-SPD-006`）

用户指定下一轮重点验证 DAG 对整个 pipeline 的监管。**本节为可执行验收计划与实现缺口清单，尚未实现或执行。** 最新报告的私有 driver／dependency checks 不证明真实 DAG engine 已接管。优先先用隔离 mock TTS 验控制面；实际 DAG executor、状态机、durable jobs、日志与 gates 保持真实，mock compute 使用独立 synthetic identity/目录，不能被标为 production passed；随后独立授权的真实计算另验 runtime／性能／质量。

主通过条件：同一冻结 run 的 submit→冻结 inputs/config/budget→按依赖派发→queued/running/outcome_unknown→artifact bytes/hash/revision 返回与接纳→review/gate→join/final state 全链均由真实 DAG executor 和状态机监管，可按 job/workUnit/attempt/span 追溯，而非入口脚本顺序调用后补图。机器审核、人工、delivery、publication 资格独立绑定，不因 mock 成功或引擎终态提升。

1. **实施准备与预检**：绑定真实 executor/engine 与 schema/profile 实现 SHA、冻结 plan/recipe、任务 allowlist、预算／授权、输入和缓存身份、恢复策略及独立 synthetic namespace。拒绝缺必需边、非法依赖／跨 run、未授权 dispatch；真实 engine 接管尚未就绪即报告 blocked，不能用 fixture 代替。
2. **正常链**：通过固定受限 client 实际 submit，记录 durable intent/jobId/idempotency；逐步观察 dependency-ready、实际 queue/start/end、typed completion leaf、artifact bytes/hash/revision 接纳与 review/gate 判定。正确 fan-out/join 只在全部必需前驱及门禁有效时完成；最终状态与原事件、账本、报告和安全投影一致，缺 clock/queue/edge 的 CP/ETA 仍 partial/unknown。
3. **失败与恢复矩阵**：上游 failed/incomplete 阻断实际下游；timeout/outcome_unknown 先按原 job/intent 对账，未确认前不重试／fallback；部分修订只恢复受影响 descendants，成功单元不重新 dispatch/收费。重复 idempotency 等价接纳、冲突拒绝；missing/corrupt/hash-mismatch artifact 不入门禁；真实 completion leaf 与 artifact/attempt/run/version 错绑拒绝。批次部分失败只恢复确认失败单元，不重跑成功部分。
4. **持久化与连接故障**：断开云端／MacBook client、重启 mini 服务／worker、断开／重启 Spark，重连后按原 jobId 恢复事件和结果观察；durable intent/state/outbox 与 reconciliation 确保未知工作不重复派发、重复事件不双记。会话断开不是取消或失败证据，工作是否继续以真实收据为准。
5. **交付与裁决**：交付冻结 plan、实现 SHA／engine version、实际各阶段收据、故障注入点／恢复窗口、完整依赖／状态轨迹、artifact 核验、join/gate/final 投影、新增请求和重复 dispatch 数、缺测清单。分别裁决 real control plane + mock compute、真实 remote roundtrip、真实模型、scheduler 接管及正式资格；任一必需监管环节缺证据，则本主验收未通过，不按 span 闭合或“图非空”补通过。

实现缺口须沿原 ID 回写：`008` producer typed completion leaf 与 recipe 必需边的语义验证；`017` 规范入口／冻结计划到真实 engine 的绑定、durable 状态／恢复和全消费者一致性；`018` 同合同 mini 接入／Spark worker、结果 bytes/hash 返回、batch partial recovery、未知对账与受限 fallback；`DEV-SPD-006` 真实 scheduler adapter、依赖驱动 dispatch／joins 与重启证据。现有 schema、outbox、账本／job primitives 可复用，不表示上述端到端接线已有；不得再建第二条顶层 backlog 或用日志修复重新推理。

**2026-10-02 云端实施进展**：PR #210 已通过独立复核及 exact-head CI 后合入 dev（`84e9d71`），补齐 `016/008` 的 MFA 分项身份比较、实际 Source completion leaves 与下游重新核验；旧真实重跑失败记录仍保留。`017/DEV-SPD-006` 的 durable mock worker / canonical log / real Prefect continuation 接线已进入实现与分项验收，详见[云端生命周期记录](reports/20261002-cloud-mock-dag-lifecycle.zh.md)。新增 controller crash-window 回归编写遇到工具安全筛查阻断，保留为明确覆盖缺口；不得据普通组件通过关闭完整引擎、Fresh takeover、真实计算或正式资格。
- 后续独立 review / CI 揭示 generic completion 接受 synthetic v2，以及 active worker terminal receipt publication 的普通读序竞争；前者修为显式 v1/v2 入口，后者先看 physical job active 状态，保留全部严格检查与原期限。PR #217/#218 修正 head 重新验收前继续 hold；旧绿色结果不替代新验收。详见生命周期记录的后续修复节。
- mock v1 的已验证准入暂限 2 units；39/128-unit 实际规模验收继续 open。schema snapshot 优化不能消除全量 ledger 扫描的 O(N²) 累计成本；后续须验证完整字节/冲突/序号不减弱的有界或增量校验，不能把 admission 上限或更长 timeout 当成性能通过。
- `017 / DEV-SPD-006` 的下一小批性能修复保留全部 write-time 字节核验：将 exact event/schema/version success cache 改为原 16 MiB payload ceiling + 8,192-entry 双上界，修正 39-job 日志 working set 未满 byte budget 却在 2,048 entries 抖动的问题。原 full-union authority、record/hash/scope/conflict/sequence 和 cap 2 均不变；pure reconciliation index 单独评估未见足够收益，不随本修复合入。配对字节、内存边界、负例与 timing 证据见[保留完整性保证的 cache 修复](reports/20261002-preserved-log-cache-scaling.zh.md)。这项 CPU 修复、PR #217/#218 已合并、完整 39/128-job 资格三者分别记录，规模 P1 不关闭。
- 单一 Fresh→strict text→mock audio→readonly final 的实现与验证合同见 [2026-10-02 Fresh full-DAG](reports/20261002-fresh-full-dag.zh.md)。本地测量 `5048daa` 的真实 Prefect 3/3（六次 invocation / 114 tasks）已通过；保留 two-unit 实验资格、layer-map 与原 canonical 日志。该测量当时的 GitHub exact-head CI 及 PR #217 合并门另计。PR #217/#224 随后已合入 dev，`58b46767` 本机回执见[合并回执](reports/20261002-merged-dev-mock-dag-receipt.zh.md)。39/128-unit 规模与被阻断的 controller 故障窗口仍 open。
- 后续有界 Source-engine 切片见 [2026-10-02 Fresh Source 六任务接管](reports/20261002-fresh-source-engine.zh.md)：五个 Source stages + locale.freeze 的固定 recipe / typed prefix / canonical stream；不得与 source.existing continuation 相加宣称完整 fresh 全流程接管，真实 SDK 以精确 PR head 验收为准。

- **2026-10-02 合并后 dev 本机失败实测**（`8c64502404f9ae7110ee49aa990bcaeb2f8cd24d`）：正常SDK场景60.804秒后失败，Source/text完成、2个submit intent均unknown、0 job/0 TTS WAV，后续重放/重试/timeout未运行。macOS framework Python自动注入`__CF_USER_TEXT_ENCODING`与mock worker环境白名单冲突已由无任务探针复现；原launcher退出详情未留存，须补脱敏失败诊断而不放宽unknown重派。206条账本事件一致，但logs inspector仍报no_detected_error，须区分完整性与业务未决状态；证据副本未覆盖全部兄弟目录输入，不能标为完整恢复包。mini的实时job.v1能力表无mock TTS task，真实tts_experiment不可用，018跨机adapter/byte回收仍未接通，不以cpu_smoke替代。修复、独立部署权限与重新验收继续开放，详见[实验报告](reports/20261002-experiment1-merged-dev-result.zh.md)。
- **2026-10-02 本机修复候选已验证**（`ab98774b4674d44a976d0e3999120e4ee8d2062a`）：收窄兼容macOS解释器注入字段、增加脱敏launcher错误、修正unknown/blocked日志诊断，并归档7份固定fixture输入。21项定向+37项集成通过；真实SDK三场景（6次invocation / 114 tasks）通过，正常重复无派发、确认失败仅重试1单元、timeout沿原job对账且无派发。独立审计7份WAV（6成功+1预设失败）、typed handles与1001个文件SHA均通过。原失败证据保留；该候选不能代替合并后 SHA。018跨机实现与部署按用户本轮范围推迟，规模及crash-window缺口不关闭。详见[修复报告](reports/20261002-macos-mock-worker-local-fix.zh.md)。
- **2026-10-02 合并后 dev 本机复测已记录**（`58b46767aea3cfad04fd89c75a27f490369d2045`，tree `77df394cc0f43a994fd231db3fb34e43d9534b09`）：既有本机三场景在该精确 SHA 上通过，工作树干净。happy／failure／timeout 场景 wall 为 230.610／209.910／185.427 秒；6 次 invocation、114 个互异 taskRunId。正常重复 2→0 mock 派发，失败恢复只新增 1 个 job，超时沿原 job 对账且新派发为 0。历史 failure／timeout 错误仍保留。真实模型调用为 0。这只补上两单元 mock 的合并 SHA 回执，不关闭 018、真实 Spark batch、39/128-unit 或 crash-window。详见[合并回执](reports/20261002-merged-dev-mock-dag-receipt.zh.md)。


**第1条实验复盘落实（PR #224；沿用 `017 / DEV-SPD-006 / 018`）**：

| 改进 | 状态 | 本批交付与验收条件 |
|---|---|---|
| macOS隔离环境兼容、启动脱敏诊断 | 候选已验证 | 保留严格环境边界与unknown不重派；原失败账本不可改写 |
| 实验前自动启动预检 | 候选已验证 | 在fixture/provider/job之前用真实隔离解释器检查worker环境；失败立即停止，日志不得泄露stderr/环境 |
| 引擎、业务、历史错误、恢复状态分开 | 候选已验证 | 只读摘要独立呈现，不凭engine Completed或最终成功推断所有历史错误都恢复 |
| 长测试进度和耗时 | 候选已验证 | 固定两单元SDK入口，输出场景/执行开始结束与wall time、保存完整log，失败停止后续；已有证据不覆盖 |
| 输入归档完整性 | 候选已验证 | 固定7份输入SHA/大小验证及audit-only标记；可执行恢复包仍未实现，不以归档代替恢复资格 |
| 测量与性能分析 | 分项归因及两项优化已验证 | 保存首次执行/凭证复用/重试/对账的独立耗时；随后定位验证、日志读取和SDK开销，成对测量后才作性能结论；不放宽cap2或校验 |
| 进度沟通 | 执行约定 | 优先汇报新证据、阶段结果和阻塞；运行中使用结构化进度，避免反复人工轮询文件 |
| 合并后dev正式复测 | 已记录 | `58b46767` 本机三场景通过；候选 SHA 与该回执分开 |
| 跨机、39/128-unit规模、controller故障窗口 | 独立待办 | 本批保持原范围，跨机部署/服务变更另行按明确目标执行，不关闭018或规模资格 |

本批落实于`8ff42bc740824640f0116cb759bf21d590a951b9`：17项新增测试+6项归档回归通过，新统一入口三场景通过（243.074/228.484/206.142秒），并完成进度/版本/状态摘要与WAV证据审计。通过[复盘验证结果](reports/20261002-macos-mock-worker-local-fix.zh.md#复盘改进的验证结果)复核。合并后 dev `58b46767` 的本机复测已记入[合并回执](reports/20261002-merged-dev-mock-dag-receipt.zh.md)。性能归因之后的进一步优化、可执行恢复包、跨机及规模项仍开放。

**验证/日志开销分项归因（优化前基线）**：三场景270次操作级测量、3个代表操作cProfile及90次临时文件追加。happy warm完整读取99.479ms、57个完成凭证校验2.753s、durable只读precheck141.275ms；缓存444条/592,732bytes，warm无miss。profile确认57个handle触发114次整账本回放，10条不缓存事件被重复校验1,140次。临时文件低层追加+os.fsync约0.047ms；非整个durable事务，不据此排除其他IO等待。详见[独立归因报告](reports/20261002-mock-log-validation-cost.zh.md)。后续仍沿`017 / DEV-SPD-006`：

- [x] 同一操作内批量验证completion，保留全局冲突、单handle绑定及新调用重新验证。V1/V2入口分离、负例与三场景配对输出等价通过，详见[批量凭证与共享快照](reports/20261002-completion-report-snapshots.zh.md)。
- [ ] 为批处理减少重复schema类型指纹；RQC policy语义与超限事件保护不能直接绕过，任何schema-only缓存须有独立版本/变更反例。
- [x] 最终layer/accounting/summary/inspect共享同一操作快照，账本读取5→1；三场景返回值和四份摘要文件等价，追加/损坏/冲突仍检出。优化候选、操作级性能及完整SDK三场景通过，合并后dev状态见[验证报告](reports/20261002-completion-report-snapshots.zh.md)。
- [ ] 完整DAG内记录调用次数/CPU/写入与锁等待，确认分项优化对真实路径的收益；当前微基准不能给出143秒重复执行的耗时占比，也不关闭规模资格。




#### 离开本地 Wi‑Fi 的 Tailscale 接入实施计划（既有 `017/018`）

先确认已知且获授权的 tailnet、mini 服务身份、client 身份和 ACL/task scopes，以同一受限 submit/status/log/artifact 合同接入；实际使用方式须在外部 Hub contract 版本与 MacBook 只读任务权限确认后冻结。验证离开本地 Wi‑Fi 后的授权连通性、认证、重连和结果读取，区分 Tailscale 网络 direct/relay 与应用内部 mini→Spark SSH direct/relay，两者不是同一证据；分别测 direct／relay 条件、断网／网络切换、ACL 拒绝、stale/cross-client 请求和重连恢复。

持久化 job 与 client 网络独立，切换网络后按原 jobId 查询／reconcile，不以新 session 重派已提交工作；mini/Spark 未知结果仍先对账，Tailscale 连通不代表 scheduler、模型或产物通过。本次只记录实施顺序与验收，不安装／启用 Tailscale、不登录／新增认证、不修改 ACL、端口、SSH、凭据或网络安全配置。MacBook 平台任务权限仍未开放，实际路径核验保持 blocked，不通过替代路由绕过；后续在受支持只读访问获准后再核验配置与原执行收据。

#### 版本、兼容与实施顺序

1. 先冻结当前版本映射及正反例，明确新增 schema/profile 版本和字段语义；旧事件／报告原始字节保持不变，旧 decoder 缺测照实，不做历史升级。
2. reader/validator/replay/export/Agent whitelist/public projection 先识别新版本并拒绝 unsupported；再让 producer 在**新 run 显式 opt-in**，同一 run 不混版本、不静默切换。若字段不适用，必须由 recipe/事件类型证明。
3. 接通真实 completion leaf、事实发生处时间和结构化 identity/receipt evidence；定向 fixture 及端到端消费者检查之后，再在独立授权的新真实运行验 fresh/cache/remote。跨 host 和队列未接通时仍保留 unknown。
4. 每项实现完成单独提交实现 SHA 与对应验收证据，回写原 ID；本次仅记录设计，不关闭 `008/015/016/017/020/021` 或 `DEV-TRACK-001`，不修改旧预算、失败、人工资格及 PR 状态。


<a id="dev-180s-first-implementation-batch"></a>

### 2026-10-01 复盘覆盖检查与第一批开发

以下为第一批开始开发前的历史复盘快照；最终对账记录后续结果。复盘十个环节优先复用既有 ID；已经执行的诊断证据与尚未完成的工程验收分开维护，不重复新建顶层事项。

| 复盘环节 | 已验证范围 | 未完成事项归属及补充验收 |
|---|---|---|
| 素材／英文源 | 新 ASR、英文源检查与 hash；下载和 MFA 复用 | `DEV-L1-001`、`DEV-DIAG-005`：从视频链接进入同一运行，绑定下载/媒体/窗口、ASR、对齐来源及英文逐字审核；复用与新执行分别记录 |
| 三语生成／审核 | 39 组在私有输入调整后机器与插件通过 | `DEV-DIAG-001/011/012`：正常版本化 prompt/policy 无私有补丁即可通过，保留失败输入、输出和枚举证据 |
| 内容返工 | 四次内容 repair，新 revision 生成并重审 | `DEV-DIAG-003/013`：系统性错误止损、执行失败与内容失败分流、只恢复受影响范围、已返回无效产物不重复付费 |
| 人工门禁 | default-pass 独立标记、正式人审 pending | `DEV-L1-001`、`DEV-L2-001`、`DEV-DIAG-007`：真实英文/全文文字/听审收据绑定当前 hash，preview 不提升正式资格 |
| 音频 | 独立 renderer 新合成 39 WAV、完整解码 | `DEV-DIAG-007/014`：原生 worker、逐单元回转写筛查、疑点裁决、整轨 1 倍速听审、原视频同步和正式 Audio Package；设备/现场独立验收 |
| Dev 交付 | 298 文件/Range 与三语短时可播 | `DEV-DIAG-005`、`DEV-L4-003/005`：同一可恢复入口生成正式 Release、发布/HTTP 收据；保留旧资产与目标身份，上传/HTTP 失败不重跑 ASR/翻译/TTS |
| 预算／身份 | 显式 linked attempts、期限、账本与绑定 | `DEV-DIAG-006/010`：通用续期/新 attempt 协议、跨阶段代码身份扩展，旧账本/paid caches 与真实 unknown 结果严格保留 |
| DAG | 固定已有 Source→Text→Preview→只读交付图 | `DEV-DIAG-005/008`：覆盖 fresh ASR 到实际发布/HTTP，真实 executor、依赖与跨进程因果，不依赖私有串接脚本 |
| 日志／ETA | 3,409 events、963 spans 闭合并导出 | `DEV-DIAG-002/008/013`、`DEV-TRACK-001`：API 未派发也有终态、typed failure receipts、完整关键路径/资源排队与工作量分母；缺测保持 partial，不能用闭合 span 推断 ETA |
| Agent API | 真实会话读取及离线诊断合同 | `DEV-DIAG-004`：授权且有独立预算的真实只读诊断，绑定当前 snapshot/evidence/session/turn；stale/越权拒绝，诊断没有执行/发布权限 |

用户已明确授权开始开发。第一批范围为 `DEV-DIAG-011/012/013`，同时补 `008` 的派发前拒绝 API 终态；代码与验证边界见[第一批开发报告](reports/20261001-dev-diagnostic-contract-fixes.zh.md)。实现独立分支 `codex/dev-diagnostic-contract-fixes-20261001`，先以实际 adapter/provider/controller 和固定 HTTP/错误响应回归验证。旧测试 run、媒体、账本和发布证据不改写；新的代码不能套用旧模型或插件通过收据。真实新模型调用、原生 TTS、完整 live DAG 和设备验收按各项条件单独留证。`013` 本批覆盖生成产物结构失败、插件拒绝及未派发拒绝；review 非法 enum/字段目前仍为粗粒度 `invalid_review_response`，安全细节收据留作该项剩余交付。响应合同增加后的审核输入须在原授权的 request caps 内预检，本批不自动提高默认上限。

## 2026-09-30：生成、独立审核、门禁与返工闭环

本次核查 `dev@fc3e2fbc60b0fd2c5b59c64fcd515c465efc6b0b`；[PR #163](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/163) 已将 #121—#162 的冻结实现整合到 Dev。下方早期“draft/尚未合并”的段落是对应批次的历史快照，不应再当作当前合并状态。合并及历史组件测试不等于完整生产、内容、设备或现场 sign-off。

新增方案见 [生成—独立审核—门禁—有界返工完整设计](generation-review-gate-design.zh.md)，开发步骤见 [RQC 开发 Backlog](generation-review-gate-backlog.zh.md)。它细化 `DEV-SPD-006` 的业务角色，关联 `DEV-L2-001` 的生产策略和 `DEV-TRACK-001` 的计量，不新增顶层 Epic；不取代四层包、人工批准、发布授权或 [LOGC-01—07 日志合同](workflow-accounting-log-contract.zh.md)。

核心闭环：**Generator 生成冻结候选 → 固定预检 → Reviewer 只读审核 → 固定 Gate → 必需人工门禁 → 下一层**。内容失败时创建绑定失败审核和候选的 Repair Plan，在新 revision 中仅修复受影响范围并重审；审核执行失败优先恢复审核，不默认重生成。已知失败路径用固定程序；仅合法修复路径不唯一时调用 bounded Decision Agent；未知程序缺陷另开 Codex engineering run。

历史 Astra→Sol 已有独立请求、逐组审校及 partial repair，不从零重建。现有 Sol 可修改最终译文，属于 reviewer-editor；新 strict-verifier 是独立 policy/prompt 行为，必须新版本、新目录、A/B 后才启用，不能悄悄改变默认模型策略或把旧收据重标成严格只读审核。正常路径不增加常规第三遍 Astra/Gemini；审核 token 是生产质量成本，不是 Codex orchestration。

| 子项 | 新增实现状态 | 交付与关键验收 | 对应顶层项 |
|---|---|---|---|
| `RQC-01` | `pending` | Generator/Reviewer 权限和输入输出隔离、strict 模式、legacy adapter；审核不改候选，旧 policy/cache/批准不退化 | `DEV-L2-001`、`DEV-SPD-006` |
| `RQC-02` | `pending` | Candidate Revision、Review Receipt、Gate Decision、Repair Plan 的闭合 schema/validator；精确 hash、覆盖、rubric、stale/冲突收据与人工门禁 | `DEV-SPD-006`、`DEV-L2-001` |
| `RQC-03` | `pending` | 固定错误路由、修复依赖闭包、有界决策/预算、partial repair 与 crash reconciliation；无关单元不重付，未知结果不盲重发 | `DEV-SPD-004`、`DEV-SPD-006` |
| `RQC-04` | `pending` | 沿 LOGC-01—07 增加 executionStatus/reviewVerdict/admissionStatus 三状态和生成/审核/返工/重审因果链；每单元真实 model/token/time 可重建 | `DEV-TRACK-001`、`DEV-SPD-006` |
| `RQC-05` | `pending` | 人工标注保留集与 rubric、editor/strict 对照、漏检/误拒/新错误、最终质量及每合格单元累计成本 | `DEV-SPD-005`、`DEV-SPD-006` |
| `RQC-06` | `pending` | Stage 0→约3分钟真实片段→10分钟→完整往期视频逐级 sign-off、Dev交付/旧客户端兼容、guarded rollout和回滚 | `DEV-SPD-003`、`DEV-SPD-006`、`DEV-TRK-002` |

开发顺序：**D1 合同/legacy fixtures → D2 日志 payload 与重放 → D3 生成/只读审核适配器 → D4 固定 Gate → D5 有界返工/预算/恢复 → D6 Stage 0 与人工校准准备 → D7 短片段/10分钟/完整视频 → D8 新周 rollout**。各批次的文件触点、依赖、Owner 角色和完成证据在 RQC backlog 中定义；这些是计划批次，不是已创建的代码 PR。

D1 合同实现可以开工；真实 A/B 前仍须冻结实际样本、工具/模型可用性、具名人审、rubric、预算与量化阈值。新 RQC 实现均未完成，`DEV-SPD-006` 仍为 `in_progress`，不因文档齐备而关闭。3 分钟素材剪辑或历史缓存回放不等于 fresh inference/sign-off。

本轮目标保持后端私有 sidecar、controller 和日志改动，不改变 public catalog/Release/URL 或 iOS binary。每个实现 PR 独立检查兼容性；若需要客户端修改，转入 `DEV-IOS-*` / `DEV-CICD-004`，不能将本方案的 backend-only 范围套用到 #163 里其他客户端变更。

## 当前已验证基线

- 2026-09-20 的 2:58 中文、韩语、西语样片已有正式 Layer 1–4 包、三语文字和音频人审、Firebase Dev HTTP／Range 及浏览器短时播放证据；iOS 真机和现场仍是 `not_run`。
- Firebase Dev 已有可保留旧 POC、旧中文九周和正式三语样片的完整预览；Production 仍按独立发布授权和核验流程处理，不能从 Dev 自动晋升。
- Layer 2 的 Astra 初译 → Sol 独立逐组复核、语言插件和人工批准链已有通用实现；9 月 27 日整篇三语音轨、听审与正式站 HTTP 已有本次收据。可移植媒体恢复和第二周复现仍未完成。
- iOS 已有正式站 v3 catalog／v2 Release reader、自动准备同语言音频和试听资料修复；相关代码已由 #102／#115 合入 `dev`，再由 #116 晋升 `main`，不再只是工作分支。原 PR 记录模拟器定向检查；实体设备上的三语下载、离线、播放和 WebView 正文可见性仍须验收。
- 远距离座位的自动声音对齐“不容易触发”是已观察现场问题；当前只有 backlog 设计，没有 AGC／10→15 秒自适应采集的运行实现或现场通过证据。
- GitHub Actions 已按改动范围运行 Python、Web／反馈 API、Swift 合同或 iOS 模拟器检查，并保持固定的 required-check 名称；Firebase 内容发布仍使用本机显式入口和独立 HTTP 收据。代码合并、内容发布、TestFlight、设备与现场各自留证。
- [9 月 27 日语言统计报告](sermon-language-listening-statistics.zh.md)已记录 Web／API 发布及真实读回、原生 URLSession／模拟器验证和 `1.0.0 (42)` 签名上传。它是有日期的历史证据，不代表本次重新查询线上或当前 `dev` 二进制已分发；实体设备验收仍未完成。

### 2026-09-30 开发中的 PR 与验收边界

本轮已开始实际实现，`DEV-SPD-002`—`006` 与 `DEV-FIELD-001` 更新为 `in_progress`。这些状态表示隔离分支/draft PR 中有代码和测试，不表示已合并或整项完成。完整 38 项逐项对照、精确提交、CI 范围及仍待人工/真实媒体/设备的门槛见 [本轮实施与剩余证据](reports/20260930-overnight-implementation-checkpoint.zh.md)。

目前包含 accounting/DAG/Weekly report、legacy 确定性 controller、canonical 只读规划与正式包检查、bounded decision/budget、崩溃与 paid-cache 持久性回归、Layer 4 共用资产复制、Web 诊断/索引预检及共享客户端 fixture。Canonical production dispatch、生产 Decision runner、完整 Stage 0 和 Stage 1–3 仍未验收；真实周产时长/token 节省没有测得，不能写百分比。当前 draft CI 的 `ios-validation`／`contract-validation` 为 skipped，`native-client` 成功只是路由结果。

### 2026-09-29 Dev／release 对照：已完成的限定范围

核查 `dev@7a35d0b`、`release/2026-W40@542ba17`、`release/2026-W39@e30258b` 与 `main@c2dcedf`。W40 已通过 #115 整合到 Dev，#116 完成代码晋升，#118 回同步 main 祖先；提交祖先分叉不等于功能未回迁。完整 SHA、来源 PR、代码差异和验证边界见[分支与 Backlog 对照](reports/20260929-dev-release-backlog-audit.zh.md)。

| 已完成的实现或历史验证 | 对应顶层项 | 仍未完成 |
|---|---|---|
| W40 代码回迁、Dev→main 晋升及回同步 | `DEV-GOV-001`／`DEV-PROD-001` | 后续每次内容部署授权、候选核验和对应环境收据 |
| iOS v3／v2 reader、默认本周、双稿阅读、自动音频及试听修复已合入 | `DEV-IOS-001` | 完整跨轨历史／定位合同、最新三语真机与系统体验验收 |
| v3 候选组装器、跨包绑定审计及负例测试已合入 | `DEV-L4-003`／`DEV-L4-004` | 真实新周候选、发布／回滚和双 App 刷新验证 |
| Dev `preview_only` 页面、模拟链接到四层页面、共用控制循环和 CI 失败注入 | `DEV-L4-005`／`DEV-E2E-001` | 通用新周追加、真实批准包回放和故障后完整恢复 |
| Producer 逐组／单元记账接线、Tracker 子阶段及时间线投影 | `DEV-TRACK-001` | 同一周账本的完整耗时、等待、重试和 token 覆盖 |
| 三维语言统计实现、Web／API 真实读回与历史 build 42 上传 | `DEV-USAGE-001`／`DEV-CICD-004` | 实体 iPhone 统计验收、目标源码與分发产物绑定及安装／审核状态 |

上表只承认限定范围，不关闭尚有剩余验收的整个工程项；原 PR 的测试结果不算本次重新运行。远场对齐、人工审核后台、第二周恢复复现及效率计划不因代码回迁而完成。

### 2026-09-27 完整视频复盘输入

以下保留当时的复盘事实；其后已合入的实现及剩余工程工作按上方 9 月 29 日对照与各项当前状态读取。

- 正式站已对指定的 31:31.677 视频提供三语页面与音轨；111/111 文件 HTTP／SHA、三条 MP3 Range 206 和 App 内浏览器短时播放有收据。它们不代替 iOS 新版安装、现场麦克风定位和会场验收。
- 当前公开 `/packages/layer3/<page>/<locale>.json` 是旧文字版 `audio_unavailable` 包，与旧 `/releases/` v1 候选哈希一致；`/releases-v2/` 绑定的是私有、已听审的正式音频包规范化 JSON 哈希。两条版本链各自成立，不能覆盖旧路径，也不能把含本机绝对路径的正式包直接放进 Hosting。缺的是正式 v2 发布前可复查的跨包证明与版本说明。
- 本周 Tracker 虽显示 46/46，公开快照仍有 43 个已完成步骤缺实测执行 span。Layer 2 模型 runner 和 Layer 3 renderer 已有逐组／逐单元计时能力，但本次正式运行没有统一归入周账本；历史时长保持未知。
- 本周先产出独立 `/pages/` 页面，后经 App 截图纠正为 App 内本周入口。下次在制作前冻结入口、语言、音频、英文对照、二维码落点及 Web／iOS 验收定义；页面 HTTP、浏览器、真机与现场状态分别报告。

## P0：下一次完整 Dev 周产与已观察问题

| ID | 范围 | 当前状态 | 下一可验收结果 | 详细合同／证据 |
|---|---|---|---|---|
| `DEV-GOV-001` | 分支、CI 与 Dev→main 晋升 | `verified_baseline` | #115／#116／#118 已完成本轮整合、晋升和回同步；后续功能仍从最新 `dev` 经 required checks 合并，晋升后按受检查 sync PR 回同步，不直接修改受保护分支 | [分支与 Firebase 环境](development-branch-and-firebase-environments.zh.md)、[版本对照](reports/20260929-dev-release-backlog-audit.zh.md) |
| `DEV-L1-001` | Layer 1 完整英文事实与锚点 | `in_progress` | 一篇真实整篇完成媒体／范围／英文逐字／词时间／句界停顿／人工审核的可重复 hash 绑定，并产出 `ready_for_translation`。2026-10-24：#1237／#1241 在 10-18 播客（709 句）上真实走到 `ready_for_translation`（v20 与第一性原理版裁判 709/709），#1300 把 v4 配置默认打开并接受授权 v2；v4 真实端到端与汇总单流程未跑，见 [10-24 核对](#backlog-merged-prs-20261024) | [Tracker 的 Layer 1 工程项](four-layer-production-tracker.zh.md#layer-1-工程-backlog) |
| `DEV-L2-001` | Layer 2 每周多语言文字 | `in_progress` | 新run的`zh-Hans`、`ko`、`es`从同一正式Layer 1使用冻结后端（2026-10-21 起新冻结默认 DeepSeek Flash low 初译→high 复核，#1287；Sol 6.1 high→medium 与 Opus 5.5 为显式后端），经绑定预算→语言插件→独立批准/适用waiver；tier以预算允许值为准。旧run保留冻结模型/后端，不把CLI实验或shadow脚手架计为正式候选；逐组失败可恢复且不污染其他语言。2026-10-22 起有跨运行续跑与派发前插件预检（#1244、#1245、#1262），尚无真实运行核对 | [当前模型策略](production-model-runtime-policy.zh.md)、[Layer 2/3 backlog](multilingual-layer-2-3-backlog.zh.md#3-layer-2目标语言文字-backlog) |
| `DEV-L3-001` | Layer 3 正式整篇音频包 | `in_progress` | 同语言正式 Candidate 经授权音色、自然语速合成、完整解码、回转写、滚动排程、字幕、全文听审与 1 倍速同步形成可移植 Audio Package。2026-10-22：10-18 broadcast ko／es 人工覆盖 speech job 在 Spark 416/416 渲染、压缩、筛查、打包并经用户全文试听批准后发布（#1324、#1325）；#1331／#1332 的显存策略与 lanes 还没有完整正式渲染证据 | [Layer 2/3 backlog](multilingual-layer-2-3-backlog.zh.md#4-layer-3目标语言音频与同步-backlog) |
| `DEV-L3-002` | 英文声学停顿驱动的自然表达 | `in_progress` | 目标语言完整自然句只在已审英文声学锚点处排程；局部 overrun 返回翻译／句界修订，不以词组拼接或拉伸掩盖 | [多语言 Prosody POC](multilingual-prosody-poc.zh.md) |
| `DEV-WEEK-001` | 周产交付定义与时长预检 | `in_progress` | 全消费者capability、窗口/媒体/元数据冻结、release intent及预检已由#242实现。剩下一真实周完整视频、三语双端/QR落点矩阵与自然时长通过；不以历史同步例外替代新周目标 | 本节复盘输入；[四层接口合同](multilingual-production-interfaces.zh.md) |
| `DEV-L4-001` | 可重复的 Firebase Dev 周更新 | `in_progress` | `build-update → preflight → deploy → verify` 从完整线上 Dev 基线追加新周，保留所有仍被 catalog 引用的旧资产，并生成逐文件 HTTP／SHA／Range 收据。2026-10-21：#1248 v5 混合来源目录覆盖（887 文件基线，Dev 部署见运行报告 `20261021-firebase-dev-v5-mixed`），#1218 诊断页允许 1–3 语发布 | [Dev 预演](evidence/2026-09-23-production-readiness/DEV-PREVIEW.zh.md#后续-dev-周次) |
| `DEV-L4-005` | 正式制作前的 v3 Dev 页面预演 | `in_progress` | #108 的 `preview_only` 页面生成器及已审旧样本 Dev HTTP／浏览器预演已完成；通用追加构建器已合并，剩真实新周批准候选追加、播放与定位验收。Dev 先包含最新 App 功能，验证语言、播放、字幕及定位；未审 fixture 不进正式目录 | [页面预演](firebase-dev-weekly-dry-run.zh.md)、[版本对照](reports/20260929-dev-release-backlog-audit.zh.md) |
| `DEV-E2E-001` | 模拟链接到四层的快速后端 dry run | `in_progress` | 模拟链接到隔离 Dev 测试页的入口、真实 Layer 1 锚点、Layer 2逐组译审控制循环（历史fixture保留Astra/Sol，新run按Sol6.1 high/medium fast）、Layer 3 排程与 PCM16 拼接及 CI 成功／四处失败注入已合入。后续补真实批准包只读回放、Layer 4 纯资产组装共用和故障后的完整恢复；正式门禁仍独立 | [后端 dry run](backend-four-layer-dry-run.zh.md)、[CI/CD backlog](ci-cd-backlog.zh.md) |
| `DEV-CICD-001` | 代码与每周内容发布的统一身份和收据 | `in_progress` | 发布环境/代码/基线/候选及上游审核绑定、attempt/lease/收据软件已由#242合并；剩跨环境新身份真实交付和回退读回。HTTP、Web、设备及现场分别记录 | [CI/CD backlog](ci-cd-backlog.zh.md) |
| `DEV-L4-003` | 正式 v2 发布包跨层绑定审计 | `in_progress` | 审计脚本及负例测试已由 #115 合入；下一步对真实待发布候选留证：逐语言校验 v3 catalog → v2 Release → 私有已听审 Layer 3 原件／审核收据 → 已批准短口播稿与公开 MP3／字幕 SHA，错绑阻止发布；旧 v1 文字包保留，报告不泄露本机路径 | [Layer 4 backlog](multilingual-layer-4-delivery-app-backlog.zh.md)、[版本对照](reports/20260929-dev-release-backlog-audit.zh.md) |
| `DEV-L4-004` | Production v3 每周内容发布器与双 App 刷新验收 | `in_progress`（2026-09-27 开始） | v3 候选组装器、跨包审计及负例测试已合入 Dev 并随 #116 晋升 main；仍须以同一真实新周候选证明正式音频审计、完整线上基线预检、目录最后发布、逐文件 HTTP／Range、回滚及同一 Web/iOS App 版本刷新选页与播放；代码晋升不是部署收据。2026-10-22：#1323 以人工覆盖收据发布 `human_reviewed` ko／es（公开 `textReviewBasis`），#1317 固定 v2 资产路径规则与 #1318 英文参照必需步骤均已在生产用过；设备验收未做 | [每周发行清单](tongxing-weekly-release.zh.md#v3-周更发布清单与验收) |
| `DEV-IOS-001` | 原生多语言消费与真机验收 | `in_progress` | v3 catalog／v2 Release、默认本周、三语内容消费及自动音频已合入；仍须证明完整跨轨 source-unit 定位与 `PlaybackHistory` v2 合同，再由真机完成 v3 主路径／v2 回退、下载、离线恢复、历史隔离、WebView 正文、VoiceOver 和系统媒体验证。2026-10-21：Beta 1.26.20（61）与正式 1.26.21（64）见 `DEV-CICD-004`／`DEV-NOTIFY-001`；#1317 把 iOS 的 v2 固定路径规则补进 Python 合同 | [iOS backlog](../apps/tongxing-ios/BACKLOG.zh.md)、[版本对照](reports/20260929-dev-release-backlog-audit.zh.md) |
| `DEV-FIELD-001` | 远场声音指纹与字幕对齐 | `in_progress` | 按 FIELD-01—09 补齐诊断、离线预备、版本化 10→15 秒连续采集、raw/AGC A/B、采样时钟、三语映射、防误跳和设备验收；不降低匹配门槛，保留远处同源至少 9/10 正确、30 次负样本零误跳的小规模门槛；FIELD-10 后续实验不阻塞本项 | [本页专项设计](#dev-field-001远场声音对齐)、[执行与验收](field-fingerprint-alignment-backlog.zh.md) |
| `DEV-TRACK-001` | Producer 自动记账、状态与 ETA | `in_progress` | Layer 2 逐组／Layer 3 逐单元记账接线、子阶段和时间线投影已合入；下一次真实周产验证同一账本覆盖筛查、构建、部署、审核等待、失败与重试，并按效率计划汇总整周时间和 token；公开 Tracker 只投影脱敏状态，未测步骤保持未知；新增总体进度／ETA 投影为 pending，须当前单次 180 秒诊断完成后实现，见[进度与 ETA 待办](#progress-eta-followup) | [Tracker 接入项](four-layer-production-tracker.zh.md#tracker-接入-backlog)、[版本对照](reports/20260929-dev-release-backlog-audit.zh.md) |
| `DEV-REVIEW-001` | 私有多语言人工审核后台 | `pending` | 两位不同语言审核者可并行审阅 Layer 2/3；权限、hash、版本、移交、修订失效和不可变收据均 fail closed。2026-10-22 起有 Layer 2 人工覆盖工作表与收据 CLI（#1280／#1290／#1323），只是收据路径，不是后台，状态不变。2026-10-24 评估：保持 `pending` 不做，人工覆盖收据路径与句子优先审核表已替代近期需求（[证据核对](#backlog-evidence-audit-20261024)） | [审核后台设计](four-layer-production-tracker.zh.md#多语言人工审核后台-backlog) |
| `DEV-LIVE-001` | 独立 Sunday `live_session` | `in_progress` | 现场 ASR final 保持事实源；翻译、术语、延迟、发布和 fallback 有独立真实回放／现场证据，不借用四层预制完成状态 | [工作流总览](workflows/README.zh.md)及 [Live POC 说明](../experiments/local-live-poc/README.md) |
| `DEV-PROD-001` | Dev 代码晋升与后续内容发布 | `blocked`（后续内容部署门禁） | W40 代码晋升记录保持有效。2026-10-05本地复盘：`--execute` 在 Firebase 前要求五项证据各自带 sha256；只有 status 或损坏 JSON 都会拒绝。当前证据仍 blocked，未部署。代码晋升、设备和现场不能代替这五项。2026-10-24 核对：10-18（`20261018-weekly-15030286`）与 10-22（`20261022-broadcast-koes-l3-l4-published`）两次生产发布经受护发布器完成并有 HTTP 收据，与本行“未部署”不一致；五项 sha256 证据门禁是否已满足待核对，状态暂不改（[证据核对](#backlog-evidence-audit-20261024)） | [验收](reports/20261005-p0-gate-acceptance.zh.md)、[Production 合并检查](multilingual-production-premerge-2026-09-23.zh.md) |

### `DEV-FIELD-001`：远场声音对齐

现场反馈表明后排座位经常无法触发可靠定位。先从 Layer 4 采集／匹配排查，同时核对源版本、索引绑定和目标时间轴；没有分层诊断前，不把 AGC、录音时长或索引生成中的任一项当作已确认根因。

- [ ] Web 保留 `raw-v1` 基线，新增 `far-field-agc-v1`，请求 `autoGainControl:{ideal:true}`；读取授权后 track 的实际 settings，只记录布尔值与区间化质量数据，不记录 device ID、PCM 或 landmark。
- [ ] 同一次麦克风会话最多 15 秒：10 秒 checkpoint 可靠匹配即停止；`silence`、`insufficient_audio`、`no_consensus`、`low_confidence` 或 `ambiguous` 时继续 5 秒并以完整 15 秒重试。
- [ ] 延长只增加证据，不降低 votes、anchor、覆盖、runner-up ratio、match fraction 或三段覆盖门槛；失败不改变播放位置。
- [ ] UI 区分麦克风未启动、音量／特征不足、没有共识、含糊和低置信，并显示“声音较远，继续听 5 秒”；取消、切后台、换篇／换轨和超时立即关闭麦克风。
- [ ] iOS 保留 `.measurement` 基线；AGC POC 必须实际启用 `AVAudioEngine` Voice Processing 并核对 route／mode，不能只改成 `.voiceChat` 后宣称生效。
- [ ] 近／中／远 × 安静／附近说话／纯环境声做 Web／iOS 独立冻结 A/B；远处有效同源至少 10 次中 9 次正确定位，非同源／纯噪声／含糊片段至少 30 次零误跳。

Firebase Hosting 只发布静态运行时和指纹索引；采集、特征和匹配留在客户端。复用现有 fingerprint runtime 文件不需要改变 Hosting 架构；新增模块时必须同步 build allowlist、deploy allowlist 和哈希验证。

**2026-09-29 补充：** 这里识别的是同一录音的音频指纹，不是说话者身份。当前 Web 已使用 AudioWorklet，published 查询已有多条件匹配门槛，iOS 已有耗时及恢复播放校正；这些不重复列为从零开发。iOS 采集 guard 为 7—12 秒，Web 录音长度校验为 9—11 秒且 binding 固定 10 秒，因此 15 秒策略须同时更新能力版本、两端采集/校验和总预算，不能只改时长常量。代码依据与具体测试见 [专项 Backlog](field-fingerprint-alignment-backlog.zh.md)。

| 子项（01／02／09 为 `in_progress`，其余 `pending`） | 待交付优化 | 关键验收边界 |
|---|---|---|
| `FIELD-01` | 失败分类、音量/削波/特征质量、分阶段耗时 | 可解释失败；诊断白名单，不上传现场 PCM/特征 |
| `FIELD-02` | 选篇时预备索引/字幕/音轨，离线 readiness | “可播放”不等于“可离线对齐”；不提前打开麦克风 |
| `FIELD-03` | 兼容协议的连续 10→15 秒与统一预算 | 不拼接两次录音，不用重试重置占麦上限；不足窗口按真实时长处理 |
| `FIELD-04` | 输入 route 与 raw/AGC profile 对照 | 核对实际设置；降噪/回声消除分开试验，不预设提升 |
| `FIELD-05` | 首样本时钟、处理/恢复播放与输出延迟 | 源定位、实际声音和字幕误差分别测，不重复补偿 |
| `FIELD-06` | 英文源→三语音轨→字幕/阅读映射 | 来源/语言/版本绑定；不按行号或时长比例换算 |
| `FIELD-07` | 重复片段、跨窗口一致性与大跳转保护 | 新证据去重，原门槛不降低，含糊位置不自动跳 |
| `FIELD-08` | 取消/撤销/微调、新鲜度与资源清理 | 用户新操作优先；不持续监听或后台重开 |
| `FIELD-09` | 真实声学保留集、跨端 parity、设备/会场 A/B | 成功率、误跳、P50/P95 耗时及对齐误差分别留证 |
| `FIELD-10` | 更早 checkpoint、增量特征、鲁棒匹配或受控播放器信号 | 非阻塞后续实验，须独立预算/保留集；不引入默认 ASR/说话人识别 |

实施顺序：先 `FIELD-01` + `FIELD-09` 建立可核对基线，再 `FIELD-02`—`04`，随后 `FIELD-05`—`06`；`FIELD-07`—`08` 贯穿全部步骤，`FIELD-10` 不作为本轮 P0 关闭条件。跨轨映射复用 `DEV-IOS-001` 和 Layer 4 合同，不在现场修复上游内容。专项中的样本扩围和精度数值是待基线后、试验前冻结的候选目标，不是当前成绩；未实施优化继续保持 `pending`。

**2026-10-13 会场中后排基准：** 10/11 主日中后排座位用 iPhone 内置麦和 AirPods 录的两段，离线回放中生产索引可命中。本批负样本未观察到误命中；iPhone 15 秒窗口的失败主要卡在 matchFraction 门槛，不能据此降门槛。下一步是同时录制的保留集（`FIELD-09`）、声道选择（`FIELD-04`）以及查询端去噪 profile（`FIELD-10`）。真实素材清单和逐窗口报告留在本机，脱敏运行摘要见[报告 PR #412](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/412)；不算设备或会场通过。

**2026-10-13 后台统计：** 应维护者要求，Web 每次听声定位都在匿名统计开关下上报一条计数记录，私有报表给出触发次数和成功率；生产失败时附带 `cmn-v1` 影子对照结果。iOS 尚未接入。范围与隐私边界见[专项第 6 节](field-fingerprint-alignment-backlog.zh.md#6-2026-10-13-听声定位后台统计与影子对照)。

**2026-10-13 Web 早停：** Web 改为与 iOS 相同的 7→10→12→15 秒连续采集早停，占麦预算 21 秒（15 秒录音 + 5 秒启动 + 1 秒余量），门槛不变；见[专项第 7 节](field-fingerprint-alignment-backlog.zh.md#7-2026-10-13-web-早停7101215-秒)。iOS 侧随后完成这四项（15 秒从首个样本起算、整次截止 45 秒、定位统计、提示本地化），待 TestFlight 与真机验证，见[专项第 8 节](field-fingerprint-alignment-backlog.zh.md#8-2026-10-13-ios-早停预算统计与本地化)。

## P1：稳定性、恢复与运营效率

| ID | 工作 | 当前状态 | 完成定义 | 详细入口 |
|---|---|---|---|---|
| `DEV-VOICE-001` | Speaker Voice Registry 授权与可移植恢复 | `in_progress` | 每语言 checkpoint 的授权范围、能力、hash、媒体恢复位置和归档验证可在干净环境重建，不依赖原工作站绝对路径。2026-10-24：七位讲员均有配音授权，zh-Hans／ko／es 人工认可（#1232、#1334、#1343）；vi 仍 `unverified_poc` | [Speaker Voice Registry](multilingual-speaker-voice-registry.zh.md) |
| `DEV-L4-002` | 原子 catalog、单语言回滚与旧资产保护 | `in_progress` | 新语言／周次更新不删除其他 locale 或旧周资产；catalog 最后发布；单 locale 可回滚 | [Layer 4 backlog](multilingual-layer-4-delivery-app-backlog.zh.md#6-layer-4-与-app-改进-backlog) |
| `DEV-IOS-002` | iOS WebView／CI 偶发空白与系统表面 | `in_progress` | 大纲／默想、显示名称、系统播放控制、全文返回当前句、前台定位反馈及锁屏最近同步字幕已由 #256 整合；锁屏不承诺离线逐句更新。相同 CI 系统和真机稳定显示正文；Now Playing、锁屏、耳机／中断、Live Activity、无障碍与 Duo 姿态仍分别验收（IOS-06—11） | [iOS backlog](../apps/tongxing-ios/BACKLOG.zh.md) |
| `DEV-CICD-002` | 四类代码改动的 CI 测试路由 | `in_progress` | 固定required checks与改动路由已实现；2373bfff的root-1失败属于2026-10-05历史。#332最终56514935的Python全部分组/汇总、iOS相关合同与Prefect模拟检查通过后合并dev；不代表iOS真机或merge后dev工作流重新通过。后续变更仍按当前head、触发范围及required checks验收。2026-10-24：CI 自 2026-10-19 关闭，其后 PR 只有本地测试报告；required checks 验收失去前提，须改写条件（[证据核对](#backlog-evidence-audit-20261024)）。2026-11-08：六个 `disabled_manually` workflow 已恢复 `active`，并以 dev 完整套件 run 42497670921 做开关验证；恢复暴露的 51 项失败已按根因在 PR #1557 修完（含兼容身份第 15 代与图标 sprite 补齐），首个 8/8 分片全绿是 run 42519233564，此后 hosted 结果重新构成 required checks 的验收前提 | [整合检查](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/332)、[CI/CD backlog](ci-cd-backlog.zh.md) |
| `DEV-CICD-003` | Firebase 页面与后端功能的 Dev→Production 交付 | `in_progress` | guarded publisher及Dev/Production环境绑定入口已存在，历史Dev HTTP有收据；剩服务级页面/API/权限真实smoke及当前Production交付/回退。main push不自动发布，代码晋升不代替部署 | [CI/CD backlog](ci-cd-backlog.zh.md) |
| `DEV-CICD-004` | iOS 安装包与 TestFlight 交付链 | `in_progress` | 仓库已有 Beta1.26.11（52）、1.26.12（53）及1.26.15（56）的版本化归档／上传／TestFlight 历史读回记录。56绑定冻结源码8c71c02及Apple于2026-10-06 16:18:05 UTC的VALID／IN_BETA_TESTING读回；本次文档候选及冻结后源码不视为已分发。实际安装、真机、App Store／正式发布仍分别待验收，不以历史读回代表当前设备状态；2026-10-21：Beta 1.26.20（61，源码 0699720f）`VALID／IN_BETA_TESTING`（#1258），正式 1.26.21（64）App Store 审核 `WAITING_FOR_REVIEW`、发布类型 `MANUAL`（#1301，运行报告 `20261022-ios-prod-build64-review-submit`）；审核通过与上架另读回 | [Beta52](../apps/tongxing-ios/BETA-RELEASE-1.26.11.zh.md)、[Beta53](../apps/tongxing-ios/BETA-RELEASE-1.26.12.zh.md)、[Beta56](../apps/tongxing-ios/BETA-RELEASE-1.26.15.zh.md)、[真机验收](../apps/tongxing-ios/DEVICE-ACCEPTANCE-1.26.15.zh.md)、[CI/CD backlog](ci-cd-backlog.zh.md) |
| `DEV-TRK-002` | 第二周真实全流程复现与恢复 | `in_progress`（2026-10-24 与 10-11 小节统一） | 用新周次验证缓存、断点恢复、上游失效、旧资产保留和 ETA 校准，不复用第一周人工结论。2026-10-24：`20261018-weekly-15030286` 第二周 `four_layer_release`、`complete_web_published`，三语线上（zh `human_reviewed`，es／ko `machine_checked`，10-22 升 `human_reviewed`）；缓存复用（804 个角色 `$0 reused`）、断点恢复（`20261018-ko-layer2-v7-partial-recovery`）、旧资产保留（`20261018-mixed-source-family-release-v2`）均在本周发生；只剩 ETA 校准（[证据核对](#backlog-evidence-audit-20261024)） | [四层 Tracker](four-layer-production-tracker.zh.md) |
| `DEV-SPD-001` | 并发、审核等待与模型路由优化 | `in_progress` | 2026-10-01 SPD-OPT-01—04代码／离线验证完成，真实组件验收取得ASR驻留减少73%–75%、正式权重三语TTS对照、两端CPU输出正确，以及正式Astra/Sol八组/档48次响应与独立预算证据。TTS听审、10分钟／整周与rollout仍待完成，不改变内容模型和批准门禁 | [四项开发](local-production-speed-backlog.zh.md)、[组件验收](local-production-performance-acceptance-20261001.zh.md)、[提速 backlog](four-layer-production-tracker.zh.md#周日页面提速-backlog本轮结束后按审计证据实施) |
| `DEV-SPD-002` | 流程环节与时间／token 基线 | `in_progress` | 从收到视频链接到 Dev App 交付画出实际依赖图，逐环节绑定入口、输入输出、缓存、审批、耗时与用量；交付可复查的关键路径及 token 消耗排名，缺测项明确列出；本轮诊断结束后冻结版本化工作量分母与分桶耗时基线，支持[资源约束 ETA](#progress-eta-followup) | [本页效率计划](#每周流程效率计划)、[记账规则](workflow-accounting.zh.md) |
| `DEV-SPD-003` | 三类 dry run 与恢复演练 | `in_progress` | 在 `DEV-E2E-001` 现有模拟器上扩展快速回放、真实代表片段、故障后恢复；区分模拟与真实调用，验证恢复后的完整交付，保留失败和中断证据 | [本页效率计划](#每周流程效率计划)、[后端 dry run](backend-four-layer-dry-run.zh.md) |
| `DEV-SPD-004` | 局部重试与修订依赖范围 | `in_progress` | 验证并接通已有翻译 partial repair、响应恢复和音频单元复用；受控故障恢复时，不受影响的成功组新增付费调用为 0、已验证音频重新合成为 0，旧收据与失效范围可追溯。2026-10-22：Layer 2 跨运行续跑（#1245 等）与 v7 并行部分恢复（#1193）已合并，12 组夹具里 1 与 8 worker 产物相同、付费集合相同；真实故障恢复证据未取得 | [本页效率计划](#每周流程效率计划)、[Layer 2/3 backlog](multilingual-layer-2-3-backlog.zh.md) |
| `DEV-SPD-005` | 整周总 token 与调度开销优化 | `in_progress` | 汇总调度、内容生成、机器复核、失败与修订的去重用量；减少重复上下文和无效模型调用，按相同工作量比较恢复后总 token 与完成时间，保留费用及缺测边界 | [本页效率计划](#每周流程效率计划)、[模型实验结果](reports/20260928-model-production-ab-results.zh.md) |
| `DEV-SPD-006` | Codex 编排三层重构与 bounded context | `in_progress` | 将正常周产拆为确定性 Workflow Engine、只处理窄歧义的 bounded Decision Agent、仅负责系统开发/未知故障的 Codex Engineer；按 TEST-A—G 验证 happy path 0 个 runtime Codex 编排 turn、State Packet 白名单/预算、子 Agent 不继承父全文、stale decision fail closed、页面 hard stop 与 token 分口径 A/B；不通过削弱质量门禁制造下降 | [Codex token 分析与测试计划](reports/20260929-codex-orchestration-token-analysis.zh.md) |
| `DEV-LOCALE-001` | 界面本地化母语复核 | `in_progress` | 中文、英文、韩语、西语、越南语界面候选分别完成核心流程、错误、权限、VoiceOver 和长文本复核；界面语言不改变内容／音频选择 | [Layer 4 语言设计](multilingual-layer-4-delivery-app-backlog.zh.md#24-app-界面语言) |
| `DEV-USAGE-001` | 按三种语言维度统计收听 | `waiting_evidence` | 三维语言／pageId 统计、私有报表、Web／API 发布与真实读回、原生 URLSession／模拟器 UI 已有 9 月 27 日记录；下一步完成实体 iPhone 实际播放／关闭／撤回、跨端口径及原始收据核对。界面语言、正文语言和实际音轨语言仍分别记录，不从界面选择推断收听 | [使用统计](sermon-app-usage.zh.md)、[三维统计与发布证据](sermon-language-listening-statistics.zh.md) |

### 每周流程效率计划

2026-09-29 确认：下一阶段先搞清楚每周制作的实际环节，再减少从视频链接到 Dev App 交付的总时间和流程总 token。以下是待实施／验收的工程计划，不是已完成优化，也不预设节省百分比。工程优先级只在本页维护；`TRK-*`、`SPD-*` 继续作为专项验收项，复用现有 `DEV-TRACK-001`、`DEV-E2E-001`、`DEV-L2-001`、`DEV-L3-001` 和 `DEV-TRK-002`。

研究依据见[每周证道流程耗时与 token 研究发现](reports/20260929-weekly-workflow-efficiency-findings.zh.md)，记录核查版本、代码与测试入口、缓存计量风险、模型实验边界及旧分支结论的修正。

**当前可复用能力与证据边界**

- [后端快速 dry run](backend-four-layer-dry-run.zh.md)已共用部分生产控制循环、保存逐步计时及失败报告，并有 CI 故障注入；固定响应和测试音不测真实 ASR／翻译／TTS 性能。较早的 [30 秒 bucket 演练](firebase-dev-four-layer-bucket-dry-run.zh.md)是另一条复用素材的交付检查，不能替代真实生成基线，也不应据其旧失败处理推断新版模拟器行为。
- [Layer 2 runner](../packages/production/src/tongxing_production/text/models.py)已有 `--partial-repair-brief`、`--reuse-from`、`--resume-cache-from`；[Layer 3 renderer](../packages/production/src/tongxing_production/audio/renderer.py)已有逐单元恢复和跨修订复用。先验证这些能力在同一周编排中的实际恢复边界，补缺口，不重建平行缓存系统。保留付费响应、旧失败及身份校验；未知请求结果不得盲目重付。
- [9 月 28 日模型实验](reports/20260928-model-production-ab-results.zh.md)已有三语 135 组／臂对照：Luna→Sol 有 10 组结构失败，尚无人审分数或修订分钟数；调度样本也未证明稳定速度优势。延续现有样本、失败证据和盲评材料，不能把较低 token 费用当作较少 token、较短总时间或正式质量通过。

**Codex 编排三层重构（DEV-SPD-006）**

历史 2026-09-20 收据显示：生产 Astra 文本 API 为 1,716,038 token，而 Codex 主任务与三个明确子任务的可观察小计为 169,298,693 token，其中 166,824,192 为已包含在输入中的缓存读取，非缓存输入为 2,148,134，输入缓存占比 98.73%。这说明优先问题是长生命周期 Agent context 与父子任务重复承载状态，不能把 1.69 亿解释成页面正文或同额非缓存成本。完整分析见 [Codex 编排 Token 消耗分析与三层重构方案](reports/20260929-codex-orchestration-token-analysis.zh.md)。

目标架构：

1. **Layer A — Deterministic Workflow Engine。** 已知的 hash/gate/cache/retry/deploy/verify 状态转换由持久化 state + receipt 驱动，stage 必须 idempotent；可唯一决定下一步时不调用 Codex。
2. **Layer B — Bounded Decision Agent。** 只处理未分类失败、多个合法恢复路径或质量问题归类等窄歧义；输入为版本化 State Packet 与 evidence refs，不携带完整 production conversation/tool history；输出必须属于 controller 给定的 allowlisted actions，state revision 变化后旧 decision 作废。
3. **Layer C — Codex Engineer。** 负责新功能、schema、未知 bug、pipeline 优化、实验、PR 与 review；正常周产不让工程上下文长期驻留。修复后把稳定规则下沉 Layer A/B。

需要实施并测试的改动：

| 测试 | 待改动 | 最小验收 |
|---|---|---|
| SPD6-TEST-A | 已知 stage transition 下沉确定性 controller；stage 提供 inspect/execute/verify 与 identity-aware reuse | 固定 happy-path fixture 从 source-ready 到 page-ready，runtime Codex orchestration turn = **0**；审批/hash/发布/HTTP gate 不减少；重复运行不重复发布或新增生产调用 |
| SPD6-TEST-B | 新增版本化 State Packet，仅含 stage、身份 hash、blocker code、允许 action、短计数与 evidence refs | 初始实验预算：serialized packet ≤ **32 KiB**、evidence refs ≤ **16**；大转写/长日志/完整 tool output/secret 不进入 packet；关键 gate 不因截断丢失 |
| SPD6-TEST-C | Decision Agent 使用结构化输入/输出、allowed actions 与 state revision | retry/open_revision/request_review fixture 通过；未知 action fail closed；模型返回前 state 改变则 decision 作废；歧义超预算后停止而非无限扩 context |
| SPD6-TEST-D | page_route、delivery_builder、local_tts_route 等改为显式输入合同，默认不继承父 conversation/tool history | 将父 context 人工放大 10×，子任务输入大小不随之同倍率增长；缺证据安全停止；父子 usage 分列且不与 SDK 聚合重复计数 |
| SPD6-TEST-E | 定义 page_ready/delivery_complete hard stop；海报、代码、文档/PR 默认成为后续 bounded task | page_ready 后 production controller 不再启动新生产 stage；后续工程任务只接 release receipt/必要引用；生产 token 报告在 hard stop 冻结 |
| SPD6-TEST-F | failure code + affected unit + receipt 持久化；已知 transient/partial repair/reuse 由 controller 处理 | 翻译组失败时未影响组新增调用 0；音频单元失败时未影响单元重新合成 0；upload/HTTP 失败时 ASR/翻译/TTS 新调用 0；重复同类失败不线性增加 Decision Agent turn |
| SPD6-TEST-G | 统一记录 Agent context 与生产调用口径 | 每次运行分别报告 total input、cached input、non-cached input、output/reasoning、decision turns、State Packet bytes、子 Agent usage、production API token、失败/重试 token、wall time 与质量 gate；不得只报 total token |

A/B 顺序固定为：**A 当前 Agent-heavy 基线 → B1 只引入 bounded State Packet → B2 Layer A + bounded Layer B → B3 加 page hard stop/工程任务拆分**。每轮只改变一个主要变量，并保持同一输入、同一语言、同一人工/质量/发布门禁。历史 9 月 20 日只能作为参考；若当前版本无法等价复现，不把旧数字冒充新的 A 基线。

候选验收原则：正常 happy path 可由 Layer A 表达时 runtime Codex orchestration turn 为 0；Layer B 不携带完整会话；生产 API token 不能因“省 Codex”而无界增加；不得通过减少语言、取消人工审核、跳过 QA/设备/发布门禁制造 token 降幅。具体百分比在真实基线形成后、A/B 前冻结，不预先承诺。


完整实施设计见 [三层编排重构：Pipeline、日志、验证与分阶段 Sign-off](codex-orchestration-pipeline-design.zh.md)。现有 codebase 审核结论是：这不是“两条独立并行流水线”，而是 **dependency-aware 业务 DAG + control plane**。Control plane 只在 dependency 满足时 dispatch durable job；job 运行期间应等待/退出，完成后重新读取 evidence。业务 DAG 内仅在依赖允许处并行，例如同一 frozen Layer 1 后的 zh/ko/es Layer 2、各语言已批准后的 Layer 3；Layer 4 前重新汇合。

**DEV-SPD-006 完整实施 Backlog**

| 子项 | 状态 | 工作 | 完成条件 |
|---|---|---|---|
| `SPD6-ARCH-01` | `in_progress` | 将现有 snapshot/recommendedAction 明确建模为 dependency DAG + deterministic controller | 依赖、convergence、human gate、waiting、terminal scope 均有机器可读状态；不改变现有业务 gate |
| `SPD6-ARCH-02` | `in_progress` | Layer A dispatch durable job、wait、reconcile、idempotency、retry budget、hard stop | outstanding job 不重复启动；exit 0 不代替 evidence；未知 outcome fail closed |
| `SPD6-ARCH-03` | `in_progress` | Layer B State Packet / Decision schema、allowed actions、state revision、budget | 只处理窄歧义；旧 state decision 作废；未知 action 拒绝 |
| `SPD6-ARCH-04` | `pending` | Layer C engineering run 与 production run 解耦 | engineeringRunId 独立；生产报表不混入 Codex 工程 token/time |
| `SPD6-LOG-01` | `in_progress` | accounting v3 已开始写入 executorType、dependsOn、blockedBy、ready/queue、workUnit/attempt/decision identity；DAG/critical-path 初始投影已实现，下一步接入 producer 完整依赖与等待证据 | 可重建 DAG 和 critical path；旧 v1/v2 历史仍可读 |
| `SPD6-LOG-02` | `pending` | 固定程序记录 script/hash/input/output receipt/runtime/CPU/RSS/cache | 固定程序耗时不记为 Codex orchestration |
| `SPD6-LOG-03` | `in_progress` | 模型调用记录 requested/actual model、role、input/cached/non-cached/output/reasoning、latency/attempt | 关键 model call usage 覆盖 100% 或显式 unknown；不重复计量 SDK 聚合与底层 receipt |
| `SPD6-LOG-04` | `in_progress` | bounded proposal 已记录 packet bytes/hash、引用/动作数量、预约/响应/验证/提交耗时；真实 SDK/model usage 与 packet 构建仍待接入，未知不补零 | 能单独得到 orchestration time/token；parentContextInherited 目标为 false |
| `SPD6-LOG-05` | `in_progress` | 生成 Weekly Pipeline Report JSON + Markdown | 同时给 end-to-end、critical path、active compute、human/external wait、production model、Decision Agent、engineering Codex、热点 work unit |
| `SPD6-VAL-00` | `pending` | 现有 synthetic/短 fixture dry run | happy path 0 runtime Codex turn；failure injection、stale decision、convergence、hard stop、账本重建全通过并生成 Stage 0 sign-off |
| `SPD6-VAL-01` | `pending` | 经授权往期视频约 2–3 分钟真实小片段 dry run | 三语真实 ASR/翻译/review/TTS/组装/Dev candidate；happy path 0 Codex turn；bounded decision 注入通过；相同输入 rerun 未影响单元不新增付费调用；Stage 1 sign-off |
| `SPD6-VAL-02` | `pending` | 连续 10 分钟真实片段 A/B | A 当前路径 → B1 bounded packet → B2 Layer A+B → B3 hard stop；同输入/模型/prompt/gate/cache 条件比较时间、token、质量、恢复；Stage 2 sign-off |
| `SPD6-VAL-03` | `pending` | 一篇完整往期视频 replay + guarded Dev delivery | 完整三语、人工 gate、Layer 4、Dev HTTP/Range/SHA、Web smoke、受控故障恢复、cold/warm rerun、旧资产保护；Stage 3 sign-off |
| `SPD6-ROLLOUT-01` | `pending` | 新周 shadow/guarded rollout + feature flag | 可切回 legacy_agent；首两周 enhanced logging；Production 仍按既有授权，不由新 controller 自动放宽 |
| `SPD6-IOS-01` | `in_progress` | backend-only / iOS contract gate | 每个 sign-off 比对 iOS 源码、App bundle、catalog/release client contract、权限/隐私；均未变时记录 ios_review_required=false；任一客户端变化立即转入 DEV-CICD-004/DEV-IOS backlog |

**开工前工业化缺口审查（已补齐设计）**

对照 durable workflow 的常见实现后，开发前补齐以下合同；详细设计、Epic、依赖和文件目标见 [完整设计 §19–22](codex-orchestration-pipeline-design.zh.md#19-工业界模式对照与本项目取舍)。

| 子项 | 状态 | 开发合同 |
|---|---|---|
| `SPD6-READY-01` | `ready` | workflowDefinitionVersion/stateSchemaVersion；in-flight run 固定版本，不兼容升级显式 migrate/finish-old/restart |
| `SPD6-READY-02` | `ready` | side-effect idempotency key + intent-before-side-effect + outcome-unknown reconciliation；覆盖 paid model/TTS/deploy/registry |
| `SPD6-READY-03` | `ready` | 每 stage timeout/heartbeat/no-progress/retryable/non-retryable/max-attempt matrix；不再只依赖统一长 timeout |
| `SPD6-READY-04` | `ready` | compensation/rollback matrix：reversible/compensatable/append-only/manual reconciliation |
| `SPD6-READY-05` | `ready` | bounded concurrency/backpressure：paid API、TTS、本地 CPU/RAM/GPU、queue fairness、同 identity 单 worker |
| `SPD6-READY-06` | `ready` | human approval correlation：run/stage/candidate hash/revision/reviewer/schema；新 revision 自动失效旧批准 |
| `SPD6-READY-07` | `ready` | Decision Agent security：packet allowlist、evidence-as-data、no shell/path/deploy control、action 二次校验、prompt-injection fixture |
| `SPD6-READY-08` | `ready` | trace identity 可映射标准 tracing：trace/span/parent/workflow/stage/workUnit/attempt/executor；critical-path projector |
| `SPD6-READY-09` | `ready` | Stage 2 前冻结 SLO/promotion gate；duplicate side effect/stale decision/missed mandatory gate 必须为 0 |
| `SPD6-READY-10` | `ready` | sign-off ownership 分 Engineering/Content/Release/Compatibility/Performance，自动化不得自签人工/内容门禁 |

**实施 Epic 与依赖**

1. **E1 Accounting/Trace foundation**：schema extension → critical-path projector → weekly JSON/Markdown report。无前置依赖。
2. **E2 Deterministic Controller**：versioned DAG → controller loop → durable dispatch/reconciliation → migration → feature flag。依赖 E1 schema。
3. **E3 Bounded Decision Agent**：State Packet → runner → validator → failure taxonomy。依赖 E1 + E2 workflow definition。
4. **E4 Reliability/Safety**：side-effect、timeout/heartbeat、backpressure、human correlation、crash-window tests。依赖 E2。
5. **E5 Validation harness**：Stage 0 → 2–3 min → 10 min A/B → full historical → rollout。按 E1–E4 能力逐级启用。
6. **E6 Compatibility gate**：freeze Web/iOS contract → automated compatibility diff → iOS review decision receipt。可与 E1–E4 并行，但 Stage 1–3 sign-off 必须执行。

Definition of Ready 已在完整设计中逐项勾选；剩余的 implementation branch/issue/owner 是“开始开发”的执行动作，不再是架构缺口。2026-09-29 冻结设计时，`DEV-SPD-006` 从 `pending` 更新为 `ready_to_start_dev`；2026-09-30 已有实际 draft PR 和组件回归，现为 `in_progress`。未完成的 canonical 执行、真实媒体与 sign-off 门槛按本页最新实施对照处理。

**分阶段 Sign-off 规则**

1. **Stage 0 — synthetic/现有短 fixture：** 不测真实内容质量，先证明 controller、dependency、logging、failure/recovery、安全停止。所有 deterministic happy path 不调用 Codex runtime。
2. **Stage 1 — 2–3 分钟真实小片段：** 片段必须含普通叙述、专名、经文/术语、长句、自然停顿和多个翻译/TTS 单元；走真实生产模型和 Dev candidate，但不 Production deploy。
3. **Stage 2 — 10 分钟连续真实片段：** 冻结同一输入、模型/prompt、质量门禁和初始 cache；逐步 A/B，不能一次改多个变量；形成 full-video 前的性能/质量阈值。
4. **Stage 3 — 完整往期视频：** 使用已有 frozen source/审核/发布参考的历史视频，在隔离目录 replay，再做 guarded Dev delivery；要求完整人工/HTTP/Range/SHA 和兼容 smoke。只有 Stage 3 签字后才进入新周 rollout。
5. **每级失败不得由后一级结果覆盖。** 修复后重新跑当前级并生成新的 sign-off receipt；sign-off 必须绑定 code SHA、config、source/slice、模型/prompt、初始 cache、结果 hash 和 reviewer。

**iOS / App Store 边界**

本优化目标是后端编排和 accounting。只要最终 diff 不修改 iOS 源码/App bundle，不改变旧 App 无法解析或语义不兼容的 catalog/Release/URL 合同，不新增客户端权限、SDK、隐私采集、背景行为或远程可执行代码，就不需要为了这次后台优化制作新 iOS build。每个 Stage sign-off 都必须重新跑 `SPD6-IOS-01`，而不是一次性永久豁免。若任何客户端代码/合同必须改变，立即撤销 backend-only 结论并进入 `DEV-CICD-004` 的 build/TestFlight/App Review 链。

**实施顺序与交付物**

1. **`DEV-SPD-002` + `DEV-TRACK-001`：流程图和可核对基线。** 列出接链、下载、范围审批、ASR／对齐、英文审核、三语翻译／机器复核／人审、TTS／筛查／排程／听审、构建／上传／HTTP／App 检查的实际入口及先后依赖。逐项标记实现／模拟／人工／未接通、输入输出 hash、最小工作单元、并发限制、缓存条件、重试范围与审核等待。冻结运行身份、样本、模型／prompt／策略、代码和初始缓存；区分执行、资源排队、审核等待、外部阻塞和返工，计算三语最长路径，不能把父子 span 或并行时间相加。分别报告首次执行、恢复后成功尝试及包含全部失败／修订的整周累计，完整用量不可得时只报已知小计及缺口。
2. **`DEV-SPD-003`：复用同一生产路径的三类演练。** 快速回放使用固定夹具和已核验缓存，检查合同及交付；真实片段选择含经文、专名、长句和衔接段落的几分钟素材，实际调用 ASR、翻译、复核和 TTS 并走各层门禁；故障演练在指定组／单元／发布步骤失败或中断后恢复，检查重复工作与新产物。先复用现有 CI 注入点，再补音频单元中断、坏缓存、上传及 HTTP 核验失败。追加记录开始、失败、重试和恢复事件，即使强制中断也保留已持久化证据；模拟用量为 0 不作为真实性能收益。片段通过后按 `DEV-TRK-002` 做完整周次验证，不从片段线性外推整篇提速。
3. **`DEV-SPD-004`：先缩小返工范围。** 从失败的翻译运行建立新修订，复用身份匹配的成功组，只重做失败及有上下文依赖的组，继续未执行组，并重新走规定复核／插件／准入链。音频修复记录具体单元、原因、旧 hash 和新 attempt，只合成受影响的完整自然句；重新排程／组装／整轨验证与重新 TTS 分开计量。以稳定单元身份核对复用，测试重排、重分组和策略变化造成的真实失效；不能靠忽略全局绑定扩大复用。临时故障采用有界退避，质量失败进入修订，未知付费请求进入状态核对；相同失败且无新证据不得无限循环。
4. **`DEV-SPD-005` + `DEV-SPD-001`：在基线上逐项优化。** 先减少重复上下文、无变化轮询、已知规则的模型判断和无效重试，再比较有界并发及模型分工。调度传最小必要的状态摘要、失败单元和证据引用，由确定性程序执行已知规则；翻译／复核仍保留所需英文上下文、术语、经文及质量合同。提示词或上下文改变须有版本与质量回归；缓存命中减少实际生成或费用，不自动等于总输入 token 下降。每次只改变一个变量，记录回退方案；基线形成后、实验前冻结接受阈值和调用预算，报告时间、token、费用及质量的取舍，不预设全部同时下降。

**整周 token 统计口径（`DEV-SPD-005`，采集由 `DEV-TRACK-001` 承接）**

- 以同一周次／来源／语言关联所有 `runId`、恢复 attempt 和 revision，统计到约定交付终点；保留成功、失败、废弃修订及返工的实际消耗。范围包括 Supervisor／Codex 调度、子 agent、ASR 中可获得的 token、翻译、机器复核、筛查模型及其他流程模型调用；编写工具的开发对话与正式生产调用分列，不能把编排消耗遗漏后称作流程总量。
- 按模型、角色、层、语言、组／单元、尝试记录输入、其中缓存输入、输出及可得推理 token。按 provider 口径去重：缓存输入是输入的子集、推理是输出的子集时不再相加；同一响应或 SDK 聚合与底层收据不能重复计算。本地磁盘缓存复用不重新计入旧调用，但旧调用若属于本周统计范围仍计一次。无法证明 SDK 与底层去重关系时分列而不相加。
- 核实实际缓存命中，而非仅凭 `--reuse-from`／`--resume-cache-from` 存在就计为命中：当前 Layer 2 某些 span 的 `cache_hit` 标志依据复用参数设置，未开始组仍可能发起新调用。补充实际缓存来源、复用响应 ID、新调用数与用量证据，并覆盖“部分命中、部分新调用”的恢复测试，不能从该布尔值推算省下的 token。
- 无法取得的 Codex／子 agent／失败请求用量为未知，列明缺失调用数、覆盖率和来源；调用总数也未知时不伪造覆盖率。迟到 usage 只读补录并去重。仅有音频计费秒数的 ASR、无 API token 的本地 TTS 单列，不换算成 token。跨模型汇总是观察到的用量汇总，模型 tokenizer 与单价可能不同，不能代替费用或账户额度。
- 交付表同时列出完整性、整周已知总 token、非缓存输入／输出拆分、失败／返工 token、调用数、每个合格源单元或每分钟源视频的用量、端到端时间和人工修订分钟数。不同模型实验以相同工作量及质量门禁比较；未完成组保留在计划总量和失败栏，另报完成量，不能通过少做工作制造节省。实际费用另按可核实价目和收据统计，实验成本与每周生产成本分列。

**恢复与优化验收**

- 指定一个翻译组失败后恢复：未受影响且通过身份校验的成功组新增付费调用为 **0**；失败组按规定修订，其他语言不重做。
- 中断一个音频单元后恢复：已验证且未受影响的单元重新合成为 **0**；坏音频进入可追溯的新尝试，旧证据保留。修改时长后重算所需排程／字幕并检查整轨，不把“免重新合成”当作“免重新验证”。
- 上传或 HTTP 核验失败后恢复：ASR、翻译、TTS 重跑为 **0**；重试受影响的交付步骤，并按基线时效重新核验必要证据。进程重启和重复调度不产生重复发布或未知重复付费。
- 源身份变化仍按合同使所有语言下游失效；文字／音频修订按语言和上下文依赖重开。人审收据默认整候选失效，只有已证明独立的 `connected_blocks` 可局部保留。保持三语音频齐备后发布的汇合点，HTTP、设备、现场分别留证。
- 并发与模型实验报告包含成功率、质量问题、恢复后总时间／token、审核修订时间和样本波动；优先完成已有 Sol→Sol 盲评及 Luna 结构失败实验，并核清调度影子模式的状态规则，再决定新路由。新模型／提示词使用独立版本和同批对照，正式 Astra→Sol 与 Qwen TTS 不因 backlog 登记而切换。

<a id="progress-eta-followup"></a>

### 总体进度与剩余时间：先实现，再恢复本轮诊断

**2026-10-01 新增要求，状态 `pending`（仅文档，尚未实现）。** 归属既有 `DEV-TRACK-001`（进度投影与采集）、`DEV-SPD-002`（工作量／耗时基线）和 `DEV-SPD-001`（资源约束关键路径），沿用 Tracker 的 `TRK-002/003/005b/006`、`SPD-006`，不新增 Epic、独立看板平台或第二套调度器。

**本轮后续决定：用户明确要求放宽额度、继续跑完全程以暴露问题，已完成真实三语 Dev preview，见[续跑报告](reports/20260930-dev-180s-continuation.zh.md)。下方暂停检查点是历史快照，不是当前暂停指令；完整 DAG、进度／ETA 和 live Agent 能力仍待实现验收。**

**较早顺序（2026-10-01）：先实现有界 Prefect 可执行 DAG、进度／ETA 和 Agents API 只读诊断接口，再恢复本轮单次 180 秒 diagnostic／dry run。** 当时此顺序取代“本轮结束后开发”的要求：主线程在用户 00:52 条件指令后，于 00:53:41 报告 L2 为 0/39、TTS 为 0、无在途请求／新增调用，真实续跑已暂停。这是主线程提供的当时检查点，不是本页实时监测或整轮未执行的声明；原 ASR、source/window、代码版本、缓存、收据及预算账本均保留。续跑已核对输入/版本绑定、已知终态、独立 attempt 的预算与期限；不把等待、心跳停止或未知结果当作安全重启许可。本文不声称扩展已启用，不给出当前总体百分比或 ETA。试点边界及原顺序见[试接合同](prefect-agents-diagnostic-pilot.zh.md#sequencing)。

#### 冻结分母与进度语义

在既有私有运行账本中增加**版本化只读投影所需的计划快照**：绑定 `runId + source/window identity + target + selected locales + delivery endpoint`、DAG definition/version/hash、稳定 work-unit IDs、依赖、适用门禁、初始 revision，以及 `planVersion/planHash/weightPolicyVersion`。以上是待实现字段语义，不表示现有 schema 已支持；扩展须走兼容 profile／版本迁移，旧账本与历史收据不改写。

- 冻结原计划工作集合 `U0`、每单元权重 `w(u)` 和总分母 `D0 = sum(w(u), u in U0)`。权重须为有限正数，单元 ID 唯一；空适用集合为 `not_applicable`，不能除以 0 或显示 100%。同质单元可用等权；跨阶段权重取冻结的同类历史服务耗时基线，保留来源、样本数及冷启动假设。权重衡量计划工作量，不是内容质量、费用或完成时间占比。共享 L1 只计一次，zh-Hans/ko/es 分支独立计量；每个所选 locale 的 L3（含允许纯文字的显式 `audio_unavailable`）仍在计划中。
- 分组／单元总数尚未确定、权重依据不足或计划范围不完整时，总体百分比为 `null/unknown`，显示已知阶段计数和缺口，不拿当前已发现文件数当分母。估时基线可以随本轮样本更新，**冻结权重与分母不能随之漂移**。
- 总体条命名为**“计划工作已处理进度”**：`100 × sum(w(u) × processed(u)) / D0`。`processed` 只在身份匹配、无冲突的终态执行／有效缓存复用证据存在时取 1；执行失败也可表示“已处理”，必须同屏显示失败、阻塞和审核状态。待执行为 0；未知结果、缺失或冲突证据导致状态不可判定时，受影响百分比为 unknown，仍展示已证实数量和 `unknownUnits`。退出零码、心跳、时间流逝或文件存在都不能单独计为完成。
- 分开显示 `processed done/total`、`reviewPassed done/total`、`actualHumanApproved done/total`、`simulatedHumanApproved done/total`，并给出各自适用单元集合／分母。机器审核通过需绑定**当前候选 revision/hash**的有效 Review Receipt；真实人工批准需独立有效人审收据，模拟批准永不计入真实人审或正式准入。诊断／synthetic／真实调用模式同时标识；不适用为 `not_applicable`，未知不是 0%。处理进度到 100% 也不能自动写业务 `complete`、发布、设备或现场通过。
- retry/repair 不新增原计划单元，不将同一单元重复加到分子或分母。单列 `reworkUnits/attempts/elapsed/token/cost`，保存旧失败、新 revision 与依赖闭包；修订使当前机器审核／人审通过计数按既有失效规则回退，历史“曾处理”事实保留。新内容、增减 locale、改变终点或单位拆分导致范围变化时生成新 `planVersion`，记录旧／新分母、变更原因和单元映射；不覆盖旧快照，也不把两版百分比当同口径连续曲线。

#### 每阶段／语言的可复用数据

| 观察面 | 拟议投影及复用来源 |
|---|---|
| 阶段、语言、工作量 | 沿 [Tracker 账本](four-layer-production-tracker.zh.md)及 [four_layer_progress.py](../packages/production/src/tongxing_production/observability/progress.py) 的检查点/history/doneUnits/totalUnits，补齐计划单元到 phase/locale/revision 的映射；每格显示上述分开的 done/total、pending/running/failed/unknown 数量 |
| 尝试、阻塞、因果 | 复用 [LOGC-01—07](workflow-accounting-log-contract.zh.md) 与 [RQC 日志 profile](rqc-accounting-profile.zh.md) 的 workUnit/attempt/revision、executionStatus/reviewVerdict/admissionStatus、dependsOn/blockedBy、request/response/reconciliation 身份；显示 retry 数、脱敏 blocked reason 和对应证据，不从缺失日志猜成功 |
| 存活与进展 | 复用 [现有 L2 liveness](canonical-layer2-liveness.zh.md) 的 exact job/request binding、heartbeat sequence、progressSequence 与 policy；同时显示最近心跳、最近真实单元进展、观测时间及 freshness。心跳不增加完成量；其他层无此证据时为 unknown，不宣称全局心跳已接通 |
| 耗时、缓存与资源 | 复用 [记账规则](workflow-accounting.zh.md)、[four_layer_measure.py](../packages/production/src/tongxing_production/observability/measure.py) 与 [Weekly DAG 投影](../tools/ops/weekly_pipeline_report.py) 的可信 elapsed、dependency/queue、模型加载、缓存复用及真实并行区间；读取实际 worker/资源容量与队列证据，缺项明确列出 |
| 费用与用量 | 沿既有 provider/SDK 去重口径展示累计 token、`known subtotal`、unknown/conflict/coverage 和额外返工费用；原始尝试均保留。本地缓存不是新模型调用，缺 usage 不补 0，不将模拟费用当真实费用；费用估算、实际账单与预算预留分开 |

聚合只读上述事实，沿已有本地摘要／Weekly report／脱敏 Tracker projection 输出，不将原文、私有路径、完整 hash 或自由错误正文送入公开页面。缺失字段通过既有 producer 计量接线补齐，不能为“补数据”重新调用模型、回填文件时间或改业务身份。重放同一账本应得到相同计数；实时 `updatedAt` 与原事件时间分列，重新渲染不能把旧证据刷新成在线。

#### 剩余 DAG 的资源约束 ETA

1. **明确估计终点。** 以冻结计划的剩余 DAG 和当前有效产物／批准为输入，区分“机器工作到下一门禁”和“到约定交付终点”。真实人审等待、未知外部请求结果、服务中断或不可确定的恢复／发布窗口使受影响的交付 ETA 为 unknown；可以另列已有证据的子图或条件情景，但不能把它标为整轮完成时间。
2. **建立可比耗时样本。** 按阶段、实际模型／runtime、locale、输入长度或组／单元规模、冷／热启动、缓存状态、设备与并发配置分桶。使用完成且时间可信的同类历史服务时长，并由本轮已完成单元更新速率／分布；样本计数按独立完成单元去重。失败尝试／重试退避、排队、人审与模型加载分别估计；正在运行的尝试是未完成观测，不能当成功样本。诊断中的真实模型耗时与模拟步骤分列，模拟人审的零等待不进入真实人审基线。
3. **投影实际可运行的剩余排程。** 串行依赖累加服务／必要等待；真正并行的分支取汇合前最长完成路径。按照实际启用的并发上限、共享 API／CPU／GPU／模型资源、当前占用和前方队列，在依赖 ready 与资源 available 两者都满足后才估计开始时间；资源竞争可使两条业务独立分支串行。队列等待只计一次，不能把父子 span、并行 wall 或资源等待重复相加，也不能因有三个 locale 就假设三路已并发。此排程仅用于估计，不 dispatch、抢占或调整 concurrency。
4. **覆盖恢复并保留未知。** 已验证缓存只估核验／读取成本，不再估完整生成；已确定且获准的剩余返工按真实依赖加入 ETA，但不改 `D0`。未来可能返工只作带假设的范围／情景，不预授重试预算。活动阶段的剩余服务时间按可比已完成单元与实际进展更新；不能因经过历史均值就倒计时到 0。缺依赖、未知队列/资源容量、跨时钟不可信、无完成样本或 stale/outcome_unknown 时，不能伪造完整 ETA。
5. **输出区间与可信度。** 每次估计同时给出 `remainingSecondsRange`／对应完成时间范围、`sampleCount`（历史／本轮、分桶覆盖）、`confidence`、`assumptions`、方法／基线版本、计划版本、`updatedAt` 和输入证据截止时间；说明区间方法与校准误差，区间不是保证。冷启动无可比历史时，仅在有显式人工先验／可解释粗基线时给低置信宽区间，否则 unknown。局部高置信不能掩盖关键路径上的未知；日期用带时区值，不声称本轮已有可用 ETA。

#### 开发顺序与验收夹具（待实现，本文未运行）

按上述更新顺序，先完成 `TRK-002/005b` 的版本化计划／事实映射与缺口标识，再完成 `TRK-003` 的只读进度与 ETA 投影，最后由 `TRK-006`／`SPD-006` 校准历史预测与实测误差。优先重放脱敏固定事件与 fake clock；真实模型／设备验证需按原有任务和预算单独执行，不能由此 backlog 自动发起。

| 固定夹具 | 预期验收 |
|---|---|
| 并行 | A=4 秒、B=6 秒，均无前驱且有独立空闲资源；join=2 秒、依赖 A/B。确定性夹具剩余时间为 8 秒，不是 12 秒；两分支单元各计一次 |
| 串行／实际容量 | 同图但 A/B 共用容量 1 且顺序已知，join 在两者之后：12 秒；不能按 DAG 可并行性忽略资源串行 |
| 排队 | 上述容量 1 的唯一资源还有 3 秒已知占用：15 秒；去掉可靠队列／占用证据则总体 ETA unknown，不能默认立即开工 |
| 重试／修订／缓存 | 原计划两等权单元，A 失败后新 attempt 修复与重审；A 的计划处理量最多 1/2，额外尝试、返工时长及成本单列。旧 hash 审核不能批准新 revision；有效缓存不新增调用／费用，失效缓存不能算复用成功 |
| 状态与人审隔离 | processed 已满而 review 有 needs_rework 或尚无人审，业务仍阻塞；simulatedHumanApproved 增加时 actualHumanApproved 不变，正式包／Gate 不获批准 |
| 心跳与 stale | 心跳递增但无工作进展时完成量不增；超过绑定 policy 的 freshness／no-progress 界限，展示 stale/unknown 原因并撤下受影响 ETA。投影更新不能恢复活性或续期任务 |
| 未知结果／停机／人工等待 | 缺 finish、outcome_unknown、外部 outage 或人审待回复：对应 ETA unknown，保留已知子计数、费用小计与未知缺口；不盲重发、不填零成本或固定人审分钟数 |
| 分母变化 | 冻结 10 个等权单元后计划扩为 12，必须新版本、原因及映射；旧版 5/10 不被改写，新版按映射显示 5/12，不展示成同口径“进度倒退”或隐匿新增范围 |
| 样本与缺测 | 冷启动、只有缓存样本、跨模型／locale／长度不可比、缺时钟或队列证据分别降级低置信／unknown；缺分母显示已知 done/unknown total，不输出假百分比 |
| 重放与行为不变 | 乱序、重复、冲突、迟到收据按现有日志合同处理；相同证据的计数稳定。开／关投影及重放前后，dispatch／模型调用、重试策略、审批、缓存身份、预算预留／消费、业务 artifact 与业务决定完全一致；唯有观测输出可变 |

本项完成需要绑定实现 commit、夹具结果、缺测降级和预测校准报告；文档齐备不关闭 `DEV-TRACK-001`／`DEV-SPD-*`，不提升任何生产或人工验收状态。

<a id="prefect-diagnostic-pilot"></a>

### 有界 Prefect DAG 与 Agents API 只读诊断试点

当前运行证据与未解决项见[三分钟真实诊断 follow-up](#dev-180s-diagnostic-followup)；下方为设计登记时的范围与状态，不能作为当前 live 集成通过的证明。

**2026-10-01 设计登记，状态 `pending`（实现由独立分支交付，本文不声明已接通）。** 这是现有 `DEV-SPD-006` 的窄试接，不新建调度平台或重写 producer。原方案的[顺序](prefect-agents-diagnostic-pilot.zh.md#sequencing)是先完成本地实现／固定夹具，再恢复诊断；用户后续授权继续测试，本轮已通过独立桥接交付 preview，不能据此关闭本项。完整接口、官方依据、失败矩阵和退出条件见 [Prefect + Agents API 试点合同](prefect-agents-diagnostic-pilot.zh.md)。

| 既有子项 | 此次新增工作与验收边界 |
|---|---|
| `SPD6-ARCH-01/02`、`SPD6-READY-02/05/06` | Prefect flow/task 仅包装现有 DAG node、durable job、receipt、预算与 gate；保持单一 controller 执行授权、本地 GPU 容量和人审身份约束。覆盖 API 响应后收据前崩溃、worker 重启、人审等待重启、并发预算争用；未知结果不自动重发付费请求 |
| `DEV-TRACK-001`、`DEV-SPD-002/001`、`SPD6-LOG-01/05` | 复用上节冻结计划／进度／资源约束 ETA 与既有日志，关联 flow/task/job/workUnit/revision；Prefect task completed 不能替代业务完成、机器审核或真实人审 |
| `SPD6-ARCH-03`、`SPD6-READY-07` | Agents API 仅诊断脱敏日志、失败单元引用和版本差异，输出 cause/hypothesis、evidence IDs、confidence、impact、affected units、suggested repair；固定 validator 拒绝过期／越权建议，controller 另行授权执行。诊断 agent 无修改、重试、内容生成、人审或发布权限 |
| `SPD6-LOG-03/04`、`SPD6-VAL-00` | session/turn/call 与证据关联、缺测费用保持 unknown；先运行固定／mock 故障矩阵。当前 $40 运行预算不包含新 Agents API 试点调用，真实诊断调用须另定模型／限制／独立批准预算；本次文档工作无真实测试或模型调用 |

本试点不改变既有 `DEV-EXP-004` Harness/Terra A/B，不启用生产云部署、定时调度或 rollout；真实诊断与生产／设备／现场验收分别留证。

## P2：实验与非阻塞扩展

| ID | 工作 | 当前状态 | 边界 |
|---|---|---|---|
| `DEV-EXP-001` | Gemini 音视频 sidecar／事件分类 | `in_progress` | 继续 Discovery/shadow；没有人工 Gold 和按类别质量证据前，不改写 Layer 1、翻译、TTS 或发布状态。 |
| `DEV-EXP-002` | VoxCPM2、MOSS、AuK 等 TTS challenger | `pending` | 只做同输入盲听 A/B；不能因为短样本更好替换 Qwen3-TTS SFT 正式 checkpoint。 |
| `DEV-EXP-003` | Cloud Run、笔记、金句与历史回放 | `pending` | 不阻塞四层 Dev 周产或独立 live session；引用必须保留 source unit 与 timecode，历史 Cloud 方案不自动成为当前部署方向。 |
| `DEV-EXP-004` | DeepSeek Harness／Terra 调度 A/B | `pending` | 先隔离比较 CUV 状态检查、工具调度和恢复；保持生产翻译／核验模型及人工门禁不变。未测量前不替换正式入口。详见[实验提案](scheduler-harness-ab-experiment.zh.md)。 |
| `DEV-CICD-005` | 评估将受控 CD 迁到 GitHub runner | `pending` | 先证明大媒体候选可恢复、短期凭据、环境隔离、同站点串行、审核收据和回退均可在 runner 重现；未通过前保持本机受控 CD | [CI/CD backlog](ci-cd-backlog.zh.md) |

## 专项文档归属

| 文档 | 现在负责什么 | 不再负责什么 |
|---|---|---|
| [四层制作 Tracker](four-layer-production-tracker.zh.md) | 单次生产检查点、证据、耗时、阻塞和 ETA | 全项目 Dev 优先级 |
| [Layer 2/3 backlog](multilingual-layer-2-3-backlog.zh.md) | 文字与音频 producer 的原子实现、schema 和验收 | 跨层排序 |
| [Layer 4 backlog](multilingual-layer-4-delivery-app-backlog.zh.md) | catalog、发布、Web／App 交互和验证矩阵 | Layer 1–3 优先级 |
| [iOS backlog](../apps/tongxing-ios/BACKLOG.zh.md) | 原生客户端详细需求与平台验收 | 上游内容／音频完成声明 |
| [分支与 Firebase 环境](development-branch-and-firebase-environments.zh.md) | Dev／Production 隔离和晋升规则 | 某次发布已完成的证明 |
| [CI/CD backlog](ci-cd-backlog.zh.md) | 上述 `DEV-CICD-*` 的执行步骤、依赖和验收样例 | 顶层优先级及具体周次／设备的运行状态 |
| [RQC 完整设计](generation-review-gate-design.zh.md)与[开发 Backlog](generation-review-gate-backlog.zh.md) | 生成/只读审核/固定门禁/返工的私有合同、D1—D8步骤及分级验收 | 新顶层排期、生产策略切换授权或任何已完成声明 |

## 2026-09-30 至 10-01：实施证据补充

本节原先接在 2026-06-22 会众字幕早期 backlog 之后；那份早期 backlog 已移除（保留在 git 历史中），其中仍有效的需求由 `DEV-LIVE-001` 和 [Live POC 说明](../experiments/local-live-poc/README.md) 承接。以下段落是 09-30 至 10-01 的实施证据，按原样保留。

2026-09-30 实施证据：[PR #122](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/122) 在 #121 基础上修复 v3 分类/字段/导入校验，新增 E1.2 DAG/slack 与 E1.3 JSON→Markdown 初始投影、E6 commit-bound 保守快照。状态为实现中：模拟单测不是 producer 全覆盖，不是 Stage 0–3 人工 sign-off。真实 source/locales/page-ready 计量、controller/Decision Agent、真实媒体阶段与合同变化后的 decoder 验证仍待后续证据。

E2 后续批次：版本化 action registry 与 opt-in deterministic controller 已开始接入既有 `legacy page_release` adapter；默认 shadow、page_ready hard stop，复用 durable jobs/admission locks/outcome reconciliation。canonical 四层 DAG/三语汇合、E3 Decision Agent、迁移收据与阶段人工验收仍待实现，不能按 legacy fixture 关闭 DEV-SPD-006。

2026-09-30 后续实现证据：canonical 四层/三语定义已有纯 planner；Source/Text/Audio 与现有 formal-dev Release candidate 的真实 validator 已接入[只读 package inspection](canonical-package-inspection.zh.md)，验证独立批准、媒体/时间表/逐句文本与 revision，并保留 lane isolation。E3 已有 bounded packet/allowlist/stale decision 验证及单次注入 responder 的 proposal 接口；E4 已加入真实子进程 crash-window 与 intent/receipt 恢复测试。上述证据是本地 synthetic 测试及 shadow inspection，尚无 canonical durable dispatch、完整跨进程 DAG/accounting、生产 Decision Agent runner、迁移/并发资源策略或 Stage 0 人工 sign-off。E1–E6 子项仍按各自完整完成条件保留未完成状态；真实小片段、10 分钟、历史完整视频、真机与现场验收不能据此关闭。

E1 producer 后续批次：已接入真实 L2 同组翻译→审校 span、L3 模型加载→推理→校验 span，并以缓存恢复与模拟音频测试验证；跨 layer/source/queue 尚不完整，SPD6-LOG-01/03 保持实现中。#122/#123 审查回归覆盖冲突 usage、非法 dependency-ready、shadow 无文件变更以及 bridge/candidate 身份变化，不能替代新 head 独立审查或真实媒体分阶段 sign-off。

E2/E3 契约后续批次：canonical definition 已编码共享 source、zh-Hans/ko/es 独立 Text→Audio→Page、显式 text-only Layer 3 与 delivery terminal 汇合；纯 shadow planner 测试按 source/单语身份失效，不读取 tracker 作为批准。它只消费本地 validator adapter 的观察，尚未接入真实 package inspection/durable dispatch，dispatchEnabled 固定 false。Bounded Decision 契约限制 32 KiB/16 refs/一个 structured turn、两次以内预留预算，固定 failure/action/reason allowlist、hash-only evidence、二次 revision/approval identity 检查，fake responder 与真实锁/预留文件验证 crash 后不重放。未接 SDK、没有付费模型或 mutation tools，返回 proposal 仍须原有锁内业务 admission；不是生产 E2/E3/E4 全验收。

E4 crash-window 证据补充：新增真实短子进程在本地 side effect 已发生、success receipt 写入前/后直接退出的测试；前者返回 uncertain，后者保留 succeeded，复用同一 identity 都不重新执行。另验证 controller 在 durable intent 后/dispatch 前、job success 后/controller commit 前中断并重建实例，均要求 reconciliation、不凭 exit 0 宣布 page-ready。40 项相关本地回归通过；这些是惰性文件 fixture，不代表真实发布、付费模型、真机或人工验收。

Canonical package adapter 第一批：Source/Text shadow inspection 已复用生产 Source/Anchor、完整 source/candidate schema、policy、机器 review 与独立人工 receipt validators，额外核对冻结 transcript 与 source review evidence。纯读取真实路径，输出只含 identity hashes 与固定诊断；缺/过期 policy/candidate/review 按语言阻塞。Audio/Release inspection 与任何 canonical dispatch 仍未接通；文本批准不会生成 voice authorization。

监督执行已启动：先完成第一批三语真实单组验收（六次返回请求，重启零新增），再整合后续修复并运行 fresh 三分钟 Dev 全链路。当前实现与证据边界见[监督验收记录](reports/20261001-dev-diagnostic-supervised-plan.zh.md)。尚未通过整链路或正式门禁的条目继续保持 in_progress / waiting_evidence。

2026-10-01 监督续跑新增实际证据：第四只读Agent合法final=needs_more_evidence（004真实合同验收通过、400根因仍证据不足）；v5历史账本1730059字节/v6 DAG计划559435字节误用private reader分别归006/005，均0新provider；只扩大版本化aggregate读写。v6 blocked状态真实Dev部署、298资产HTTP与Range通过、三语Chrome禁播/无误导通过；安全reason映射及长HTTP数值进度归009/008/013。原生合成与ready完整播放仍待下一恢复，007正式听审/同步/设备/现场未执行。完整收据见监督报告。


## 2026-10-01 监督续跑更新

实施和真实验收以[监督计划及证据](reports/20261001-dev-diagnostic-supervised-plan.zh.md)为准，原问题观察保持原时间边界。

- `DEV-DIAG-004`：真实只读Agent第四phase已完成两次实际工具提交及最终诊断合同核验，唯一root completed；诊断为needs_more_evidence，因为旧HTTP400正文缺失。只读诊断没有生成、人审或发布权限，四phase成本仍unknown，观察预留保留。
- `DEV-DIAG-005/008/014`：v7真实Source-cache→韩语/中文13组最终文字→26个原生WAV→Dev300文件HTTP全部SHA/Range206已经观察。西语派发前守卫失败，三语join仍blocked；Chrome两语仅短播放，整轨三语验收尚待续跑。原sox启动问题在冻结native runtime中已解阻并真实加载/合成；不得继续将两语状态写为原生尚未运行。
- `DEV-DIAG-006/010/013`：新增派发前Git/tree身份witness，守卫内不用Git子进程；精确受控失败blocked，未知结果及日志写失败仍保守处理。Layer2 v2可复用同闭父普通返工最终修订；完整直接原生v3 lane可按worker v4独立历史proof重绑定，必须在新attempt完整冻结后实际复验。旧预算、期限、42项D5未知保留。
- `DEV-DIAG-007`：继续保持waiting_evidence。诊断试听与default-pass不关闭正式逐单元回转写、疑点人工裁决、整轨听审、同步、正式Audio/Release、设备与现场验收。将这些作为正式交付的独立验收项，不能用本次preview验收替代。

本次用户已授权按plan持续开发和续验；下一恢复局部修西语并复用已验证中韩产物，完成同一Dev诊断页三语整轨浏览器播放，再更新上述软件诊断项终态。


### 2026-10-01 旧 v7/v8 监督验收最终对账（历史范围）

`DEV-DIAG-001–006/008–014` 的本次隔离诊断软件范围已完成实现、定向回归和相应真实路径核验；`done`不关闭既有正式Layer1–4/Prefect/Agents执行权限或完整性能项目。旧HTTP400正文缺失，原供应商精确原因仍无法追认。008通过的是已记录因果/终态/单调时钟合同，资源/provider排队没有真实测量；新收尾空档明确留在015，不冒充完整ETA。

- 39组最终机器/完整语言插件/admission通过；v7/v8合计39个真实native单元，本轮13新合成+26缓存完整核验，人审pending。
- Dev301文件HTTP内容SHA/源Range通过；旧295资产无丢失、正式catalog未改。真实Chrome三语音轨和180.013秒源视频均从0、1倍速到ended；旧周次观察5秒进度。初次浏览器工具按钮遮挡/未处理watch退出已保留，只修工具后独立重测，不作为产品故障或人工听审。
- 首次ready汇合的Fresh/legacy Source目录错误已修复。闭父只读恢复检查三语交付通过，0新provider/ASR/Text/TTS/MFA/账本写，原920个证据文件不变。原v8 final=incomplete/失败日志仍保留，恢复报告独立绑定旧执行与新检查器；没有重新发布App中的恢复状态标记。
- 本轮2条provider returned、0unknown、新D5为空；累计业务387请求/84,563,795 microUSD保守占额，Agents四phase8M观察预留另保留，旧42项未知不退款/不补结算。费用缺测仅报已知小计。
- `DEV-DIAG-004`真实只读Agents完成工具提交和final合同核验；needs_more_evidence是缺少原400正文的正确诊断结果，不代表故障根因已确定。Prefect实际SDK引擎测试仍为可选skip，不把固定Python DAG等同引擎验收。
- `DEV-DIAG-007`继续waiting_evidence：正式源文/译文/术语人审、逐单元回转写与疑点裁决、人工整轨听审/语言质量/同步、正式Audio/Release、物理设备与现场逐项验收；诊断default-pass和浏览器播放不能替代。

证据与验证边界统一见[监督最终报告](reports/20261001-dev-diagnostic-supervised-plan.zh.md)。私有模型/媒体/日志/账本留在ignored artifacts，不进入Git。

PR #198 首轮CI进一步发现旧CLI夹具缺runtime/checkpoint声明，补齐后暴露live preflight只读scope遗漏`binding`属性；两项均已修复，守卫不放宽。相关48项回归47通过、1本地可选Prefect SDK跳过，0真实API/模型调用；原失败保留，远程实际引擎及测试结果以最新PR head检查为准。此项归入既有诊断入口修复范围，详见报告的PR CI记录。

收尾head `885d0f1` 的实际Prefect SDK CI157项全部通过，仍只证明模拟/本地回放引擎合同。随后dev合入PR #194图标更新：保留新SVG按钮及diagnostic文案两者，补齐Dev snapshot固定15个UI资产依赖（包括真实旧baseline遗漏的fingerprint-diagnostics.mjs），避免旧baseline缺icons模块/精灵图。此项归入DEV-DIAG-005交付兼容；原v8发布/完整播放版本与新合并代码验证分开，正式catalog/旧媒体/历史证据不改。

最新CI还发现两处旧测试兼容：POC父修订测试误取时钟workload，现精确选render_output；历史actual-trace测试逐项验新增clock/telemetry缺测字段后完整比较旧合同。生产指标、收据守卫和历史报告未变；全POC346项、报告/时钟90项及最终15资产快照20项定向回归通过，原失败保留。

CI环境还暴露工具下载占用原job期限：18ae2f0的root-0已通过1609 tests/8可选skip；Prefect安装阶段被10分钟上限取消，root-1安装后测试被20分钟上限取消，均保留日志且不冒充完整测试终态。仅将CI job上限改为30/40分钟，测试和业务provider预算/期限/守卫不变；归入既有诊断验证接线，最终远程结果以最新head检查为准。


<a id="podcast-log-audit-followup-20261003"></a>

## 2026-10-03 播客逐轮日志审计：证据与验收补充

依据[Layer 1–4 复盘的逐轮审计](reports/20261003-podcast-layer1-4-retrospective.zh.md#2026-10-03-逐轮日志审计补充)。本轮读取 20 个 accounting JSONL、235042 条事件、22 次运行；业务账本 11707 次 API attempts，另有 234 条已保留但未接入账本的请求/回复收据，已知业务请求下限为 11941。早期中文 r1–r4、部分 speaker-hypothesis batch 及其他子 Agent 遥测缺口保持 unknown。本节沿既有 ID 补充，不新增 Epic；只回写证据和待验收要求，不关闭任务或改变生产、审核、设备/现场资格。

| 复盘证据 / 优先级 | 既有任务及待交付 | 可核验关闭条件与限制 |
| --- | --- | --- |
| F01 / P1：执行分支成功，dev 缺 producer | `DEV-L3-001/004`、`DEV-DIAG-017`：将实际双讲员 renderer/audio builder/schema 整理为正式入口可消费的版本化实现，落实 R05/R06；保存原分支及产物恢复路径。准备基线 `dev@d31cdc2` 缺三个文件，代码在 `codex/stage2-activation-packet@e8218e7`。 | 提供合并 SHA、schema/迁移及正式入口端到端消费收据；校验 speaker/checkpoint/text/audio hash、不同单元数、完整解码及 reader 兼容；中断恢复只复用匹配完整 batch。既有 branch 产物/文档合并不自动满足正式 worker 验收，也不默认重新生成三语全文。 |
| DAG / P1：局部边不代表全层接管 | `DEV-DIAG-008/017`、`DEV-SPD-002/006`：沿既有 typed completion leaf 和真实调度主验收，将当前 canonical source/revision 与各 locale 的 L2→L3→L4 输入、调度决策及产物关联。 | 本播客 60808 条边全部 producer-local、跨 run/workflow/file 为 0、decisionId 无值；该基线不关闭完整 DAG。旧 approved 包即使内部一致也在新付费请求前拒绝；改变源/locale revision 时正确失效受影响下游，留下真实 decision 与完成叶/产物依赖，未知 critical path 保持 partial。其他运行/mock 的跨进程边不外推本播客。 |
| F02 / P1：语义上下文夹具 | `DEV-L1-001`、`DEV-L2-001`：沿 R04 保留 ES And Him / Let's，补 KO them 的 referent uncertainty 和前后 unit 上下文；repair brief 绑定检查项及证据。 | 对照真实失败与修复译文，覆盖独立完整意义、指代、禁止新增含义与有限受影响组恢复；保留未解决疑点。目标语失败不自动修改已批准源边界；若需源裁定，按音频及 source revision 合同执行。And Him / Let's 已登记，不再称新增遗漏。 |
| F03 / P1：中断/诊断保真 | `RQC-04`、`SPD6-LOG-05`：以中文 r11 KeyboardInterrupt 和中文 r8/ES 换源 r3 的缺 message 异常为真实夹具；分列 execution/review/admission、actor/reason 与安全异常摘要。 | 1204 个 completed 请求保留，取消不伪装质量失败或 provider 失败；actor/reason 缺测时 unknown。恢复核对 602 组缓存只派发剩余工作；require 拒绝保留安全 code/原因且不泄露文本/凭据。保留原 failed/异常事件，以新解释/修订关联，不重写历史。 |
| F04 / P1：234 条账本外收据 | `DEV-TRACK-001`、`SPD6-LOG-03`：接入 source judge 224、术语 POC 6、diarize 3、Whisper 1 的 provider/role/run/attempt/response/usage 身份，统一跨 adapter 去重和覆盖检查。 | 固定保留收据离线重建 11707 + 234 = 11941 的已知下限；缓存/重复响应不双加，历史消耗与本轮复用分开；早期轮次缺口显式列出，未观测请求/时间/账单不补零。日志回放/修复为 0 新模型请求，实际计费仍独立对账。 |
| F05 / P1：Luna/Agents 计时与分母 | `SPD6-LOG-04`、`DEV-SPD-005`，沿 `SPD6-ARCH-04`：记录 native response 与工程/生产用途、request-start/first-token/生成结束及工具等待；Agents HTTP POST/GET、model response、tool operation 分别计数并绑定 session/turn/call/attempt。 | 本轮 Luna 2862 响应、1401366 output / 63694 秒 = 22.00 窗口平均输出率仅为混合窗口基线；缺 request/first-token 时纯 TPS、TTFT、纯调度耗时 unknown。验证 reasoning 是 output 子集、cached 是 input 子集，SDK/direct 覆盖不双加；没有绑定 HTTP 收据时次数 unknown，不以模型响应数或“没找到”冒充 HTTP 总数/0。真实 Agents API 试点仍遵守既有独立预算/授权。 |
| F06 / P2：batch/ASR/部署去重计时 | `DEV-TRACK-001`、`SPD6-LOG-02/05`：落实 R10 batch 生成/写入、worker/job wall、ASR/组装/发布 span，落实 R07 当前部署/reader 收据绑定；区分生产 batch=8 与未执行的 batch=2 实验。 | 同 batch 各 unit 从调用前到 WAV 写入/hash 后的累计值不逐项相加；并行 worker 累计不冒充 job wall。验证 315 个生产 batch 和 ASR 各 839 单元；缺计时保持 unknown。v2 收据复制到 v3/v4 不增加发布次数；当前部署另绑 version/hash/locale，device/venue not_run 不被 HTTP 或浏览器结果提升。已有 R10 要求不重复称新增遗漏。 |

建议先落实 F01 与 canonical source/DAG 准入，再补 F03/F04/F05 的保真及计量，F02/F06 随对应 producer/日志修改定向回归。实施交付绑定 code SHA、固定夹具和真实路径证据；本次文档记录及核对不是这些实现验收。

## 2026-10-03：授权范围记录

本节最初只授权文档与只读计划；文档已写不表示实现完成。用户随后在本任务明确“在我们这开始开发”，并要求“审核，继续开发完”，本地软件实施范围已更新，见[本地开发入口](pr229-local-development.zh.md)。模型／设备实验、通知、新 build、部署和真实账号配置仍须各自前置及授权。

<a id="app-final-delivery-contract-20261003"></a>

## 2026-10-03 最终 App 交付合同与 PDF 按需解耦

用户反馈当前最终页面与预期有出入；尚未凭截图定位具体 App UI 缺陷。明确的产品目标是 **App 内讲道页面及配套翻译、配音、大纲、默想**。初稿记录待实现合同；后续本地实现新增只读产物与证据检查，实际客户端功能、每语言配音批准和发布仍按完整交付范围处理。

| ID | 优先级／状态 | 待交付与验收条件 | 依赖 |
|---|---|---|---|
| `DEV-L4-006` | P1 / `in_progress` | 新增四产物准入及显式 App 交付包 producer，接入 Supervisor、end_to_end 和 local production 的独立 completion scope；无 PDF、失败／恢复、重启去重、旧批准拒绝、活／未知 owner 和自包含包消费通过离线集成。完成仅 prepared_not_published，默认 dual_pdf 保留。详见[入口](pr229-local-development.zh.md)及[producer](app-delivery-workflow.zh.md)。模型生成、双端 publisher／回退、通知及真实双端批准／设备验收仍待完成；软件测试不关闭实际交付。 | `DEV-L4-001/003/004/005`、`DEV-E2E-001`；语言及声音决策分别归 `DEV-L2-002` / `DEV-L3-003` |

用户已确定产品目标和 PDF 按需定位；语言覆盖和实际执行窗口仍按运行计划确认；跨语言声音授权已于 2026-10-24 对所有讲员确认。后续本地实现新增独立 schema／检查入口和客户端能力门禁，保留旧协议／历史收据；没有改正式发布器、PDF 生产配置或新增客户端产品功能，没有启动生成／部署。


### 内容页面必需发布顺序（用户 2026-10-03 决策）

`DEV-L4-006` 的正式内容发布门禁：冻结同一内容候选 → iOS Beta 与 Firebase Dev 都可见 → 人工查看并保存明确批准收据 → 提升至 iOS 正式内容源与 Firebase 正式 App。两端校验相同来源、内容版本及翻译/配音/大纲/默想的对应产物 hash；记录环境身份、App/协议版本、审核范围、批准者与时间。受影响内容或绑定变化后，相关查看/批准失效并重做；机器 pass、HTTP 成功或一端可见不能替代两端人工批准。

这是内容页面发布路径，不要求每周重打 iOS 包。若代码/协议变更确需新版 iOS，另走 TestFlight/App Review，核对仓库 Beta/Production 各自身份和配置；不承诺同一二进制直接晋级。用户 14:26 UTC 明确正式 App 指 iOS 和 Firebase 两个正式版 App，两端分别验收可见、可用。生产双端发布须记录各自版本与产物 hash、部分失败及回退一致性；一端成功不得宣布整体发布完成。本地检查覆盖同源双端、错误环境/版本、变更后旧批准拒绝及未批准不提升，不发布任何 Beta、Dev 或正式内容。


### Dev 期次目录可辨识与正式入口范围

| ID | 优先级／状态 | 已知证据及待交付与验收 | 依赖 |
|---|---|---|---|
| `DEV-L4-007` | P1 / `in_progress` | Web/Swift候选隔离、Beta+Dev origin、正式cold/cache/offline仅已核验人审语言及sibling保护已由#231合并。相关Web/Core/Infrastructure/AppModel与Beta build历史测试已有；实际候选部署/真机验收仍缺，不能继续写待合并 | `DEV-L4-006`、`DEV-L4-005`；实际 catalog/run 身份待核对 |

原截图只证明 Dev 下拉混展示，不证明正式生产目录如此。菜单遮挡正文，不能据此判断四项产物缺失或质量差。图中没有 v2/v3/PDF；术语与 PDF 定位变更依据明确用户决策。后续 Web 分区／过滤实现的本地验证与原截图、远程环境验收分别记录。


<a id="ste-instructions-ab-backlog-20261003"></a>

### STE 文档澄清准备

| ID | 优先级／状态 | 待交付与验收 | 依赖／待决定 |
|---|---|---|---|
| `DEV-STE-003` | P1 / `in_progress` | 文档已区分 locale 审批依赖独立与单 active job 容量/uncertain 占位；controller 定向离线回归通过，release-plan 条件静态核对。对应软件已随#231合并；本项仅合同澄清，当前生产/实际验收未关闭 | 保留现有容量；跨 locale 并发另立范围 |
| `DEV-STE-004` | P1 / `in_progress` | 文档已区分 renderer 声音身份、batch 实现身份与受控兼容分支；离线验证兼容/不兼容及 WAV/收据篡改拒绝，未扩大名单，软件已由#231合并。剩新运行当前声音/runtime身份的实际验收 | `DEV-L3-001`；仅澄清现有边界 |
| `DEV-STE-005` | P1 / `in_progress` | 已补 unit-instructions 完整输入、job/locale/group/text hash、operatorEvidence、override 与 zh-Hans spokenText 限制。审核后恢复 renderer 原字节，现有 CLI 参数用新增文档交接，避免说明改动使音频缓存失效。离线输入拒绝例通过，软件已随#231合并；实际新job验收另记 | `DEV-L3-001`；现有输入契约不变 |

#### 2026-10-03 本地首批开发与验证

用户在当前任务明确“在我们这开始开发”，本批在基于 PR #229 的 `codex/pr229-development` 独立 worktree 实施 `DEV-STE-003/004/005`。此前“今天仅文档计划／云端实现”的执行限制在这三项本地开发范围内由此授权更新；其他 App、费用配置、模型／设备实验、生产与发布事项仍按各自前置和授权处理。

后续“审核，继续开发完”将本地软件范围扩至 `DEV-L4-006/007` 和 `DEV-COST-001` 的离线部分，交付在 [PR #231](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/231)。真实客户端／账号／生产结果仍独立验收；完整范围与迁移边界见[本地开发入口](pr229-local-development.zh.md)。

改动见 [Agent 指令](../AGENTS.md)、[四层合同](multilingual-production-interfaces.zh.md) 和 [renderer 说明](formal-layer3-renderer.zh.md)。首批 `4899885` 未改变 controller 容量、输入校验、合成参数、声音身份或兼容名单，但 CLI help 改变实现文件 SHA。后续独立审核复现旧 batch>1 缓存续跑拒绝及 preview 重新合成，现已恢复 renderer 与 #229 基线完全相同的文件字节；原 cache 身份、兼容名单和生产产物不变。

验证：临时隔离 Python 环境按 requirements 的 `jsonschema>=4.23,<5` 补齐依赖后，`python -m unittest tests.test_canonical_layer2_controller tests.test_render_formal_target_language_speech tests.test_formal_audio_batching` 共 69 项通过；renderer `--help` 退出 0。临时离线夹具另核验 unit-instructions 的 3 条接受路径、11 条拒绝路径，以及现有兼容谓词的 2 条接受／3 条拒绝路径。仅调用现有校验函数和模拟测试，不调用真实模型、不修改生产产物，不作为新音频或设备验收。

<a id="provider-cost-isolation-20261003"></a>

## OpenAI 环境隔离、用途归因与费用对账

| ID | 优先级／状态 | 待交付与验收 | 依赖／待决定 |
|---|---|---|---|
| `DEV-COST-001` | P1 / `in_progress` | 离线Costs导入/Decimal对账/分页nullable归因已由#231合并；configured_runtime producer路由归因已有。真实Costs账单、费用reservation接线、新CLI实际debit与credit硬预算仍缺；配置和账单分别取证 | 既有日志合同与 `DEV-STE-006`；真实 Project 映射、最小权限、secrets、hard limits 数值及执行窗口待单独安全授权 |

只在实际 ASR provider=OpenAI 时配置 OpenAI transcription key；其他 provider 独立账本，按实际计量，不强制换 provider。纯阶段归因不必每 stage 拆 Project；只有需要各阶段独立 hard budget、权限或模型/速率政策时，再决定 workload Projects。

截至 2026-10-03 核实：[Costs API](https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/usage/methods/costs) 支持 api_key_id 分组及 api_key_ids 筛选，成本按日聚合，归因字段可为 null。保留 unattributed，不强行分摊。组织/Project 的 [hard spend limit](https://developers.openai.com/api/docs/guides/spend-limits) 达限会拒绝受影响请求（429）；传播并非即时，金额可能略超。Spend alert 仅通知而不中断，不能把所有 budget 写成 soft，也不能承诺绝对实时零超额。环境隔离参照 [production best practices](https://developers.openai.com/api/docs/guides/production-best-practices)。

应用账本建议字段：environment、provider、project_id、credential_alias 或 api_key_id、job_id、stage、experiment_arm、model、provider_request_id、attempt_id、usage、estimated_cost、pricing_version、status。仅记安全别名/ID，不记 key 原值；最小权限和 Secret Manager 配置步骤需独立授权。不得将个人充值金额、卡号或付款资料写入仓库。

每次重试独立计账，unknown 不记零；估算与 provider cost 每日对账，保留时间桶、归因缺口及差异，不能把 aggregate 当逐请求账单。输入、输出、缓存 token 分开保存，缓存 token 与输入总量的包含关系按 provider 定义，避免重复相加；ASR 按实际 provider 计量。历史充值不等于 usage 或阶段费用；新分 key 不能追溯恢复缺失旧日志。

- [x] 无付费 offline fixtures 验证 dev/prod 和用途别名路由、错误映射拒绝、非 OpenAI ASR 不取 OpenAI key、日志脱敏及无密钥原文。
- [x] 离线覆盖每 attempt、未知结果、缓存 token、nullable/unattributed、日聚合延迟/分页和估算对账差异，不伪造精确阶段费用。
- [ ] 将 A/B 成本预算和独立缓存接入 `DEV-STE-006`；应用有界派发预算与 provider hard limit 分别验收，429/unknown 不自动重发。
当前两环境launcher和既有项目/key配置已存在；新增账号变更、hard limit和真实归因验收归DEV-COST-002，不据旧日期重新创建key。DEV-COST-001保留离线账单范围。

本地软件实现不创建 Project、key 或 service account，不改额度／权限、不读秘密、不调用模型。新代码是离线证据检查，不证明真实配置、限额生效或账单验证。


## 2026-10-04：STE 任务定义

以下稳定任务定义由本主 backlog 保留。独立依赖 [PR #230](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/230) 的日期文档展开候选文本、实验矩阵及操作清单；其延迟、关闭或分支删除不移除这些任务的状态和验收标准。没有前提的工作不承诺当天完成。

| ID | 优先级／状态 | 交付与验收 | 依赖／待决定 |
| --- | --- | --- | --- |
| `DEV-STE-001` | P2 / `pending` | references_only及经文短引用候选设计已有；部分诊断口播分支防新增未说引用。生产B行为未启用；剩阅读稿/元数据完整候选、source-bound批准与效果证据，不把未批准候选写进生产模板。2026-10-24 处置：推迟，无近期失败证据驱动（[证据核对](#backlog-evidence-audit-20261024)） | `DEV-L2-001`；引用范围签字、获批样本、费用上限及执行窗口 |
| `DEV-STE-002` | P1 / `pending` | check_unresolved_concerns离线原语及runtime返回非空issues/uncertainty阻断已有；新版reviewer prompt尚未接。当前修正一个draft issue后清空issues措辞仍需review，剩部分修复保留他项的真实paired/人工真值验收。2026-10-24 处置：合并进 `DEV-PROMPT-004` 的一次 A/B；10-22 ko 2 组需人工判定、机器复核 fail 靠人工覆盖，复核质量仍是痛点（[证据核对](#backlog-evidence-audit-20261024)） | `DEV-L2-001`；候选批准、新版本／独立缓存及回归预算 |
| `DEV-STE-006` | P2 / `in_progress` | STE候选/hash/批准/预算/盲评软件准入已合并，不dispatch；API输出cap/microUSD契约尚未适配新CLI。剩有批准计划/预算的prompt-only runner、人工质量阈值及回滚证据；A冻结，未决B不执行 | `DEV-STE-001/002`；样本、费用硬上限、阈值及窗口待签字；未决 B 不执行 |
| `DEV-L2-002` | P1 / `waiting_evidence` | 将 ES／KO 待定模板补为可批准的 source-bound 语言策略，冻结模型、机器筛查、术语、经文、register 及全文／口播规则；逐项绑定实际 run、决策与责任。豁免依据／范围和批准状态独立保存。付费前拒绝模板、缺字段、错误来源及未批准输入；旧片段或 fixture 不替代真实全文批准。2026-10-24：ko／es 冻结策略已用于 10-11、10-18 两周真实运行（es／ko `machine_checked`）；#1231 重新冻结后 ko／es `terminology` 仍 `pending`；付费前拒绝有真实例 `20261018-ko-source-bound-plugin`、`20261018-ko-r5-plugin-migration-preflight-failure`。仍缺人工批准收据（[证据核对](#backlog-evidence-audit-20261024)） | `DEV-L2-001`；实际 run／截图身份、策略与独立豁免／批准 |
| `DEV-L3-003` | P1 / `in_progress`（2026-10-24 起） | 先确认 ES／KO 配音范围，再明确 locale、声音选择、参考音频、adapter／checkpoint／policy 与获批口播／speech job 的身份绑定；所有讲员的跨语言配音授权已于 2026-10-24 确认并登记在 Registry。核验语言能力与音质并独立批准；未知或不匹配仅阻断受影响 locale。中文能力认可不外推其他语言，不自动选声或用生成替代批准。2026-10-24：能力听审有真实证据：`20261021-john-thomas-voice` zh／ko／es 试听认可、`20261019-grp005-ab-listening` 盲听、10-22 broadcast ko／es 用户整轨试听通过；vi 除外（[证据核对](#backlog-evidence-audit-20261024)） | `DEV-L2-002`、`DEV-L3-001`；语言覆盖、声音能力及真实测试授权 |
| `DEV-L3-004` | P1 / `in_progress`（2026-10-24 起） | 冻结获批输入和受控运行环境，核对资源门禁、双副本实际路由与各自声音／checkpoint；在明确样本与预算后验证完整链路、缓存恢复、失败和 unknown 处理。截图中 batch／API／GPU 状态只属于当时观察，不证明双副本或跨语言运行已通过，不自动启动服务。2026-10-24：8×8 副本池真实渲染多次（10-19 三语音频 QC、10-22 broadcast、#1331 四臂 A/B），`20261019-spark-zh-flow-test` 记录 8 副本内存门限失败，10-22 ko 内存保护后续跑；跨语言并行只有 #1332 lanes 诊断（[证据核对](#backlog-evidence-audit-20261024)） | `DEV-L3-003`；运行范围、授权、资源及 checkpoint 绑定 |
| `DEV-COST-002` | P1 / `in_progress` | 现有tongxing-dev/prod及两运行key launcher已配置，本轮两环境--check均exit0（只证明本地有效，未请求provider）。复用既有两项目/两运行key；Transcribe API与订阅CLI分账。剩真实归属/权限/hard limit/429传播/账单，不重新建用途专属多key | DEV-COST-001、STE-006及R242-026/027；任何新增账号/额度操作仍按明确安全授权 |
| `DEV-NOTIFY-001` | P1 / `in_progress` | Beta本机纯文字通知的语言/订阅/去重/点击绑定与模拟器显示已由#232合并。APNs/FCM sender、富媒体海报、真实单设备收件及正式通知仍待；正式发送保留双端批准和发布门禁，不扩大收件人；2026-10-21 #1258 Beta 61 本地通知路由到绑定页与语言（模拟器），#1301 正式 App opt-in 生产推送后端与受控 APNs 操作者上线、0 个活跃订阅、未发广播，真机收件未验证 | `DEV-L4-006`、`DEV-IOS-001`、海报流程；APNs／FCM、sender／安全配置、单设备身份与权限 |
| `DEV-IOS-003` | P1 / `in_progress` | Beta对齐事务状态与ActivityKit接线已由#232合并；历史Beta51已上传。此前真机未见灵动岛的失败仍保留，剩机型/系统/后台锁屏/中断/无灵动岛路径和现场实际验收，不以模拟器关闭 | `DEV-IOS-001/002`、live_session 录音授权／状态机、`DEV-L4-006`；能力与架构核验 |

日期文档展开范围：

- DEV-STE-001 / 002 / 006：提示词行为修复及有预算、有阈值的 A/B。
- DEV-L2-002：ES/KO 策略模板补齐、独立豁免/批准与输入绑定。
- DEV-L3-003 / 004：跨语言声音能力绑定、资源门禁及双副本真实链路。
- DEV-COST-002：实际账号/key/额度配置，需安全授权和云端环境。
- DEV-NOTIFY-001：多语言通知/海报实现、单设备 Beta 验收。
- DEV-IOS-003：现场对齐灵动岛新能力及真机验收。
- DEV-TTS-MLX-001：配音渲染切 MLX 8bit 逐句流式（PR #1696）：权重转换、驱动/重配/文档改造、生产机 rollout 与整轨听审待完成。

依赖本 PR 的今天合同；先合并今天文档，再将明天 PR base 改为 dev。PR #228 保持独立。

2026-10-03 后续修复及联合检查：用户明确合并 #228–#231；候选隔离／Beta 入口、App 准备包 durable 接线与费用导入已修复并独立审核，证据见[修复回执](reports/20261003-pr231-fixes-and-stack-review.zh.md)。实际内容生成、双端批准、发布、通知与设备／现场状态继续独立记录。

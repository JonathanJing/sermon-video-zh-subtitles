# Codex 本地周末生产 Runbook

**Drive 正式证道先查[周更操作指南](weekly-auto-production.zh.md)。** 2026-12-19 起，生产机对指定 Drive 文件夹中每周新接收的单讲员正式证道默认使用 Gemini Transcribe 1（en-US）。自动开工、手动接手与恢复共用以洛杉矶周六日期命名的 `YYYYMMDD-sermon`。2026-12-12 沿用原单期授权。其他来源、播客、演练不沿用此授权。

先在生产机只读核对路线。将示例日期换成实际接收证道的周六。

```sh
.venv/bin/python tools/ops/weekly_auto.py route --saturday 2026-12-19
```

新任务应显示 `route=gemini-transcribe-1` 和 `languageCodes=["en-US"]`。`productionWeek` 和 `budgetWeek` 都对应所查的周六所在周。跨周预查时，`budgetAvailableNow` 按那一周账本的现状判断，不足时在 `budgetReason` 说明而不中断；实际派发前仍会复查。缺少授权、路线不符、预算不足或有未决费用时先停止并核对原项目，禁止换模型或另开账本。

已有任务按冻结记录续跑，复用来源、账本和缓存。整段英文和词时间来自同一次请求，v6 在本地处理断句和时间轴。开工确认与英文表批准后，各语言共用已审英文包。不要另开统一 Source、双 PDF 或独立 ASR 任务重建同一份英文。

当前新 dev／正式任务以[2026-10-21 模型及调用策略](production-model-runtime-policy.zh.md)为准：Layer 2 默认 DeepSeek Flash low 初译、high 独立复核；Sol 6.1 high／medium 和 Opus 5.5 high／medium 仅显式选择，不自动回退。Supervisor 使用 `gpt-6-luna`／medium／fast，走 ChatGPT 登录的 Codex CLI。已有运行保留冻结的后端、模型、凭据、预算与收据身份；下文带日期的 Agents API／Astra／Sol 记录保持原参数，不用于推定新任务状态。DeepSeek 默认已接线，canonical 真实运行验收仍见策略中的证据边界。

并发、请求上限和新计划预算的当前规则见[周更运行配置](weekly-run-profile.zh.md)；既有运行保留冻结授权与缓存身份，API-only 阶段不占 Spark，GPU 阶段按原准入门执行。

在 git worktree 里跑测试或脚本前，先执行 `python3 tools/development/worktree_venv.py`。共享 `.venv` 的可编辑安装指向主 checkout，`PYTHONPATH` 管不到 `python -I` 启动的子进程；该脚本建 `<worktree>/.venv`，先导入本 worktree 的 `packages/production/src` 与 `services/api/src`，再用共享 `.venv` 的依赖（依赖仍装在共享 `.venv`）。只用共享 `.venv` 跑 pytest 时见 [CONTRIBUTING](../CONTRIBUTING.zh.md#在-git-worktree-里跑测试)。

### 开工前：预算文件与开工检查（2026-10-13 起）

1. 按[运行配置](../config/weekly-run-profile.json)为当前选定阶段写出预算文件：每种语言一个质检预算根（文本质检、校准共用；音频机器听审已于 2026-10-28 退役，确定性音频 QC 只是预检；`plan_run_budgets.py` 仍按旧配置预留已退役的二级 ASR，清理前实际预留见[周更运行配置](weekly-run-profile.zh.md)），以及绑定已有 Layer 2 执行配置的预算。`--approved-by`／`--evidence` 写明实际批准人和出处，工具不代写批准；任一环节上限加已结算超过总额时不写任何文件。全部 cap 超过总额时必须显式选择 `--stage`，未选不写授权。前一阶段先结算与对账；同一冻结代码身份换预算根时才可用 `--reuse-from <上一份计划目录>`，该模式只重放已有响应，缺失操作拒绝付费。部分 QC 使用 `--resume-qc-authorization <原v4授权>` 在原根、原额度下继续；两模式互斥，见[恢复合同](canonical-layer2-budget-and-migration.zh.md#qc-部分运行继续原授权与跨根只读重放分开)。#380 合并后的首次运行禁止复用旧身份缓存。

```sh
.venv/bin/python tools/ops/run_with_openai_environment.py --environment dev -- \
  .venv/bin/python scripts/plan_run_budgets.py --out <新目录> --scale clip|week --total-usd <批准总额> --settled-usd <已结算> --approved-by <批准人> --evidence <出处> [--stage qc.ko|layer2] [--qc-inputs <inputs.json>] [--layer2-execution <execution.json>] [--reuse-from <上一份计划目录>]
```

新 Layer 2 计划在显式 launcher 中离线签发授权 v3／批准 v2，冻结实际完整 OpenAI 路由与凭据 SHA-256；不调用模型。控制器在启动、缓存读取和每次派发前核对，项目或 key 改变需重新批准。正式内容将上述 launcher 的环境改为 prod；旧授权不原地重标。

QC 的 inputs v3 必须含实际 launcher 的非秘密 `openaiRoute`（schemaVersion、environment、projectId、credentialAlias、identitySource）及实际凭据的非秘密 `credentialSha256`；授权 v4 将完整路由冻结到批准收据，启动与每次调用复验，不能仅改 project ID 或凭据后沿用原批准。旧 scoped v2/v3 与 inputs v1/v2 须显式重规划；不把旧收据重标为新身份。

2. 开工前一次检查所有条件，只读，不开会话、不派发：代码是否干净并对上提交、质检实现哈希、dev/prod 凭据启动器、预算计划是否完整未改、Spark 主机与已部署代码目录、输出目录是否为新、测试页 ID 是否已在线上。只调 API 的环节不需要 Spark 会话；进入 GPU 环节前加 `--spark-stages` 再查一次。

含 QC 或 Layer 2 的预算计划必须显式传 `--openai-environment`，不能只检查预算文件后跳过 launcher。只传 `--env-file` 也不会选择环境。传 `--page-id` 时必须显式传目标 Hosting 的 `--origin`；production 使用对应 production origin，预检不再默认检查 Dev。没有 launcher 或页面输入的 code-only 检查仍将这些项记为 skip。

```sh
.venv/bin/python scripts/check_run_start.py --expected-commit <冻结的完整40位commit> --expected-implementation <冻结的实现哈希> --openai-environment dev --env-file .env.openai --budget-plan <计划目录> --spark --spark-code-dir <Spark 上的 repo 目录> --fresh-dir <输出目录> --page-id <测试页 ID> --origin https://ai-for-god-sermon-audio-dev.web.app --out <报告.json>
```


额度耗尽时的后续方向见[API fallback 设计](codex-quota-api-fallback-design.zh.md)：需要明确拒绝证据、独立调用身份、入口验收和绑定预算；目前没有实现或启用。不能通过更换环境变量、认证或删除 started marker 将未决调用转到 API。

合并后的真实模型片段演练（Layer 1–4、按语言质检、质检失败回 Layer 2 修订、Spark 配音与音频质检、受控发布）曾按[真实模型片段 E2E](clip-real-e2e.zh.md)用 `tools/development/run_clip_real_e2e.py` 和一份运行规格执行，可断点续跑。该夹具与入口已于 2026-10-28 随机器听审链退役，该文档只作历史说明；新的端到端验证走正式四层入口与人工整轨 1× 听审。

真实 Dev 音频测试的原入口 `tools/development/run_dev_local_audio_test.py` 与它依赖的 ASR 筛查 producer 已于 2026-10-28 退役，入口文件、对应测试和幂等权重在 2026-11-08 移除（[历史参数页](local-production-next-dev-test-parameters.zh.md)）。2026-10-28 起音频发布只认人工整轨 1× 听审；正式 renderer 的 `--dev-test` profile 参数仍在 `tongxing_production.audio.dev_profile`，不依赖该入口。合并 dev 和 CI 不会自动运行 GPU 或付费模型。

每周正式制作前先运行 `python tools/development/evaluate_backend_four_layer_dry_run.py --out <忽略目录内的评估收据>`，再按[后端四层快速 Dry Run](backend-four-layer-dry-run.zh.md)生成 Firebase Dev 独立测试页。该评估模拟拿到链接，走 Layer 1–4 的短夹具交接，并测试四处失败阻断及无效故障点；CI 也在非文档 PR 上执行。模拟通过只说明这条测试链路工作；正式周次仍从真实来源、审核和音频证据继续。本 runbook 下文的 Supervisor 仍只覆盖 `dual_pdf` 范围。

2026-09-11 的安装与验收状态见 [Agents API 生产切换记录](agents-api-production-cutover-20260911.zh.md)：当时代码已安装，正式入口 shadow/execute 验收通过，每周调度已启用，业务状态为等待目标周日匹配源。该状态是切换收据，不是永久运行状态；每次执行必须重新读取当前 source、lease、审批、run status 与 QA。2026-09-20 的完整内容制作证据另见[本周制作记录](production-2026-09-20.zh.md)。

## 生产边界

双 PDF 的本地生产入口默认使用 Codex CLI，采用 local-first hybrid；Supervisor 为 Luna medium fast，内容参数见模型策略：

- GCP Cloud Scheduler：只发现直播源并写入 GCS state
- GCS：保存 source、lease、run-status、timeline、审批、QA 和最终 PDF
- Codex 本地 automation：唤醒本机入口；Codex CLI 返回结构化监管操作，本机校验并执行确定性工具
- Cloud Run Web：继续提供网页和公开交付入口

不再让 Cloud Run Job 负责 YouTube 下载和 post-live 重处理。

2026-09-11 已退役旧 `sermon-post-live-timeline` Job；其配置、IAM 和执行记录保存在本地 `artifacts/evidence/gcp-cleanup-20260911/`。对应 `sermon-sat-post-live-subtitles` Scheduler 保持暂停，不能仅恢复调度就恢复云端生产。

## 今后预制生产的四层主线

今后凡是要生成可持久的多语言文字、音频或页面，都必须按[多语言生产四层接口](multilingual-production-interfaces.zh.md)从上游到下游执行。不得把旧双 PDF、配音 job 或 Firebase 发布状态直接更名为新四层状态。

| 层 | 必须输入 | canonical 输出 | 进入下一层前的门禁 |
|---|---|---|---|
| Layer 1 共享英文事实与锚点 | 授权媒体、人工批准范围、冻结英文和一条选定的字词时间轴 | `English Source Package` | `status=ready_for_translation` 且 `translationEligible=true` |
| Layer 2 目标语言文字 | Layer 1 package、`targetLocale`、翻译／术语／经文策略 | 每个 locale 一份 `Target-Language Candidate` | 完整覆盖同一套英文锚点，独立复核与人工文字批准 |
| Layer 3 目标语言音频与同步 | 已批准的同 locale 文字包、授权声音、Layer 1 锚点 | 每个 locale 一份 `Target-Language Audio Package` | 自然语速、完整解码、排程／字幕绑定和全文人工听审；纯文字发布也生成包并显式标为 `audio_unavailable` |
| Layer 4 多语言发布与播放 | 同 locale 文字包、同 locale 音频包、页面和发布文件清单 | `Target-Language Release Package` | 资产 hash、HTTP／Range、客户端与现场状态分别留证 |

下述双 PDF 的 Layer 1 shadow 只生成候选。新周次可以继续完成双 PDF 或 legacy 中文产物，但没有对应 canonical package 时必须报告具体范围，不得报告 `four_layer_release=complete`。一种 locale 失败不自动阻塞或批准其他 locale。

### 逐组（DEV-GRP）操作入口（2026-10-20 起，部分）

逐组流水线把每个 Layer 1 组（通常一句）从翻译到配音当作独立任务，只在发布前合并。入口是 `tools/ops/group_tasks.py`；配置是 `sermon-group-run-config-v1`：

```json
{"schemaVersion": "sermon-group-run-config-v1", "source": "english-source-package.json",
 "anchor": "anchor-manifest.json", "locale": "ko", "policy": "policy.json",
 "plugin": "plugin.py", "records": "run/groups", "work": "run/work", "merge": "run/merge"}
```

```bash
python tools/ops/group_tasks.py status --config run.json          # 只读：每组每步状态 + layer3 进度
python tools/ops/group_tasks.py run --config run.json --budget <budget.json>   # 只跑过期或点名的组
python tools/ops/group_tasks.py redo --config run.json --group-id <id> --reason "…" --budget <budget.json>
python tools/ops/group_tasks.py merge --config run.json [--affected <id> …]
python tools/ops/group_tasks.py release-basis --config run.json --receipt <文本 QC/人审收据>
python tools/ops/group_tasks.py prepare-l3 --config run.json --text-release-basis <收据> \
  --adapter <adapter.json> --speaker-registry <registry.json> [--voice-authorization <收据>] --out <新目录>
python tools/ops/group_tasks.py stages --config l3-stages.json --out <L3 输出目录> [--dry-run]
python tools/ops/group_tasks.py lanes --config l3-lanes.json --out <lanes 报告目录> [--dry-run]   # 多语言共用一个 GPU 槽
python tools/ops/group_tasks.py plan --manifest <整篇产物清单> [--locale ko]   # 只读规划
python tools/ops/group_tasks.py verify --manifest <整篇产物清单> --locale ko   # 只读：候选与逐组记录/插件收据一致
```

边界：

- `run` 是一组一次 `run_accounted`，每次写新的 `attempt-NNNN` 轮目录；付费前必须用 `--budget`（逐组 `admit`）或显式 `--confirm-unbudgeted`。
- `redo` 写一条 `sermon-group-directive-v1` 指令，理由进入 T/R prompt 与 `revisionSha256` 记录键；旧记录变 `stale`。指令不是内容批准。
- `merge` 输出 candidate/evidence/language-review，放在 `merge/<locale>/<candidateSha256前16位>/`，`current.json` 指针原子切换；再次合并的变化组必须等于 `--affected`。第 4 步（校准）与第 7–10 步（渲染、排程/字幕、整轨、打包）仍待接线；筛查/音频 QC 与试听豁免已随机器听审链于 2026-10-28 退役，音频发布只待人工整轨 1× 听审。
- `release-basis` 把现有文本 QC/校准或人审收据绑定到当前 candidate（校验 candidate/source/policy 哈希），写 `text-release.json`；它不创建 waiver、批准或披露。`prepare-l3` 发现已绑定的收据与传入的不同会拒绝。
- `prepare-l3` 只调用现有 speech job producer；文本放行和声音授权由操作者提供，不在此创建或升级。
- `stages` 的草案在 [`config/group-l3-stages.draft.json`](../config/group-l3-stages.draft.json)：它不是已验收配置，复制到目标运行旁、替换全部路径，并逐个核对 `produces` 是否是该运行真正写出的文件；先 `--dry-run`。
- `stages` 的 `paths` 必须给 7 个输入文件；可选 `mergeDir` 指向当前合并目录时，运行后会在那里写一份最新 `l3-stages.json`（完整证据仍在 `--out`）。
- `stages` 的 `paths` 必须给 7 个输入文件；`variables` 可声明 `locale`、`code`、`stageDir` 等字符串，在命令里用 `{变量名}` 引用；命令的工作目录是 `variables.repoRoot`（缺省为配置目录），所以仓库相对命令要设它。`produces` 必须写 producer 真正会生成的文件，否则按失败处理。
- `stages` 按配置顺序执行第 7–9 步的现有 producer 命令（渲染、压缩、打包；筛查/音频 QC 阶段已于 2026-10-28 从草案删除），每个 stage 绑定命令 SHA-256 并写 `stage-report.json`；非零退出或“成功但没产出 `produces`”都停止后续 stage。命令仍含未解析 `{placeholder}` 时在派发前拒绝。`--dry-run` 只计划。stage 可声明 `failures` 指向 producer 自己的汇总 JSON；失败时从 `failedGroups`/`failedGroupIds` 读出组 ID，写进 `stage-report.json` 的 `failedGroupIds` 与 `nextActions`，用于 `redo`。
- `stages` 的每个 stage 可声明 `resource`：`gpu`（缺省，不标就按今天的方式串行）或 `cpu`。`lanes` 读 [`config/group-l3-lanes.draft.json`](../config/group-l3-lanes.draft.json) 形状的多语言计划：每条 lane 是一种语言的 `stages` 计划和各自的输出目录；`gpu` stage 在所有语言间轮流占用唯一的 GPU 槽（8×8 渲染已把 GPU 用满，两语同渲不会更快，内存准入也不允许），等待时序号低的 lane 先拿到；`cpu` stage（压缩、打包、拷回）可以在另一语渲染时进行。一条 lane 失败只停这一种语言。`lanes-report.json` 记录每个 stage 的起止、等待时间和实际发生的重叠，是运行证据，不是放行材料。
- （历史，2026-10-28 随机器听审链删除）ASR 筛查（`audio.screening`）加载模型前做宿主内存准入：筛查在 renderer 的 24 GiB 保留内运行，不再叠加保留，只要求 `MemAvailable` 不低于自身 6 GiB 预算（`--memory-budget-gib` 可改）。2026-10-23 两次 402 句 batch 1 筛查实测宿主占用 3.9 GiB、CUDA 峰值 1.8 GiB（[诊断记录](../data/benchmarks/l3-lanes/2026-10-23/lanes-diagnostic-run.json)）；筛查会在收据旁写 `*.memory.json`，记录加载前后与结束时的 `MemAvailable` 和 CUDA 分配器峰值。
- 逐组记录、指令和合并产物都是中间证据，不能当发布批准。

### 本周中文配音策略（2026-09-27 起的新 job）

用户听审 2026-09-20 的 POC 后，选择整句自然语速版，否决 40.67 秒的句内多段拼接版。新的 legacy 中文配音 job 绑定 `complete_chinese_sentence_natural_pace_v1`：按完整中文句子或已审稿中的完整分句建立 TTS 单元，每单元一次合成；禁止按英文词停顿把中文句内词组拆开，不做为了凑英文总时长的变速或时间拉伸。句间保留既有短停顿；英文原声的词级停顿只作为 Layer 1 参考和后续对齐证据，不直接成为中文合成切点。过长句子须回到文字审核选择自然断句，不能静默按词长切割。

这项策略由 `weekly_dubbing.py` 准备新 job、`render_weekly_audio.py` 渲染前校验，并随 job hash 冻结；旧 job 不迁移、不重生成。同步预算、人耳全文听审、经文／术语和发布门禁保持独立（ASR 完整性检查已于 2026-10-28 随机器听审链退役）：自然度较好不等于 1 倍速同视频同步通过。若整句方案不满足同步预算，先保留失败证据并审查译文、句界或语音候选，不能退回句内碎片拼接来制造接近的总时长。此为当前可运行的 `zh-Hans` legacy adapter 策略；其他语言的正式 Layer 3 producer 仍未完成，不因本项变更宣称多语言周更已可发布。

## MFA 阅读对齐

新 reading 生产默认使用 MFA 词/音素对齐，替代字符比例估时。2026-10-01 起按[本地计算策略](local-production-compute-policy.zh.md)采用 **DGX Spark 优先、MacBook fallback**；MFA／G2P 先检查 Spark 独立环境，明确的基础设施故障才回本机。`--mfa-backend auto` 为默认，`spark`／`macbook` 可明确指定且失败即停；旧 `MFA_SPARK_FALLBACK=0` 或 `--no-mfa-spark-fallback` 在 auto 下仍关闭 Spark、只用本机。远端使用独立的 `MFA_SPARK_*` 模型路径。远程可经 Tailscale 的 Mac mini relay。配置与缓存边界见 [MFA 生产接入](mfa-production.zh.md)。

备用仅处理运行环境或推理可用性故障；文字错误、未知音素、损坏对齐与待审核状态仍停止，不能通过切换机器绕过。MFA 时间仍为模型估计，句界来自冻结英文标点；源窗口审批与人工审核要求保持不变。代码路由不代表两端部署、真实推理或某周产物已验收。

双 PDF 的 OpenAI 云端转写与语言 API 保持不变。legacy 每周 TTS 和配音质检的新任务也默认 Spark 优先、MacBook fallback；已存在的任务继续其核验后的原后端。canonical TTS 的 CUDA 默认与完整跨机 dispatch/fallback 是不同能力，接入边界见[计算策略](local-production-compute-policy.zh.md)。MacBook MPS 已有真实短样本合成证据；短样本成功不代表整篇吞吐、音质或人工听审获准。媒体处理、排版和校验可保留在调度端；无模型声音指纹匹配继续在听众浏览器内执行。提速和云端资源调研见 [GCP 评估](gcp-production-feasibility-20261001.zh.md)。

### Layer 1：默认用 v4 配置和一次确认

2026-10-22 起，使用统一 Source 入口的新运行先用 `tools/ops/prepare_source_run.py draft` 从同来源的上一份配置写出 v4 配置（ASR 每块一个 worker、裁判 8 并发、共享裁判缓存、按块 MFA 缓存、汇总单、ASR 零成本回放全部打开），用户批准预算后 `approve` 记录原话，再 `source.unified_stage execute`。第一次 execute 返回 `awaiting_confirmation` 并写出 `review-sheet.md`；用户确认后再 execute 一次，只重算受影响的块和批。细节见[统一 CLI 的正式 Source 候选准备](unified-source-preparation.zh.md#新运行默认v4-配置2026-10-22-起)。

### Layer 1：英文事实与锚点 shadow

已有完整本地礼拜录像、且不应重新下载时，可先用 `sermon_pipeline.py` 的 `--english-source-only` 从原文件和已批准的绝对窗口生成英文 ASR、MFA 词时间与 `summary.json`。该模式要求 reading/MFA，写入 `status=english_source_candidate`，不调用中文翻译，也不授予 Layer 2 正式资格。`summary.json` 将原媒体 SHA-256 绑定到 `pipelineInputIdentity.sourceAudio`；仍须用同一媒体哈希、来源 URL hash 和窗口另存人工范围收据，再生成锚点、机器裁判和英文人工审核收据。没有可用的本机或 Spark MFA 时，默认按预检要求停在付费转写之前。若操作员明确授权这份媒体的外部转写，可单独选择 `--english-transcript-only`：它保存原始英文 ASR 和 `transcript-only-summary.json`，不运行 MFA、翻译或正式 Layer 1 放行；MFA 恢复后以同一 `--outdir` 运行 `--english-source-only`，按输入身份复用仍有效的 ASR 缓存。

```bash
.venv/bin/python tools/ops/run.py workflows.dual_pdf.pipeline \
  --input /absolute/path/to/service-complete.mp4 \
  --start-time HH:MM:SS --end-time HH:MM:SS \
  --slug weekly-source --outdir /absolute/path/to/ignored/run/pipeline \
  --output-mode reading --reading-aligner mfa --english-source-only
```

配置 `--dubbing-config` 的双 PDF 任务，会在冻结英文和 MFA 对齐完成后自动运行 clause-stable v2 shadow。入口读取 `pipeline/segments_timed_en_corrected.json`，在 `pipeline/sentence-interpretation-v2/<identity>/` 保存不可变的 `anchor-manifest.json`、`english-source-package.json` 和 `receipt.json`。单元目标为约 6–8 秒；内部切点必须有分句标点或至少 0.35 秒词间停顿，并保留父句、原始 `wordId` 和 `splitEvidence`。Layer 1 不包含中文 prompt、译文、TTS 或发布状态。

shadow receipt 的 `ready_for_model_translation` 只表示自动锚点结构干净；English Source Package 的 `candidate_ready_for_translation` 也只能用于 shadow 模型实验。生产 Layer 2 必须另外绑定 `sermon-english-source-review-v1` 人工收据：重用同一来源与全部已核实的原生成参数，并追加 `--sentence-interpretation-shadow --sentence-interpretation-english-review /absolute/path/english-source-review.json` 后重跑。

只有 package 变为 `ready_for_translation` 且 `translationEligible=true` 才能进入 Layer 2。`waiting_anchor_review` 表示词对齐或安全分句仍需处理，不能继续翻译或 TTS。仅做双 PDF 的范围可用 `--no-sentence-interpretation-shadow`，但该 run 不属于四层完整生产。

## 人工范围流程（2026-09-19 代码更新）

完整礼拜不再调用模型识别证道起止位置。当前顺序为：下载完整媒体 → ffprobe/完整性核验 → 操作员提供绝对起止时间 → 持久化审批 → 英文转写、中文翻译与双 PDF。纯证道来源沿用独立同视频入口；在归档入口也可人工确认 `0 → 完整片长`。`gpt-transcribe` 仅在后续内容转写等独立阶段使用。

新媒体准备报告使用 `schemaVersion=2`、`stage=source_media_verified`、`boundaryMethod=operator_supplied`，记录实测 `durationSeconds`、`audioSha256`、`audioSizeBytes`，`modelsUsed=[]`，不产生建议范围。审批写入及恢复校验均检查范围未超出实测时长，并继续绑定来源、周次和报告哈希。媒体子报告存为 `timeline/source-media-report.json`。

为兼容已有审批、租约和会话，`run_timeline_probe`、`resume_failed_timeline`、`timelineReportSha256` 与既有 job-report 路径保留旧名称；它们现在只对应媒体准备或旧证据读取。历史报告及仍有效的审批不自动迁移、覆盖或重跑。旧 `build_post_live_timeline.py` / `build_multistage_post_live_timeline.py` 明确拒绝执行，HTTP `timeline-probe` 返回 410；新 Scheduler 配置不再提供该 action 或模型参数。

删除旧模型配置会改变 Supervisor 会话配置指纹。自动入口会检查同目录其他配置的 active 指针；旧会话未确认远端终止、或仍有未结算工具时，停止并要求核对旧会话，不能以新配置绕过执行记录。部署升级前结束旧 runner；本次本地代码和离线测试不代表远端服务、已部署容器或调度已更新。

## 按现有状态续跑

先读取当前 source、timeline、approval、run status 和 QA；已有授权及仍与 source/timeline hash 匹配的人工审批可继续使用。只推进确定性状态允许的下一阶段，不为重新整理流程再次下载、付费生成或重复索取相同批准。独立资料审核可并行，持有同一 source lease 的生产阶段保持顺序执行。

每次时间线、生成和配音运行自动追加阶段耗时、API Token 与费用估算；失败及缓存复用分别记录。交付时同时检查账本覆盖缺口，不把未知用量记为零。文件位置、汇总命令及费用口径见[流程记账说明](workflow-accounting.zh.md)。对话内审核／人工听审等进程外阶段另列未记录项，不用媒体时长代替执行时长。

这些字段必须保存在本地 log 中，不能仅在对话结束时口头报告。每次完成或停止都保留执行摘要，并关联来源／版本、工作量、质量、审批、交付和恢复证据；尚未采集的指标明确注明。必记内容与现有采集边界见[日志内容规范](workflow-accounting.zh.md#已接入的指标与保留边界)。

Layer 2 的每组耗时、恢复跑并行度和周投影诊断，按[周更运行配置的验收步骤](weekly-run-profile.zh.md#layer-2-本地开销与恢复并行真实运行怎么验收2026-10-20-改动)量，并与其中的 10-18 基线并列写进运行报告。

排查最近一次执行：`.venv/bin/python tools/ops/run.py observability.logs artifacts/post-live-runs/YYYY-MM-DD/accounting --level WARNING`。需要完整事件去掉 `--level WARNING`；需要检查退出码加 `--check`。入口、阶段和子进程共享 `runId`，失败及业务等待状态保留在同一账本；详见[统一事件与错误追踪](workflow-accounting.zh.md#统一事件与错误追踪)。

## 每周默认交付海报

每周内容发行并完成 HTTP 核验后，默认继续制作本周分享海报，作为周末交付的一部分；用户无需每周重复提出。复用已核验的发行包和页面 ID，由 Codex 使用内置 ImageGen 生成主视觉，再用 `tools/ops/run.py delivery.posters.build` 按[当前单行标题格式规范](tongxing-weekly-poster-format.zh.md)合成本周已发布语言的双二维码海报。临时制作、历史重做和单语补图也走同一模板与入口，单语用 `--locales`；旧 `build_sermon_poster.py` 只供复现既有 `weekly.json` 格式。不传 `--art` 先准备来源 brief，再按[内容 brief 流程](tongxing-weekly-poster-content-brief.zh.md)写实际主视觉 prompt；提供 `--art`、`--art-prompt` 后渲染并通过公开 HTTP 核验输入，实际目视后追加 `--visual-reviewed` 记录机器验收。交付 `poster.png`、`poster-preview.png` 与 `poster-receipt.json`。详细命令、绑定和验收见[每周海报交付](tongxing-weekly-release.zh.md#每周海报交付)。

此处是 Codex 执行流程约定，不表示现有 Supervisor 或 Scheduler 已接入图像工具。准备与本地合成不自动发起付费 API 调用，不自动上传或发送海报；ImageGen 阶段由 Codex 按工具与已有授权执行。工具不可用或 QA 未通过时，保留待完成状态与证据，不把页面发行完成等同于海报完成。

## 自动运行入口

Drive 周更由监控写入触发文件，再由[周更驱动](weekly-auto-production.zh.md)处理。以下命令用于双 PDF。

需要连同配音候选一起检查或顺序推进时，使用[周六统一入口](saturday-harness.zh.md)：默认只读，显式 `execute` 才调用现有生产阶段；不会自动替换当前定时任务。续租、超时、目录锁和远端结果核对见[执行保护与恢复](sermon-execution-harness.zh.md)。

```bash
.venv/bin/python tools/ops/run_with_openai_environment.py --environment prod -- \
  .venv/bin/python tools/ops/run.py workflows.dual_pdf.codex_local \
  --mode execute --agent-backend codex-cli --model gpt-6-luna --reasoning-effort medium --service-tier fast \
  --notify-sendgrid-secret '' --notify-recipients-secret '' --notify-sender-secret ''
```

默认配置：

- Sunday：按 `America/Los_Angeles` 计算当前或下一个周日
- state：`gs://sermon-zh-artifacts-ai-for-god/sundays/live-source-monitor/backend-state.json`
- work root：`artifacts/post-live-runs`
- report：`artifacts/sermon-production-supervisor/<Sunday>/latest.json`
- artifact bucket：`sermon-zh-artifacts-ai-for-god`
- OpenAI：由显式 `prod` 启动器注入 `tongxing-prod-runtime` 与 Project 身份，不再向生成子进程传入默认 OpenAI Secret Manager 引用；YouTube Data API 仍通过 Secret Manager resource reference 读取
- 本任务通知：命令中禁用 SendGrid，仅在 Codex 内报告；CLI 保留兼容配置，单独启用须有收件通知授权
- Supervisor 调度：`gpt-6-luna` / `medium` / `fast`，默认 `--agent-backend codex-cli`。旧 Agents API 仅可明确续跑原会话；新 SDK 会话禁用，未决工具先对账。

正式内容生成使用上述 `--environment prod`；开发、Beta 和实验将它改为 `--environment dev`。先按[双 Project 启动器配置](openai-minimal-project-setup.zh.md)准备忽略的 `.env.openai`，不要在命令中传 OpenAI key 或另加 `--api-key-secret`。整个 Supervisor 在选定环境下启动，其正常继承环境的后代沿用同一配置。已有持久任务继续原凭据身份，不用此模板就地迁移旧任务。

## Agents API 会话与生产工具

模型只看到 ISO 周日日期、固定下一步枚举、source/timeline 是否存在、窗口审批/QA/发布是否通过和租约布尔值。完整路径、源 URL、讲稿、配置、日志及审批细节留在本机。API 使用 `environment: none`，不向远端沙箱上传仓库。

工具只允许检查状态、执行确定性状态允许的来源媒体准备、执行已有人工批准的双 PDF 生成，以及提交结构化决定。每次修改后必须重新检查；同一会话每阶段最多尝试一次，持久化结果防止重放。最终完成同时要求根 turn 完成、结构化输出齐全和新的本地生产证据通过。底层 lease、下载授权、QA、hash 与审批契约保持生效。

默认报告目录下的 `agents-api-runs/` 保存绑定指纹、session ID 和工具收据。未确认远端停止的 timeout/cancel ACK 不允许另开会话重置执行记录；异常停止先检查本地 `state.json`、`result.json` 与远端状态。保留 executing 工具记录时必须人工核实实际阶段结果，不删除记录重试。确认原会话终止、无未决工具且生产状态允许后，才可决定新的运行身份；不自动回退到 SDK。

### 旧 Agents API 会话恢复

恢复使用 `tools/ops/run.py workflows.supervisor.agent` 的直接入口，显式传入 `--agent-backend agents-api --agent-run-dir ORIGINAL_AGENT_RUN_DIR --resume-agent-session`。Saturday harness 没有会话恢复参数；本地自动入口要求新 API 任务使用环境启动器，也不能拿它的新任务模板替换旧会话配置。

以下仅适用于原会话使用旧 Secret Manager 引用的情况。清除新 Project 路由及继承的 OpenAI key，让直接入口读取**原来的 secret 引用**；不使用 dev/prod 启动器，不创建 key。将所有 `ORIGINAL_*`、日期及原有可选参数从原完整启动命令与绑定配置复原。示例为原 `execute` 会话，原会话为 `shadow` 时须保留 `shadow`；模型、目录、GCS、glossary、cookies、通知及可选 release 配置同样不得因当前默认值改变。

```bash
env -u SERMON_OPENAI_ENVIRONMENT -u SERMON_OPENAI_CREDENTIAL_ALIAS \
  -u OPENAI_PROJECT_ID -u OPENAI_API_KEY \
  .venv/bin/python tools/ops/run.py workflows.supervisor.agent \
  --sunday YYYY-MM-DD --state-file ORIGINAL_STATE_FILE \
  --work-root ORIGINAL_WORK_ROOT --out ORIGINAL_REPORT_PATH \
  --gcs-bucket ORIGINAL_BUCKET --gcs-prefix ORIGINAL_PREFIX \
  --api-key-secret ORIGINAL_OPENAI_SECRET_REFERENCE \
  --youtube-api-key-secret ORIGINAL_YOUTUBE_SECRET_REFERENCE \
  --model ORIGINAL_MODEL --mode execute --agent-backend agents-api \
  --agent-run-dir ORIGINAL_AGENT_RUN_DIR --resume-agent-session
```

恢复入口将会话标志和原配置传给 Agents API adapter，由其核对配置／payload 指纹、读取原 session 和工具收据；不因显式恢复而豁免指纹检查。若原会话已经绑定 Project 启动器，则保留那个环境、凭据和配置，不能使用上述清除环境的旧 secret 示例。遇到配置不匹配或远端结果未知，先对账，不删除状态或改建新会话重发。

`--mode shadow` 不刷新源、不执行生成、不恢复失败阶段。`execute` 的源刷新仍由本机确定性入口负责；已完成周次先走 completion latch，证据仍有效时无需模型调用。API usage 是 best-effort；账本记录 backend 与已知用量，缺失用量/金额保持 unknown。设计、恢复与验证详见 [Supervisor 设计](sermon-production-supervisor-agent.zh.md)。

## 每周模型与交付策略（2026-09-06 起）

新 canonical Layer 2 的翻译／复核按[当前模型及调用策略](production-model-runtime-policy.zh.md)执行。legacy 双 PDF、阅读稿和证道同行仍以各入口实际参数与运行收据为准：`sermon_pipeline` 的文字请求走 OpenAI API，手动阅读稿入口默认 `--reading-edition-provider openai`，Supervisor 的 generation 命令显式指定阅读稿 provider 为 `codex`。这些入口不能统称为“全部 CLI”或视为已自动迁移到 canonical Layer 2。ASR 保持 `gpt-transcribe` 及所属 API 环境。模型审核只标记机器审核，不等于人工 Gold 或周日双语提示词批准。

后续同行制作默认使用和合本（CUV）。英文来源冻结后、交付与配音前，按[和合本经文锁定与证道重译](sermon-cuv-production.zh.md)执行 `tools/ops/run.py text.cuv_translation run`：识别直接经文、从固定库精确取文、锁定引用，再完成全篇翻译和独立审校。字幕、阅读 PDF、TTS 及大纲中的经文引用须采用同一份通过审校的锁定中文；大纲仍可概括讲解，不能作为配音稿。解释、玩笑和讲员错引保留为讲员话，不强改成经文；机器审核不授予人工批准。现有 Supervisor 不会自动调用此新步骤，须核对实际执行收据；重译后更新关联产物，并用新音频重新测量时长。

Supervisor 的 generation 命令显式传入 Sol 6.1、high、阅读稿 provider `codex` 及 `--export-sunday-context`，不据此推断其他阶段的后端或实际 service tier。手动调用 post-live 入口时按其各项 provider/model 参数执行：`.venv/bin/python tools/ops/run.py workflows.dual_pdf.post_live`（`--dubbing-config` 与 `--sentence-interpretation-english-review` 在该模块定义；旧 `run_post_live_subtitle_generation.py` 已于 2026-10-19 移除）；需要周日产物时显式加 `--export-sunday-context`。

双 PDF QA 通过后，在同一 run 的 `pipeline/sunday-context/` 导出：

- `saturday-segments.jsonl`：稳定英文及机器中文候选。
- `weekly-pack.json`、`manifest.json`：内容、目标周日、来源 hash、模型与有效期。
- `pack-readiness.json`：当前可用能力及降级原因。
- `message-identity-approval.json`、`asr-phrases.candidate.txt`：同篇确认状态与英文短语候选。

归档 `release_timestamp` 按洛杉矶时区确定来源日期；缺失时停止导出，要求通过 `--source-service-date` 提供核实过的日期，不用目标周日倒推来源日期。导出失败不能报告整次生产完成；这些结构化文件随两个 PDF 上传并验证远端 hash。旧周次不自动重做。

自动导出初始 `matchStatus=unknown`，不会把讲道窗口批准当成周六/周日同篇确认，也不会自动激活本地现场 pack。操作员确认同篇信息后，可按 exporter 的 `--message-approval` 与 `--message-match-status human_confirmed` 重新导出并检查 readiness；现场启动时仍要重新检查有效期与能力上限。

2026-09-11 迁移检查发现旧文档所述任务未出现在本机自动化清单；用户明确授权后已创建并回读核验 ACTIVE 跟进任务「每周周六双 PDF 与周日 Context Pack」（ID：`pdf-context-pack`）：洛杉矶时间周六 18:00、20:00、22:00 执行检查/续跑，周日 08:00 补查。调度器同时唤醒的其他周末时段由任务提示词跳过；无变化时保持安静，需要人工窗口确认、失败或完成时才通知当前任务。此跟进通过命令行禁用 SendGrid 通知，仅在 Codex 内汇报。

## 周六运行

以下是 YouTube 归档与双 PDF 的调度顺序。Drive 周更另见[周更驱动](weekly-auto-production.zh.md)。

1. Cloud Scheduler 在直播窗口内尝试把 canonical YouTube URL 写入 GCS state。
2. Codex automation 在周六晚间周期性运行本地生产入口，并先从本地网络刷新同一份 GCS state；这是 Cloud Run 被 YouTube bot-check 阻断时的正式兜底。
3. Supervisor 取得 GCS lease，避免多个生产实例重复执行。
4. 直播仍是 `is_live` 时，本次运行安全退出。
5. 直播进入 `was_live/post_live` 后，本地 `yt-dlp` 下载完整音频，检查媒体完整性并记录实测时长与哈希。
6. 来源媒体报告上传 GCS，流程停止在 `requires_operator_review`，等待操作员提供并确认起止时间。
7. 范围批准后生成冻结英文、字词时间轴和 Layer 1 候选；干净 shadow 锚点先待独立机器裁判。机器收据只放行 Layer 2 shadow，正式 Layer 2 仍须绑定英文人工审核收据。
8. 每个 `targetLocale` 从同一 English Source Package 直接生成和批准 Target-Language Candidate；不经中文中转其他语言。
9. 仅对人工文字批准的 locale 生成自然语速音频、排程和字幕，完整听审后冻结 Audio Package；可以显式选择纯文字发布。
10. 按 `pageId + targetLocale` 生成 Release Package，再发布并分别记录 HTTP、设备和现场验收。9 月 20 日 2:58 三语样片的正式 producer 已实跑；本周新整篇须逐层重新取得来源与人审证据，再按[合并 main 前检查](multilingual-production-premerge-2026-09-23.zh.md)准备完整 Production 候选。遇到未实现的周更入口或缺失门禁，停在对应层并报告 blocker，不用 legacy `complete` 越过。

### 运行前冻结与等待（2026-10-11 复盘 C 项）

- **代码身份冻结。** 运行开始时在运行计划里记下 `tongxing_production.review.waiver.implementation_sha256()`（`PYTHONPATH=packages/production/src .venv/bin/python -c "from tongxing_production.review.waiver import implementation_sha256; print(implementation_sha256())"`），之后每次调用 `tools/ops/run.py review.qc_text_run` 都带 `--expected-implementation <该值>`；代码不一致时驱动在任何模型调用之前以退出码 2 拒绝并打印各哈希文件的当前哈希。运行期间不改哈希文件集里的代码；要改就开新运行计划。2026-10-11 两次未察觉的改动让已签发的豁免失效，重签了两轮。`plan_run_budgets.py` 的 `plan.json` 同时记下逐文件哈希 `expectedImplementationFiles`；`check_run_start.py --budget-plan` 和该驱动（`--expected-implementation-files <plan.json>`）据此在拒绝时列出 `changedFiles`，回答“变的是不是我关心的文件”。音频机器听审驱动已随 2026-10-28 退役，不再有 `run_machine_qc_audio_test.py`。
- **一周一份预算授权。** `api-budget-authorization-<ISO 周>.json` 只写一份，当周的筛查、校准、重签都复用它和同一账本（账本本就支持跨轮复用）；当时的请求上限按三语 × 一次筛查 + 一次校准估，当周账本 27,292 次请求里 Layer 2 只占约 220 次，其余是哈希翻转导致的重签。筛查已于 2026-10-28 随机器听审链退役；校准与文本重签仍复用同一账本。超限即停并通知，不自动续。
- **Spark 独占会话冻结定时器，派发前等待。** `spark_exclusive_session.py begin` 现在把 `job-reasoning-review.timer` 一起停掉、结束时最后恢复（主机上没有该定时器时记为 `not-found`）。派发链在每次派发前运行 `.venv/bin/python tools/ops/spark_wait_ready.py --poll-seconds 30 --max-minutes 30`：只对 `competing_service_active:*`、`competing_launcher_active`、`insufficient_available_memory` 等会自行消退的状态轮询，其他错误立即返回；退出码 0 就绪、3 超时、1 需要人处理。

## CUV 证据与生产收尾

直接读经、讲员概述、混合引述与未决来源先分类，冻结精确范围及证据后才翻译；实际投影图与共享经节须进入相关审校 payload，不能只给本地路径。新建 CUV run 默认先作本地结构与媒体预检，在全篇独立审校后冻结 `quotation-preflight.json` 再翻译；结构分类不替代语义裁定。遇到阻断先区分内容裁定、来源证据、程序错误与 API 错误，按原请求身份复用成功缓存并保留最后全篇审核。具体规则及接口见[CUV 生产流程](sermon-cuv-production.zh.md#引用先分类定位冻结再翻译)。

每周交付收尾还须检查实际生产副本与主线差异：临时修复、定向测试、旧缓存兼容、真实证据离线重放、文档和授权后的远端提交分别记录。不能由本周成品已发布推断下周入口已修复。[9 月 20 日 CUV 复盘](cuv-retrospective-2026-09-20.zh.md)记录本次教训及实施边界。

## 周日恢复

- 如果同一 Sunday 已经保存了周六直播链接，本地任务直接复用，不再运行 discovery，也不会覆盖该 source。
- 如果到周日仍没有已保存 source，本地 discovery 改用 `auto`，按 8:30、10:00 的顺序查找 Sunday service。
- 若设置了 `SERMON_YOUTUBE_COOKIES_FILE`，timeline 与人工批准后的 reading-PDF generation 会使用同一个本地 cookies 文件；路径只进入子进程参数并在 supervisor report 中脱敏。

## 人工确认

缺少有效窗口审批或绑定的 source/timeline 已改变时，Operator 必须独立观看完整回放并确认绝对时间；已存在匹配审批时直接续跑：

```bash
.venv/bin/python tools/ops/run_with_openai_environment.py --environment prod -- \
  .venv/bin/python tools/ops/run.py workflows.supervisor.agent \
  --sunday YYYY-MM-DD \
  --state-file 'gs://sermon-zh-artifacts-ai-for-god/sundays/live-source-monitor/backend-state.json' \
  --work-root artifacts/post-live-runs \
  --gcs-bucket sermon-zh-artifacts-ai-for-god \
  --youtube-api-key-secret 'projects/ai-for-god/secrets/youtube-data-api-key/versions/latest' \
  --approve-window \
  --start-time HH:MM:SS \
  --end-time HH:MM:SS \
  --approved-by Jony \
  --content-scope sermon_only \
  --approval-note '独立观看完整录像后确认' \
  --mode execute
```

下一次 Codex automation 会读取有效审批并启动阅读版生成。

## YouTube 下载授权

先尝试公开回放，不读取浏览器 cookies。

若本地也出现 `waiting_for_download_access`，operator 可以明确提供已授权导出的 Netscape cookies 文件：

```bash
export SERMON_YOUTUBE_COOKIES_FILE=/absolute/path/youtube.cookies.txt
```

不要把 cookies 文件加入 Git、GCS artifact 或 automation prompt。

## Broadcast Message 网盘上传检查（2026-10-18 起）

周六晚间另有一份证道录像上传到公开 Google Drive 文件夹「Broadcast Message Files」：<https://drive.google.com/drive/folders/1PsAKaZhYCXsNfzYFkFBTng66N1tPw1sF>（文件夹 ID `1PsAKaZhYCXsNfzYFkFBTng66N1tPw1sF`，所有者在公开视图中隐藏）。首个观察样本是 `20261018 BROADCAST MESSAGE.mp4`（`video/mp4`，1,085,721,714 字节），页面内嵌的两个时间戳为洛杉矶时间 2026-10-17 18:47:54 与 18:50:01；未登录视图不标明哪个是创建、哪个是修改时间，上传落在这两分钟内。

2026-10-24 的文件名为 `Saturday_400pm_Live__1080.mp4`（903,783,961 字节，时间戳 19:37:03 与 19:46:10 PT），不带日期前缀；上周的文件已从文件夹移除，文件夹每周替换而不是累加。旧的 Claude 定时任务 `sermon-drive-upload-watch` 按日期前缀匹配，这一周漏报为 `missing_final`。

现在由 [`tools/ops/drive_upload_watch.py`](../tools/ops/drive_upload_watch.py) 检测上传，规则如下：

- **时间。** LaunchAgent `org.sermonvideo.drive-upload-watch` 在周六 18:00（launchd `Weekday 6`）启动一个进程，每 60 秒加 0–5 秒抖动读一次，23:00 退出，一个窗口约 300 次请求。已上传各周的落盘时间在 19:22–20:42 之间（2026-12-12 那次 22:17 才到，靠当时延到 23:30 的窗口接住）；2026-12-15 用户定下每周默认 18:00–23:00，并且驱动受理本期触发文件、自动生产开工后，监控就提前收尾，不再空等到 23:00。`RunAtLoad` 让登录或安装时补跑：窗口外立即退出；睡眠错过 18:00 时，launchd 在唤醒后补跑，窗口内照常轮询，23:00 后到当天午夜之间只读一次再发收尾消息。进程由 `caffeinate -i` 包住，窗口内不会闲置睡眠；合盖或断电仍会错过，需要时由用户执行 `sudo pmset repeat wakeorpoweron S 17:58:00`。
- **读取方式。** 匿名 HTTP GET 文件夹页面，解析内嵌的 `_DRIVE_ivd` 文件列表（文件 ID、名称、MIME、大小、两个毫秒时间戳），不用浏览器、不登录 Google、不读 cookies，也不需要 API key。
- **判定规则。** 没见过的文件 ID 即为新文件，名称只作标签（「名称含 / 不含 `YYYYMMDD`」）。最早时间戳早于本周日 00:00 的文件静默记为基线；之后上传的文件即使在窗口开始前或进程启动前出现也会通知，窗口前上传的另标「窗口前已上传」。同一文件 ID 只通知一次，重启、补跑都不重发。
- **开工即停。** 驱动 `weekly_auto.py pending` 把触发文件受理为 `status=accepted` 的 intake 收据（写在 `local.json` 的 `workRoot` 下 `artifacts/weekly-auto/drive-intake/<json_sha(文件 ID)>.json`）之后，监控下一轮就记下 `productionStarted` 和 `production_started` 观测并收尾退出，不再等到 23:00；`rejected`／`week_claimed` 不算开工，继续轮询到窗口结束。停的只是当周这个进程，LaunchAgent 保持加载，下周六 18:00 照常再起。推送到手机的消息不变，不会有额外的开工通知。
- **通知。** Bark `POST https://api.day.app/push`，发到钥匙串里服务 `org.sermonvideo.drive-upload-watch` 下的每个设备 key（账户 `bark-iphone`、`bark-mac`），key 只在请求体里，不进 URL、日志或仓库。每条重试 3 次；`bark-mac` 没有送达或未配置时，非静默消息改用本机 `terminal-notifier`（没有则 `osascript`）。所有消息 `group=sermon-upload`：

  | 时机 | 标题 | Bark `level` |
  |---|---|---|
  | 进程开始 | 开始监控证道视频上传（含已配置的设备，缺 key 时注明） | `passive`，缺 key 时 `active` |
  | 发现新文件 | 证道视频已上传：文件名 · GB · 最早时间 PT · 名称标签，点开为 Drive 文件页 | `critical` + `volume=0`（忽略静音与专注模式、亮屏显示，但不响铃；需先开「重要警告」） |
  | 23:00 仍没有新文件 | 本周未见新证道视频，列出文件夹现有文件 | `active` |
  | 连续 3 次读取失败 / 之后恢复 | 证道视频检查失败 / 已恢复 | `timeSensitive` / `passive` |

  所有渠道都没送达时不记为已通知，下一次读取重发。

  除 Bark 外，非静默消息（发现新文件、检查失败、23:00 未见新文件）还会用 Gmail SMTP 另发一封邮件：钥匙串服务同为 `org.sermonvideo.drive-upload-watch`，账户 `gmail-user` 存发件地址、`gmail-app` 存应用专用密码（Google 账号开启两步验证后生成），可选 `gmail-to` 改收件人（可写一个或多个地址，逗号或分号分隔；写了多个时同一封邮件投递到每个地址），默认发给发件人自己。主题前缀 `[证道视频监控]`，正文含文件信息与 Drive 链接，并带 `Importance: high` / `X-Priority: 1` 标准头（Outlook 等客户端会显示为高重要性；Gmail 的「重要」标记由算法判定，发件人无法通过 SMTP 设置，邮件也无法像 Bark 的 `critical` 那样绕过静音或专注模式）；邮件是独立的兜底与记录，不保证响，`passive` 消息（进程开始、恢复）不发。邮件失败只记录异常类型名，不记录地址和密码；Bark 与邮件都没送达时同样不记为已通知，下一次读取重发。邮件与 Bark 都成功时，按任一渠道送达即视为已通知。

  发现新文件现在用 `level=critical` + `volume=0`：忽略静音和专注模式、亮屏显示，但铃声音量为 0。它要求先在手机设置里给 Bark 打开「重要警告」权限；未授权时这条推送可能投递失败，因此切换后要用 `test-push --critical` 确认手机确实收到，收不到就退回 `timeSensitive`（可加 `call=1` 重响 30 秒）。
- **安装与检查。** 先存 key（会提示输入，不回显）：`security add-generic-password -s org.sermonvideo.drive-upload-watch -a bark-iphone -w`，Mac 再加 `-a bark-mac`；要开邮件兜底再加 `-a gmail-user`（Gmail 地址）和 `-a gmail-app`（应用专用密码），可选 `-a gmail-to` 改收件人。`python3 tools/ops/drive_upload_watch.py install` 把脚本复制到 `~/Library/Application Support/org.sermonvideo.drive-upload-watch/`（以 `/usr/bin/python3` 运行，不受本 checkout 切换分支影响）并加载 LaunchAgent；改代码后重新 `install`。`status` 显示加载状态、已存的 Bark 账户、邮件是否已配置、下次窗口、日志末尾，以及已安装副本是否与当前文件一致；`check` 只读一次文件夹并打印 JSON；`test-push` 向每个 key 和已配置的邮件通道各发一条测试（`--critical` 用发现文件同样的 critical + volume=0 形状），邮件已配置却没送达时退出码为 1；`uninstall` 卸载但保留状态。`run --now 2026-10-31T19:30 --no-push --state <临时路径>` 从指定时刻模拟窗口，只打印不推送。
- **记录。** 同一目录下 `state.json`（已通知与基线文件、每个窗口的消息状态，版本 1）和 `observations.ndjson`（每个新文件的 ID、名称、大小、两个时间戳、首次看到时间与送达结果，以及每个窗口的收尾，开工即停时另有 `production_started`），供核对每周上传时间与 [H1](design/saturday-first-service-preparation.zh.md) 使用。旧 Claude 定时任务在新检查经过一个周六并行验证后停用。

**每周记录**（抄自本机 `state.json` 与 `observations.ndjson`，云端读不到这两个文件）：

| 窗口（周六） | 文件 | 大小 | 最早 / 最新时间戳 PT | 首次看到 | 送达 | 备注 |
|---|---|---|---|---|---|---|
| 2026-10-18 | `20261018 BROADCAST MESSAGE.mp4` | 1.09 GB | 18:47:54 / 18:50:01 | 人工查看 | 旧 Claude 任务 | 带日期前缀的最后一个样本 |
| 2026-10-24 | `Saturday_400pm_Live__1080.mp4` | 0.90 GB | 19:37:03 / 19:46:10 | 10-31 18:00:08 记为基线 | — | 早于本检查上线，静默记基线、不通知 |
| 2026-10-31 | `Saturday_530pm_Live__1080.mp4` | 0.97 GB | 19:19:10 / 19:29:31 | 19:29:39 | Bark ×2 | 首次实跑；20:20:04 一次瞬时读取失败，未到 3 次阈值 |
| 2026-11-07 | `Saturday_530pm_Live__1080-2.mp4` | 1.00 GB | 19:30:02 / 19:37:45 | 19:37:50（通知 19:37:53） | Bark ×2 + 邮件 | 18:00 时机器不在运行，18:25:52 由 `RunAtLoad` 补跑，22:00:00 退出码 0 |

检测延迟按「最新时间戳到首次看到」算：10-31 为 8 秒，11-07 为 5 秒。10-24 起文件名不再带日期前缀，10-31 与 11-07 连续两周是 5:30 场，11-07 还带 `-2` 后缀；按文件 ID 判定不受影响，名称只作标签——这正是旧任务按日期前缀匹配会漏报的原因。5:30 场连续出现也说明 [H1](design/saturday-first-service-preparation.zh.md)「正式版多半来自 4:00 场」只能按周核对，不能当作固定前提。

2026-11-07 实跑暴露的三处边界：

- **手机是否显示未验证。** 11-07 是 `critical` + `volume=0` 与 Gmail 兜底上线后的第一次实跑。`delivery` 为真只说明 Bark 服务端返回 `code=200`、SMTP 接受，手机是否真的弹出（需先在系统设置里给 Bark 开「重要警告」）没有人工确认；切换或怀疑时用 `test-push --critical` 确认并回写结果。
- **开始时刻没有记录。** 18:00 机器没开机或没登录时，实际开始时间取决于登录时刻（11-07 是 18:25:52，窗口前的约 26 分钟没有轮询）。开始消息是 `passive`，正文固定写 18:00–23:00，`watch.log` 与 `state.json` 都不记开始时刻；这段空档靠启动后的第一次读取兜住，窗口内已经存在的文件不会漏。
- **跨午夜不补读。** 23:00 后、当天午夜前登录会补读一次再收尾；跨过午夜再登录只剩 `outside the window`，既没有补读也没有「未见新文件」的收尾消息，需要手动 `check`。

2026-11-25 起，每个新文件除了通知，还会在同目录的 `triggers/` 下写一个触发文件（`<文件 ID>.json`，只写一次，不管通知有没有送达）。监控自己不读它；生产机上装了[周六自动开工](weekly-auto-production.zh.md)的驱动时，由驱动据此开工。来源授权记录在 `config/weekly-sermon-auto.json`，Google 上传与付费另按生产机上覆盖该周、该文件夹和项目的授权核对。

边界：该检查只读，不下载视频，不写 GCS state，不建立 Layer 1 来源身份，自己也不启动任何生产阶段。检测到文件不等于确认它与周六直播或周日讲道同篇，也不等于确认可用于生产；要把它作为来源，须另行核实使用授权与来源署名，并按[四层合同](multilingual-production-interfaces.zh.md)从 Layer 1 开始绑定 source ID、URL、媒体哈希与时长。

## 完成标准

下列条件只能建立 **`dual_pdf` 范围完成**：

- generation report `status=completed`
- `reading-edition-v2/reading_quality_report.json` 为 `pass`
- `sermon_zh_en_reading.qa.json` 为 `pass`
- `sermon_interpretation_zh.qa.json` 为 `pass`
- 阅读版 PDF 和证道解读 PDF 都已上传 GCS
- 当前人工审批仍与 source URL 和 timeline SHA-256 匹配
- generation 的 `publication.status=pass`，已验证本地/远端要求产物的 hash 一致；配置周日导出时也包含该批 Context Pack/readiness 产物

Supervisor 以新读取的 `snapshot.recommendedAction.action == "complete"` 为 `dual_pdf` 范围的最终判断；其实现位于 [sermon_production_supervisor.py](../packages/production/src/tongxing_production/workflows/supervisor/production.py)。不要另列更宽松的模型口头标准。

**`four_layer_release` 范围完成**还必须有：

- `ready_for_translation` 的 English Source Package；
- 每个要发布 locale 的 `human_translation_approved` Target-Language Candidate；
- 同 locale 的 Target-Language Audio Package：需要音频时人工听审通过，纯文字时状态显式为 `audio_unavailable`；
- 同 locale 的 Target-Language Release Package 与实际发布资产 hash 一致；
- HTTP、实体设备、现场验收各自按实际状态记录，不互相代替。

当前 Supervisor 没有完整验证上述四层 package；因此它的 `complete` 不得被 Agent、runbook 或通知改写为整条预制多语言生产完成。

## 运行报告

每次正式运行或测试结束后，不论成功失败，都按[运行报告与复盘](test-run-retrospective.zh.md)生成脱敏报告并开报告 PR，云端会话据此复盘。运行目录有多处时（例如 L2 和音频），一并传给导出命令：

```bash
.venv/bin/python tools/development/export_run_digest.py artifacts/<运行目录> [更多运行目录...] --name <YYYYMMDD-简称>
tools/development/publish_run_report.sh artifacts/run-reports/<YYYYMMDD-简称>
```

报告只汇总证据，不改变 `dual_pdf` 或 `four_layer_release` 的完成判断。

## 本地恢复与云端重建

本地任务漏跑或机器不可用时：

1. 保留 GCS state，不修改或清空已捕获的 source。
2. 先检查是否已有 timeline 或 generation 在运行，并核对 GCS lease；不要绕过现有租约或清空审批。
3. 在已配置的可用本机上按现有状态续跑，复用仍有效的 source、timeline 和人工审批。
4. 若确需恢复云端执行，先使用留存配置和可用容器镜像重建、验证 Job，再考虑恢复 `sermon-sat-post-live-subtitles` Scheduler。旧 Job 已删除，本次退役没有进行云端重建或运行验证。

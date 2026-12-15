# 周六自动开工：从 Drive 新文件到页面发布

生产机已安装 Drive 监控、定时驱动、审核服务及云同步。常规来源和发布决定见 [周更配置](../config/weekly-sermon-auto.json)。2026 年 11 月的原流程演练见文末。12 月 12 日的[部署报告 #1729](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/1729)记录的是服务、配置和缓存复验，真实音频尚待接收。

## 每周单讲员正式证道

洛杉矶时间每周六 18:00–23:00 监听已授权的 Drive 文件夹；触发文件被驱动受理、自动生产开工后，当周监控就停止。2026-12-12 沿用原单期授权。**自 2026-12-19 起，后续每周新接收的单讲员正式证道默认走 Gemini Transcribe 1 v6，直至取消。** 每期允许向同一 Google 项目上传整段音频，按 `en-US` 转写一次。该响应同时提供原文和词时间。本地用同源 PCM 修正词尾和断句。Layer 1 不调用第二路识别、强制对齐或模型裁判。开工页开放后可以转写，开工确认和英文表批准都生效后才进入翻译。

每期按接收日命名为 `YYYYMMDD-sermon`，对应次日的证道。自动接收、手动开工和审核接手共用同一记录。已建档的运行沿用冻结身份。其他文件夹、演练、播客、双 PDF 和现场字幕均不继承授权。生产机的主检出和固定周更检出都支持以下只读检查。将日期和后续生产名换成实际的周六。

```bash
.venv/bin/python tools/ops/weekly_auto.py route --saturday 2026-12-19
```

新任务应显示 `route=gemini-transcribe-1`、`languageCodes=["en-US"]` 和 `frozen=false`。`productionWeek` 和 `budgetWeek` 都是所查周六的 ISO 周：转写在周六当晚付费，读的是那一周在共用项目账本上的现状。`budgetAvailableNow=false` 时命令仍然显示路线，并在 `budgetReason` 给出原因（该周已记账加一次预留超过 `weeklyCapUsd`），这不保证未来余额；账本与 Gemini 实验共用，正式转写前同一周的实验也计入。命令只读本机设置、凭据格式和项目账本，不建档、不预留费用、不联系 Google。已建档时读取冻结路线和状态。新一期显示 `legacy` 或报错时，先检查授权、检出和账本，勿在另一个目录试付费。

| 入口 | 本期操作 |
|---|---|
| 自动接收 | 监听器只写触发文件。驱动的 `pending` 先检查来源文件夹、视频类型和文件大小，再绑定首个有效来源。重复触发沿用原生产，其他文件不能覆盖已绑定来源。 |
| 手动开工 | 只在自动接收未建档时，用同一个监控触发文件执行下方的 `start`。不要复制授权到 `--config`、新目录或演练。 |
| 继续与审核 | 已建档先查 `status`，使用 `run` 继续。审核服务与云同步的回调均用生产检出的 `apply`。沿用已安装的排程。 |
| 人工接手三语 | 继续同一审核记录。各语言共用下述已批准的英文包。手动 `sfa.py start` 也从原包取词时，不再生成 WhisperX 兄弟包。 |
| 失败与对账 | 原因已处理且费用明确后才用 `run --retry`。未知结果按下文查 Google 项目，不能改用旧模型或新请求绕过。 |

以下命令按当前状态选择，不要逐条批量执行。手动开工前将 `TRIGGER` 指向监听器为本期正式视频写出的 JSON 文件。

```bash
.venv/bin/python tools/ops/weekly_auto.py start --trigger "$TRIGGER"
.venv/bin/python tools/ops/weekly_auto.py status --production 20261219-sermon
.venv/bin/python tools/ops/weekly_auto.py run --production 20261219-sermon
```

**审核与交接。** 在开工页核对讲员、标题和经文。若[标题表](series-sermon-titles.zh.md)尚无本期，须在开工时补填，并在页面配置前核实系列和经文。审核时留意零时长重复词、句尾偏晚、长句拆分和连续多词漂移。压缩或缺少时间的词需要结合原声复听。禁止靠第二路模型补时间。改字或并句改变分组时重新检查新版。英文包批准前可用 `rebuild-english` 复用已保存响应，批准后不原地替换。

示例来源目录为生产检出下的 `artifacts/sentence-first-agent/20261219-sermon-source/`。在 `layer1/` 核对 `gemini.request.json`、`gemini.receipt.json`、`gemini.raw.json`、`raw-gemini.txt` 和候选锚点。交接用 `layer1/english-source.json` 和批准的 `layer1/anchor-manifest.json`。逐句配音在该生产检出按[手工步骤](../experiments/sentence-first-agent/AGENTS.md)执行。仅传 `--english-package` 时自动复用同一时间轴，也可把同一文件显式传给 `--timeline-package`。禁止切换 `--allow-parent-timeline`、重跑旧转写或覆盖已有词时。试听和发布仍需原有人工审批。

### Google 预算与恢复

- 单次上限 3.2768 美元，同一项目每周上限 4.153215 美元。按实际派发时的洛杉矶当地 ISO 周计费，跨周恢复仍查同一账本。12 月 12 日所在周启用时已结算 0.876415 美元。余额不足或有未决请求时停止派发，不能切换模型。周更 OpenAI 预算另算。
- 仓库配置由 `weekly-sermon-auto-config-v1` 升到 `weekly-sermon-auto-config-v2`，在原 `transcription` 下增加 `formalDefault`，其中 `route=gemini-transcribe-1`、`fromSaturday=2026-12-19`。旧配置和历史记录不需改写。生产机使用固定检出的默认配置。仓库配置本身不授予付费权限。
- 生产机 `local.json` 保留原 `weeklyGemini` 和 `saturday=2026-12-12`，单期优先。新增 `weeklyGeminiDefault`，其中 `enabled=true`、`fromSaturday` 与仓库一致、`folderId` 与来源一致，`settings` 沿用同一项目、账本、语言和限额，使用独立的长期授权编号。每期按周六日期、来源文件夹、起始日和设置冻结摘要，仍只接收该周首个有效来源。
- `settings` 记录 `projectAlias`、`credentialVersion`、`authorizationId`、`uploadAuthorized`、`paidTranscriptionAuthorized`、`perRequestCapUsd`、`weeklyCapUsd`、`languageCodes`、`customVocabulary`（空列表）及账本根目录的绝对路径 `budgetDir`。顶层 `geminiEnvFile` 指向原 Google 凭据文件。授权和凭据仅存生产机。
- 取消长期授权时将 `weeklyGeminiDefault.enabled` 设为 `false`，保留原设置供对账。新请求停止，已发出的请求仍须核对结果。缺少授权或配置不符时不会改走旧模型。未建档的触发文件会留待处理，重新启用前先核对积压来源。
- 核对 `<budgetDir>/google/<projectAlias>/ledger.json` 及本期请求摘要。已有落盘响应时优先恢复缓存。若无响应，先查明实际扣费，再按原请求的 `requestSha256` 执行 `reconcile --production 20261219-sermon --entry-id <摘要> --outcome charged` 或 `not_charged`。结果未知时不要重发。已扣费但无响应不能再自动请求。
- 继续、重建和对账共用原检出、原账本及凭据版本。驱动按生产日期和设置摘要核对身份。正式生产已启动时保留原配置和全部证据，禁止改名重开。部署前的私有副本只供未开工时回退。

## 它做什么

```text
周六 18:00–23:00  Drive 监控发现新文件 → 写一个触发文件
                  ↓ 驱动被触发文件唤起（另外每 5 分钟检查一次）
自动              核对来源 → 下载并算哈希 → 切音频 → 打开「开工确认」并通知
                  → 按本期路线转写并生成词时间 → 拆句和经文标记 → 打开「英文表批准」并通知
等人              你在审核页提交两个决定（英文表可以带着改字直接批准）
自动              再次核对哈希 → 写开工记录 → 应用你的改字 → 生成英文来源包和收据
                  → 建三语运行目录 → Opus 写本篇用词约定 → Opus 逐句翻译 → 另一个 Opus 独立审计
                  → 口播稿（估计放不下的句子先由 Opus 口语化）→ 预检
                  → 每种语言依次：配音 → 合轨（去静音、逐句加速）→ 同步闸门 → 打开「整轨听审」并通知
等人              你逐条听审；下一种语言同时在配
                  标了问题的句子：Opus 按意见改字或只换声音 → MLX 逐句重配 → 重新合轨 → 这一条再请你听
自动              三条都批准后写出听审结论文件
                  → 生成页面配置 → 发布预检 → 各语言的页面、文稿、字幕、MP3 → 原视频的声音指纹和每种语言的指纹索引
                  → 取线上现状、做第一份快照并核对 → 打开「发布授权」并通知（到这里只写本机文件，没有部署）
等人              你在发布授权页上看三语标题、经文、要做的两次部署，授权或暂不发布
自动              第 1 次部署（页面与资产）→ 逐文件核对线上 → 第二份快照（release、目录、英文对照、现场对齐）
                  → 中英对照阅读版 PDF（用本页已发布的中文正文与英文对照排版）+ /downloads/<pageId>.json
                  → 第 2 次部署 → 回读线上 → 发布完整性门禁 → 打开「发布后确认」并通知
等人              你在手机上把三种语言各打开看一遍，提交确认
页面上线后（配置里开了海报，现在是开的）：起草主视觉概念 → 生成主视觉 → 合成三语海报 → 打开「海报」并通知
等人              你选一张批准（批准就是上传的指示），或者都不用（重画、换概念、本周不发）
自动              按你的名字记下审看 → 绑定到各语言的 release → 取线上现状、做快照并核对 → 部署一次 → 回读
到此为止          研读手册条目、统计目录、学习内容不在这条自动流程里：按 runbook 10.7 继续
```

监控每 60 秒查一次文件夹，最晚到 23:00；驱动受理了本期触发文件、自动生产已经开工，当周的监控进程就提前退出，不空等到窗口结束。

配置里的 `automation.through` 决定自动做到哪里：`publish`（现在的默认值，用户 2026-11-26 决定）做到页面发布和发布后确认，`tracks` 做到整轨听审，`layer1` 做到英文表批准为止。驱动在生产目录写下 `next-step.json`，里面是接着往下做所需的路径和冻结的决定；之后的步骤仍由人或代理会话按 [runbook](../experiments/sentence-first-agent/AGENTS.md) 执行。

## 生产机上装了什么

| 部件 | 是什么 | 在哪里 |
|---|---|---|
| Drive 监控 | LaunchAgent `org.sermonvideo.drive-upload-watch`，周六窗口内轮询；每个新文件写一个触发文件 | `~/Library/Application Support/org.sermonvideo.drive-upload-watch/triggers/` |
| 驱动 | LaunchAgent `org.sermonvideo.weekly-auto.driver`，运行 `tools/ops/weekly_auto.py pending`；触发文件出现时、登录时和每 5 分钟各运行一次 | 日志 `~/Library/Application Support/org.sermonvideo.weekly-auto/driver.log` |
| 审核服务 | LaunchAgent `org.sermonvideo.weekly-auto.review`，常驻运行 `tools/ops/review_gate_server.py`，只监听本机回环地址 | 日志同目录 `review.log` |
| 云同步 | LaunchAgent `org.sermonvideo.weekly-auto.cloud-sync`，每 15 秒把本期审核任务和页面点名的媒体推到审核站；原始视频以 `source/episode.mp4` 一份上传 | 日志同目录 `cloud-sync.log` |
| tailnet 入口 | `tailscale serve --bg --https=8444 http://127.0.0.1:8444`，仅 tailnet 内可见的 HTTPS | `tailscale serve status` |
| 本机设置 | 产物所在的检出、端口、Python、tailnet 地址、对齐 runtime 路径与设备；不进 Git | `~/Library/Application Support/org.sermonvideo.weekly-auto/local.json` |
| L3 渲染机（2026-12-09 起默认 mbp14） | 配音在另一台 Mac 上跑；生产机只同步脚本、口播稿和已完成的句子，跑完拉回并按清单核对 | `local.json` 的 `ttsHost`／`ttsRemoteRoot`／`ttsRemotePython`／`ttsRemoteRuntime`；渲染机上的 `~/sfa-l3`、`~/tts-runtime` |
| Gemini 周更路线 | 原生词时，Python 读取本机 Google 项目配置 | 上述本机设置及共用账本 |
| Cohere runtime（常规路线） | 独立 Python 3.11 + `transformers` main 分支 + torch；权重约 4.3 GB | `local.json` 的 `coherePython`（或用 `COHERE_PYTHON`）、`cohereDevice`（默认 `mps`） |
| WhisperX runtime（回退） | 独立 Python 3.11 + `whisperx==3.8.6` + torch 2.8；模型缓存约 3.3 GB | `local.json` 的 `whisperxPython`（或用 `WHISPERX_PYTHON`） |

代码从主检出下的 `artifacts/worktrees/weekly-auto`（一个固定在已部署提交上的 worktree）运行，产物也写在这个 worktree 自己的 `artifacts/` 下：路线的脚本按自己所在的检出找运行目录、渲染锁和证据路径，所以代码和产物必须在同一个检出里。生产记录在 `artifacts/weekly-auto/<生产名>/`，Layer 1 来源目录在 `artifacts/sentence-first-agent/<生产名>-source/`，三种语言的运行目录是 `<生产名>-zh`、`-ko`、`-es`。真实生产名是 `<周六日期>-sermon`。这个 worktree 有自己的 `.venv`（`tools/development/worktree_venv.py` 建的），OpenAI 凭据文件仍在主检出，路径记在 `local.json` 的 `envFile`。

安装、查看和卸载都用同一个命令（在部署 worktree 里，用它自己的 `.venv/bin/python`）：

```bash
.venv/bin/python tools/ops/weekly_auto.py agents install --port 8444
```

```bash
.venv/bin/python tools/ops/weekly_auto.py agents status
```

`agents install` 会读出本机的 tailnet 名称并写进 `local.json` 和审核服务的启动参数；`agents uninstall` 卸载两个 LaunchAgent，不动产物。更新前先核对生产记录、触发文件和当前固定提交。按已验证版本更新生产检出，保留原有本机设置。若审核代码变化，重新加载审核服务和云同步，确认两者与驱动指向同一检出。生产机配置单期或长期授权时，主检出的周更命令会调用固定检出的脚本及解释器。显式指定生产目录的审核服务和云同步也使用该版本。更新后复查 `route`、审核接口和同步状态。

## L3 在渲染机上跑（默认 mbp14）

同一份 413 句输入，mbp14（M5 Max）的 MLX 逐句流式是 mbp16 的 3.0×，三语渲染 76.5 → 25.4 分钟（[20261208-mlx-sermon-ab](reports/runs/20261208-mlx-sermon-ab/RETROSPECTIVE.md)）。周更默认把 Layer 3 放到渲染机，生产记录、审核页和发布仍留在生产机。

渲染机准备一次（在渲染机上跑；它自己也是手工逐句线的配音机）：

```bash
tools/ops/bootstrap_mlx_tts.py            # 建 ~/tts-runtime/mlx/venv，装 mlx 0.32.5 / mlx-audio 0.6.10，准备并校验三位讲员的 8bit 权重
tools/ops/bootstrap_mlx_tts.py --check    # 只检查，不一致退出码 1
tools/ops/bootstrap_mlx_tts.py --from-host mbp16   # 本机没有源权重时，从已有转换的 Mac 拷
```

生产机 `local.json` 加上四项（`agents install` 会保留未列出的键）：

```json
{"ttsHost": "jonathans-mbp-14", "ttsRemoteRoot": "~/sfa-l3",
 "ttsRemotePython": "~/tts-runtime/mlx/venv/bin/python", "ttsRemoteRuntime": "~/tts-runtime"}
```

- 所选语种完成 `l2.speech` 后，每个语种在 `l3.tts` 入口单独选机。驱动按口播稿、冻结的讲员及模型参数生成任务 ID，在远端 `~/sfa-l3/jobs/<jobId>/` 准备独立的脚本、输入和已有音频，并进行资源预检。听审返修另绑定返修轮次和句号。
- **派发前**，远端不可达、内存不足或被其他渲染占用时，驱动改查生产机本地的同一 MLX 权重、内存和锁，并记录切换原因。两边都繁忙时等下一轮定时检查。模型或音频身份校验错误会阻塞该语种。
- **派发后**，生产记录中的 `ttsDispatch` 保存执行主机和任务 ID。SSH 或回传中断后，下一轮按原 ID 查询。仍在运行就等待，成功就补取结果。确认原任务已因基础设施故障停止后，核验已落盘的句子，在本机补完余句。原机持续失联时保持等待，恢复连通后会继续对账。
- 回传先写入暂存目录，核验输入、讲员、模型、轮次、种子及原始 WAV 哈希，再接纳已验证的句子。返修成功后退役该句的裁切前和变速前备份，随后照常合轨和送整轨人工听审。
- 计划整期只用生产机时，可在开工前移除本机配置中的 `ttsHost`。已有远端任务先完成对账。两台 Mac 上的新版周生产与手工渲染均使用各自账户的 `~/Library/Caches/org.sermonvideo.tts/render.lock`。升级使用旧版同步 SSH 的部署前，先确认远端渲染已退出、清单与 WAV 已取回核验。旧记录没有任务 ID。有失联或回传待核对的旧任务时，保留原工作目录并先查清结果。
- 手工逐句 run 不受影响：不带 `ttsHost` 时行为和以前一样，`tools/ops/tts_remote.py run --run <目录> --host <机器> ...` 可以手动在渲染机上跑一次并校验。

### 仅常规双遍路线的本机对齐环境

使用 Gemini 原生词时的周更任务跳过本节。Cohere runtime 不能装进部署 worktree 的 `.venv`；用独立 Python 3.11（默认后端）：

```bash
uv venv artifacts/cohere-runtime --python 3.11
uv pip install --python artifacts/cohere-runtime/bin/python \
  'transformers[torch,audio] @ git+https://github.com/huggingface/transformers'
# local.json: {"coherePython": "<检出>/artifacts/cohere-runtime/bin/python", "cohereDevice": "mps"}
```

WhisperX 回退 runtime 同样不能装进 `.venv`；用独立 Python 3.11：

```bash
uv venv artifacts/whisperx-timeline-ab/runtime --python 3.11
uv pip install --python artifacts/whisperx-timeline-ab/runtime/bin/python whisperx==3.8.6
```

`local.json` 示例增加：

```json
"whisperxPython": "/Users/<user>/.../artifacts/whisperx-timeline-ab/runtime/bin/python"
```

用 WhisperX 回退时，新一期到英文表前先确认对齐结果是 WhisperX 做的（`raw-aligned.json` 的 `alignment.aligner=whisperx`；`textBase=timing-pass` 时看 `raw-whisperx.json`），review 页的时间说明也写 WhisperX；`setup.json` 的 `timelineSource` 应是 `explicit_english_package`（weekly-auto 把批准包作为 `--english-package` 传入），不是 `parent_explicit`。旧 production 的 `l1.anchor` 已经批准时，驱动会跳过 `l1.whisperx`，不会替换旧句表（2026-11-27 修复）。

## 它守的规则

- **可续跑。** 开工决定绑定当时可选的讲员和配音配置。应用决定时，驱动把后端、讲员、权重 SHA-256 和渲染参数写入 `ttsIdentity`（`weekly-tts-identity-v1`）。新开工默认 MLX 8bit，修改本机默认值只影响后续开工。旧记录缺少这项时，驱动先查本期各语言的渲染清单、日志和批次记录。迁移前已经开工且尚无音频的任务沿用 Torch。遇到后端冲突、权重不符或 WAV 缺少来源记录时，先查明原始身份再续跑。
- **失败后由操作者重试。** 定时驱动把失败保留给操作者。用 `run --production <名> --retry` 可重新应用当前版本上暂时失败的决定，或重试失败阶段。已确认终止且可恢复的远端渲染会得到新的任务编号，保留上一次的结果和已验证的句子。
- **读经标记在英文表之前（2026-11-29）。** 拆句后 `l1.scripture` 找出直接读经并对到节，英文表页用「读经」标出；确认是读经且一节跨了几句时，先按节重切再请你批准一次。本期经文段默认取标题表这一周的「经文」，开工确认页上可以改；改了就按新的经文段重做读经标记，英文表再出一版。批准后 `l2.scripture` 把确认的整节换成各语言登记的译本（中文和合本；韩语 NKRV-1998、西语 RVR60-1960，生产机 `artifacts/scripture-downloads/` 里要有哈希相符的文件，否则该语言按原话翻译）。设计见 [Layer 1 经文识别与按节对齐](design/l1-scripture-alignment.zh.md)。
- **常规双遍路线的本地词时间。** `transcription.timelineBackend` 默认 `cohere`（2026-12-07 起）：先在本机用 Cohere 转写 `source.wav` 得到词级时间（`raw-cohere.json`），再跑付费的 `gpt-transcribe` 文本遍（在 Cohere 词界切块）。2026-12-08 起（`transcription.textBase=gpt-transcribe`）句表以 `gpt-transcribe` 文本为底：同一个对齐器带上下文窗口把这份文本强制对齐，在对齐后的时间上拆句，Cohere 自己的识别只做逐句文字核对；英文表页另外标出「边界可疑」的句子。你在英文表页看到并批准的就是这份时间轴（不需要再单独批准一次）。你改了字时，驱动对改后的文本整篇重新对齐：边界移动都不超过 `realignReviewSeconds`（默认 0.3 秒）就按你的批准继续；超过就把新句表作为下一版再请你看一次，只标出移动了的句子。规则、回退（`textBase=timing-pass`）和失败处理见[三层解耦](layer1-three-layer-decoupling.zh.md#每周自动流程以-gpt-transcribe-文本为底2026-12-08dev-l1-005006007)。`local.json` 没有 `coherePython` 或这一步失败时通知，不会静默退回 `whisper-1`。回退 `whisperx` 时，付费 timing 遍之后用 WhisperX 对分段文本做强制对齐（2026-12-08 起每块连同前后各一段一起对齐、只保留本块的词时间，块边界不再被 `whisper-1` 的分段边界钉住；两块交界的小重叠取中点并记在 `raw-whisperx.json` 的 `whisperx.seamsResolved`，大重叠让这一步失败）。回滚：把 `timelineBackend` 设为 `whisperx` 或 `whisper-1`，或对该 run 用 `--allow-parent-timeline`。
- **OpenAI 双遍路线的预留。** 转写前在周预算账本（`artifacts/weekly-auto/budget/openai-<年>-W<周>.json`，按花钱当天所在的 ISO 周，不按证道所属的周）按最坏情况预留；超过上限就不发请求。预留用的单价是估算，不是账单。
- **OpenAI 结果不明就停。** 付费步骤没有明确结果时记为未知，之后所有付费步骤都不再发出，直到用 `reconcile --production <名> --outcome charged|not_charged` 对账。
- **决定要再核对一次。** 审核服务只接受当前版本、带着当前哈希的决定；驱动应用之前再把哈希和文件比一遍，对不上就作废，不产生批准；作废之后驱动按现在的文件把这一步重开成新版本并再通知一次，不会停在那里。开工确认绑定的是来源文件和页面上给出的选项（默认值、标题表里这一周的那一行、讲员列表），不是整个配置文件：2026-11-25 一次部署改了配置里别的设置，把一个已经提交的开工确认判成了作废，之后也没有重开。
- **来源只认授权的文件夹和合格的视频。** Drive 监控独立记录通知送达和触发器，启动或轮询会补写失败的触发器。驱动先逐文件核对条件，再给合格文件分配周生产名。拒绝项和同周选源冲突记录在 `artifacts/weekly-auto/drive-intake/`。已被不合格文件占住的旧生产保留证据，合格文件使用对应的 `-source-recovery` 记录。
- **OpenAI 按原账本对账。** 付费请求的检查、预留和结算共用跨周账本锁。上周的未结项仍会挡住新的付费调用，`reconcile` 会写回原周文件。既有生产若有多笔未结项，按命令给出的 `--entry-id` 逐笔核对。归档后仍可对账。
- **L2 续跑查阅各语种预检。** 驱动核对与当前输入相符的 `setup.json` 和每种语言的通过收据，保留已通过检查的句表和译文。同步改写进入重配前先保存候选及口播稿的绑定，恢复时从绑定的候选继续。
- **同步只用 Opus 改写。** 合轨时先去句首句尾静音、再逐句加速（不超过 1.15 倍）。仍然落后时，先让 Opus 把落后的句子改成更口语的说法，不够再让 Opus 精简；不调用 DeepSeek。每次改写都要过检查：数字不变、不变长、精简不超过一半。两步之后还跟不上就停下并通知，不把落后的音轨拿给你审。估计放不下的句子在第一次配音之前就先口语化，省一次重配。
- **听审退回的句子自己改、自己重配。** 你在整轨听审页把句子标成「有问题」并提交「要求修改」后：
  1. 你标的句子、问题类型和你写的话，连同这一版音轨的哈希和你这一版的听审记录，存进该语言运行目录的 `repair/issues-r<版本>.json`。
  2. Opus 逐句处理（`opus_tasks.py repair`）：你写了改成什么就照改；只说了哪里不对就只改那一处；问题只在声音上的不改字、只重配；看不懂要求的不猜，原样留着并说明哪里不明白。每句都要有答复，缺了或不合格的再问一次，仍然不行这一步就失败，什么都不写。
  3. 改了字的句子写进 `review.json`（备注以 `review fix` 开头），重建口播稿。
  4. MLX 只重配标出的句子。即使文字相同，新一轮听审退回也会按轮次生成新的候选音频。同一轮中断重试使用同一个种子，已完成的句子可续用。新音频通过检查后才替换原件。Torch 任务按 `tts-batches.jsonl` 里的原窗口重配。合轨前恢复原始音频，再去静音、逐句加速。
  5. 重新合轨、过同步闸门，再打开这一条的听审（版本号加一）并通知你。新一版的页面在每句上标出「按你的要求改了」「重新配音」或「没看懂要求」，显示你上一版写的话和改之前的译文，「这次改的」筛选只列这些句子。
  6. 改句之后如果这条音轨跟不上视频，流程停下并通知，不会为了同步去改别的句子、重配整条：整条你已经听过。
  7. 新一版只需要听改过的句子就可以批准，前提是上一版你已经按「整轨」或「只听标记」听过；上一版没听完的，仍然要听完有标记的句子或整轨。收据里这一版记为「只听这次改的」，整条音轨的听审方式沿用上一版的，并列出之前每一版的听审记录和重配过的句子。页面声称「只听这次改的」而上一版其实没听完时，驱动把听审方式记为不完整。
- **没有授权就不部署，部署不重试。** 发布授权页列出这一个发布意图要做的两次部署和每次改什么；你在页面上授权之前，驱动只写本机文件。授权绑定第一份快照的封存哈希、各语言的 release 和听审结论文件，之后这些文件变了，授权作废并重新请你授权。每次部署走带保护的发布器：线上现状和取快照时不一样就拒绝。一次部署只做一次：快照里已有一次没有以「已部署」结束的尝试时，驱动停下并通知，由人核对线上版本，`run --retry` 也不会再发。
- **发布完整性门禁不过就停。** 第 2 次部署之后回读线上文件，再对目标站点跑 `sfa_publish_gate.py`（带现场对齐时加 `--require-alignment`）；不过就通知「发布门禁没过」，不打开发布后确认，这一期不记为已发布。
- **海报不挡页面，没有批准不上传。** 海报在页面上线并过了门禁之后才做（合成要读线上的页面）。概念由文字模型根据已发布的文稿起草，主视觉由图像模型画，两者都经 Codex CLI 用 ChatGPT 登录调用，不用 API key。候选做好后停在海报页；你批准其中一张，才会把它的三语海报和公告清单上传（一次部署，只能带本页的海报文件，别的页面的公告原样保留）。「都不用」可以选重画、换概念或本周不发，最多三轮。任何一步做不成只发一条「海报没有做成」，流程继续走到发布后确认。海报不会发到聊天或邮件。这一段由 `automation.poster` 打开：2026-11-26 用户在 Dev 上的上传实跑之后决定打开（「周六打开海报」）。
- **演练不发布。** 演练的听审结论和英文包都不是人工批准，发布驱动会拒绝它们，所以演练做完整轨听审就结束。开工确认里选「不出页面」的也到整轨听审为止；选「只出 Dev 审核」的发到 Dev 站点，同样要授权。
- **内存不够就等。** MLX 加载前至少需要 8 GiB 可用内存，运行中低于 3 GiB 就在下一句前停下。Torch 的两个门槛分别为 15 GiB 和 6 GiB。远端开跑前内存不足或渲染锁被占时会检查本机。都无法接单时，在后续定时检查时重试。每台机器同时只允许一个配音进程。
- **英文表可以几个人同时审，每一步立刻保存（2026-12-08 的代码，装到生产机之后生效）。** `config/weekly-sermon-auto.json` 的 `review.events.kinds` 列出启用的步骤，现在是 `english`、`track`、`decisions` 和 `confirm`；去掉哪一个，哪一步就回到一次提交。审核者的改字、删除、同意逐条存进 `gates/l1.english-review/events.ndjson`，同一句上有不同意见时不能批准。批准之后驱动先用这些事件再核对一次：提交之后又到了不同意见，步骤重开并发「按新意见重开」；批准并应用之后才到的意见不改动任何东西，发一条「批准之后收到新意见」。应用时在步骤目录写 `review-evidence-<决定编号>.json`（谁改了哪句、谁同意、谁裁决），英文表批准收据引用它的哈希。可选的审核人名单 `artifacts/weekly-auto/reviewers.json`（`sermon-reviewers-v1`，不进 Git）把一个人的 Google 邮箱、Tailscale 登录名和本机用户并成一位审核人并给出角色；没有这个文件时每个登录身份各算一位审核人，都能审和批准，只有本机用户能裁决分歧。设计见[多人同时审核](design/multi-reviewer-review-events.zh.md)。
- **整轨也可以几个人分着听（同一批代码）。** 每种语言的听审页随听随存：谁听了哪几秒、几倍速，逐段写进 `gates/l3.review.<语言>/events.ndjson`。几位审核者听过的部分合在一起算，合计按 1 倍速满 98% 就记为整轨，不要求其中一位单独听完；批准的人可以不是听的人。`reviews/<语言>.json` 的 `listening` 由生产机从所有人的事件算出，不取页面报的数：`scope` 为 `combined` 表示几位合计、`wholeTrackAlone` 列出单独听完的人（合计时为空），`reviewers` 是每人的秒数；`reviewScope.evidence` 指向同目录下的 `review-evidence-<决定编号>.json`。`human-review-verdict.json` 的备注会写明哪种语言的整轨是合计。修句重配之后，上一版听过而这次没有重配的句子不用再听；句子有没有重配按 `tts/<句号>.wav` 的哈希判断。问题标记逐条保存，退回修改时几位审核者标的句子进同一次修句。
- **开工确认和发布后确认也是逐项保存（同一批代码）。** 开工确认的每一项决定单独保存在 `gates/l0.decisions/events.ndjson`，几个人可以各填一部分；同一项选得不一样时不能开工。标题表或默认配置在确认之前改了，步骤出新版本，只有变了的那一项要重新确认（每种语言的讲题各算一项），`kickoff.json` 的 `reviewEvents.answeredBy` 写明每一项是谁选的。发布后确认按语言、按项保存谁看过、结果是什么、用的什么设备，写进 `device-confirmation.json` 的 `reviewEvents.lookedAt`；没人看的项目仍是 `default_ok`。
- **几个人一起审时的三种通知（同一批代码）。** 两位审核人在同一处意见不同：通知一次「审核意见不一致」，由负责人或名单上能裁决的人在页面上定；一步被新意见重开、或批准之后又收到意见：同一步 10 分钟内只发一条，其余的合成一条稍后发（`review.events.noticeGapMinutes`）；能登录但不在这一步审核人名单上的人保存了操作：通知一次「有审核操作没有计入」，把这个身份加进 `artifacts/weekly-auto/reviewers.json` 之后，已保存的操作一起计入。分歧通知靠驱动每 5 分钟的定时运行发现，所以最多晚 5 分钟。
- **发布授权会列出批准之后才到的意见。** 英文表、整轨或开工确认生效之后又有人提了会改变结果的意见时，这些意见不改动任何已生效的内容，发布授权页把它们列为要逐项勾选的检查项；授权还在等的时候来了新意见，步骤按新清单出新版本并重新通知。`publish-authorization.json` 的 `acknowledgedLateOpinions` 记下授权人看过的是哪几条。要采纳其中一条，就「暂不发布」，再重开那一步。两次部署之间到达的意见只发通知，不会让发布停在一半。
- **英文表带改字的「要求修改」会自己重出。** 你的改字被应用到你看到的那一版上，旧版留存，新版再推送给你批准。只写备注、没有改字的「要求修改」要有人处理。
- **演练不产生批准。** `start --rehearsal` 走完同样的流程，但文件都标为演练：`humanApproval` 为 false，英文包不能用于翻译，听审结论文件写的是 `rehearsal`，通知和页面都带「演练」。`--limit-units N` 只翻译和配音前 N 句，`--quiet` 不发任何通知。

## 目前的限制

- 只支持整段媒体作为窗口、整期形态、单讲员。开工确认里改了窗口或选了片段，驱动会报「决定没能应用」并停下，由人在生产机上处理。
- 整轨听审里只写了备注、没有标出句子的「要求修改」要有人处理：决定会被记下并通知，之后按 runbook 第 9 步改句、重配、重新打开这一步。
- 七件套里自动做前五件（页面与资产、release、目录、英文对照、现场对齐）。
- 中英对照阅读版 PDF 用中文正文与英文对照排版。经 QA 通过且在授权页列出的 PDF 和下载清单，可以作为一组随第二次部署上线。生成或准备失败时，release、目录和英文对照继续部署，发布后确认页单独标出 PDF 的状态。本地结果写在发布目录的 `reading-pdf-result.json`，可用 `weekly_auto.py retry-reading-pdf --production <名>` 重新生成 PDF 与下载清单。第二次部署已经选定快照后，补做的文件留在 `reading-pdf/overlay/`，另一次上线须经过单独授权。
- 证道解读 PDF（companion）使用单独的解读稿。发布授权页和发布后确认页会列出需按 runbook 10.7 另行补上的研读手册条目和统计目录。统计目录补齐后，本页才提供赞踩和收听统计。大纲与默想另走学习内容流程。
- 现场对齐只在「跟视频同步」的音轨上做；独立音轨的页面不带对齐。
- 页面的系列名和经文取自[标题表](series-sermon-titles.zh.md)，页面编号是「系列键的第一个词-英文讲题-主日日期」。标题表里找不到这一篇英文讲题，或者经文的书卷认不出来，流程停在「页面配置」并通知；系列的韩语、西语名称取自同一系列已发布页面的配置，新系列的第一篇要先有人登记。
- 发布前要取一份线上现状：每次发布在生产机上多占约 12 GB（线上现状和两份快照各约 4 GB），可以在发布后确认之后删除。
- 发布后确认之前没有浏览器冒烟；回读和门禁只核对文件。
- 常规双遍路线的转写提示词只有通用人名加当周英文讲题；两遍转写不一致的句子会在英文表页上标出来。机器不会自己改英文。
- 本篇用词约定由 Opus 根据英文表写出，必须沿用 [`established-terms.json`](../experiments/sentence-first-agent/established-terms.json) 里已发布页面用过的写法；这个文件要在每次发布出现新的固定译名时补一行。约定里和它不一致的写法会被改回已发布的写法，改动记在约定文件的 `correctedToEstablished` 里。
- 开工页和配音程序都先查 `local.json` 的 `ttsRuntime`（省略时用 `~/tts-runtime`），再查部署检出的 `artifacts/model-routing/macbook-tts`。讲员可用性变化后，尚未应用的开工决定需要重新确认。
  - `ttsBackend` 默认 `mlx`，`ttsMlxPython` 默认 `~/tts-runtime/mlx/venv/bin/python`。每位讲员需要 `checkpoint-<原始哈希前缀>-mlx8bit/model.safetensors`，转换权重的完整哈希由[讲员权重映射](../experiments/sentence-first-agent/tts_identity.py)提供。开工时核对实际权重和 8bit 量化配置，渲染器在预检、正式配音和命中缓存时独立复核，按讲员和句子更新 `tts/tts-mlx-manifest.json`（v2）。
  - 需要旧版批量渲染时，开工前设置 `"ttsBackend": "torch"`。`ttsPython` 默认 `~/tts-runtime/venv/bin/python`，原权重放在 `checkpoint-<原始哈希前缀>/model.safetensors`，按登记的原哈希核验。已有任务的重配沿用开工记录。
- 驱动的阶段记录写在生产目录的 `journal.ndjson` 和 `outcome.json`；各语言运行目录里的脚本仍各自写 `run_status` 的记录，两边没有合并成一个面板。

## 出问题时

| 通知 | 含义 | 做什么 |
|---|---|---|
| 新文件没有开工 | 来源没通过核对 | 确认是不是本周的文件；是的话在生产机上手工开工 |
| 下载失败 | 试了 3 次仍不完整，或 Drive 返回了网页 | 稍后 `run --production <名> --retry` |
| 转写没有开始 · 预算上限 | 本周预留加已用超过上限 | 看账本；确实要做就改配置里的上限（要你决定） |
| Gemini 费用未知 | 网络中断且缺少可复用结果 | 核对本期请求摘要和共用 Google 账本，见上文 |
| OpenAI 付费请求结果未知 | 转写进程没有干净结束 | 在 OpenAI 用量页核对后 `reconcile`，再 `run --retry` |
| 决定没有生效 | 提交时文件已经变了 | 打开新版本重新审 |
| 决定没能应用 | 驱动做不了页面上选的事 | 看通知里的原因 |
| 失败 · 页面配置 | 标题表里没有这一篇，或经文、系列名补不齐 | 在标题表登记这一周（新系列还要有一份页面配置给出三语系列名），再 `run --retry` |
| 失败 · 第 N 次部署 | 发布器拒绝了（线上现状变了、凭据问题），或上一次尝试结果不明 | 先看生产目录同名的 `-publish` 目录里那份快照的 `deployment-attempt-v2.json` 和线上版本；结果不明时不要重试，按 runbook 第 10 步核对后人工收尾 |
| 海报没有做成 · 页面编号 | 概念草稿、图像生成、合成或上传的某一步失败（常见：Codex CLI 的 ChatGPT 登录过期，要在生产机上重新登录） | 页面不受影响；看通知里的原因，之后按[海报流程](tongxing-weekly-release.zh.md#每周海报交付)手工补 |
| 发布门禁没过 · 页面编号 | 上线后的文件和目录、release 对不上 | 看 `-publish/publish-gate.json` 里失败的检查；这一期不记为已发布，修好后重新过门禁 |
| 配音没有开始 · 内存不够 | 可用内存低于当前后端门槛（MLX 8 GiB，Torch 15 GiB） | 关掉占内存的应用，等驱动再试 |
| 失败 · 某语言同步 | 口语化和精简之后配音仍然跟不上视频；或者按听审意见改句之后跟不上 | 按 runbook 第 7 步人工处理这条音轨，再 `run --retry` |
| 失败 · 改句 | Opus 没有给每个被退回的句子一个可用的答复（已自动再问过一次） | 看该语言运行目录的 `repair/repair-r<版本>-report.json`，确认 Claude CLI 登录有效后 `run --retry` |
| 失败 · 翻译／独立审计／本篇用词约定 | Claude CLI 没有产出合格的文件（已自动重发过一次） | 看生产目录的 `events.ndjson`，确认 Claude CLI 登录有效后 `run --retry` |

停住、确认不再推进的生产可以归档（演练或失败的都行）：

```bash
.venv/bin/python tools/ops/weekly_auto.py archive --production <名> --reason "为什么不再做"
```

它把这一期标成 `failed`、写失败结果，并把整个生产目录移到 `artifacts/weekly-auto/archive/`；驱动、审核总览和云同步都不再列出它，文件留在本机备查。已发布的、审核页还有人在等的、已经归档过的会拒绝。云端镜像不再更新，按它自己的保留期过期。

查看状态：

```bash
.venv/bin/python tools/ops/weekly_auto.py status
```

## 2026-11-25 演练（mbp16）

演练用上周六的文件，转写复用第 11 周已有的结果，没有付费请求；决定由代理在审核页上代为提交，所以全部标为演练，不是人工审核。

| 项目 | 结果 |
|---|---|
| 下载 | 1,303,217,330 字节，约 20 秒；SHA-256 与第 11 周来源一致 |
| 从开始到等人 | 约 40 秒（不含转写） |
| 句表 | 462 句，92 句有标记，其中 63 句是两遍转写不一致 |
| 通知 | 5 条都送达：被动通知走 Bark（手机、Mac），「可审」另加邮件 |
| 审核页 | 从另一台 Mac 经 tailnet HTTPS 打开；原声可播放；身份来自 Tailscale |
| 决定 | 两个决定都被接收、核对、应用，页面依次显示三个状态 |
| 英文包 | 标为演练，`humanApproval=false`；发布前检查里只有「人工批准」「可翻译」两项不过，其余哈希绑定 10 项通过 |

同一天的补测（运行报告 `20261125-weekly-auto-paid-transcription`）：

| 项目 | 结果 |
|---|---|
| 付费转写（launchd 环境，经启动器） | 两遍共 213 秒，一次通过；文本那一遍 9 块都没有重试 |
| 预算账本 | 预留 0.86 美元，按用量结算约 0.43 美元（估算单价，未对照账单） |
| 从开始到等人 | 3 分 48 秒（媒体已在本机时；真实下载另加约 20 秒） |
| 句表 | 470 句，94 句有标记；与第 11 周人工整理提示词的转写逐词相似度 0.9915 |
| 触发 | 触发目录里出现新文件，驱动随即被唤起 |
| 配音探针（16 句，Eric 的声音，不属于上面的运行） | 合成约 2.1× 实时（mbp14 约 3×）；驱动内存峰值约 11.5 GiB，可用内存保持在 20 GiB 以上。按这个速度，31 分钟证道每种语言约 13–15 分钟 |

生产机上后续环节要用的工具（从图形会话核对；SSH 会话读不到登录钥匙串，在那里看 Claude CLI 会显示未登录）：Claude CLI 已登录，版本 2.1.292，与[模型栈](sentence-first-model-stack.zh.md)冻结的 2.1.325 不同；Codex CLI 已用 ChatGPT 登录；Firebase CLI 已登录，默认 Node 是 26，另装有 Node 22（第 10 周用 Node 26 部署时进程被杀）；DeepSeek 密钥文件、ADC、Swift 和海报用的字体都在；`.venv-sfa` 没有建。

没有验证的：手机上通知是否真的弹出；真实周六由监控发现新文件；英文表批准之后接到翻译的那一步。

### 做到整轨听审的演练（`rehearsal-20261125-tracks`）

只取前 40 句，三种语言，不发通知；两个 Layer 1 决定和三个听审决定都由代理直接写入并标明是演练，没有人听过。

| 项目 | 结果 |
|---|---|
| 批准之后到三条音轨可审 | 约 12 分半：用词约定 36 秒，翻译 62 秒，审计 21 秒，口播稿（含配音前的口语化）99 秒，配音 157／144／164 秒，合轨各 15 秒 |
| 翻译 | 每种语言 4 片，全部一次通过检查；审计中文、韩语各提 1 条低级别意见，西语 0 条 |
| 配音前的口语化 | 中文 10 句、韩语 21 句、西语 13 句被采纳 |
| 同步 | 首次合成就过闸门：最大落后中文 1.4 秒、韩语 3.0 秒、西语 3.4 秒；没有触发重配 |
| 配音速度 | 合成 1.43–1.56× 实时，比 16 句探针的 2.1× 慢（真实句子更长），也比 mbp14 的约 3× 慢 |
| 整轨听审页 | 从另一台 Mac 经 tailnet 打开：40 句，整轨和逐句音频可播放，视频预览在，非媒体文件拿不到 |
| 听审结论文件 | `verdict` 为 `rehearsal`，不能用于发布 |

### 整篇长度的演练（`rehearsal-20261125-full`）

同一篇证道的全部 470 句（35 分 39 秒），三种语言，不发通知；所有决定由代理写入并标明是演练，没有人听过。完整复盘在运行报告 `docs/reports/runs/20261125-weekly-auto-full/RETROSPECTIVE.md`（随它的报告 PR 进仓库）。

| 项目 | 结果 |
|---|---|
| 英文表批准到中文整轨可审 | 47 分钟：用词约定 103 秒，翻译 388 秒，审计 64 秒，口播稿（含配音前口语化）299 秒，配音 1,695 秒，合轨 227 秒 |
| 韩语、西语整轨可审 | 批准后 1 小时 25 分、1 小时 57 分（其中含中文那条 5 分钟的改句重配和一次驱动重启）；不被打断约 1 小时 50 分钟 |
| 配音 | 每种语言 28 到 29 分钟，约 1.2 到 1.4× 实时；全程可用内存不低于 21.6 GiB |
| Opus | 约 20 次调用，最多 6 路并发，没有被限流，翻译 12 片全部一次通过检查 |
| 同步 | 三条都在首次合成后过闸门：最大落后中文 2.7 秒、韩语 7.7 秒、西语 4.7 秒。韩语离 8 秒的上限只差 0.3 秒，有 97 句落后超过 3 秒 |
| 听审退回后的改句重配（中文，3 句） | 从处理决定到第 2 版可审 5 分钟：Opus 14 秒，重配 3 批 108 秒，重新合轨 174 秒；没重配的句子加速结果和上一版相同 |
| 驱动重启 | 韩语配音做到 40 句时重启，从第 41 句接着做 |
| 每次生产占用磁盘 | 约 6.5 GB（每种语言 1.7 GB，来源 1.4 GB） |

这次 Torch 演练从英文表批准到第一条音轨约 45 到 50 分钟，之后每 30 多分钟一条，三条共约两小时。MLX 整期用时需从对应任务的日志核算。

没有验证的：真实（非演练）运行里带已批准英文包的预检（只做过不落盘的开工计划检查）；人在手机上做整轨听审；口语化之后仍然落后、需要精简和整条重配的情况；改句之后同步闸门不过的情况（后两种只在离线测试里走过）。

## 2026-11-26 发布阶段的 Dev 演练（mbp14）

用上周已经人工审核、已在正式站发布过的那一页（`revelation-jesus-will-return-20261122`）的真实运行目录，目标换成 Dev 站点，让驱动的发布阶段从「页面配置」一直做到「发布后确认」打开。授权是用户在会话里给的（只限 Dev），由代理按原话记到发布授权这一步上。

| 项目 | 结果 |
|---|---|
| 页面配置 | 生成的配置和上周手写的那份逐字段相同，只有标题核对那一块的理由措辞不同 |
| 部署前（没有部署） | 发布预检 1 秒，资产 13 秒，声音指纹 3 秒（原声指纹和三个索引的哈希与上周线上的完全相同），取线上现状 104 秒，第一份快照 4 秒 |
| 授权之后 | 第 1 次部署 122 秒，核对线上资产 8 秒，第二份快照加对齐 10 秒，第 2 次部署 114 秒，回读 1 秒，门禁 9 秒；从授权到「发布后确认」打开约 4 分半 |
| 部署次数 | 两次：英文对照和现场对齐都并进了第二次部署 |
| 发布完整性门禁（Dev） | 90 项检查全部通过，包括三种语言的对齐清单、指纹索引和时长偏差 |
| 线上（Dev） | 三语页面、文稿、字幕、release、英文对照、对齐清单返回 200，MP3 支持按范围请求；目录里多了这一页并带对齐能力 |
| 浏览器 | 在桌面浏览器里打开了中文页：标题、系列、经文、标注和正文都在，音频元素指向已发布的 MP3。没有在手机上看，「发布后确认」停在等人 |

没有验证的：正式站点上的部署（同一套工具，站点不同）；生产机 mbp16 上的发布（这次在 mbp14 上跑）；一次失败的部署之后人工核对的过程；发布后的手机确认。演练在 Dev 站点留下了这一页，Dev 目录默认打开的页面变成了它。

### 海报阶段的 Dev 演练（同一天，mbp14）

接着上面那一页，用真实工具跑海报的前半段，只出一张候选：

| 项目 | 结果 |
|---|---|
| 概念草稿和校验 | 33 秒；起草模型在三个概念里选了「白马与骑者」，依据是经文里的原句 |
| 主视觉 | 65 秒，其中第一次生成主体偏低，按构图检查自动重画了一次（共两次图像生成） |
| 合成 | 4 秒，三种语言各一张 1200×1800 的海报和预览，两个二维码解码核对通过 |
| 海报审核步骤 | 已打开，候选的成品图和概念依据都在；没有人批准，没有上传 |
| 上传前的工具链（不部署） | 用真实工具空跑通过：审看标记（记为代理看过，不是人工批准）、三语绑定（Dev 上已有的公告原样带上）、海报快照（7 个文件）、带公告检查的部署前核对；没有部署，快照已删除 |
| 批准后的上传（Dev，用户同意后实跑） | 驱动从批准走到回读一次通过：审看标记 1 秒，取线上现状 91 秒，三语绑定和快照 4 秒，部署 118 秒，回读 2 秒。Dev 上三语海报的字节与本机一致，公告清单从 9 条变成 12 条（其他页面的 9 条原样保留），三份绑定收据可以访问 |

同一天在生产机 mbp16 上用真实工具对 Dev 的这一页跑了海报前半段（不上传）：概念草稿 29 秒，主视觉 39 秒，三语合成 5 秒，二维码核对通过。Codex 用的是 ChatGPT 登录，凭据在 `~/.codex/auth.json` 文件里，不依赖钥匙串，所以后台任务也能读。这张主视觉的构图检查报了「主体偏低」（骑者头部被信息框挡住）：那次检查没有开自动重画，周六的流程遇到这种情况会自动重画一次，审核页上也会标出来。

没有验证的：正式站点上的海报上传；重画和换概念的第二轮；在驱动的后台任务里调用 Codex（同一台机器上从终端调用过）；App 里显示这条公告。Dev 演练的批准是用户在会话里给的，用户只看过中文预览，韩语和西语海报没有人看过，但收据按审核页的规则把三种语言都记成了人工看过：这是演练的记录方式造成的，正式运行里审核人在页面上勾「我看过选中这一张的三种语言」才能批准。

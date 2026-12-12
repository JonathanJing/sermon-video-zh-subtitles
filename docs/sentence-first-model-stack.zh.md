# 逐句优先：模型栈与开工前安装清单

**单讲员 Drive 周更。** 2026-12-19 起，[周更驱动](weekly-auto-production.zh.md)对指定文件夹中新接收的正式证道默认使用 Gemini Transcribe 1 v6（en-US）。每期整段转写一次，保留原生逐词时间。Google 项目授权和预算独立于 OpenAI，缺失或不足时停止派发。2026-12-12 仍按原单期授权执行。下列旧版 Layer 1 模型及其预检不用于 Gemini 任务。后续步骤沿用原审核要求。

本文冻结 2026-11-15 第 10 周生产使用的转录、翻译和 TTS 身份，并列出开工前必须安装或处理的环境项。代码身份见同日锁定标签 `sfa-prod-20261115`；逐条哈希在忽略目录的 `artifacts/sentence-first-agent/20261115-rehearsal/stack-lock.json`。

> **2026-12-08 双遍路线记录。** 旧运行保持冻结身份。OpenAI 已宣布 `gpt-4o-transcribe`、`gpt-4o-mini-transcribe` 和 `whisper-1` 弃用，2027-02-26 停服。该路线的英文文本只用 `gpt-transcribe`（`response_format=json`、`languages=["en"]`，每 240 s 在最近词界切块），词时间由本地 Cohere Transcribe 2 识别与强制对齐给出，不再付费跑 `whisper-1`。流程见[三层解耦](layer1-three-layer-decoupling.zh.md#每周自动流程以-gpt-transcribe-文本为底2026-12-08dev-l1-005006007)。下表与下面的脚本哈希、可用性核对是 2026-11-15 的冻结记录，按原样保留。

冻结的是**模型、CLI、镜像、参数和脚本**，不是某一期的标题、经文、讲员或 run 名。每周按来源更新这些内容字段，不另换模型栈；要换栈就新建一份锁定并在 `run.md` 记明。

## L3 本机配音（2026-12-08 起的新任务）

默认运行时是 `~/tts-runtime/mlx/venv/bin/python`，使用 mlx-audio 0.6.10 和 mlx 0.32.5；运行时和三位讲员的 8bit 权重用 `tools/ops/bootstrap_mlx_tts.py` 一次准备好（`--check` 只校验，`--from-host` 从已有转换的 Mac 拷）。周六自动周更默认把这步放到渲染机（`local.json` 的 `ttsHost`），见[周六自动开工](weekly-auto-production.zh.md#l3-在渲染机上跑默认-mbp14)。每位讲员的原始权重由[讲员 Registry](../config/speaker-voice-registry.json)登记，转换后的完整 SHA-256 由 [`tts_identity.py`](../experiments/sentence-first-agent/tts_identity.py) 的 `MLX_8BIT_SHA256` 按原始 SHA-256 查询。目录名使用原始哈希前缀，加载时用 `--expect-model-sha256` 核对转换后的 `model.safetensors`。

| 讲员键 | 原权重前缀 | MLX 8bit 权重前缀 |
|---|---|---|
| `eric_pilot` | `75d28ce6` | `a5dc8be7` |
| `steve_bang_lee` | `b480bc6a` | `9bb89a3f` |
| `john_thomas` | `3f722b17` | `b68223ca` |

单路逐句流式写入，间隔 1.0 秒，基础种子 7。可用内存至少 8 GiB 才加载模型，低于 3 GiB 在下一句前停止。`tts/tts-mlx-manifest.json` v2 按讲员和句子保存权重、渲染参数与原始音频身份。听审退回时用 `--repair-round r1` 标识第一轮，同轮重试复用种子，新一轮派生新种子。替换前保留原音频。操作命令见[逐句生产手册](../experiments/sentence-first-agent/AGENTS.md)第 6、9 步。

已有 Torch 任务沿用原始权重，MPS/float32、batch 8、15 GiB 起跑、低于 6 GiB 停止。`repair_sentence.py --backend torch` 按 `tts-batches.jsonl` 重配原窗口。新任务如需使用这条路径，在开工前把 `local.json` 的 `ttsBackend` 设为 `torch`。

## 2026-11-15 冻结表

| 层 | 身份 | 冻结值 | 关键参数 |
|---|---|---|---|
| L1 英文转录 | OpenAI API（`--environment prod`） | `whisper-1` 提供词级时间；`gpt-4o-transcribe` 提供文本 | whisper-1：`verbose_json`，`timestamp_granularities=["word","segment"]`，`language=en`；gpt-4o-transcribe：`response_format=text`，每 240 s 在最近词界切块，单块上限 1400 s |
| L2 逐句翻译 | Claude Code CLI | 2.1.325；`--model opus` → `claude-opus-5-5` | 每语 4 片、4 并发；`--permission-mode acceptEdits`；合并后另一 Opus 子代理只读审计 |
| L3 Spark TTS（回退） | Qwen3-TTS 12Hz 1.7B Base | Registry revision `fd4b254…`；镜像 `nvcr.io/nvidia/pytorch:26.06-py3` | batch 8、seed 7、`--steps tts`；ASR 已退役；独占会话最低 96 GiB |

## L1 OpenAI 转录

- 启动器：`tools/ops/run_with_openai_environment.py --environment prod -- <command>`；凭据文件 `.env.openai`（权限 600）。正式内容用 `prod`，实验和测试用 `dev`，两套都在同一文件里。
- 模型可用性：2026-11-14 在 prod 项目用 models 列表核对，`whisper-1`、`gpt-4o-transcribe`、`gpt-4o-mini-transcribe` 均可见；本轮没有发起付费转写。
- 2026-11-25 起这些脚本在仓库里：`experiments/sentence-first-agent/l1_transcribe.py`、`l1_anchor.py`、`l1_review_rows.py`、`l1_english_source.py`，本期内容通过参数和提示词文件传入；用第 11 周的转写和修订重跑 `l1_anchor.py`，得到的锚点清单与当时逐字节一致。下面是 2026-11-15 冻结时各期运行目录里的版本。
- 脚本（`20261108-sermon-source/layer1/`）：
  - `transcribe_openai.py` — `76cf462d…`，whisper-1 词级时间；
  - `transcribe_second_pass.py` — `d7abd45e…`，gpt-4o-transcribe 分块文本，检查每块尾部是否落在词界；
  - `build_anchor_manifest.py` — `43c182e6…`，按词序对齐两路，生成 `sermon-sentence-anchor-manifest-v2`；
  - `build_english_source.py` — `63529cb7…`，绑定窗口、媒体哈希、审批收据和模型身份。
- 提示词是**本期内容**：标题、经文、讲员、已核实人名写入 `PROMPT`，不能沿用上一期；`words.json`/`TOTAL` 也按本期媒体更新。
- 英文表仍要人审：转录模型身份只证明文本来源，不代替人工批准。

## L2 Opus 翻译

- CLI：`/opt/homebrew/bin/claude`，版本 `2.1.325`（npm `@anthropic-ai/claude-code@2.1.325`）；`claude auth status` 显示 `loggedIn: true`、`authMethod: claude.ai`，登录有效期到 2026-12-12；过期后重新 `claude auth login`。
- 模型：`--model opus` 解析为 `claude-opus-5-5`（由 `--output-format json` 的 `modelUsage` 确认）。
- 调用：`claude -p <prompt> --model opus --permission-mode acceptEdits`；每语 4 片、4 并发，单片超时 3600 s。
- 脚本：`dispatch_translation.py` — `64ee82a2…`（提示词与三语术语/语气约定）；`dispatch_audit.py` — `aa1c8b3f…`（只读保真审计）；`translate_parts.py` — `4bca6800…`（切分与合并）。
- 审计：主代理先把 `translations.jsonl` 复制成 `audit/translations.audit.jsonl` 并记哈希，审计子代理只读该副本、只写 `audit/audit-<locale>.jsonl`；改哪些句子由主代理决定。
- 冒烟（2026-11-14）：两句英文，输出两行合法 JSON，`done 2`，9.8 s，`claude-opus-5-5`，费用 $0.1485（含 15.7k cache creation）。整期 460 句的三语翻译本轮没有执行。
- 派发脚本里的 week-9 run 名是本期占位，今晚改成 `20261115-*`；提示词、模型和参数不变。

- 2026-11-25 起派发脚本在仓库里：`experiments/sentence-first-agent/opus_tasks.py`（`brief`／`translate`／`audit`／`rewrite`／`repair`），CLI 调用方式不变。同步改写也用同一个栈（用户决定：先 Opus 口语化，不够再 Opus 精简，不用 DeepSeek）。生产机 mbp16 上的 CLI 版本是 2.1.292，与上面冻结的 2.1.325 不同。

## L3 Spark TTS

- 模型：`Qwen/Qwen3-TTS-12Hz-1.7B-Base`，revision `fd4b254389122332181a7c3db7f27e918eec64e3`；Registry `config/speaker-voice-registry.json`（sha256 `8553d2a9…`）。
- 镜像：`nvcr.io/nvidia/pytorch:26.06-py3`，镜像 ID `sha256:9629b436…`；voice packages 在 Spark 固定路径。
- 讲员 checkpoint（路径见 runbook §6；Eric/Steve 已在 2026-11-14 重算哈希并与 Registry 一致，John 为 root 所有、只沿用 Registry 值）：
  - `eric_pilot` — `75d28ce6…`；
  - `steve_bang_lee` — `b480bc6a…`；
  - `john_thomas` — `3f722b17…`（Registry 记录）。
- 脚本：`spark_run.sh` — `4a73e62d…`；`tts_sentences.py` — `f22afce3…`；`tts_pool.py` — `559de1c6…`；`asr_check.py` — `a1a8e011…`；`spark_queue.py` — `266f2368…`；`spark_session_job.py` — `41e167f7…`。
- 并发：`spark_queue.py` 逐语言串行，每个语言任务通过 `spark_session_job.py` 登记；独占会话一次只接一个运行中的任务。单讲员（默认 `--pool-replicas 0`）一个任务只起一个 `tts_sentences.py` 模型进程，batch 8 按批串行；双讲员加 `--pool-replicas 8` 时一个 `tts-pool` 任务起 8 个 worker（4+4，每 worker 独立模型与 batch 8），这 8 路才并发。8 副本已把 GPU 用满，不要为“并行”再开第二个会话或第二条队列。
- 参数：整期 batch 8、seed 7、`--steps tts`；不拉伸、不变速；改批量要先问用户。
- 冒烟（2026-11-14）：Eric、3 句、batch 1；3 个 0.96 s / 24 kHz wav，`MemAvailable` 111.5→111.6 GiB，`cudaReservedBytes` 峰值 4032 MiB，合并 26.9 s、maxLag 0.82 s。batch 8 的整期速度沿用 2026-10-23 的 2.68× 证据，本轮没有再跑整期。
- 会话：`spark-38f8`；`begin` 按本线预算给到 96 GiB（8 副本池的 24+9×8；单讲员 `--steps tts` 自身准入是 24+9×1=33 GiB）。`begin` 前后按 runbook §0.5/§1 处理未登记容器与 `failed` 单元。

## 开工前安装与处理清单

| 项 | 状态 | 操作 |
|---|---|---|
| `firebase` CLI | 已装 15.29.0 | `npm i -g firebase-tools@15.29.0`；`firebase login:list` 必须已登录；`publish` 走 `firebase deploy` |
| Claude Code CLI | 已装 2.1.325 | `npm i -g @anthropic-ai/claude-code@2.1.325`；`claude auth login`；`claude auth status` 为 `loggedIn: true` |
| OpenAI 凭据 | 已配置 | `.env.openai` 权限 600；正式内容用 `--environment prod`；先用 models 列表确认 `gpt-transcribe`（还跑 timing 遍时加 `whisper-1`） |
| Synology 点目录 | 已补 | `firebase/dev/public/.well-known/apple-app-site-association` 与 `firebase/production-overlay/public/.well-known/apple-app-site-association` 缺失时从锁定 checkout 复制；Synology 不落点目录 |
| Spark `h3image` | 已停 | `bash ~/h3image/web/deploy/spark-h3.sh --stop`；`systemctl --user stop h3-image-studio.service`；生产后再启 |
| 停服务后的 `failed` 单元 | 有流程 | `systemctl --user reset-failed spark-api.service llama-server.service` → `reconcile` → `resume-begin`；不要新开 session |
| 裁切边距 | 有流程 | 单元 0 从 0.0 开始时 `--margin-before 0 --margin-after 8` |
| 发布门禁顺序 | 有约束 | 本页 stage2 部署后立刻跑 `sfa_publish_gate --require-guide --require-alignment`；此时本页应已是目录 `defaultPageId` |
| Bark 推送 | 未配置 | 钥匙串服务 `org.sermonvideo.production-progress` 不存在；`notify` 只做 plan，不阻断生产 |

## 验证命令

```bash
claude --version && claude auth status
firebase --version && firebase login:list
tools/ops/run_with_openai_environment.py --environment prod --check
# 模型可见性（免费，不转写）：
tools/ops/run_with_openai_environment.py --environment prod -- .venv/bin/python -c \
  "import openai; ids=[m.id for m in openai.OpenAI().models.list()]; print([i for i in ids if 'whisper' in i or 'transcribe' in i])"
ssh achillesjing@192.168.1.152 'sha256sum ~/dgx-spark-benchmark/results/sermon-voice-poc-20260905/checkpoints/checkpoint-epoch-0/model.safetensors'
```

## 边界

- 2026-11-14 验证的是：OpenAI 模型可见性、Opus 两句翻译与文件写入、Spark 三句 TTS 与合并；**未执行**整期转录、三语整期翻译、batch 8 整期 TTS、页面发布。它们仍按 runbook 在今晚执行并各自留证据。
- 机器复核不是人审：英文表、三语译文、每条整轨和每次部署仍由用户本人批准。
- 改变模型、CLI 版本、镜像、batch/seed 或任何脚本哈希，都要新建 stack lock；不要就地改这份记录。

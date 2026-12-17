# 周更运行配置：并发、请求上限与预算预留

本页是正式周更和周六片段彩排的默认运行配置（2026-10-13 起）。数值来自两次真实运行的账本：

- 2026-10-11 周更全篇：461 句，三语。
- 2026-10-12/13 片段端到端：16 句，三语，dev API，账本在 `artifacts/clip-test-20261012`。

[本地生产手册](codex-local-production-runbook.zh.md)按本页配置开工。需要偏离时记录理由。已冻结的运行保留原配置。

**单讲员 Drive 周更的 Layer 1 预算。** 2026-12-19 起，[周更驱动](weekly-auto-production.zh.md)对指定文件夹中新接收的正式证道默认使用 Gemini Transcribe 1 v6（en-US）。生产机的持续授权限同一 Google 项目，直至取消。每期整段请求一次，单次上限 **3.2768 美元**，项目每周上限 **4.153215 美元**。账本按实际派发时间所在的洛杉矶 ISO 周累计项目用量。每次派发前必须有足够余额预留单次上限。

2026-12-12 的原单期授权不变。该周已结算的 0.876415 美元只计入该周。授权缺失、余额不足或存在未决请求时停止派发，保留原账本和缓存，不切换模型。下列分块 ASR 并发、机器裁判并发及 OpenAI 预算不适用于 Gemini 路线。

## 结论先行

1. **瓶颈不在并发。** 10-11 周 12.5 小时里纯计算约 1.5 小时，其余是返工和等人（见[复盘](reports/20261011-weekly-release-resi-54475d42-retrospective.zh.md)）。片段测试同样如此：中途卡住的几次都来自预算预留用完、开工条件缺失和质检代码变更。并发再调高，节省的时间也只是分钟级。
2. **预算预留按最坏情况计，约为实际花费的 8 倍。** 每次请求都按请求上限预留，用掉的部分不退。上限给得不够，就会中途 `budget_exhausted` 或 `source_budget_exhausted`。片段测试因此停了三次：中文 Layer 2、西语校准、中英音频质检。
3. **Layer 2 的输出上限可以从 4096 降到 2048。** 实测 329 次 Sol 调用（10-11 周 220 次，片段 109 次），最大输出 623 tokens，p99 为 471。降到 2048 后，每次预留从约 0.058–0.063 美元降到约 0.038–0.043 美元，仍有 3 倍以上余量。超出上限的回复因 `finish_reason` 不是 `stop` 而判为不完整，该组按失败处理并走修复，不会放过截断的译文。

## 并发设置

统一 Source 的 Layer 1（2026-10-22 起，v4 配置默认）：ASR 每 180 秒块一个 worker（上限 16；播客实测 14 块 14 s），英文机器裁判 8 并发、每批 6 句（播客实测吞吐 2.2 s/次）。这些是 `sermon-unified-source-preparation-v4` 的默认值，见[统一 CLI 的正式 Source 候选准备](unified-source-preparation.zh.md#新运行默认v4-配置2026-10-22-起)。

| 环节 | 设置 | 说明 |
|---|---|---|
| Layer 2 翻译与复核（按冻结后端：DeepSeek／OpenAI／Claude CLI） | execution-v3 及以上（含 v6 缓存续跑、v7 部分恢复）`layer2AutoRepair`：`groupWorkers: 8`；`maxActiveLocales`：正式周更 3，10 美元以内的 dev 测试 1 | 共享 job-root 的 API 槽位上限 24（[controller 合同](canonical-layer2-controller.zh.md#并发上限)）。三语同开时，三份预留同时占用预算 |
| 文本质检与校准（OpenAI API） | `run_machine_qc_clip_test.py --workers 8`；预算账本 `maxConcurrent` 16 | 只在 Mac 上调 API，不占 Spark，可以与另一语言的 Spark 环节重叠 |
| 配音渲染（Spark） | `--spark-production`：8 个常驻副本、每批 8 句、CUDA/BF16/SDPA | 全篇约 6–8 分钟／语言 |
| 静音压缩（Spark CPU） | 单任务 | 约 15 秒／片段 |
| Spark 整体 | 独占会话内同一时间只有一个 GPU 任务 | 三种语言的渲染依次进行 |

> 2026-10-28 起音频机器听审链（ASR 初筛、二级 ASR、机器试听豁免）已退役，上表只列当前环节；历史测量里的初筛和音频质检数字保留在 [2026-10-13 实测](#2026-10-13-实测16-句片段三语同时跑374-代码) 一节，作为旧链路记录。音频发布门禁只有人工整轨 1× 听审（含视频同步核对）；确定性音频 QC（时长／静音／削波）只是预检。

### 编排

1. 三语 Layer 2 同时开（正式周更）。
2. 每种语言的候选一出来，就在 Mac 上跑该语言的文本质检，不必等其他语言。
3. Spark 按语言依次做渲染 → 压缩 → 打包；确定性音频 QC（时长／静音／削波）只作预检，音频发布前唯一门禁是人工整轨 1× 听审。
4. 文本质检走自身已绑定的评判入口；Layer 2 按冻结后端调用 API 或 Claude CLI，都不占 Spark GPU，可以与另一语言的 Spark 环节重叠。

这样能省掉三语文本质检的串行时间，全篇约 10–20 分钟，但前提是所有开着的预算加起来仍在批准范围内。

## 2026-10-13 实测（16 句片段，三语同时跑，#374 代码）

> 本节是机器听审链退役（2026-10-28）前的旧链路实测；表中的初筛、音频质检与 31 分钟放行时间是历史记录，不再指导当前编排。当前音频侧只有确定性预检与人工整轨 1× 听审。

| 环节 | 用时 |
|---|---|
| Layer 2 三语一次运行（maxActiveLocales 3、groupWorkers 8、输出 2048） | 67 秒，96 次调用，实际 0.65 美元（预留 3.61） |
| 文本质检＋校准，三语同时 | 142–165 秒 |
| Spark 每种语言：渲染 86 秒、压缩 16 秒、初筛 36–41 秒、打包 3–4 秒 | 约 2.4 分钟 |
| 音频质检（分开预算根，含重复的文本评判） | 338–451 秒 |
| 三语全部拿到放行证明 | 约 31 分钟；共用预算根后预计约 18 分钟 |
| Layer 4 准备、发布到 Dev、回读、冒烟 | 约 4.5 分钟，另因 CDN 传播两次停下（已由 PR #379 改为限时等待） |

当时音频质检用 `--workers 4`、`--max-api-calls 150`，并与该语言的文本质检共用同一个预算授权（同一 `budgetRoot`）；换新的预算根会把文本校准的评判全部重买一遍，每种语言多花约 0.3–0.38 美元、多 3.5–5 分钟（校准预取 211–288 秒，共用时 0.8 秒）。这是旧链路记录；当前音频链不再派发这些 API 调用。

## 预算预留怎么定

规则：**已结算花费 + 当前所有开着的预算上限 ≤ 批准总额**。上限按下表"预留"列设定，再留 20–30% 余量；一个预算结束后，只计它的实际结算。测试预算很小时，把花钱的环节一个接一个跑，每次只开一个预算。

历史 Layer 2 运行每次按实际输入的保守字节界与输出上限预留，约 0.038 美元（片段）／0.043 美元（全篇）；下表的调用、预留及实际列都是该次历史数据。当前规划准入还须按冻结后端覆盖完整 requestLimits 输入上界（16,384 输入＋2,048 输出）：默认 DeepSeek 每次约 0.00737 美元，16 组翻译＋复核共 32 次约每语 0.236 美元，详见下方 DeepSeek 表。Sol 显式回退的冻结费率为每次 0.06144 美元、32 次每语 1.96608 美元；新片段 profile cap 仍为每语 2.00 美元。此数值是初始轮次保守上界，不是实测或账单，也不保证额外修复有足够预算。质检历史每次约 0.011–0.0125 美元。

| 环节（每种语言） | 历史片段 16 句：调用 / 预留 / 实际 | 历史全篇 461 句：调用 / 预留 / 实际 | 当前新计划上限 |
|---|---|---|---|
| Layer 2（翻译＋复核，一次修订） | 约 32 / 1.2 / 0.22 美元 | 约 75 / 3.2 / 0.6 美元（10-11 周三语 220 次，实际 1.73 美元） | 新片段 2.00（初始 16 组）；全篇 5（不足时拒绝） |
| 文本质检＋校准（历史列含当时的音频质检） | 约 210＋20–50 / 2.6 / 0.35–0.45 美元 | 约 1,450＋音频专有调用 / 约 20 / 约 2.5–3 美元 | 片段 3.5＋旧 ASR 预留 2.025；全篇 30＋旧 ASR 20.25（规划器现行；二级 ASR 已退役，待配置清理） |

片段彩排三语一轮历史实际约 2 美元（2026-10-13 分开预算根时为 2.69，均含当时已退役的音频质检）。当前规划器仍按旧配置预留二级 ASR：Layer 2 三语初始 cap 合计 6.00 美元，每语 QC 连二级 ASR cap 为 5.525 美元，三语为 16.575 美元，全部阶段同时批准共 22.575 美元，超过 10 美元。`config/weekly-run-profile.json` 与 `scripts/plan_run_budgets.py` 尚未清理 `secondaryAsr` 键；清理后每语文本侧为片段 3.5 美元、全篇 30 美元，三语片段合计 10.50 美元。显式总额与开工门会拒绝不合适的并行组合；选阶段后仍须在后续余额不足时停止或取得新批准，不能保证 10 美元内所有阶段必完成，也不自动提高已有授权。

### DeepSeek Flash 后端的 Layer 2（默认）

Layer 2 政策冻结为 `deepseek_flash` 时（[运行时模型政策](production-model-runtime-policy.zh.md)），初译 `deepseek-flash` low、复核 `high`，走 `DEEPSEEK_API_KEY` 的官方 API。账本按 peak 列价最坏情况预留：16,384 输入 × 0.30 美元／百万 + 2,048 输出 × 1.20 美元／百万 ≈ 每次 0.00737 美元。

| 规模 | 每语言首轮上界 | 说明 |
|---|---|---|
| 片段 | 16 组 × 2 次 ≈ 0.236 美元 | 仍受 `capUsdPerLocale.clip = 2.00` 约束 |
| 全篇 | 按实际组数 × 2 次 | 仍受 `capUsdPerLocale.week = 5.00` 约束 |

DeepSeek 的金额是真实 API 规划上界，`countsTowardTotal: true`，不像 Claude 订阅那样记为列价等价。

### Claude CLI（Opus 5.5）后端的 Layer 2

Layer 2 政策冻结为 `claude_cli_opus` 时（[运行时模型政策](production-model-runtime-policy.zh.md)），走订阅额度。账本仍按 Claude 列价最坏情况逐次预留，每次约 0.172 美元等价（16,384 输入 × 8 美元／百万 + 2,048 输出 × 20 美元／百万）。

| 规模 | 列价等价上限（每语言） | 首轮 |
|---|---|---|
| 片段 | 8 美元等价 | 16 组 × 2 次约 5.5 美元等价 |
| 全篇 | 200 美元等价 | — |

这个上限限制用量，不是花费：规划器把该阶段记为 `countsTowardTotal: false`，不计入批准的美元总额。profile 因此升为 `sermon-weekly-run-profile-v3`，旧计划保留原 profile 哈希。

## 开工条件（片段测试中实际卡住过）

- **开工前跑一次检查。** 用 `scripts/check_run_start.py`（PR #382）一次查完代码与质检实现哈希、凭据启动器、预算计划、Spark 主机和已部署代码、输出目录、测试页 ID；预算文件用 `scripts/plan_run_budgets.py` 按 `config/weekly-run-profile.json` 生成，不再手写。
- **只有 GPU 环节占用 Spark 会话**（PR #380 合并后）：Layer 2、文本质检等只调 API 的环节不检查会话、不建 job hold，Spark 服务照常运行；渲染前才 `spark_exclusive_session.py begin`，用完 `finish`。合并前的代码里 Layer 2 仍要求会话（`spark_exclusive_session_required`）。
- **GPU 环节的会话出状况时**（job 异常退出后变成 `reconcile_required`）：先确认派发进程已退出、账本里没有 intent 状态的请求，再 `reconcile --job-id … --confirm-dispatcher-terminal`，最后 `resume-begin`。
- **QC 换预算根时复用已付回复**（PR #381 合并后）：新授权明确批准 `reuseBudgetRoots`，只复用完整身份匹配、已返回的直接付费响应；复用未命中时拒绝新增付费。
- **Layer 2 跨顶层运行复用**：execution v6 的 `priorSuccessRoots` 与 budget authorization v4 的逐语言 `reuseBudgetRoots` 必须同时批准。需要零成本重放时设置 `cacheRequired=true`；任何 payload、runtime、实现、成功收据或直接付费账本证明不匹配都会在新请求前停止。规划器仍按完整首轮最坏情况签发上限，不把预计命中当作降低预算依据。
- **开跑前冻结代码。** 文本质检、校准和读法规则都在机器质检实现哈希里。运行中途改代码，已签发的文本放行证明就作废，所有语言都要重签。片段测试第二轮因此多花约 2.5 美元。
- **质检规则改变后，用新的 state 目录。** 修复账本会拒绝原样重筛已失败的候选（`blocked_prior_failure`），旧 state 留作证据。
- **同一候选不要反复重跑质检直到通过。** 质检失败的组，开新修订（Layer 2 重新翻译）后再质检。

## Layer 2 本地开销与恢复并行：真实运行怎么验收（2026-10-20 改动）

10-18 周末（来源 15030286）的账本显示，缓存命中多的 Layer 2 运行，墙钟大部分花在本地复核上，不是 API，也不是 Python 本身慢：worker 在每次缓存命中前后都把执行配置、代码身份和输入完整重验一遍，每组约 12 次、每次约 0.6 秒。全新调用多的运行则卡在并行度上：v6/v7 恢复跑按 `groupWorkers: 1` 一次只跑一组。改动如下：

| PR | 改了什么 | 影响谁 |
|---|---|---|
| #1150、#1161 | 绑定复核按文件 stat 备忘，文件没变就不重算快照、代码身份和 package view（[stat 备忘](canonical-layer2-controller.zh.md#worker-绑定复核的-stat-备忘)） | 所有 canonical Layer 2 worker |
| #1164 | 缓存命中不再前后复核；完整复核只在准入、每次付费派发前和结束时做，结束时在候选写盘后再核对配置和代码身份（[缓存命中不逐次复核绑定](canonical-layer2-controller.zh.md#缓存命中不逐次复核绑定)） | 同上 |
| #1174 | span 的 UTC 与 monotonic 读数配对、允许匀速漂移，高负载下不再误报 `utc_clock_discontinuity_between_spans`（[日志合同](workflow-accounting-log-contract.zh.md)） | 所有记账与周投影 |
| #1193 | v7 部分恢复允许多组并行；v6/v7 恢复跑按本页[并发设置](#并发设置)用 `groupWorkers: 8` | v6 缓存续跑、v7 部分恢复 |
| #1144 | 单独 codex-cli 路径的请求身份不再每次哈希 250 MB 的 CLI 二进制 | 只有 standalone codex-cli runner，不含 controller |

这些改动改变代码身份：**只有新准入的 job 用新代码**。已有 job 保留冻结的 `--expected-code`，在新代码上恢复会照旧报 `worker_configuration_or_code_changed`，这是预期行为，不是故障。目前的证据只有单元测试和缓存回放（[#1163 回放](reports/runs/20261019-layer2-cache-hit-end-binding-replay/INDEX.md)：24 个缓存命中组约 85 秒降到约 2 秒；[#1194 回放](reports/runs/20261020-layer2-parallel-v7-recovery/INDEX.md)）；真实周跑尚未验证，报告里不能写成已验证。

### 基线（10-18 周末，旧代码）

| 运行 | 形态 | 墙钟 | 组数 | 同时在跑的组 | API 调用（中位数） | 缓存回放中位数 | 每组本地秒 |
|---|---|---|---|---|---|---|---|
| `text-zh-c2`（v7） | 几乎全是缓存命中 | 99.9 分钟 | 804 | 1 | 10（12.4 秒） | 1.31 秒 | 7.28 |
| `text-zh-f1`（v3，16 路） | 一半新调用、一半命中 | 30.4 分钟 | 804 | 16 | 814（24.5 秒） | 11.22 秒 | 11.19 |
| `text-ko-r3`（v6） | 全部新调用，串行 | 110.1 分钟 | 403 | 1 | 804（7.4 秒） | — | 0.68 |

账本在 `artifacts/weekend-live/layer2-15030286-20261017/<run>/<locale>/accounting/`。c2 的周投影里 `leafElapsedByExecutor.deterministic_program` 为 5,858 秒，`production_model` 只有 133 秒。

### 预期与判定

| 看什么 | 旧值 | 新代码预期 | 不达预期时先查 |
|---|---|---|---|
| 缓存命中组的每组本地秒 | 7.28（c2，串行） | 低于 1 秒 | 这个 job 是否用新代码准入（见下） |
| 16 路时缓存回放中位数 | 11.22 秒（f1） | 低于 1 秒 | 同上；机器负载 |
| v6/v7 恢复跑同时在跑的组 | 1 | 8 | 执行配置里的 `layer2AutoRepair.groupWorkers` |
| v6 全新调用恢复跑墙钟 | 110.1 分钟（ko-r3） | 约 15–20 分钟（按 8 路估算） | 同上；API 槽位 24 是否被别的 locale 占满 |
| 周投影诊断 | 高负载下出现 `utc_clock_discontinuity_between_spans` | 不出现 | 账本是否来自新代码；是否真的有墙钟跳变 |
| 周投影 `deterministic_program` 与 `production_model` 之比 | c2 约 44:1 | 大幅下降 | 同第一行 |

预期值来自回放和估算，不是实测；以实测为准，偏离时如实记录。另有两条行为变化要认得：缓存命中期间配置、代码或输入被改，不再立刻失败，而是跑到结束时报 `worker_configuration_or_code_changed_during_models` 且不保存候选；之后的付费调用仍会在派发前被拒。

### 怎么量

确认这次 job 用的是新代码：运行报告记录的提交须包含 #1164 与 #1193 的合并提交。

```bash
git merge-base --is-ancestor 2a04804a <运行时的提交> && git merge-base --is-ancestor bb0a52b4 <运行时的提交> && echo new-code
```

账本完整性与错误。退出码 2 表示账本里有失败或未结束的尝试（重试很常见）；先用 `--level WARNING` 看是哪次 `runId`，下面的耗时只拿成功完成的那次比较：

```bash
.venv/bin/python tools/ops/run.py observability.logs <lane 输出目录>/accounting --json --check
```

周投影的诊断与按执行者分的耗时，看 `report.json` 里 `runs[].diagnostics` 与 `runs[].leafElapsedByExecutor`：

```bash
.venv/bin/python tools/ops/weekly_pipeline_report.py --accounting-dir <lane 输出目录>/accounting --out-dir <临时目录>
```

每组耗时（只读 `stage-attempts.csv`，与上面基线同一口径；第二个参数可选，只统计该 `runId`，不给则统计账本里的全部尝试）：

```bash
python3 - <lane 输出目录>/accounting [runId] <<'PY'
import csv, re, statistics, sys
from datetime import datetime
from pathlib import Path
run = sys.argv[2] if len(sys.argv) > 2 else None
rows = [r for r in csv.DictReader(open(Path(sys.argv[1]) / "stage-attempts.csv", encoding="utf-8-sig"))
        if r["finishedAt"] and run in (None, r["runId"])]
if not rows:
    sys.exit("no finished stages" + (f" for runId {run}" if run else ""))
ts = lambda s: datetime.fromisoformat(s).timestamp()
groups = [r for r in rows if re.match(r"layer2\.group\.", r["stage"])]
leaf = [r for r in rows if re.match(r"layer2\.(prepare|translator|draft_validation|reviewer|review_validation)\.", r["stage"])]
api = [float(r["elapsedSeconds"]) for r in leaf if r["billing"] == "api"]
local = sum(float(r["elapsedSeconds"]) for r in leaf if r["billing"] != "api")
hits = sorted(float(r["elapsedSeconds"]) for r in leaf if r["cacheHit"] == "True")
events = sorted([(ts(r["startedAt"]), 1) for r in groups] + [(ts(r["finishedAt"]), -1) for r in groups])
inflight = peak = 0
for _, step in events:
    inflight += step; peak = max(peak, inflight)
wall = max(ts(r["finishedAt"]) for r in rows) - min(ts(r["startedAt"]) for r in rows)
print(f"wall {wall / 60:.1f} min | groups {len(groups)} | max groups in flight {peak}")
print(f"API calls {len(api)} | median {statistics.median(api) if api else 0:.1f} s")
print(f"cache-hit replays {len(hits)} | median {statistics.median(hits) if hits else 0:.2f} s")
print(f"local (non-API) seconds per group {local / max(len(groups), 1):.2f}")
PY
```

每个 locale 的 lane 各量一次。结果连同机器负载（`sysctl -n vm.loadavg`）写进该次[运行报告](test-run-retrospective.zh.md)，与上面的基线表并列，并标明哪些是实测、哪些仍是回放或估算。

## 不在本页范围

模型、reasoning 档位、审核链路以[运行时模型政策](production-model-runtime-policy.zh.md)为准；预算批准流程以[预算与迁移](canonical-layer2-budget-and-migration.zh.md)为准。本页只给数值和编排建议，不构成新的预算或支出授权。

## 规划器 v3 的可执行边界（#382）

本页的原始测量来自 #376 的运行配置文档；#382 将其作为机器配置的所属文档纳入。历史 75 次调用／语言不是当前逐句分组的容量保证。新周更授权使用 `sermon-canonical-layer2-budget-authorization-v3`／批准 v2，`ledgerScope=locale`，每语使用 8 MiB 账本；每语请求维度为 4,000，输入／输出维度按同一容量设置。金额仍保留用户给定的 5 美元建议，工具不擅自提高它：若实际执行配置的分组数连首次完整翻译＋复核轮次的五维保守预留都超过此金额，规划在写任何授权前拒绝，需操作者提供另行明确批准的 profile 和总额。请求额度够不等于美元额度够，也不承诺所有修复都完成。

新 QC 授权 v4／context v3 绑定一语的来源包、anchor、语言政策、环境、完整 OpenAI 路由（project ID、credential alias 及 configured-runtime 身份）、实际凭据的非秘密 SHA-256 指纹、当前质检实现哈希及来源哈希运行身份。`--qc-inputs` 指向 `sermon-machine-qc-inputs-v3` JSON（字段 `environment`、`openaiRoute`、`credentialSha256`、`source`、`anchor`、`policies`；`openaiRoute` 使用显式 launcher 的非秘密 `sermon-openai-runtime-route-v1` 五字段路由）；路径相对此 JSON，实际消费者从解析后的输入重算身份。文本和音频 QC 使用同一语言、同一根；不能用一语授权启动默认三语，也不能把它用于其他来源。

2026-10-28 前，QC 上限还计入二级 `gpt-transcribe` 的保守预留：按已冻结的 transcription-request-v1 最多 180 秒／请求、每分钟 4,500 microusd 整分钟预留，片段 150 次另计 2.025 美元，周更 1,500 次另计 20.25 美元。二级 ASR 随机器听审链退役后，新运行不再派发，这项支出不再发生；预算文件里的历史预留键保留原值，不代表当前链的需求。当时这些预留与评判请求共用该语言的持久硬金额／请求／时限账本；不把进程内调用计数当总费用上限，也不把预留当实际账单。实际所有新 paid 请求均受合计 cap 约束。

`plan.json` v3 只给已选阶段签发授权。若全部阶段的 cap 加既有花费不适合总额，工具只给出串行建议，不写文件；显式 `--stage qc.ko` 或 `--stage layer2` 选择当前阶段。前一阶段有在途或未知结果时先对账，不把未知预留当结算释放；后续阶段需按实际剩余额度另行规划与批准。此工具不撤销旧授权，也不代替操作者关闭先前阶段或批准额外花费。

开工检查必须得到完整预期 commit 与实现哈希（显式参数，或来自所选计划）；检查器将重新验证授权、批准、计划文件哈希和实际输入。旧 plan v1/v2 与 profile v1 保留历史文件，不能重标为当前 plan v3／profile v2，需显式重新规划。#380 改变 API 评判身份，合并后首次运行用新 state／响应缓存，不从旧身份预算根复用，重新校准并生成新的放行收据。

计划 v3 的 `plan-approval.json` 冻结完整计划（包括总额、已结算费用、选定阶段及各授权哈希），`plan.json` 绑定该批准文件的哈希。修改总额、减少已用费用或重排阶段后，不能沿用旧批准；须明确重新规划与批准。预检核对整份 binding，不只重算一张可编辑的 schedule。

旧 scoped QC 授权 v2/v3／inputs v1/v2 保留原证据，须显式重新规划为 v4／inputs v3，不自动补 project 身份或重标旧收据。启动与每次调用按实际 launcher 路由复验；项目、凭据别名或凭据指纹变化须重新批准，不能沿用原授权重新购买同一质检请求。legacy unscoped v1 仅保留原合同，不称作新的 route-bound 计划。

`credentialSha256` 只记录已选择运行凭据的 SHA-256 指纹，不记录 key 值；可在显式 launcher 环境中用 `machine_qc_budget_authorization.credential_fingerprint` 生成。规划工具读取该非秘密指纹，真实消费者用当前环境中的凭据重新计算核对；不要将 `.env.openai` 或 key 值写入 inputs。

Layer 2 计划中的 `sizing.<locale>.initialReservation` 是按当前分组、翻译与复核角色及 `requestLimits` 计算的初始完整轮次保守上界，不是实测用量、提供商报价或账单。每次请求都预留完整 `maxInputTokens`（复核包含尚未生成的候选、规则、上下文与 JSON 序列化开销），以及输出与时间上限，再按冻结价格假设计入输入和输出费用。请求数、输入、输出、时间、费用任一维不足，规划器在写任何授权前拒绝；超大实际 payload 仍由运行时逐请求准入检查拒绝。规划器不会自动增加现有预算；需要缩小分组范围或提供明确批准的新 profile。

新 Layer 2 授权 v3 必须在显式 `run_with_openai_environment.py` launcher 内离线生成，绑定完整 `openaiRoute` 和实际凭据指纹。控制器启动、缓存读取及派发前均核验；跨环境、项目或 key 不能沿用原批准或响应。旧 Layer 2 授权 v1/v2 保持原冻结合同，不自动补字段。规划器 `--reuse-from` 仅对 QC 的明确批准预算根只读重放已有响应，不补付缺失操作、不隐式迁移 Layer 2 缓存；部分 QC 使用互斥的 `--resume-qc-authorization` 继续原 v4 授权、原根和原额度，见[恢复合同](canonical-layer2-budget-and-migration.zh.md#qc-部分运行继续原授权与跨根只读重放分开)。

新片段 cap 2.00 仅用于此后明确批准的新计划；已有预算文件、批准和历史报告保持原值。全篇 cap 5.00 未变，逐句 461 组（922 次）按完整输入上界，默认 DeepSeek 约预留 6.79772 美元／语，Sol 显式回退为 56.64768 美元／语，两者都会在写授权前拒绝默认周 profile；需明确批准的新 profile 或更小范围，不能用历史约 75 次调用的花费代替当前容量门。

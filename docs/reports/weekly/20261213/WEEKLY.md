# 周汇总：20261213

服务周 2026-12-07 至 2026-12-13。本页由 `tools/development/weekly_rollup.py` 从本周已入库的运行报告生成，数值来自 `weekly.json`；**机器生成，`humanApproval=false`**。审核人在本页写结论和决定，合并本 PR 即批准这些决定，不批准任何内容产物。

## 结论

- **本页由机器写成，尚未经人审核；下面的陈述只是对已入库报告的转述，不是人工批准。**
- 本周入库 25 份报告，其中生产运行 1 份（[20261208-mlx-sermon-ab](../../runs/20261208-mlx-sermon-ab/INDEX.md)，测试交付，墙钟 25m46s、计算 25m38s、重复轮次 0m00s）；其余 24 份是代码审查、验收和离线试验。各报告都没有登记正式页面发布，周更部署记录和门禁文件本周没有产生。设备播放、场地验收未做（not_run）。
- Gemini 句尾试验：[20261211-gemini-frozen-holdouts](../../runs/20261211-gemini-frozen-holdouts/INDEX.md) 和 [20261211-gemini-v5-holdouts](../../runs/20261211-gemini-v5-holdouts/INDEX.md) 的独立验证按其复盘均未达到目标；[20261211-gemini-v6-holdouts](../../runs/20261211-gemini-v6-holdouts/INDEX.md) 的原口径达标率没有得出。[20261211-gemini-v6-weekly-default](../../runs/20261211-gemini-v6-weekly-default/INDEX.md) 记录的是部署测试，没有真实音频上传，也没有正式生产。
- 重做与发现时机：journal 里没有重复启动的阶段（重复轮次 0m00s），但 24 份报告缺 journal，这个 0 不代表没有返工。复盘登记的错误 15 条，其中预检发现 3 条，其余 12 条未标明发现时机，晚发现占比 0.0% 不可靠。最早的一类错误在 [20261208-mlx-sermon-ab](../../runs/20261208-mlx-sermon-ab/INDEX.md) 的预检里。上周改进项没有待验证的，所以没有效果可比。
- 采集缺口：无 manifest 的报告 5 份，缺 journal 24 份，复盘未填完 5 份，25 份都未上传私有证据；其中 20 份复盘不是八项骨架，错误和改进只能由下面的 N 行补入。因此本周的时间、部署和错误数值不完整，不能与上周直接比较。

## 本周运行

| 报告 | 类型 | 墙钟 | 计算 | 等待 | 重复轮次 | 部署 | 门禁 | 复盘 | 私有证据 |
|---|---|---|---|---|---|---|---|---|---|
| [20261207-cohere-transcribe2-ab](../../runs/20261207-cohere-transcribe2-ab/INDEX.md) | 其他 | — | — | — | — | — | — | 缺失 | 未上传 |
| [20261208-mlx-pr1696](../../runs/20261208-mlx-pr1696/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261208-mlx-sermon-ab](../../runs/20261208-mlx-sermon-ab/INDEX.md) | 生产 | 25m46s | 25m38s | 0m00s | 0m00s | — | — | 已填 | 未上传 |
| [20261209-dev-weekly-review](../../runs/20261209-dev-weekly-review/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261209-weekly-mlx-failover](../../runs/20261209-weekly-mlx-failover/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261209-weekly-production-efficiency](../../runs/20261209-weekly-production-efficiency/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261209-weekly-production-flow](../../runs/20261209-weekly-production-flow/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261209-weekly-review-reliability](../../runs/20261209-weekly-review-reliability/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261210-gemini-transcribe1-ab](../../runs/20261210-gemini-transcribe1-ab/INDEX.md) | 其他 | — | — | — | — | — | — | 缺失 | 未上传 |
| [20261211-gemini-drift](../../runs/20261211-gemini-drift/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261211-gemini-en-us-edges](../../runs/20261211-gemini-en-us-edges/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261211-gemini-frozen-holdouts](../../runs/20261211-gemini-frozen-holdouts/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261211-gemini-l1-rehearsal](../../runs/20261211-gemini-l1-rehearsal/INDEX.md) | 其他 | — | — | — | — | — | — | 缺失 | 未上传 |
| [20261211-gemini-layer1-production-replay](../../runs/20261211-gemini-layer1-production-replay/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261211-gemini-multispeaker-baseline](../../runs/20261211-gemini-multispeaker-baseline/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261211-gemini-multispeaker-en-us](../../runs/20261211-gemini-multispeaker-en-us/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261211-gemini-transcribe1-test-suite](../../runs/20261211-gemini-transcribe1-test-suite/INDEX.md) | 其他 | — | — | — | — | — | — | 缺失 | 未上传 |
| [20261211-gemini-v5-holdouts](../../runs/20261211-gemini-v5-holdouts/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261211-gemini-v5-protocol](../../runs/20261211-gemini-v5-protocol/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261211-gemini-v6-development](../../runs/20261211-gemini-v6-development/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261211-gemini-v6-holdouts](../../runs/20261211-gemini-v6-holdouts/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261211-gemini-v6-saturday-deploy](../../runs/20261211-gemini-v6-saturday-deploy/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261211-gemini-v6-weekly-default](../../runs/20261211-gemini-v6-weekly-default/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261211-gemini-weekly-series](../../runs/20261211-gemini-weekly-series/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261211-qwen4-35b-a3b-mlx](../../runs/20261211-qwen4-35b-a3b-mlx/INDEX.md) | 其他 | — | — | — | — | — | — | 缺失 | 未上传 |

墙钟取该报告所有 journal 的最早到最晚事件；没有 journal 的报告显示「—」，不是零。「重复轮次」是同一阶段再次启动后的计算时间，包含返工和变更，下面由审核人区分。

## 对比上周

| 指标 | 本周 20261213 | 上周 20261206 | 变化 |
|---|---|---|---|
| 运行报告数 | 25 | 3 | +22 |
| 其中生产运行 | 1 | 0 | +1 |
| 生产墙钟 | 25m46s | — | — |
| 生产计算 | 25m38s | — | — |
| 生产等待 | 0m00s | — | — |
| 重复轮次计算 | 0m00s | — | — |
| 重复轮次占计算比 | 0.0% | — | — |
| 发布阶段失败事件 | 0 | — | — |
| 复盘登记的错误 | 15 | — | — |
| 预检发现 | 3 | — | — |
| 占用资源后发现 | 0 | — | — |
| 发布后发现 | 0 | — | — |
| 晚发现占比 | 0.0% | — | — |
| 无 manifest 的报告 | 5 | 3 | +2 |
| 缺 journal 的报告 | 24 | 3 | +21 |
| 复盘未填完 | 5 | 0 | +5 |
| 未上传私有证据 | 25 | 3 | +22 |

两周的来源长度和运行数不同时，时间类指标不能直接算提速比。

## 上周改进项结果

没有待验证的改进项。

## 错误与发现时机

| 报告 | 层／阶段 | 现象 | 发现时机 | 提交或 PR |
|---|---|---|---|---|
| 20261208-mlx-pr1696 | — | — | 未标明 | — |
| 20261208-mlx-pr1696 | — | — | 未标明 | — |
| 20261208-mlx-pr1696 | — | — | 未标明 | — |
| 20261208-mlx-pr1696 | — | — | 未标明 | — |
| 20261208-mlx-sermon-ab | L3 合轨 | 听审页没有生成：`review player skipped: ... translations.jsonl` | 预检 | 未登记 |
| 20261208-mlx-sermon-ab | L3 合轨 | 视频预览没有生成 | 预检 | 未登记 |
| 20261208-mlx-sermon-ab | L3 渲染（环境） | 渲染机 上没有 MLX 运行时和 8bit 权重 | 预检 | 建议登记 backlog（bootstrap 脚本） |
| 20261211-gemini-layer1-production-replay | — | — | 未标明 | — |
| 20261211-gemini-layer1-production-replay | — | — | 未标明 | — |
| 20261211-gemini-layer1-production-replay | — | — | 未标明 | — |
| 20261211-gemini-layer1-production-replay | — | — | 未标明 | — |
| 20261211-gemini-v6-saturday-deploy | — | — | 未标明 | — |
| 20261211-gemini-v6-saturday-deploy | — | — | 未标明 | — |
| 20261211-gemini-v6-saturday-deploy | — | — | 未标明 | — |
| 20261211-gemini-v6-saturday-deploy | — | — | 未标明 | — |

## 重复轮次：返工还是变更

<!-- 审核人在「归类」填 返工 或 变更。用户改主意、口径变化造成的重做是变更，不算返工。 -->
本周的 journal 里没有重复启动的阶段。

## 候选改进

<!-- 审核人填后三列：决定写 接受／拒绝／推迟；接受的必须有 backlog ID 和验证信号，信号写成 `指标 比较符 数值`，指标名见 weekly.json 的 metrics。每周最多接受 3 条。可以自己加行。 -->
| 编号 | 来源 | 类别 | 改进 | 依据 | 决定 | backlog ID | 验证信号 |
|---|---|---|---|---|---|---|---|
| C1 | 20261208-mlx-sermon-ab | 速度 | 把 MLX 运行时与 8bit 权重的准备做成一键脚本（本机 `~/tts-runtime/mlx/venv` + `checkpoint-*-mlx8bit`） | 本次手工约 6 分钟（拷 2.9 GB、建 venv、装依赖） | — | — | — |
| C2 | 20261208-mlx-sermon-ab | 速度 | 若周更 L3 移到 渲染机：同一份输入再快约 35%（协调机 MLX 约 2.5× vs 本机 3.9×） | 本节三张表 | — | — | — |
| C3 | 20261208-mlx-sermon-ab | 质量 | 中文听审优先听长句（>1.15× 的 70 句） | 中文平均 +4.3%，maxLag 2.693 s | — | — | — |
| C4 | 20261208-mlx-sermon-ab | 流程 | 测试目录补齐 L2 产物（`translations.jsonl`、`review.json`、`slices/`）后再跑 L3，才能一起验证听审页 | 错误 #1 | — | — | — |
| N1 | 20261208-mlx-pr1696 | 流程 | 整轨采用前由音频负责人按正常流程做 1 倍速人工听审（三语发音、音色、同步）；本次只证明技术路径可用。 | 该报告复盘的后续改进 | — | — | — |
| N2 | 20261208-mlx-pr1696 | 流程 | 周生产维护者独立复核跨周对账读取的预算周，同时保留付费结果未知时暂停派发的保护。 | 该报告复盘的后续改进 | — | — | — |
| N3 | 20261211-gemini-v6-saturday-deploy | 流程 | 部署核查加入云端审核回调路径的比对，避免两份驱动版本不同。 | 该报告复盘的后续改进 | — | — | — |
| N4 | 20261211-gemini-v6-saturday-deploy | 流程 | 账本维护者单独补测跨周对账，并明确选择原请求所在周；单期 Gemini 路线与旧 OpenAI 分开核算。 | 该报告复盘的后续改进 | — | — | — |
| N5 | 20261211-gemini-v6-holdouts | 质量 | 后续评测留存绑定源音频、窗口、逐词参考和审核身份的私有快照，使原口径的句尾达标率可以复算。 | 该报告复盘的后续改进 | — | — | — |
| N6 | 20261211-gemini-v6-weekly-default | 流程 | 首次真实运行分别记录接收至英文审核、审核至批准的等待时间，并复听零时长词、句尾偏晚和连续多词漂移。 | 该报告复盘的后续改进 | — | — | — |
| N7 | 20261211-gemini-frozen-holdouts | 质量 | 用本次样本开发新规则后，必须另留未参与开发的录音做独立验证。 | 该报告复盘的后续改进 | — | — | — |
| N8 | 20261211-gemini-multispeaker-en-us | 质量 | 讲员标签只作审核线索，保留人工映射；优先复听短应答、时间重叠和交接点。 | 该报告复盘的后续改进 | — | — | — |
| N9 | 20261211-gemini-layer1-production-replay | 流程 | 上线前由周更操作员核实项目、结算、来源授权和预算，并在其他讲员录音上测首尾准确度和总审核分钟。 | 该报告复盘的后续改进 | — | — | — |
| N10 | 20261209-weekly-review-reliability | 验收 | 部署阶段用两位真实测试审核人在桌面和手机上做托管验收，并分开确认页面、回执和实际播放。 | 该报告复盘的后续改进 | — | — | — |

## 前端

前端数值是私有运营资料，不进本页（[使用统计](../../../sermon-app-usage.zh.md)规定不提交 Git）。本周三份报表在私有证据库 `frontend/<周>/`，带前端数值的私有周汇总在 `weekly/<周>/`。审核人在此只写结论：

待填写。

## 采集缺口

- `20261207-cohere-transcribe2-ab`：不是导出器生成的（无 manifest），没有可比数值；复盘未填写；私有证据未上传。
- `20261208-mlx-pr1696`：复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261208-mlx-sermon-ab`：私有证据未上传。
- `20261209-dev-weekly-review`：复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261209-weekly-mlx-failover`：复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261209-weekly-production-efficiency`：复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261209-weekly-production-flow`：复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261209-weekly-review-reliability`：复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261210-gemini-transcribe1-ab`：不是导出器生成的（无 manifest），没有可比数值；复盘未填写；私有证据未上传。
- `20261211-gemini-drift`：复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261211-gemini-en-us-edges`：复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261211-gemini-frozen-holdouts`：复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261211-gemini-l1-rehearsal`：不是导出器生成的（无 manifest），没有可比数值；复盘未填写；私有证据未上传。
- `20261211-gemini-layer1-production-replay`：复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261211-gemini-multispeaker-baseline`：复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261211-gemini-multispeaker-en-us`：复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261211-gemini-transcribe1-test-suite`：不是导出器生成的（无 manifest），没有可比数值；复盘未填写；私有证据未上传。
- `20261211-gemini-v5-holdouts`：复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261211-gemini-v5-protocol`：复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261211-gemini-v6-development`：复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261211-gemini-v6-holdouts`：复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261211-gemini-v6-saturday-deploy`：复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261211-gemini-v6-weekly-default`：复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261211-gemini-weekly-series`：复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261211-qwen4-35b-a3b-mlx`：不是导出器生成的（无 manifest），没有可比数值；复盘未填写；私有证据未上传。

## 证据边界

- 本页只汇总已入库的运行报告；不在仓库里的运行不在本页。
- 代码与测试、发布与 HTTP、浏览器渲染、设备播放、场地验收是分开的状态；本页的数值不证明后两者。
- 私有证据（译文、审核表、听审结论、反馈正文）在私有证据库，本页只引用计数和哈希。

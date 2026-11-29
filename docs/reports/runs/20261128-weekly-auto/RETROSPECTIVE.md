# 复盘：20261128-weekly-auto

数据见同目录 INDEX.md 和 manifest.json。本页记录 2026-11-28（PT）周六自动周产：来源到已发布页面、发布后确认、海报、统计目录与研读手册。

## 结论先行

- **交付类型：`four_layer_release`**（L1–L4，到已发布页面）。`outcome.json`：`status=published`、`exitCode=0`、`humanApproval=true`。
- 页面 `revelation-jesus-will-make-all-things-new-20261129`（讲员 Christine Caine）23:12:09 完成两次部署，23:12:54 发布完整性门禁 **pass**；三语页面 HTTP 200、MP3 Range 206。
- 用户在 23:2x 提交发布后确认；海报选 `a2`（23:18:07 批准），三语海报已上线并逐字节核对（1200×1800、约 1.8 MB、SHA 一致）。
- 两项手工补做：统计目录已重建并重新部署函数（`sermon-feedback-api-00028-qel`，三语 `/api/session` 200）；研读手册第 12 周已发布（manifest 4→5 条，抓取字节与 SHA 相符）。
- **已知缺陷**：英文对照 `u0020` 仍为 “peer research study”（第二遍转写与三语译文都是 Pew）。已按用户决定在发布后修，本轮未修。
- 证据边界：页面 HTTP、三语文案/音频、发布门禁、统计 API 为机器证据；App 内展示、实体设备播放、现场（venue）验收**未验证**。

## 总时间

自动汇总（journal，已核对）：

- `20261128-sermon`：墙钟 **3h32m34s**；计算 **3h07m27s**，等待 **24m36s**，返工 **55m41s**（10 次重跑）。
- 关键路径：L3 TTS 占主要计算量（中文 31m13s、韩语两轮 33m49s + 22m00s、西语两轮 24m24s + 23m08s）；韩语、西语都因 `l3.sync` 判定跟不上画面而口语化+精简后整条重配（设计内循环）。
- 等待主要是人工：英文表批准（20:01）、三条整轨听审（21:2x–22:54）、发布授权（22:57–23:08）、发布后确认与海报（23:1x）。
- `20261128-sermon-publish` 与统计目录/手册两次手工部署没有 journal，无法自动计算；实际耗时为 23:12–23:29。

## 各层模型、耗时与速度

| 层／阶段 | 模型或后端 | 推理强度／tier | 调用次数 | 计算耗时 | token 或音频秒数 | 速度 | 费用 | 证据 |
|---|---|---|---|---|---|---|---|---|
| L1 来源 ASR | `whisper-1`（词级时间）+ `gpt-4o-transcribe`（第二遍） | 固定 | 分块请求（240 s/块） | 2m34s | 1853.076 s 音频 | 约 12× 实时 | **$0.3706**（账本 settled，预留 0.7412） | `budget/openai-2026-W48.json`、journal `l1.transcribe` |
| L1 词级对齐 | WhisperX（本机运行时） | — | 1 | 0m53s | 同源音频 | — | 本机 | journal `l1.whisperx` |
| L1 英文机器评审 | 两次转写差异标记（`disagree`） | — | — | — | — | — | — | 英文表 91 句带标记 |
| L2 初译 | Claude CLI（Opus，2.1.292） | 默认 | 每语 4 片 | 4m24s | 340 句 × 3 语 | — | 订阅 | journal `l2.translate` |
| L2 独立审核 | Claude CLI（Opus） | 默认 | 每语 | 1m05s | 340 句 × 3 语 | — | 订阅 | journal `l2.audit` |
| L2 口播稿与精简 | Claude CLI + 确定性脚本 | — | 每语 | 3m05s | — | — | 订阅 | journal `l2.speech` |
| L3 配音（TTS） | Qwen3-TTS 1.7B + 讲员 checkpoint `480bc27e…`（Christine Caine），mbp16 MPS float32、batch 8、seed 7 | 固定 | 中文 1 轮、韩语 2 轮、西语 2 轮 | 31m13s / 33m49s+22m00s / 24m24s+23m08s | 每语约 1853 s 音频（含补尾对齐音轨） | 约 5.5 s/句 | 本机 | journal `l3.tts.*`、tts-log |
| L3 回转写筛查（ASR） | 2026-10-28 已退役 | not_run | — | — | — | — | — | — |
| 音频质检 | 机器听审已退役；人工 1× 听审由用户完成 | — | — | — | — | — | — | 三条整轨审核收据（`reviews/*.json`，均为 `whole_track / declared`） |
| L4 构建与发布 | 本机 publisher（hosting incremental） | — | 2 次部署 | 1m53s + 1m54s（另 stage1 1m01s、stage2 12s、回读 35s、门禁 10s） | 页面 + 三语资产 + release/目录/英文对照/对齐/指纹 | — | 托管 | `publish-gate.json`（pass）、`readback.json` |
| 海报 | Codex CLI（ChatGPT 登录）图像 + 本机合成 | — | 1 轮 2 候选 | 设计 32s、主视觉 68s、合成 11s、上传 2m49s | 3 语 1200×1800 | — | 订阅 | `poster-approval.json`、`weekly-announcements-v1.json` |
| 统计目录 | 本机 catalog 构建 + `gcloud functions deploy` | — | 1 | 约 3 分钟（含构建） | 70 个来源（新增 3） | — | GCP 函数 | `artifacts/weekly-feedback/20261129/` |
| 研读手册 | `delivery.weekly_guide_staging candidate` + guarded publisher | — | 1 | 约 4 分钟（含抓取快照） | 5 周条目（新增第 12 周） | — | 托管 | manifest 4→5、抓取 SHA 相符 |

## 错误

| 层／阶段 | 现象 | 原因 | 发现时机 | 处理 | 回归测试 | 提交或 PR |
|---|---|---|---|---|---|---|
| L1 英文表 | `u0020` 留了第一遍转写 “peer research study”；第二遍是 “Pew Research study”，该行英文表本来带 `disagree` 标记 | 英文表批准时没有处理这个差异；三语译文都按 Pew 翻译，所以音频意思正确 | 用户听中文整轨时（发布前） | 按用户决定（B 方案）发布后修：英文表改 Pew → 三语重译 → zh/ko 重配 → 重开三轨 → 重发。本轮未执行 | 待补 | 待办 |
| L3 同步 | 韩语首版合轨最大落后 >8 s；西语首版同样 | 首版配音语速偏慢/句长 | 发布前（自动） | 设计内：口语化 + 精简后整条重配（韩语 161 句标记、西语 138 句） | 现有 gate | — |
| 中文听审退回 | 用户标 `s0019`「重新翻译」；repair 返回 `unclear`（现译已是皮尤，无法判断要改什么） | 备注没有给具体改法；且上游英文表有缺陷 | 听审 | 不修改，开 rev2 让用户确认；用户批准 rev2 | 现有 | — |
| 统计目录 | 按线上快照重建时，工具拒绝：`2026-11-08`／`2026-11-15` 的 cue 绑定与 11-26 部署的目录不一致 | 两周页面在目录生成后被重发，下游绑定未跟随（`DEV-SF-005` 类） | 发布后手工补做（预检） | 用户决定按线上现状重绑：只改 6 条记录的 cues/duration 并补 `pageId/audioLocale`，留回执；`week/trackId/audioSha256/cueIds` 不变 | 三语 `/api/session` 200；抽查两周 200 | 本报告 |
| 研读手册 | 候选构建失败：手册经文范围 `21:9–22:21`，页面/官方系列页 `21:9–21` | 印刷手册覆盖到 22 章，讲道页按系列页写 21 章 | 发布后手工补做（候选校验） | 用户决定「以页面为准、手册正常发布」：加 `SCRIPTURE_OVERRIDES[12]` 记录改写，发布条目保留 `scriptureOverride{from,to,reason,decidedAt}` | `tests/test_weekly_guide_staging.py` 42 passed（新增 1 条 override 测试） | 待提交（代码在部署副本，未推 dev） |

## 可以改进的地方

| 类别 | 改进 | 依据（本报告的数值或错误） | 预期收益 | 负责人 | 跟踪 |
|---|---|---|---|---|---|
| 质量 | 英文表批准页把 `disagree` 的第二遍文本放在行内显眼位置，默认展开 | 本轮一个词导致一次发布后返工计划 | 减少“批准后才发现上游错” | 代理 | backlog `DEV-SF-*` 待挂 |
| 流程 | 统计目录随发布自动重建并部署（`DEV-SF-005` 清单） | 本次手工补做约 3 分钟，且旧两周漂移需人工判断 | 每周省 5–10 分钟并避免 400 | 代理 | `DEV-SF-005` |
| 预检 | 手册绑定前核对“手册经文范围 vs 页面元数据”，冲突在候选前暴露 | 本轮在候选构建最后一步才失败 | 少一次重跑 | 代理 | 本报告 |
| 流程 | 音轨听审的覆盖方式（`declared` vs `measured`）在发布授权页显式展示并要求确认 | 本轮三条收据均为 `whole_track / declared` | 发布标签与证据对齐 | 用户 | 本报告 |

## 实际覆盖范围

- **L1 执行**：下载、抽音频、两遍转写、WhisperX 词级时间、句表；英文表由用户批准（含 3 处改字，未含 `u0020`）。
- **L2 执行**：三语初译、独立审核、口播稿与精简；中文一次退回（repair `unclear`，rev2 批准）。
- **L3 执行**：三语配音各至少一轮；韩语、西语各重配一次（同步修复）；三条整轨审核收据齐全（均为声明整轨）。
- **L4 执行**：两次部署 + 回读 + 发布门禁 pass；发布后确认由用户提交；海报单轮选中并上传。
- **手工补做**：统计目录重建/部署/smoke；研读手册第 12 周绑定与发布。
- **未执行／未验证**：学习内容（大纲与默想）、研读手册的 App 内展示、实体设备与现场验收、英文对照缺陷修复、旧两周统计目录的观众端回归。

## 遗留状态

- **英文对照缺陷待修**：需 Layer 1 修订（`u0020` → `Pew Research study`），随后三语重译、zh/ko 该批次重配、三轨重开、重新发布。发布后修，未开始。
- **研读手册 override 代码未推 dev**：`SCRIPTURE_OVERRIDES` 与 payload 记录在部署副本（detached HEAD），需要另开 PR；PR #1650（hub 层/进度）、#1651（云端契约）仍未合并。
- **本地产物**：`artifacts/weekly-guide-staging/`（live-snapshot 约 3.3 GB、candidate、restored staging）、`artifacts/weekly-feedback/20261129/`、`artifacts/sentence-first-agent/20261128-sermon-*`、`artifacts/run-reports/20261128-weekly-auto/`。
- **线上版本**：Hosting `e57795bcb193e87f` → `61db3bbadf430dda`（手册发布）；函数 revision `sermon-feedback-api-00028-qel`。
- **未结束 job hold**：无；发布租约已释放（`attemptId 9723df69…`）。

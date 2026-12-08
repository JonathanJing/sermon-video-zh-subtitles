# 复盘：20261203-jesus-will-begin-better-beginning-r3

数据见同目录 INDEX.md 和 manifest.json。

## 结论先行

- **交付类型**：four_layer_release（播客页），最终状态 **published**；三语页面、content、captions、MP3、英文对照均 HTTP 200；`readback` 7/7。
- **门禁**：`sfa_publish_gate` 唯一失败项 `es.content.drift`（3152.57s ÷ 2307.28s = **1.366 > 1.35**）。用户 2026-12-07 16:23（PST）决定「接受并披露」，es 页面备注已写明 1.37× 与参考区间；音频未改，`track.wav`/`review.mp3` 仍与听审收据哈希绑定。
- **时间线**：production 于 2026-12-03 04:57 建好并开讲员/英文表门，之后停滞 3 天多；12-07 09:32 讲员确认、09:41 英文表批准、10:01 revision 3（s0174 修正）。实际制作 09:41–16:33（PST），其中 L3 TTS 124 分钟。
- **证据边界**：页面与资产 HTTP 200 + readback 是线上证据；设备/手机确认 `not_run`；统计目录、海报、现场对齐不在本次播客流程内。

## 总时间

INDEX 里的 journal 墙钟（115h）从 12-03 开工算起，包含 3 天多等待人工审核，不是制作耗时。实际制作段：

| 段 | 起止（PST） | 墙钟 | 说明 |
|---|---|---|---|
| 审核恢复 + 修正 | 09:32–10:01 | 29m | 讲员确认 applied；英文表 stale → revision 2 → s0174 → revision 3 |
| L2 翻译/审计/口播稿 | 10:01–10:03 | 2m | 12 片 Opus 翻译 + 三语 Opus 审计 + speech/spoken forms |
| L3 TTS | 09:56–12:00 | 124m | 单路串行，三语 1746 句；zh 2324.8s / ko 2390.9s / es 2545.0s |
| 整轨审核页 | 12:00 | — | 三条 gate 自动打开 |
| 人工整轨听审 | 12:00–16:00 | 4h | 用户在托管页声明式整轨听审并通过 |
| L4 发布 + 披露重发 | 16:03–16:33 | 30m | 6 次部署（首次 3 次 + es 披露替换 3 次） |

同系列 11-22 那期（493 句）TTS 88 分钟；本期 582 句、双讲员，124 分钟，约 1.19–1.22× 实时。

## 各层模型、耗时与速度

| 层／阶段 | 模型或后端 | 推理强度／tier | 调用次数 | 计算耗时 | token 或音频秒数 | 速度 | 费用 | 证据 |
|---|---|---|---|---|---|---|---|---|
| L1 来源 ASR | OpenAI whisper-1 词级 + gpt-4o-transcribe + diarize | 默认 | 2026-12-03 weekly-auto 完成 | — | 582 句 / 7544 词 | — | 已结 | `layer1/raw-whisper.json`、`gpt-transcribe-chunks.json`、`anchor-manifest.json` |
| L1 英文表/讲员 | review service | 人工 | 2 次提交（stale 1 次） | — | 582 句 | — | — | receipts `l1.english-review`、`l1.speakers` |
| L2 初译 | Claude Code CLI Opus | 4 片/语 | 12 次 | ~2.5 分钟墙钟 | 582 句/语 | — | 订阅 | `translate/output-*.jsonl`、`translations.jsonl` |
| L2 独立审核 | Claude Code CLI Opus | 1 次/语 | 3 次 | ~70 秒 | 582 句/语 | — | 订阅 | `audit/audit-*.jsonl`（3/6/12 条，全部采纳） |
| L3 配音（TTS） | Qwen3-TTS 12Hz 1.7B Base，MPS float32，seed 7，batch 8 | 单路串行 | 6 段（2 讲员 × 3 语） | 2324.8 / 2390.9 / 2545.0 秒 | 8736 秒音频 | 1.19–1.22× 实时 | 本机 | `tts/`、`tts-run.log`、`finish-run.log` |
| L4 构建与发布 | sfa_publish + Firebase Hosting REST | 6 次部署 | — | 首次 f506d9b/11b1292/516c8f6；替换 1992f0c/6e18d2a/315b944 | — | — | `publish-gate.json`、`DEVIATION-es-drift.md` |

## 错误

| 层／阶段 | 现象 | 原因 | 发现时机 | 处理 | 回归测试 | 提交或 PR |
|---|---|---|---|---|---|---|
| L1 英文表 | 英文表提交被判 `rejected_stale` | 讲员确认在英文表页面打开后改写了三语共用 `sentences.jsonl`（speakerId），哈希变化 | 提交后立即 | 重开 revision 2；用户重新批准 | review flow 应自动重开 | 待开（review flow） |
| L1 英文表 | `s0174` ASR 漏掉否定词：“There'll be more suffering” | whisper 转写错误，人工批准时未发现 | L2 审计时 | 修正为 “There'll be no more suffering”，重开 revision 3 并获批准 | 建议批准前关键否定词检查 | 本轮英文表 revision 3 |
| L4 assets | iOS 阅读器拒绝 `translation-u0037`（74.2–74.84 vs 2307.28） | 句表 16 处亚 50ms 重叠，源钟内容 cue 直接取句子起止 | 发布前 assets | `sfa_publish` 内容 cue 首尾相接（`build_content_cues`）+ 单测 | `tests/test_sentence_first_publish_config.py` | **PR #1682** |
| L4 门禁 | `es.content.drift` 1.366 > 1.35 | 西语译文偏长 + 自然语速；轨尾无静音可裁 | 发布后门禁 | 用户接受并披露；es 页面备注写明 1.37×；用 `published_page_replace` 两段式替换页面字节 | 无（策略决定） | 本轮 `DEVIATION-es-drift.md` |
| L4 发布 | `sfa_publish publish` 读 `allowPendingReplacements` 报 TypeError | 配置键 camelCase 与 `publish()` 参数 snake_case 不一致 | 替换发布时 | 改用 `guarded_hosting_publish.py` 部署 | 建议兼容键 | 待开 |
| L4 流程 | 已发布页面无法用常规 `stage1/stage2` 改内容 | `sfa_publish` 只支持首次发布（页面不许已在目录里） | 披露重发时 | 用 `delivery.published_page_replace` 两段式替换 | 建议补播客重发 runbook | 待开 |

## 可以改进的地方

| 类别 | 改进 | 依据（本报告的数值或错误） | 预期收益 | 负责人 | 跟踪 |
|---|---|---|---|---|---|
| 流程 | 讲员决定生效后自动重开英文表（revision+1），或先英文表后讲员确认 | 本次 stale 白跑一次批准 | 少一次人工批准 | 代理 | 待开 |
| 质量 | 英文表批准前跑关键否定词/数字/人名检查 | `s0174`、`s0236`、`s0553` 三处 ASR 错句 | 少一次英文表 revision | 代理 | 待开 |
| 流程 | 把播客重发路径（published_page_replace）写进 podcast runbook；`sfa_publish publish` 兼容 `allowPendingReplacements` | 本次披露重发 3 次部署，且要绕开 sfa_publish | 重发可脚本化 | 代理 | 待开 |
| 合同 | 播客 1.35 上限按源语音时长而非整段窗口，或给逐语允许区间 | es 1.366 只超 1.2% 却触发 3 次重发 | 减少误报 | 代理/用户 | 待开 |
| 审核页 | 整轨「声明式听审」在页面和收据里明确写 basis=declared / 未计时有声播放 | 三条 track 决定 `heardSeconds=0, basis=declared` | 审核边界更清楚 | 代理 | 待开 |
| 速度 | TTS 单路串行（内存约束）仍是主要墙钟；评估 MBP14 或两路限制 | 124 分钟 TTS，占制作段大头 | 缩短周期 | 用户 | 待开 |

## 实际覆盖范围

- **L1**：复用 2026-12-03 weekly-auto 完成的 ASR/说话人/英文表（582 句、2 讲员）；讲员确认与英文表批准在本轮完成。
- **L2**：本轮全量 Opus 初译 + 独立 Opus 审计（三语）。
- **L3**：本轮全量 Qwen3-TTS（双讲员 × 三语 1746 段），整轨合并与审核页。
- **L4**：本轮首次发布三份快照 + es 披露替换三份快照。
- **not_run**：设备/手机验收、统计目录同步、海报、现场对齐/指纹索引（播客独立音轨不做）、`/api/session`。

## 遗留状态

- PR #1682（页面配置 + cue 防重叠修复）待审。
- 页面配置与 `DEVIATION-es-drift.md` 在 `weekly-auto` 工作区（detached HEAD，混有他人未提交改动），本报告只带走脱敏摘要。
- 私有证据未上传（GCS bundle 路径冲突，11-22 已记录）；线上页面与 readback 在本机。
- 统计目录（sermon-feedback-api）未同步；`/api/session` 未验。

## 外部可见的变化

- 页面：`/pages/if-i-had-more-time-jesus-will-begin-a-better-beginning/{zh-Hans,ko,es}/index.html`，origin `https://ai-for-god-sermon-audio.web.app`。
- 部署版本：首次 `f506d9b36fc24f97` → `11b1292f58985bbb` → `516c8f64e8823844`；es 披露替换 `1992f0cb3e0b8d23` → `6e18d2af97bbae86` → `315b944b1efe1072`。
- 目录 v3/v4/v5 均含本期；英文对照 582 段/语；`readback` 7/7。
- 门禁：`es.content.drift` 保留失败（已披露），其余通过。

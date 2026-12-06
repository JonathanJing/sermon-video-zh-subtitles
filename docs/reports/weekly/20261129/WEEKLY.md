# 周汇总：20261129

服务周 2026-11-23 至 2026-11-29。本页由 `tools/development/weekly_rollup.py` 从本周已入库的运行报告生成，数值来自 `weekly.json`；**机器生成，`humanApproval=false`**。审核人在本页写结论和决定，合并本 PR 即批准这些决定，不批准任何内容产物。

## 结论

- **本节由机器撰写，尚未经人审核；`humanApproval=false`。**
- 交付：`20261128-weekly-auto` 报告记为 `four_layer_release`，状态 `published`、发布门禁 `pass`、两次部署，端到端墙钟 3h32m；该报告写明 App 内展示、实体设备播放和现场验收未验证，三条整轨听审收据均为用户声明（`declared`），不是页面实测。另有 `20261126-weekly-auto-publish-dev` 与 `20261126-weekly-auto-poster-dev` 的发布与海报演练、`20261125-*` 的演练，以及 3 份手写的 WhisperX 报告（见采集缺口）；共 13 份报告，其中生产运行 5 份。
- 最贵的重复与晚发现：重复轮次计算 1h31m，占计算 26.2%（上周 10.1%）；`20261128-weekly-auto` 的复盘说其中约 94% 来自同步门的整条重配（韩语 22m00s、西语 23m08s），是设计内循环，不是故障；该报告另记一处英文对照 “peer／Pew” 的差异在发布后才定为缺陷，修订尚未执行。「错误」表登记 36 条，其中预检发现 4、占用资源后 5、发布后 6，晚发现占比 30.6%（上周 9.1%）；该表有 21 条发现时机为未标明，所以这个占比偏低估。
- 上周改进项：没有待验证的改进项，本周无结果可比。
- 采集缺口：13 份报告全部未上传私有证据；6 份缺 journal，3 份无 manifest（均为 WhisperX 手写报告）；`20261125-weekly-auto-paid-transcription`、3 份 WhisperX 报告和 `20261128-weekly-auto` 的复盘不是八项骨架，其错误与改进没有全部进表（已补 N 行）。`20261125-weekly-auto-paid-transcription` 的 journal 停在 `wait.review`，所以其时间不完整；本周的时间类数值不完整，不能与上周直接算提速比。

## 本周运行

| 报告 | 类型 | 墙钟 | 计算 | 等待 | 重复轮次 | 部署 | 门禁 | 复盘 | 私有证据 |
|---|---|---|---|---|---|---|---|---|---|
| [20261125-weekly-auto-full](../../runs/20261125-weekly-auto-full/INDEX.md) | 生产 | 11h14m | 2h08m | 9h16m | 35m25s | — | — | 已填 | 未上传 |
| [20261125-weekly-auto-paid-transcription](../../runs/20261125-weekly-auto-paid-transcription/INDEX.md) | 其他 | 3m48s | 3m48s | 0m00s | 0m00s | — | — | 非骨架格式 | 未上传 |
| [20261125-weekly-auto-rehearsal](../../runs/20261125-weekly-auto-rehearsal/INDEX.md) | 其他 | 2m55s | 0m07s | 2m48s | 0m00s | — | — | 已填 | 未上传 |
| [20261125-weekly-auto-tracks-40](../../runs/20261125-weekly-auto-tracks-40/INDEX.md) | 生产 | 3h11m | 13m01s | 2h58m | 0m00s | — | — | 已填 | 未上传 |
| [20261126-feedback-catalog-podcasts](../../runs/20261126-feedback-catalog-podcasts/INDEX.md) | 其他 | — | — | — | — | — | — | 已填 | 未上传 |
| [20261126-prod-static-heading](../../runs/20261126-prod-static-heading/INDEX.md) | 其他 | — | — | — | — | 4 | pass／pass | 已填 | 未上传 |
| [20261126-prod-web-header-align](../../runs/20261126-prod-web-header-align/INDEX.md) | 其他 | — | — | — | — | 1 | — | 已填 | 未上传 |
| [20261126-weekly-auto-poster-dev](../../runs/20261126-weekly-auto-poster-dev/INDEX.md) | 生产 | 4h29m | 11m48s | 4h03m | 0m00s | 1 | — | 已填 | 未上传 |
| [20261126-weekly-auto-publish-dev](../../runs/20261126-weekly-auto-publish-dev/INDEX.md) | 生产 | 16m43s | 6m29s | 10m09s | 0m00s | 2 | pass | 已填 | 未上传 |
| [20261127-weekly-whisperx-l1](../../runs/20261127-weekly-whisperx-l1/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261127-whisperx-timeline-ab](../../runs/20261127-whisperx-timeline-ab/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261127-whisperx-timeline-production](../../runs/20261127-whisperx-timeline-production/INDEX.md) | 其他 | — | — | — | — | — | — | 非骨架格式 | 未上传 |
| [20261128-weekly-auto](../../runs/20261128-weekly-auto/INDEX.md) | 生产 | 3h32m | 3h07m | 24m36s | 55m41s | 2 | pass | 非骨架格式 | 未上传 |

墙钟取该报告所有 journal 的最早到最晚事件；没有 journal 的报告显示「—」，不是零。「重复轮次」是同一阶段再次启动后的计算时间，包含返工和变更，下面由审核人区分。

## 对比上周

| 指标 | 本周 20261129 | 上周 20261122 | 变化 |
|---|---|---|---|
| 运行报告数 | 13 | 3 | +10 |
| 其中生产运行 | 5 | 1 | +4 |
| 生产墙钟 | 22h44m | 2h23m | +20h21m |
| 生产计算 | 5h47m | 1h17m | +4h29m |
| 生产等待 | 16h53m | 0m00s | +16h53m |
| 重复轮次计算 | 1h31m | 7m51s | +1h23m |
| 重复轮次占计算比 | 26.2% | 10.1% | +16.1 个百分点 |
| 托管部署次数 | 10 | — | — |
| 单份报告最多部署次数 | 4 | — | — |
| 发布阶段失败事件 | 0 | 5 | -5 |
| 发布门禁未通过份数 | 0 | — | — |
| 复盘登记的错误 | 36 | 11 | +25 |
| 预检发现 | 4 | 0 | +4 |
| 占用资源后发现 | 5 | 1 | +4 |
| 发布后发现 | 6 | 0 | +6 |
| 晚发现占比 | 30.6% | 9.1% | +21.5 个百分点 |
| 无 manifest 的报告 | 3 | 1 | +2 |
| 缺 journal 的报告 | 6 | 2 | +4 |
| 复盘未填完 | 0 | 0 | 持平 |
| 未上传私有证据 | 13 | 2 | +11 |

两周的来源长度和运行数不同时，时间类指标不能直接算提速比。

## 上周改进项结果

没有待验证的改进项。

## 错误与发现时机

| 报告 | 层／阶段 | 现象 | 发现时机 | 提交或 PR |
|---|---|---|---|---|
| 20261125-weekly-auto-full | 口播稿（配音前口语化） | 韩语有 59 句估计放不下的句子没有进口语化；如果闸门不过，它们会没经过口语化就直接被精简，不符合「先口语化、不够再精简」 | 占用资源后 | PR #1633 |
| 20261125-weekly-auto-full | 文档 | 整篇用时的估算偏乐观（每种语言 20 多分钟、共一个半小时） | 未标明 | PR #1633 |
| 20261125-weekly-auto-full | 配音（稳健性） | 机器上已有另一条配音在跑时，驱动会把配音阶段记为失败并通知，不会自己重试 | 未标明 | PR #1633 |
| 20261125-weekly-auto-full | 提醒 | 一个审核步骤重新打开（新版本）后不会再提醒 | 未标明 | PR #1633 |
| 20261125-weekly-auto-full | 审核决定（同一晚的另一个演练 `rehearsal-20261125-paid`） | 用户 20:59 在手机上提交的开工确认被判为「提交后文件变了」而作废，通知让他打开新版本，但新版本一直没有出现，流程卡住到第二天早上 | 发布后 | PR #1633 |
| 20261125-weekly-auto-full | 运行日志 | 导出器把重启后的续跑和改句重配都算成「返工 32 分钟、5 次重跑」 | 未标明 | 遗留 |
| 20261125-weekly-auto-rehearsal | 审核服务 | 经 tailnet 访问返回 403「不认识的主机名」 | 占用资源后 | `4652c23f` |
| 20261125-weekly-auto-rehearsal | 通知 | 在 SSH 会话里读不到钥匙串里的 Bark key 和邮件密码 | 预检 | `4652c23f` |
| 20261125-weekly-auto-rehearsal | 安装 | 重装后审核服务没有加载 | 占用资源后 | `0962692d` |
| 20261125-weekly-auto-rehearsal | 审核页 | 第一次演练的页面上看不出是演练 | 占用资源后 | `d4b75498`、`ad0055fe` |
| 20261125-weekly-auto-tracks-40 | L2 本篇用词约定 | 约定把 Mariners Church 和 Eric 保留成英文；已发布的页面写的是「水手教会」「埃里克」 | 未标明 | 提交 `6c80a02b`，PR #1629 |
| 20261125-weekly-auto-tracks-40 | 监控 | 从另一台 Mac 用一条长 SSH 连接盯进度，连接中途断开 | 未标明 | — |
| 20261126-feedback-catalog-podcasts | 统计目录 | 四期播客与 11-01 证道新音轨 `unknown_source` | 发布后 | — |
| 20261126-feedback-catalog-podcasts | 目录构建 | 构建器拒绝：11-08、11-15 证道六条已登记行「cue 绑定变化」 | 预检 | — |
| 20261126-feedback-catalog-podcasts | 核验 | 冒烟 `/api/session` 429 | 未标明 | — |
| 20261126-prod-static-heading | 播客 B | 重出英文对照找不到 `english-source.json`，随后找不到 `window-approval.json` | 占用资源后 | — |
| 20261126-prod-web-header-align | 合并前 CI | 开发版 CSS 前缀检查、原生依赖范围检查失败 | 预检 | `90bc6751` |
| 20261126-prod-web-header-align | 冒烟 | 播客页 `/api/session` 交替 400／200 | 发布后 | — |
| 20261126-weekly-auto-poster-dev | 海报收据 | 三种语言的收据都记成人工看过，实际只有中文预览被用户看过 | 发布后 | 文档 PR |
| 20261126-weekly-auto-poster-dev | 批准记录 | `poster-approval.json` 的依据写的是「页面上的提交算正式结论」，没有写海报上传那一条决定 | 发布后 | — |
| 20261126-weekly-auto-publish-dev | runbook 10.7 | 对齐步骤里「重新封存」排在「目录绑定」之前；按这个顺序部署会被拒（上周手工执行时因此失败两次） | 预检 | 本分支 |
| 20261126-weekly-auto-publish-dev | 结果文件 | 生产目录的 `outcome.json` 把所有非演练运行都写成「Layer 1 only」，`humanApproval` 只在停在英文表时为真 | 未标明 | 本分支 |
| 20261126-weekly-auto-publish-dev | 已发布页面（不是这次引入的） | 页面里有一个内联样式块，被站点的内容安全策略拦下，浏览器控制台报错 | 发布后 | 遗留 |
| 20261127-weekly-whisperx-l1 | — | `l1_whisperx` 调 adapter 报 `No module named numpy` | 未标明 | — |
| 20261127-weekly-whisperx-l1 | — | adapter 报 `token count 73 != 74` | 未标明 | — |
| 20261127-weekly-whisperx-l1 | — | 测试中新阶段找不到 runtime | 未标明 | — |
| 20261127-weekly-whisperx-l1 | — | `STAGES[:9]` 断言失败 | 未标明 | — |
| 20261127-weekly-whisperx-l1 | — | 旧 production 恢复时新阶段替换旧 `words.json` | 未标明 | — |
| 20261127-whisperx-timeline-ab | — | MFA 把 `wife` 拉到 6.99 秒 | 未标明 | — |
| 20261127-whisperx-timeline-ab | — | 27 个非单调起点、36 对重叠 | 未标明 | — |
| 20261127-whisperx-timeline-ab | — | `c0049` 报 `Invalid MFA phones timing` | 未标明 | — |
| 20261127-whisperx-timeline-ab | — | torchcodec 解码警告 | 未标明 | — |
| 20261127-whisperx-timeline-ab | — | 首版只有 1,391 词 / 75 单元 | 未标明 | — |
| 20261127-whisperx-timeline-production | — | 写候选包时 `artifact_missing` | 未标明 | — |
| 20261127-whisperx-timeline-production | — | 批准包 checks 是 `inherited_parent_approved`，发布器拒绝 | 未标明 | — |
| 20261127-whisperx-timeline-production | — | 类属性读不到实例字段 | 未标明 | — |

## 重复轮次：返工还是变更

<!-- 审核人在「归类」填 返工 或 变更。用户改主意、口径变化造成的重做是变更，不算返工。 -->
| 报告 | 阶段 | 重跑次数 | 重复轮次计算 | 归类 |
|---|---|---|---|---|
| 20261125-weekly-auto-full | l3.tts.ko | 1 | 27m32s | — |
| 20261125-weekly-auto-full | l3.finish.zh-Hans | 1 | 2m54s | — |
| 20261125-weekly-auto-full | l3.finish | 1 | 2m54s | — |
| 20261125-weekly-auto-full | l3.repair.zh-Hans | 1 | 2m05s | — |
| 20261125-weekly-auto-full | l3.sync.zh-Hans | 1 | 0m00s | — |
| 20261125-weekly-auto-full | gate.track.zh-Hans | 1 | 0m00s | — |
| 20261125-weekly-auto-tracks-40 | l1.preflight.setup | 1 | 0m00s | — |
| 20261126-weekly-auto-poster-dev | l4.config | 1 | 0m00s | — |
| 20261126-weekly-auto-publish-dev | l4.config | 1 | 0m00s | — |
| 20261128-weekly-auto | l3.tts.es | 1 | 23m08s | — |
| 20261128-weekly-auto | l3.tts.ko | 1 | 22m00s | — |
| 20261128-weekly-auto | l3.finish.ko | 1 | 3m37s | — |
| 20261128-weekly-auto | l3.finish.es | 1 | 3m17s | — |
| 20261128-weekly-auto | l3.finish.zh-Hans | 1 | 3m13s | — |
| 20261128-weekly-auto | l3.repair.zh-Hans | 1 | 0m15s | — |
| 20261128-weekly-auto | gate.track.zh-Hans | 1 | 0m11s | — |
| 20261128-weekly-auto | l3.sync.zh-Hans | 1 | 0m00s | — |
| 20261128-weekly-auto | l3.sync.ko | 1 | 0m00s | — |
| 20261128-weekly-auto | l3.sync.es | 1 | 0m00s | — |

## 候选改进

<!-- 审核人填后三列：决定写 接受／拒绝／推迟；接受的必须有 backlog ID 和验证信号，信号写成 `指标 比较符 数值`，指标名见 weekly.json 的 metrics。每周最多接受 3 条。可以自己加行。 -->
| 编号 | 来源 | 类别 | 改进 | 依据 | 决定 | backlog ID | 验证信号 |
|---|---|---|---|---|---|---|---|
| C1 | 20261125-weekly-auto-full | 质量 | 韩语音轨落后偏多，需要人听过再决定闸门要不要收紧，或者韩语在首次合成后加一轮按实测的口语化 | 最大落后 7.7 秒，97 句落后超过 3 秒；口语化之后估算时长仍是预算的 1.01 倍，半数句子被加速 | — | — | — |
| C2 | 20261125-weekly-auto-full | 质量 | 独立审计分片做 | 一次调用读 470 句，64 秒，只报 1 到 2 条；第 11 周人工派发的审计报 3 到 5 条 | — | — | — |
| C3 | 20261125-weekly-auto-full | 速度 | 三种语言的配音是依次做的，生产机 上约 1.3× 实时 | 每种语言 28 到 29 分钟，三条共两小时 | — | — | — |
| C4 | 20261125-weekly-auto-full | 速度 | 合轨里的整片视频编码可以推迟到发布前 | 每种语言合轨 3 到 4 分钟，`dub.mp4` 每个 1.3 GB；听审只用到 640 宽的预览 | — | — | — |
| C5 | 20261125-weekly-auto-full | 成本 | 记录 Opus 调用的 token | 上表多处「未记录」 | — | — | — |
| C6 | 20261125-weekly-auto-full | 流程 | 运行日志区分「续跑」「按听审意见重做」和「失败后重跑」 | 导出器把 32 分钟算成返工 | — | — | — |
| C7 | 20261125-weekly-auto-full | 预检 | 周六之前让人在手机上走一次整轨听审，包括退回一句 | 这四次演练的听审决定都是代理写的 | — | — | — |
| C8 | 20261125-weekly-auto-paid-transcription | 成本 | 结算金额对照一次 OpenAI 用量页，确认估算单价 | 账本里的 0.43 美元来自配置里的估算单价 | — | — | — |
| C9 | 20261125-weekly-auto-paid-transcription | 质量 | 转写提示词加入本篇经文与术语 | 用通用提示词时，与第 11 周（人工整理提示词）的转写逐词相似度 0.9915，49 处不同；句表 470 句对 462 句 | — | — | — |
| C10 | 20261125-weekly-auto-paid-transcription | 成本 | 预算账本按花钱当天所在的周分周 | 这次在 11-25（第 48 周）花的钱记进了第 47 周的账本，因为账本当时按证道所属的周六分周；演练或补跑旧文件会绕开当周上限 | — | — | — |
| C11 | 20261125-weekly-auto-rehearsal | 预检 | 第一次真实周六前，在 launchd 环境下验证一次付费转写 | 付费转写从未在这条路径上执行，只做了启动器的本地配置校验 | — | — | — |
| C12 | 20261125-weekly-auto-rehearsal | 质量 | 转写提示词加入本篇经文和术语；在英文表给人看之前加一步机器修订建议 | 没有人工修订时 462 句里 63 句两遍不一致；第 11 周代理做了 24 处修订和 4 处合并 | — | — | — |
| C13 | 20261125-weekly-auto-rehearsal | 流程 | 把整轨听审、学习内容、发布授权、发布后确认接到驱动 | 页面已有，驱动只接了两步 | — | — | — |
| C14 | 20261125-weekly-auto-rehearsal | 预检 | 把其余讲员的声音文件放到生产机 | 开工确认页显示 生产机 上只有 Eric Geiger 和 John Thomas 的声音文件就位 | — | — | — |
| C15 | 20261125-weekly-auto-rehearsal | 流程 | 安装命令自带安装后检查 | 重装后服务没加载，要另跑状态命令才发现 | — | — | — |
| C16 | 20261125-weekly-auto-tracks-40 | 预检 | 跑一次整篇长度的演练 | 这次只有 40 句、12 片翻译；整篇约 47 片乘三种语言，并发和订阅限额都没有试过 | — | — | — |
| C17 | 20261125-weekly-auto-tracks-40 | 速度 | 配音是三种语言依次做，生产机 上约 1.5× 实时 | 157／144／164 s 配 40 句 | — | — | — |
| C18 | 20261125-weekly-auto-tracks-40 | 质量 | 每次发布出现新的固定译名时给 `established-terms.json` 补一行 | 本次的 Mariners／Eric | — | — | — |
| C19 | 20261125-weekly-auto-tracks-40 | 流程 | 整轨听审里的「要求修改」自动改句重配 | 目前只记下决定并通知 | — | — | — |
| C20 | 20261125-weekly-auto-tracks-40 | 流程 | 记录 Opus 调用的 token 和次数 | 上表多处「未记录」 | — | — | — |
| C21 | 20261126-feedback-catalog-podcasts | 流程 | 播客发布清单加统计目录同步，并在 `sfa_publish_gate` 里对每条音轨请求 `/api/session` | 四期播客漏同步约四周 | — | — | — |
| C22 | 20261126-feedback-catalog-podcasts | 预检 | 构建器对「已登记但 cue 来源不同」的旧行给出明确选项（保留或迁移），而不是直接失败 | 六条手工旧行挡住构建 | — | — | — |
| C23 | 20261126-feedback-catalog-podcasts | 质量 | 决定六条手工旧行是否迁移到字幕 cue | 同一周证道新旧口径不同 | — | — | — |
| C24 | 20261126-prod-static-heading | 预检 | 原地替换在部署 A 之前先离线跑一遍 B（演练模式），并检查 Layer 1 来源可读 | 播客窗口因来源路径多开了约 1.5 分钟 | — | — | — |
| C25 | 20261126-prod-static-heading | 流程 | 把「列出所有绑定 release 哈希的文件并一起重绑」（公告、收据、对齐、手册、英文对照）收进 `published_page_replace` | 证道页 16 个文件靠手写驱动重绑 | — | — | — |
| C26 | 20261126-prod-static-heading | 质量 | 查明播客页 `/api/session` 400 | 20261126-prod-web-header-align 冒烟 | — | — | — |
| C27 | 20261126-prod-web-header-align | 质量 | 查明播客页 `/api/session` 400（疑似反馈目录未同步 11-22 播客） | `smoke-if-i-had-more-time-jesus-will-return-*.json` | — | — | — |
| C28 | 20261126-weekly-auto-poster-dev | 质量 | 第一次正式开海报时，由人在手机上把三种语言的候选都看一遍再批准 | 本次韩语、西语没有人看过 | — | — | — |
| C29 | 20261126-weekly-auto-poster-dev | 速度 | 海报上传复用发布阶段刚取的线上现状 | 取线上现状 91 秒，发布阶段几分钟前刚取过一次 | — | — | — |
| C30 | 20261126-weekly-auto-poster-dev | 流程 | App 里核对这条公告 | 这次只核对了文件 | — | — | — |
| C31 | 20261126-weekly-auto-publish-dev | 预检 | 在生产机 生产机 上走一次发布前这一段（到等授权为止） | 这次在 另一台机器 上跑；生产机 上的 node、发布凭据和 12 GB 磁盘占用没有实测 | — | — | — |
| C32 | 20261126-weekly-auto-publish-dev | 流程 | 研读手册条目和统计目录接进自动流程，或者明确不做 | 七件套里这两件每周仍要人工补；统计目录补之前本页的统计接口返回 400 | — | — | — |
| C33 | 20261126-weekly-auto-publish-dev | 速度 | 取线上现状可以缓存 | 104 秒、约 4 GB，每次发布重取 | — | — | — |
| C34 | 20261126-weekly-auto-publish-dev | 质量 | 发布后确认之前加一次浏览器冒烟 | 门禁和回读只核对文件，不看页面能不能播 | — | — | — |
| C35 | 20261126-weekly-auto-publish-dev | 质量 | 页面的内联样式和站点策略对齐 | 上表第三行 | — | — | — |
| C36 | 20261128-weekly-auto | 质量 | 英文表批准页默认展开 `disagree` 第二遍差异，尤其数字与人名 | 本轮一个词导致发布后返工计划 | — | — | — |
| C37 | 20261128-weekly-auto | 流程 | 统计目录随每周发布自动重建+部署（含旧周漂移的显式重绑流程） | 手工 3 分钟 + 旧两周需人工判断 | — | — | — |
| C38 | 20261128-weekly-auto | 速度 | 同步门的重配代价：先估算整条是否超时，再决定重配批次；或按批次增量重配 | 韩/西各整条重配 22–23 分钟，占总墙钟约 21% | — | — | — |
| C39 | 20261128-weekly-auto | 预检 | 手册绑定前核对「手册经文范围 vs 页面元数据」 | 本轮在候选最后一步才失败 | — | — | — |
| C40 | 20261128-weekly-auto | 流程 | 听审覆盖方式（`declared`）在发布授权页显式展示并要求确认 | 三条收据均为 `whole_track / declared` | — | — | — |
| C41 | 20261128-weekly-auto | 运维 | 某台机器的通知账户 失效 key 换掉或删除 | 每条通知 3 次 400 | — | — | — |
| C42 | 20261128-weekly-auto | 速度 | 监督/开发操作避开 TTS 窗口，或把审核服务与测试放到 另一台机器 | 中文配音 1.011× vs 后续 0.71–0.75× 实时 | — | — | — |
| N1 | 20261127-weekly-whisperx-l1 | 预检 | 用真实 Drive 文件从头跑一次到英文表的完整演练，再依靠真实周六运行。 | 该报告写明只验证了 `l1_whisperx` 到 `l1_anchor build`，完整演练 `not_run` | — | — | — |
| N2 | 20261127-weekly-whisperx-l1 | 质量 | 确认审核者接受 WhisperX 分词后的英文表文本；不接受则改为对齐已批准文本。 | 同一报告记录 6,124 词对 whisper-1 的 6,136 词 | — | — | — |
| N3 | 20261127-weekly-whisperx-l1 | 流程 | 回滚到 `whisper-1` 时按新 run 或显式清理 `raw-whisperx.json`，避免新旧时间轴混用。 | 同一报告的「回滚」一条 | — | — | — |
| N4 | 20261127-whisperx-timeline-ab | 质量 | 先做两期 shadow 加人工抽查，再决定是否切默认；人工词级听审尚未做。 | 该报告状态 `machine_ab_requires_human_timing_gold` | — | — | — |
| N5 | 20261127-whisperx-timeline-ab | 预检 | WhisperX 运行时与生产轻量环境隔离，并加受控 worker 和模型缓存预检。 | 该报告的预检一条 | — | — | — |
| N6 | 20261127-whisperx-timeline-ab | 流程 | 把对齐、MFA、评分串成一个工具，输出导出器认识的固定摘要。 | 该报告写明导出器没识别自定义产物名，报告是手写的 | — | — | — |
| N7 | 20261127-whisperx-timeline-production | 预检 | 把 WhisperX 运行时路径写进 runbook 和环境预检，不依赖忽略目录里的实验环境。 | 该报告的运行环境一条 | — | — | — |
| N8 | 20261127-whisperx-timeline-production | 质量 | 连续监控精确分块失败率，并抽查窗口首尾、专名、数字、否定和掌声边界。 | 该报告的质量与精度两条 | — | — | — |
| N9 | 20261127-whisperx-timeline-production | 流程 | 候选包生成并入 `sfa.py` 的预检，并让工具输出导出器认识的结果文件。 | 该报告的流程与报告两条 | — | — | — |

## 前端

前端数值是私有运营资料，不进本页（[使用统计](../../../sermon-app-usage.zh.md)规定不提交 Git）。本周三份报表在私有证据库 `frontend/<周>/`，带前端数值的私有周汇总在 `weekly/<周>/`。审核人在此只写结论：

待填写。

## 采集缺口

- `20261125-weekly-auto-full`：私有证据未上传。
- `20261125-weekly-auto-paid-transcription`：复盘不是八项骨架，错误和改进没有进表；私有证据未上传；journal 里未收尾的阶段：wait.review。
- `20261125-weekly-auto-rehearsal`：私有证据未上传。
- `20261125-weekly-auto-tracks-40`：私有证据未上传。
- `20261126-feedback-catalog-podcasts`：私有证据未上传。
- `20261126-prod-static-heading`：私有证据未上传。
- `20261126-prod-web-header-align`：私有证据未上传。
- `20261126-weekly-auto-poster-dev`：私有证据未上传；journal 里未收尾的阶段：wait.confirm。
- `20261126-weekly-auto-publish-dev`：私有证据未上传；journal 里未收尾的阶段：wait.confirm。
- `20261127-weekly-whisperx-l1`：不是导出器生成的（无 manifest），没有可比数值；复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261127-whisperx-timeline-ab`：不是导出器生成的（无 manifest），没有可比数值；复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261127-whisperx-timeline-production`：不是导出器生成的（无 manifest），没有可比数值；复盘不是八项骨架，错误和改进没有进表；私有证据未上传。
- `20261128-weekly-auto`：复盘不是八项骨架，错误和改进没有进表；私有证据未上传。

## 证据边界

- 本页只汇总已入库的运行报告；不在仓库里的运行不在本页。
- 代码与测试、发布与 HTTP、浏览器渲染、设备播放、场地验收是分开的状态；本页的数值不证明后两者。
- 私有证据（译文、审核表、听审结论、反馈正文）在私有证据库，本页只引用计数和哈希。

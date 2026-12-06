# 审核页上云：只读板与决定回传（设计）

状态：**设计稿（2026-11-28）。** 本页只定义边界、三条接口契约和两份安全规则；没有创建 Firebase 项目、没有部署、没有把任何写路径交给云端。今晚的 `20261128-sermon` 仍完全在本机跑。

相关：[人工审核页与通知](review-gates-and-notifications.zh.md)、[四层合同](../multilingual-production-interfaces.zh.md)、[实时字幕的 Firebase 公开查看器](../../experiments/local-live-poc/FIREBASE_PUBLIC_VIEWER.zh.md)（本设计复用的出站发布模式）。

## 一、边界

云端只做两件事：**给人看**、**收意图**。状态只有一个写入者：生产机。

```
生产机 mbp16（唯一写状态的地方）
  │ ① hub-view 快照：覆盖写，小 JSON
  ▼
Firebase RTDB ──── 只读订阅 ────▶ 多人查看（手机 / 电脑）
  ▲
  │ ② decision-intent：每个审校人一条，只追加
  │
生产机拉取 → 核对 revision + bindings 哈希 → 写本地收据
  │ ③ decision-receipt：applied / rejected_stale / rejected_invalid / duplicate
  ▼
Firebase 只显示镜像「已应用 / 被拒」，永不自己把门改成 applied
```

四条不变量（都与现有审核设计一致）：

1. **页面提交的是意图，不是收据。** 收据只能由生产机在本机核对哈希后写。
2. **云端永不产生批准。** 镜像里没有 `applied` 的来源，只能回放生产机写下的回执。
3. **时间以生产机为准。** 云端时间只用于显示。
4. **自报听审仍是自报。** 多人各听一遍是流程约束，不是设备或现场证据。

## 二、通道 A：`hub-view-v1`（生产机 → 云端，覆盖写）

- 契约：[`review-hub-view-v1`](../../schemas/review-hub-view-v1.schema.json)（与 `sermon-review-*-v1` 分开命名，避免把「本机审核」和「云端视图」混成一份合同）
- 示例：[`hub-view.json`](../../services/review-hub/examples/hub-view.json)
- 内容：`production`、`episode`、`worker`、`progress`（当前层/阶段、五层状态、每语句子数与配音数）、`gates`（含 `revision`、`state`、`waitingOn`、`submittedBy`）、`receipts`、`counts.pendingIntents`
- 发布时机：阶段变化立即发，窗口内每 20–30 秒补一条心跳；`sequence` 单调递增，读取端只认更大的 `sequence`
- 大小上限：单条约 32 KB（`gates` ≤ 32、`receipts` ≤ 50、`locales` ≤ 6）
- **脱敏**：不写本机路径、内网地址、主机名、服务账号、邮箱地址（只留显示名）、bindings 哈希、媒体直链。媒体是否上云见 §8 阶段 C。
- **陈旧判定**：读取端用 `pushedAtMs`，超过 90 秒显示「生产机已 N 秒没上报」，不把旧快照当现状。

## 三、通道 B：`decision-intent-v1`（浏览器 → 云端，只追加）

- 契约：[`review-decision-intent-v1`](../../schemas/review-decision-intent-v1.schema.json) 与示例 [`decision-intent.json`](../../services/review-hub/examples/decision-intent.json)
- 关键字段：`intentId`（客户端生成，8–64 字符）、`gateId`、`revision`、`bindings`（页面当时看到的哈希，原样带回）、`verdict`、`checks`、`payload`、`note`（≤ 4000 字符）、`idempotencyKey`（16–64 字符）、`submitter{uid,display,emailVerified}`、`client{submittedAt,userAgent}`
- 身份：由 Firebase Auth 决定 uid；`display` 只是显示名；自定义 claim `reviewer=true` 才能写，且 `emailVerified` 必须为真
- 幂等：同一 `idempotencyKey` 只应用一次；改主意 = 新意图（旧意图永久保留）
- 上限：`payload` 顶层 ≤ 200 个键；文档远低于 Firestore 1 MiB 限制；云端不做业务判断
- 云端**不写** `state`、不写 `applied`、不产生收据。

## 四、通道 C：`decision-receipt-v1`（生产机 → 云端，镜像）

- 契约：[`review-decision-receipt-v1`](../../schemas/review-decision-receipt-v1.schema.json) 与示例 [`decision-receipt.json`](../../services/review-hub/examples/decision-receipt.json)
- 四种 `kind`：

  | kind | 含义 | 生产机做了什么 |
  |---|---|---|
  | `applied` | 通过核对并生效 | 写本机收据、驱动应用 |
  | `rejected_stale` | revision 或哈希已变 | 拒绝，不产生批准；驱动按现文件重开新版本 |
  | `rejected_invalid` | 结构或绑定不合法 | 拒绝，零影响 |
  | `duplicate` | 同一门已有决定应用 | 记录在案，不重复应用 |

- **权威副本在本机**：`artifacts/weekly-auto/<production>/gates/<gate>/decisions/`；云端 `receiptSha256` 指向本机收据文件的哈希。
- `identity.source` 如实写断言来源：`firebase-uid`（云端断言，本机未验证签名）、`tailscale`（Serve 注入）、`local`。不把「云端说他是谁」写成「本机已验证」。

## 五、安全规则

### 5.1 Realtime Database：只有发布者能写视图

文件：[`services/review-hub/database.rules.json`](../../services/review-hub/database.rules.json)

- 全局默认拒绝；`view/$production` 的读要求 `auth.token.reviewer == true`，写要求 `auth.token.reviewPublisher == true`
- `sequence` 不得回退；`pushedAtMs` 不超过 `now + 60 s`；每个字段单独校验并有 `$other: false`
- 早期快照可能还没有门或回执，`gates`/`receipts`/`locales` 不强制非空，改由发布器按 JSON Schema 校验，避免 `[]` 被 `hasChildren` 拒绝
- 发布器沿用实时字幕那套 **service account impersonation**（`gcloud auth print-access-token --impersonate-service-account`，token 缓存 45 分钟，不下载 JSON key、不进日志）。已知限制：OAuth 服务账号 token 以管理员身份绕过 RTDB 规则，路径收敛依靠「发布器只写 `/view/<production>`」+ 独立项目，规则只是纵深防御。

### 5.2 Firestore：意图只追加，回执只由生产机写

文件：[`services/review-hub/firestore.rules`](../../services/review-hub/firestore.rules)

| 路径 | 读 | 写 |
|---|---|---|
| `productions/{p}/gates/{gateId}` | `reviewer` | 禁止（生产机用 admin 同步门修订） |
| `productions/{p}/intents/{intentId}` | `reviewer` | `create` 需 `reviewer` + `submitter.uid == auth.uid` + `revision == 当前门修订` + 字段白名单与长度上限；`update`/`delete` 永远禁止 |
| `productions/{p}/receipts/{intentId}` | `reviewer` | 禁止（生产机 admin 写镜像） |
| `productions/{p}/presence/{uid}` | `reviewer` | 仅本人（阶段 B 的「在场」预留） |

- 门修订镜像的作用：明显过期的意图在**进库前**就被规则拒绝；生产机拉取时仍会再核对一次 revision 与 bindings，双保险。
- 自定义 claims：`reviewer`、`reviewPublisher`；邮箱必须已验证。
- **未验证**：这两份规则还没有在 Firebase Emulator 跑过。部署前必须补模拟器用例（至少：允许/拒绝写、uid 冒充、过期 revision、超长 note、update 被拒），并把结果写进运行报告；本页不声称规则可用。

## 六、生产机侧流程

1. **发布器**（待写 `tools/ops/hub_publish.py`）：读 `Store.index()` 与各门汇总 → 脱敏 → 覆盖写 RTDB → 同步门修订镜像到 Firestore。失败只记日志，不阻塞生产。
2. **拉取器**（待写 `tools/ops/hub_intents.py`）：每 15–30 秒取新意图，按顺序核对：schema → 门是否 open → `revision` 是否当前 → `bindings` 与本地文件哈希逐一比对 → 幂等键去重 → 记录身份断言。全过才进入现有 `record_decision` + 驱动应用；任何一步不过只写回执。
3. **回执回传**：写 Firestore `receipts/{intentId}` 镜像，顺带刷新快照。
4. 云端不可达时生产照跑；恢复后按序核对，过期意图一律 `rejected_stale`。

| 失败场景 | 行为 |
|---|---|
| 云端不可达 | 生产不受影响；查看页显示「生产机离线」；意图积压 |
| 生产机离线 | 意图只排队；回来后逐条核，过期即拒 |
| 两人批同一门 | 先核对过的应用；第二条回执 `duplicate`，页面显示「X 已应用，你的结论记录在案」 |
| 版本已变 | `rejected_stale` + 驱动重开新 revision（现有逻辑） |
| 意图被篡改 | `rejected_invalid`，零影响 |
| 重复提交 | 幂等键去重，只应用一次 |
| 时钟偏差 | 状态与回执时间一律用生产机时钟 |

## 七、页面（契约之后）

三层，按阶段实现：

1. **查看页（只读）**：与今天 HUB 同构——五层条 + 每语进度 + 各门状态 + 「生产机最后上报 N 秒前」。订阅 RTDB 小快照，无需登录以外的写权限；`noindex`；读不到快照时显示「没有快照 / 生产机离线」，不是空白页。
2. **提交态**：页面提交后只显示 `submitted`——「已提交，等生产机核对」；回执到达才变 `applied` 或 `rejected`。被拒显示原因和「打开新版本」；重复提交显示「你已提交过，X 已应用」。
3. **多人**：门卡片显示 `waitingOn` 与 `submittedBy[]`（显示名 + 结论 + 时间）；认领/在场留在阶段 B（`presence` 规则已预留）；观察者只读。

约束：严格 CSP、无内联样式/脚本、深色优先、`noindex`；层与阶段的中文标签仍在 `apps/review-web`，服务端只给 id 和数据，避免把展示文案写进契约。移动端单列、进度用整数（`216 / 340`），不用百分比假精度。

## 八、阶段与验收

| 阶段 | 内容 | 验收 |
|---|---|---|
| A 只读板 | 发布器 + 云端查看页 | 关掉 Firebase 生产照跑；快照里没有任何本机路径/邮箱/哈希；两台设备看到同一 `sequence` |
| B 意图回传 | intents + 拉取器 + receipts + hub 状态 | 断云可恢复；伪造意图被拒且有原因；重复意图只应用一次；页面从不自称 `applied`；三条音轨并发审不串 |
| C 音频上云 | 审核用 MP3 走 Storage 签名 URL（可选） | 链接过期、Range 播放、流量计量；WAV 仍留本机。原始视频自 2026-12-01 起以 `source/episode.mp4` 一份上传到私有桶（内容寻址），开工确认与英文表页共用同一对象 |

每阶段结束按[运行报告](../test-run-retrospective.zh.md)出脱敏报告与 PR；任何阶段都不改变本机 gate 的语义。

## 九、未验证与风险

- 未创建 Firebase 项目、未部署、规则未过模拟器；本页与规则是设计稿。
- 身份强度：本机只记录云端断言，不验证 Firebase ID token 签名。要更强就在云端函数里给意图签 RS256、生产机存公钥验签；现阶段不值得。
- 多人 quorum 是流程约束，不是证据；「两人各听一遍」仍应记为自报覆盖。
- 成本：Hosting 免费档、RTDB 一次覆盖写很小、Firestore 每个意图一次写；主要成本在阶段 C 的音频流量。
- 隐私：uid、显示名、批注会进入云端；需要保留策略与可见范围决定（见「待定」）。
- 规则风格与 `services/feedback`、`services/push` 的默认拒绝一致。

## 十、待定

1. 查看范围：邮箱白名单，还是带不可猜 token 的链接？
2. 音频：只上状态（听审仍走 tailnet），还是审核 MP3 也上云？
3. 先 dev 项目验证还是直接上正式项目？

## 附录：本设计新增的文件

- `schemas/review-hub-view-v1.schema.json`、`schemas/review-decision-intent-v1.schema.json`、`schemas/review-decision-receipt-v1.schema.json`
- `services/review-hub/database.rules.json`、`services/review-hub/firestore.rules`、`services/review-hub/examples/{hub-view,decision-intent,decision-receipt}.json`
- `tests/test_review_cloud_contracts.py`（示例对 schema、规则默认拒绝与只追加的静态检查；模拟器用例待补）

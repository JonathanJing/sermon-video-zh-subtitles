# 生产进度与审核页托管到 Firebase

状态：**代码和测试已完成（2026-11-29），还没有部署，也没有在手机上走过一遍。** 部署步骤见 [infra/firebase/review](../../infra/firebase/review/README.zh.md)。本页只讲设计：为什么这样分、权威在哪、决定怎样回到生产机。审核页本身、决定格式和通知见[人工审核页与通知](review-gates-and-notifications.zh.md)。

## 要解决的问题

周六自动生产的总览页（进度）和八个审核页由生产机上的 `review_gate_server.py` 提供，经 Tailscale Serve 只在 tailnet 内可见。手机不在 tailnet、Tailscale 掉线或生产机休眠时，打不开页面，也看不到进度。用户在 2026-11-29 要求把这些页面放到 Firebase 上，作为和讲道页面分开的一类页面；登录方式选了 Google 账号（同日在决定卡上选定）。

## 决定

1. **单独的一类站点。** 新建 Hosting 站点（例如 `ai-for-god-sermon-review.web.app`），只放审核页，与给 App 和网页用户的讲道站点（`ai-for-god-sermon-audio`）分开：不同站点、不同 Firestore 命名数据库 `sermon-review`、不同私有存储桶、不同运行身份。讲道站点和它的目录、release、反馈数据库都不受影响。
2. **页面不改写法，换一个后端。** 页面仍用相对地址请求 `api/gates`、`api/gate`、`files/...`、`api/decisions`。在生产机上由本机服务回答，在 Firebase 上由 Cloud Function `sermonReview`（`services/review/`）回答，两边返回同样的 schema。同一套 `apps/review-web/` 两处都能用，Tailscale 入口保留作备用。
3. **生产机仍是唯一权威。** 云端只是镜像和信箱：它保存生产机推上去的任务，收下页面提交的决定并标为 `queued`，不写收据、不判断哈希是否和文件一致、不推进任何步骤。
4. **Google 账号登录，白名单邮箱。** 登录在函数里用 OAuth 授权码流程完成（不在页面里加载 Firebase 或 Google 的脚本，严格 CSP 不变）。只接受 Google 确认过的、在白名单里的邮箱；会话放在 HttpOnly、Secure、SameSite=Lax 的 `__session` cookie 里，有效 14 天，用 Secret Manager 里的密钥签名。

## 数据怎么流

```text
生产机                                      Firebase（sermon-review 数据库 + 私有桶）            手机
weekly_auto.py 打开审核任务
  └ review_cloud_sync.py（常驻，每 15 秒）
      push：总览 → reviewProductions/{生产}        ─────────►  函数读镜像 ───► 总览页、审核页
            任务 → reviewGates/{生产~步骤}                          媒体：短时签名地址（6 小时）
            页面数据和列出的媒体 → objects/<sha256>
      pull：reviewDecisions 里 state=queued      ◄─────────  POST api/decisions（登录后）
            → Store.record_decision（同本机服务）                 只接受当前版本、哈希原样带回、
            → 标 recorded 或 refused（附原因）                     每版只一个待处理决定
            → 启动驱动 apply，与本机服务相同
weekly_auto.py 核对哈希 → 收据 → 下一步
            push 新状态                          ─────────►  页面轮询看到「已应用」
```

- **决定的三步照旧分开显示。** 云端收下时页面显示「已存到云端，等生产机领取并核对哈希」；生产机记下后显示「等待本机核对哈希并生成收据」；驱动核对完显示收据和下一步。生产机拒绝（版本过期、已有决定、身份不在白名单）时页面显示原因，旧决定不产生任何批准。
- **双重核对。** 函数按与 `review_gates.validate_decision` 相同的规则先挡掉明显过期或缺项的提交；生产机领取时再按本机文件核对一次，以本机为准。生产机另有自己的审核人白名单。
- **身份如实记录。** 云端提交的审核人记为 `source: "google"`，收据里写成「某某 (google, review page)」。`humanApproval` 和演练标记照旧由生产机决定。
- **生产机离线时。** 决定留在 `queued`，生产机恢复后领取，只会记一次（同一幂等键返回同一个本机决定）。总览页显示「云端同步」的最后时间，超过 3 分钟提示决定会排队。
- **只上传页面要的东西。** 同步器只上传任务数据里点名、且位于该任务媒体目录内的媒体文件，按内容哈希命名、只建不覆盖；桶不公开，浏览器只拿到函数签发的短时地址。文件路径、日志、密钥不上传。

## 安全边界

| 位置 | 谁能读写 |
|---|---|
| Hosting 静态页（`apps/review-web/`） | 公开（代码本来就在公开仓库）；不含任何生产数据 |
| `api/*`、`files/*` | 只有登录且邮箱在白名单里的人；其余一律 401 |
| `sermon-review` 数据库 | 安全规则全部拒绝；只有函数的运行身份和生产机的 ADC 经 IAM 访问 |
| 私有桶 | 不公开；函数签发 6 小时的只读签名地址 |
| 会话 | 14 天；换掉 `REVIEW_SESSION_KEY` 即让所有会话失效 |

提交还要求 `Origin` 与站点一致、`Content-Type: application/json`、大小不超过 2 MB。站点加了 `X-Robots-Tag: noindex`。

## 保留期

镜像和决定带 `expiresAt`（60 天和 90 天），需在数据库上开 TTL；桶设 60 天删除。生产机上的原件、决定和收据不受影响，仍是正式记录。

## 不做什么

- 不把审核页并进讲道站点，也不让 iOS App 读这个数据库。
- 不在云端运行任何生产步骤；生产机关机时，页面能看进度、能提交决定，但什么都不会往下走。
- 不改审核页的判断规则、决定格式和通知规则；通知链接在装好同步器后改指向托管站点（`local.json` 的 `cloudReviewBaseUrl`），没装时仍是 tailnet 地址。

## 还没有验证的

部署、Google 登录、手机上播放签名地址的音频与拖动、从托管页提交一次决定并在生产机上生效：这些都要在部署后实测，结果写进运行报告。`tracker-remote-review-bridge.zh.md` 里的 Callable + 指令队列设计没有采用：现在的审核任务存储已经有幂等和版本核对，直接复用比另立指令合同少一层。

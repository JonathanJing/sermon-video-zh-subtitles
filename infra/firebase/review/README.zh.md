# 审核站点（Firebase）

周六自动生产的进度总览和审核页的托管站点，与讲道站点分开。设计见[生产进度与审核页托管到 Firebase](../../../docs/design/review-pages-on-firebase.zh.md)。

| 文件 | 作用 |
|---|---|
| `firebase.json` | Hosting 目标 `sermonReview`（静态页由 predeploy 从 `apps/review-web/` 同步到 `public/`，不构建）；`/api/**`、`/files/**`、`/auth/**` 转给函数 `sermonReview`（us-west1）；函数代码库 `review`（`services/review/`）；命名数据库 `sermon-review` 的规则 |
| `firestore.rules` | 全部拒绝：浏览器不能直接读写，函数和生产机经 IAM 访问 |
| `firestore.indexes.json` | 空：现有查询只用单字段条件 |

`.firebaserc`、`services/review/server-config.json` 只在本机，不进 Git。

`firebase-tools` 15 拒绝 `source`/`public` 指向项目目录之外（报 `outside of project directory`），所以这里让 predeploy 先把要部署的东西复制进本目录：`functions/` 来自 `services/review/`（并在那里 `npm ci`，否则分析源码时报 `Couldn't find firebase-functions`），`public/` 来自 `apps/review-web/`。两个目录都是每次部署前重建的暂存副本，不进 Git；要部署的内容仍以源目录为准。

## 第一次部署（在生产 Mac 上）

下面以讲道正式站所在的项目 `ai-for-god-caption-dev` 为例；换项目只需改 `PROJECT` 和配置里的名字。部署用 Node 22。

```bash
PROJECT=ai-for-god-caption-dev
SITE=ai-for-god-sermon-review
BUCKET=ai-for-god-sermon-review-private
SA=sermon-review-runtime@$PROJECT.iam.gserviceaccount.com

# 1. 数据库、TTL、私有桶（只建一次）
gcloud firestore databases create --database=sermon-review --location=us-west1 --project=$PROJECT
for group in reviewDecisions reviewGates reviewProductions; do
  gcloud firestore fields ttls update expiresAt --collection-group=$group --enable-ttl --database=sermon-review --project=$PROJECT
done
gcloud storage buckets create gs://$BUCKET --project=$PROJECT --location=us-west1 --uniform-bucket-level-access --public-access-prevention
printf '{"rule":[{"action":{"type":"Delete"},"condition":{"age":60}}]}' > /tmp/review-lifecycle.json
gcloud storage buckets update gs://$BUCKET --lifecycle-file=/tmp/review-lifecycle.json

# 2. 函数的运行身份：读写这个数据库、读这个桶、给自己签名（签发媒体地址）
gcloud iam service-accounts create sermon-review-runtime --project=$PROJECT
gcloud projects add-iam-policy-binding $PROJECT --member=serviceAccount:$SA --role=roles/datastore.user \
  --condition='expression=resource.name.startsWith("projects/'$PROJECT'/databases/sermon-review"),title=sermon-review-only'
gcloud storage buckets add-iam-policy-binding gs://$BUCKET --member=serviceAccount:$SA --role=roles/storage.objectViewer
gcloud iam service-accounts add-iam-policy-binding $SA --member=serviceAccount:$SA --role=roles/iam.serviceAccountTokenCreator --project=$PROJECT

# 3. Hosting 站点
firebase hosting:sites:create $SITE --project=$PROJECT
cd infra/firebase/review && firebase target:apply hosting sermonReview $SITE --project=$PROJECT && cd -
```

4. **Google 登录的 OAuth 客户端**（控制台，只做一次）：Google Cloud 控制台 → API 和服务 → OAuth 同意屏幕，用户类型「外部」、发布状态「测试」，把你的 Google 邮箱加为测试用户；→ 凭据 → 创建 OAuth 客户端 ID → Web 应用，已获授权的重定向 URI 填 `https://ai-for-god-sermon-review.web.app/auth/callback`。记下客户端 ID 和密钥。

```bash
# 5. 两个密钥（各按提示粘贴）：会话签名密钥用随机值，OAuth 密钥用上一步的
openssl rand -base64 48            # 复制输出，作为 REVIEW_SESSION_KEY
firebase functions:secrets:set REVIEW_SESSION_KEY --project=$PROJECT
firebase functions:secrets:set REVIEW_OAUTH_CLIENT_SECRET --project=$PROJECT

# 6. 函数配置：复制示例后填 oauthClientId 和 reviewers（你的 Google 邮箱）
cp services/review/server-config.example.json services/review/server-config.json
open -e services/review/server-config.json

# 7. 部署（predeploy 把 services/review 同步到 functions/、装好依赖，把 apps/review-web 同步到 public/）
(cd services/review && npm ci --ignore-scripts)   # 只为在 services/review 跑测试；部署不需要
cd infra/firebase/review
firebase deploy --only functions:review,firestore:sermon-review,hosting:sermonReview --project=$PROJECT
cd -
```

## 生产机上的同步器

同步器用这台 Mac 的 Application Default Credentials（`gcloud auth application-default login`，账户要能读写这个数据库和桶）。配置文件放在 `~/Library/Application Support/org.sermonvideo.weekly-auto/review-cloud.json`：

```json
{
  "projectId": "ai-for-god-caption-dev",
  "databaseId": "sermon-review",
  "bucket": "ai-for-god-sermon-review-private",
  "origin": "https://ai-for-god-sermon-review.web.app",
  "reviewers": ["你的 Google 邮箱"],
  "ownerEmails": ["你自己的 Google 邮箱"]
}
```

```bash
CONFIG="$HOME/Library/Application Support/org.sermonvideo.weekly-auto/review-cloud.json"
WORK=<生产 worktree，即 weekly-auto 的 --work-root>
.venv/bin/python tools/ops/review_cloud_sync.py --work-root "$WORK" --config "$CONFIG" --no-apply once   # 先推一次，看输出
.venv/bin/python tools/ops/review_cloud_sync.py --work-root "$WORK" --config "$CONFIG" agent install     # 常驻，每 15 秒
```

`agent install` 同时在 `local.json` 写入 `cloudReviewBaseUrl`，之后的通知链接指向托管站点；`agent uninstall` 撤掉常驻并恢复 tailnet 链接。日志在同目录 `cloud-sync.log`。

### 托管站点上的逐步保存（审核事件）

默认关闭：托管页照旧一个步骤一次提交。要让托管站点也收发审核事件（多人同时审、每一步立刻保存），按这个顺序做：

1. 先部署带 `api/events` 的函数和页面（上面第 7 步的同一条命令），并给新集合开 TTL：

   ```bash
   gcloud firestore fields ttls update expiresAt --collection-group=reviewEvents --enable-ttl --database=sermon-review --project=$PROJECT
   ```

2. 再在 `review-cloud.json` 里加 `"reviewEvents": true`，重启同步器（`agent install`）。

顺序反了页面会去请求还不存在的接口，事件留在设备上发不出去。关掉只需删掉这一项并重启同步器；已经存下的事件留在生产机的日志里。

启用后：托管页的事件先存进 `reviewEvents`（只创建、不改事件正文），站上的审核者之间立刻互相可见；同步器每一轮先把这些事件收进生产机的日志，再把每条事件的记录（审核人代号、内容键、在日志里的顺序）写回同一个文档，经 Tailscale 来的事件也写一份。生产机不在线时站点照常收事件，批准要等它回来核对。事件按单字段条件读取（`queue`、`order`），不需要新建复合索引。同步器把「登录身份 → 审核人」的对照表写在步骤镜像的 `reviewersJson` 里（来自生产机上的审核人名单），函数用它给还没同步的事件标出是谁做的，这张表不会发给页面。

没有启用时还有一条保护：有人已经经 Tailscale 在这一步留下审核事件之后，托管页的一次性决定会被生产机以 `page_outdated` 拒收，页面显示原因，不会盖掉别人的工作。

`ownerEmails` 是“我自己”的邮箱（可以写一个或多个）。**其它白名单邮箱提交决定时**，同步器会给这些地址发邮件，同时用这台 Mac 的 Bark key 推一条通知；只有我的邮箱提交时不发。每次只发一次，按本机 decisionId 去重；结果写进本期 `reviewer-activity.ndjson`、中央 `other-reviewers.ndjson` 和 `cloud-sync.log`。

## 验证

1. 手机上打开 `https://ai-for-god-sermon-review.web.app/`，应跳到 Google 登录，登录后看到最近一期的总览和「云端同步」时间。
2. 用不在白名单里的账号登录，应看到「这个 Google 账号不能查看审核页」。
3. 打开一个审核页，原声能播放、能拖动。
4. 在演练生产上提交一次决定：页面先显示「已存到云端」，15 秒内变成本机核对，再到已应用。

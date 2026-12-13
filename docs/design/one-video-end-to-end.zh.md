# 同一份视频：从入库到播放只做一个成品

状态：提案（2026-12-13，基于本周 20261212-sermon 的实跑）。本文只描述目标形态、要改的点与验收方式；没有声称已经实现下面所有条目。

## 一、今天的事实（2026-12-13 实测）

| 环节 | 现状 | 证据 |
|---|---|---|
| 源片 | h264 High 1080p30 + AAC 48k 立体声，分片 MP4，1847.14 秒，987,539,588 字节 | ffprobe；sha256 `4703151685…72d8` |
| 审核站 | 私有桶 `ai-for-god-sermon-review-private` 里按内容寻址存了同一份 `objects/4703151685….mp4` | 桶内对象，大小与本地一致 |
| 交付 | 公开媒体桶 `ai-for-god-sermon-media-prod/weekly/<pageId>/4703151685….mp4`，由私有对象**服务端复制**而来（0.1 秒，无本机重传、无重编码） | GCS 复制回执；Range 206 `video/mp4` |
| Hosting | 只放一条 302：`/pages/<pageId>/full-video-browser.mp4` → 媒体桶对象；站点上没有视频副本 | 线上 302 + CSP `media-src … storage.googleapis.com` |
| 目录 | v5 `sourceMode=per_target`，三个 target 各自声明 `editionId` / `sourceIdentitySha256` / `sourceMediaSha256` / `videoDelivery`，`videoDelivery.sha256` 与 `sourceMediaSha256` 同为 `4703151685…` | 线上 `multilingual-v5.json` |
| iOS | `fullVideoURL` 的三个条件满足（per_target 来源绑定、`mediaType != "podcast"`、delivery 字段合规） | 按 `MultilingualCatalog.swift` 的 validate 规则逐条模拟 |

也就是说，「同一份字节从头到尾」已经成立；剩下的重复只有两处：**私有桶与媒体桶各存一份相同对象**，以及**配置变更在增量发布路由里被静默丢弃**（本周第一次部署只更新了目录、重定向没上，改用整站 CLI 路由才生效）。

## 二、目标

一条视频，从入库到播放满足：

1. **一个成品**：入库时确定的那份可播文件；它的 sha256 就是目录里该页的 `sourceMediaSha256`。
2. **一次写入**：最多一次向对象存储写入；发布不重新上传、不重新编码。
3. **播放只读一处**：Hosting 只做 302，媒体桶是唯一的播放来源。

## 三、设计

### 1. 入库时定稿容器（只判定一次）

| 源片情况 | 处理 | 说明 |
|---|---|---|
| h264 + aac，且目标客户端可播（本周即是） | **原字节**，不处理 | 分片 MP4 在 iOS/Safari 有先例（`resi-20261018-broadcast` 同为分片） |
| 编码兼容但容器不利于网页渐进播放 | 一次 `ffmpeg -c copy -movflags +faststart` | 无损、秒级；结果 sha 作为成品哈希 |
| 编码不兼容（如 HEVC 目标要 h264） | 一次转码 | 这是唯一允许的「重新制作」，并且必须在入库时完成，之后不再重做 |

判定结果写进入库收据：源 sha、成品 sha、是否处理、命令与工具版本。页面 `sourceMediaSha256` 从此指向成品。

### 2. 单写与单读

- 成品放公开媒体桶：`weekly/<editionId>/<sha>.mp4`，对象名即哈希，天然幂等。
- 审核页在发布前不能读公开对象（会提前泄露），有两条路：
  - **推荐**：审核页用短时效签名直链读同一个对象（同一份字节，零复制）；这需要审核服务加签名能力。
  - **可接受**：保留私有镜像，发布时做 GCS 服务端复制（本周做法，0.1 秒、不占本机带宽），发布后按生命周期规则清理私有对象。
- Hosting 永远不放视频副本，只保留 302 与 `media-src` CSP。

### 3. 发布器必须处理配置差异

现状：`publication.publish(method='auto')` 在只改文件时走增量路由，而增量路由是**克隆上一版版本**，配置（redirects/headers/rewrites）不会跟随。本周因此多了一次部署。

建议：

1. 规划阶段比较候选快照的 `firebase.json` 与基线版本配置；有差异就不是「只改文件」。
2. 有配置差异时二选一：走整站 CLI 路由（本周用它修好了），或克隆版本后 `PATCH /versions/<v>?update_mask=config` 再 finalize、release。
3. 发布回执记录：是否带配置变更、走的是哪条路由、配置差异摘要。这样「只改配置」的部署不会静默无效。

## 四、迁移与验收

- 历史页：`tools/ops/prepare_v3_bucket_video_migration.py` 已实现「把 hosting 里的 `full-video-browser.mp4` 移出 + 加 302 + 校验只改了目录与配置」，可作为单页迁移模板；本周的 v5 版本做法见 `artifacts/sentence-first-agent/20261212-sermon-video/build_overlay.py`（未进 Git）。
- 新周更：开工确认增加「是否交付原片视频」；勾选时在入库阶段就按第三节定稿容器并上传，目录在封存阶段带上 `videoDelivery`，不再事后补一次部署。
- 验收（每次都要）：
  - 目录契约：`contract.video_matches_source` 与投影校验通过；本页三个 target 的 `videoDelivery.sha256 == sourceMediaSha256`。
  - 线上：`/pages/<editionId>/full-video-browser.mp4` 返回 302，跟随重定向后 Range 至少 `206 video/mp4`。
  - 回执：媒体桶对象名与 sha 一致、字节数一致；发布回执记录所走路由与配置差异。
  - 真机播放、浏览器播放与现场验收各自单独留证，不能互相替代。

## 五、未验证与风险

- **桌面 Chrome** 对分片 MP4 的渐进播放未验证；要网页也稳，就在入库时做那一次无损重封装。
- **签名直链**与**生命周期规则**都还没有实现；本周用的是「服务端复制 + 私有镜像保留」。
- **真机**没有实际播放测试；本周只验证了目录契约、302 与字节可达。
- 审核页当前读的是审核站私有桶里的镜像；若改用公开桶对象，需先解决发布前的可见性。

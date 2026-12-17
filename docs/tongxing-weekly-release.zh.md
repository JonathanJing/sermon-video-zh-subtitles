# 同行每周内容发行

本流程接收既有生产脚本生成的单周候选包，保存完整历史目录，再核验发布后的公共资源。它不调用模型、不重新生成音频、不授予内容审核或现场同步批准，也不创建或替换现有定时任务。Drive 证道的自动开工、人工接手及续跑见[周更操作指南](weekly-auto-production.zh.md)，其他来源见[本地生产手册](codex-local-production-runbook.zh.md)。

2026-12-19 起，指定 Drive 文件夹中新接收的单讲员正式证道默认使用 Gemini Transcribe 1（en-US）和 v6 时间轴。制作发布候选时，按接收日的 `YYYYMMDD-sermon` 记录核对英文包、时间轴和人工批准收据。2026-12-13 证道仍绑定原单期记录 `20261212-sermon`。发布重试沿用原来源和英文包摘要，缺少批准或绑定变化时回到对应生产阶段处理。

正文核查日期：2026-10-22；2026-10-28 同步音频门禁：音频机器听审已退役，人工整轨 1× 听审（`audio-human-review-receipt-v5`）是唯一音频收据。当前 registry／`weekly.json` 流程是 Layer 4 的 legacy adapter。Production 多语言周更输入同一 `targetLocale` 的有效 `Target-Language Candidate` 和 `Target-Language Audio Package`，文字按人工审核或有效的[文本机器质检豁免](machine-quality-waiver.zh.md)生成，音频按人工整轨 1× 听审收据生成逐语言 Release。当前目录以 [Catalog v3](../schemas/sermon-multilingual-catalog-v3.schema.json) 为人工审核基数、[v4](../schemas/sermon-multilingual-catalog-v4.schema.json) 增加文字机器质检、[v5](../schemas/sermon-multilingual-catalog-v5.schema.json) 汇聚跨来源 family；两端优先读取 v5→v4→v3。Release schema v3 提供四产物合同，v4 增加文字机器质检，历史 v2 继续可读；`/releases-v2/` 同时承载 v2/v3，`/releases-v4/` 承载 v4，旧 `/releases/` 保留 v1 兼容。纯文字发行也必须由同语言 Layer 3 显式记录 `audio_unavailable`，且先确认 Web/iOS 都支持该能力。旧 v1/v2 CLI 不能作为正式 v3 周更证据。`published_http_verified` 不反向提升翻译、音频或现场审核状态。

## 每周路径

来源完整可用 → 现有流程生成候选 → 内容审阅与对应音轨收据 → 自动生成并绑定听音定位指纹 → 在正式站完整快照上追加对应 Release／Catalog 候选 → 检查历史文件与目录差异 → 资产先发、适用的 v5/v4/v3 目录最后原子更新 → HTTP 文件核验 → Firebase App 和同版本 iOS App 刷新选页／播放验收 → 三语页面发布与 HTTP 核验阶段完成后，制作中／韩／西三语海报（分别验收）。每周只更新内容；客户端出现不支持的新 schema、语言或能力时才安排 App 版本更新。

对听众而言，每周目标是从 App 的“选择证道”进入本周内容，在原有界面中观看视频、切换已发布语言、收听配音和阅读文稿；单独的 `/pages/<pageId>/index.html` 只是资产地址与浏览器兼容入口。HTTP 核验可先记录 `published_http_verified`，但本周 App 交付须另外核对 Web App 根路径及原生 iOS 的目录展示、页内播放，并在实际安装版本上验收。未分发的新二进制不能视作用户手机已经拥有本周页面。

周次、source route 和 source ID 共同决定内容项。同一周的直播归档与独立 YouTube 视频分别保留。已存在的源身份不能借同一个 page ID 改写。音频与审核声明沿用各页原始数据，不因进入发行清单而升级。

正式多语言目录的页面名称采用默认内容语言已批准的「系列名 · 本篇标题」，例如「启示录：耶稣带来的安慰与盼望 · 耶稣配得」。`multilingual-v3.json` 的 `pages[].title` 供 iOS 选页列表和本周页头直接读取；只改目录元数据即可让已安装的 App 在刷新目录后显示新名称。每周发布前用同语言 `content/<pageId>/<locale>.json` 的 `series`、`title` 校验该字段，不能只写简称或从未审核文字另造系列名。本篇标题已在[系列各篇标题表](series-sermon-titles.zh.md)登记且英文标题与来源一致时，直接采用表中三语标题，不再单独批准标题。

### 文字机器质检周次：v4 目录与 v3 投影

按[文本机器质检豁免](machine-quality-waiver.zh.md)自动发布的语言走四层封存（`build_full_video_app_release.py seal` 与托管发布），不走下面的 v3 组装器；音频自 2026-10-28 起仍须人工整轨 1× 听审，不随文字豁免自动放行。封存写出 `/releases-v4/<pageId>/<locale>.json`、`/multilingual-v4.json`，并把 `/multilingual-v3.json` 写成 v4 去掉文字机器质检语言后的投影：旧版 iOS 看到的目录与上周相同，新版网页和 iOS 先读 v5，再回退 v4/v3，显示“机器质检”标签和披露文案。两份目录一起比较交换、一起回读；只会改 v3 的旧组装器遇到带 v4 的基线会拒绝。字段见 [四产物公开交付](layer4-four-product-public-delivery.zh.md#文字机器质检发布release-v4--catalog-v4)。

### 同一讲道、不同视频来源：v5 family 页面

中文与西语／韩语等 target 若绑定不同 L1 或视频，使用 `multilingual-v5.json` 的 `per_target` family；用户在一个 `page.id` 中切换语言，各 target 继续引用自己的 `editionId`、release/content、来源哈希、视频和定位。网页与新版 iOS 先读 v5；v4 兼容投影仍按 edition 显示为两个来源页面，v3 仍只含人工审核 target。海报二维码编码 target edition 以兼容 v4 fallback，v5 reader 会把这个 edition 深链映射回 family；App announcement 的 `pageID` 仍指向 family，收据与实际资源校验仍绑定 target edition。具体身份和晋升限制见[四产物公开交付的跨来源单页](layer4-four-product-public-delivery.zh.md#跨来源单页catalog-v5)。

这类周更必须从当场取得的完整 production baseline 构造原子候选：同一 Hosting 版本更新受信任 reader runtime、缺失的视频精确 302、v5/v4/v3 三份目录及 seal report；edition 的 release、content、字幕、音轨、学习产物和 sidecar 字节保持不变。部署前比较 live version 与三份目录基线，部署后按本次 Firebase version 回读三份目录。任何 target 的 edition/source/media/video 交叉不一致都停止发布。

Dev 验证同一流程时，从 Dev 的完整实时 baseline 起步；缺少已公开的 edition 文件可由 `prepare_mixed_source_catalog_overlay.py --environment dev --asset-source <已封存候选>` 按 release 哈希与来源 seal 逐项导入。候选中的视频 `storageUrl` 必须指向 Dev 媒体桶，先核对对象大小、校验和与 Range，再用生成的 `publish-config.json` 走受保护的 Hosting 发布。Dev 原有页面和文件不可用 Production 整站快照替换；私人生产数据不进入 Dev。


<a id="v3-周更发布清单与验收"></a>

### legacy v3 周更发布清单与验收

本节保留人工审核 v3 stage adapter 的文件数和操作合同，不覆盖上文的 v4 封存及 v5 family 路径。对这一 adapter，清单优先于下文仅适用于 `weekly.json` 的 legacy 命令。当前仓库的 `assemble_multilingual_hosting.py`、`deploy_multilingual_hosting.py`、`verify_multilingual_hosting.py` 仍只处理 v2 Catalog／v1 Release；在 v3 入口实现并通过定向测试前，不得用这些命令部署新周后宣称两端已经刷新可用。

[9/27 专用 L4 adapter](sep27-full-video-app-layer4.zh.md#命令与输出) 的 `seal` 只生成单页 catalog，不能直接覆盖完整旧目录。它的 `published_http_verified` 包只绑定 12 项资产 GET／SHA 收据；最终包和合并后 catalog 的第二次部署核验、音频 Range 与 App 验收仍须分别完成。该专用输出不能替代下列完整周更 stage 合同。

### 正式三语周更文件数合同

已发行的 Hosting 视频周次沿用 `three_locale_full_video_v1`：**21 个新周 Hosting 资源 + 1 个更新的 `/multilingual-v3.json` = 22 个 Hosting 文件**。新的 bucket 视频周次使用 `three_locale_bucket_video_v2`：**20 个新周 Hosting 资源 + 1 个更新的 catalog = 21 个 Hosting 文件，另有 1 个不可变 Cloud Storage 视频对象**；合计处理 22 个 Firebase 资源，但不可把它写成 22 个 Hosting 文件。两个配置都只约束单周增量，既有完整站点、客户端代码、海报和 Dev dry run 分别计数。

从模拟链接到 Layer 1–4 的快速测试使用独立的 [Firebase Dev 四层演练](firebase-dev-four-layer-bucket-dry-run.zh.md)。它按正式周资源的 20+1+1 形状验证资产，再额外更新 1 个 Dev App 演练周次指针；**App 内选页、三语切换与播放是演练通过条件**，独立 HTML 仅供调试。模拟包不取得正式人审资格，也不写入 Production catalog。

| 资源 | 数量 | 固定路径 |
| --- | ---: | --- |
| 完整视频，旧配置 | 1 Hosting | `/pages/<pageId>/full-video-browser.mp4` |
| 完整视频，新配置 | 1 bucket 对象、0 Hosting 文件 | `https://storage.googleapis.com/<专用媒体bucket>/weekly/<pageId>/<播放文件SHA>.mp4`；原同源路径用精确 302 指向该对象 |
| 中文、韩语、西语的页面、全文、字幕、音轨、v2 Release、听音定位指纹 | 18（每语 6） | `/pages/<pageId>/<locale>/index.html`、`/content/<pageId>/<locale>.json`、`/captions/<pageId>/<locale>.json`、`/media/<pageId>/<locale>.mp3`、`/releases-v2/<pageId>/<locale>.json`、`/fingerprints/<sha前16位>-landmarks.json` |
| 英文对照与对齐索引 | 2 | `/english-reference/<pageId>.json`、`/alignment/<pageId>.json` |
| v3 目录 | 1（更新） | `/multilingual-v3.json` |

旧配置的 `stage-public`、manifest v2 和 21 文件校验保持可读。新配置的 `stage-public` **不包含 MP4**，manifest v3 使用 `profile=three_locale_bucket_video_v2`，列出恰好 20 个新 Hosting 文件及 `videoDelivery`（同源固定路径、bucket HTTPS URL、播放文件 SHA-256、字节数）。同一 `videoDelivery` 必须写入 v3 catalog 的本周 page；三语 content 的 `sourceVideoUrl` 仍是同源路径，`browserVideoSha256` 均等于视频对象 SHA。`--video-file` 指向暂存区外的已审完整 MP4，组装时实测字节数与 SHA；来源母版的 `sourceMediaSha256` 保持原身份，不能混用。组装器拒绝缺失／多余文件、对象不匹配及不安全 URL。新报告分别记录 `addedFileCount=20`、`catalogUpdateFileCount=1`、`weeklyFileCount=21`、`bucketObjectCount=1`、`weeklyFirebaseObjectCount=22`。

发布顺序是：在与正式站分离的 Dev 项目用模拟视频和真实 bucket 完成端到端测试；正式发布时先上传并验证不可变对象的大小、哈希、`Content-Type: video/mp4`、公开 GET、首尾 206／`Content-Range`，再准备 Hosting 完整快照及精确 302、限定 `media-src` 的 CSP，最后更新 catalog。发布后的同源视频 URL 必须返回预期重定向并可在 Web 播放和拖动；未点视频时不应下载完整视频。当前独立页面使用 `preload="metadata"`，仍可能下载少量视频数据；若要零预取，须在新周页面生成时改为 `preload="none"` 并重算页面及 Release 哈希。回退保留上一版 catalog、Hosting 配置及旧视频文件，不能先删除旧资源。原生 iOS 的 `FullVideoSheet` 已在[当前源码](../apps/tongxing-ios/App/ContentView.swift)实现；不能据此推断任意已安装版本都有该功能。记录实际分发版本、来源、完整播放与拖动的真机证据；bucket 视频 HTTP 验证不代替 iOS 视频验收。2026-09-28 迁移记录中“无原生视频”的限制仍是该次历史状态。

旧 `sermon-multilingual-v3-stage-manifest-v1` 候选只需保留原始文件与审核证据，按实际选择的配置重新生成清单；组装器不自动迁移或替旧清单补齐文件。输出状态固定为 `validated_not_deployed`，不能直接作为上线收据。bucket 配置还须传 `--video-file`；入口如下：

```bash
.venv/bin/python tools/ops/run.py adapters.legacy.assemble_multilingual_v3_update \
  --base-public artifacts/<已核对的完整正式站快照>/public \
  --stage-public artifacts/<本周已审公开资产>/public \
  --stage-manifest artifacts/<本周已审公开资产>/stage-manifest.json \
  --base-firebase-json artifacts/<已核对的完整正式站快照>/firebase.json \
  --video-file artifacts/<本周已审完整播放视频>.mp4 \
  --out artifacts/<本周-v3-候选>
```

上例用于 bucket 配置；旧 Hosting 视频配置不传 `--video-file` 和 `--base-firebase-json`。bucket 配置的候选同时输出带精确 302 与视频 CSP 的 `firebase.json`，但组装器不上传对象、不部署站点。发布后以如下命令单独取得视频的线上收据；它会完整读回一次 MP4 核对 SHA，并检查旧同源 URL 的 302、首尾 206／Range 和 CORS，因此会产生一次视频大小的下载流量：

```bash
.venv/bin/python tools/ops/run.py adapters.legacy.verify_v3_bucket_video \
  --origin https://ai-for-god-sermon-audio.web.app \
  --catalog artifacts/<本周已发布候选>/public/multilingual-v3.json \
  --page-id <本周pageId> \
  --out artifacts/<本周视频HTTP收据>.json
```

组装后的本地候选可再独立运行只读检查，先固定当前干净代码 commit 和 `build-report.json` 的文件 SHA-256：

```bash
.venv/bin/python tools/ops/run.py adapters.legacy.inspect_multilingual_v3_release \
  --candidate artifacts/<本周-v3-候选> \
  --baseline artifacts/<原始完整正式站快照>/public \
  --expected-commit <40位代码commit> \
  --expected-report-sha256 <build-report.json的64位文件SHA256> \
  --project ai-for-god-caption-dev \
  --site ai-for-god-sermon-audio \
  --video-file artifacts/<本周已审完整播放视频>.mp4
```

旧 Hosting 视频配置不传 `--video-file`。检查器重新读取所有候选和基线文件，核对 manifest、rollback catalog、旧页面/资产保留、新三语 package/sidecar 绑定、精确文件数量，以及 bucket 视频本地字节和候选 Hosting 目标；结束前再检查文件和代码身份。输出到 stdout，输入目录不变、无网络或部署动作。成功只标记 `local_snapshot_consistent_release_gates_pending` 且 `deploymentAllowed=false`，同时保留新增/替换/保留文件集合及上游 package hashes。

这个本地结果不能证明基线仍与线上一致，不独立验证上游人审收据，也不验证 Firebase alias 的当前映射或取得发布授权。当前没有部署器消费该结果来自动放行；线上基线 CAS、独立人审、精确发布批准、受保护代码晋升、site 串行锁、部署后 HTTP/Range、设备与现场门槛仍需分别完成。不要将旧 v2 部署 CLI 用于该 v3 候选。

| 阶段 | 必须保存的结果 |
| --- | --- |
| 构建 | 从冻结的 Layer 1–3 包与批准的系列／标题生成本周各语言 v2 Release、页面、全文、英文对照、字幕、完整播放视频、音频和定位 sidecar；按所选配置把视频放在 Hosting 或独立 bucket。每个公开资源有固定路径及 SHA；不公开含绝对路径的私有包。 |
| 合并 | 读取正式站完整基线与旧 v3 hash，追加本周 `pageId` 和 target，设置本周 `defaultPageId`；旧周、旧语言、legacy 功能及被引用资产逐一保留，覆盖／丢失即失败。 |
| 发布 | 先上传不可变资产与 Release，最后更新 `/multilingual-v3.json`；目录明确 `no-store`，记录新旧目录 hash 和可回退的旧版本。 |
| HTTP | 对 catalog、Release、页面、全文、英文对照、字幕、定位文件和音频逐项 GET／SHA；音频验证 206／Range。bucket 配置另验对象身份、视频首尾 Range 及同源 URL 的重定向和播放；确认三语和功能声明与真实资产相符。 |
| App | Firebase App 重新加载后，在 App 选页中打开本周每个已发布语言并试播；同一已安装 iOS 版本点击“刷新证道目录”后完成相同检查。记录构建版本、时间、所选 pageId／locale、结果；不得以独立 HTML 页、HTTP 收据或模拟器代替真机结论。 |

当用户正听旧周时，刷新只增加本周选项，不强制中断播放；本周仍须在选页入口容易找到。设备、现场和海报分别记录，不阻塞已通过的 HTTP 状态。

[可选 Agents API 全流程](agents-end-to-end-workflow.zh.md)可通过 `--release-workflow-config` 连接配音、同步、页面、发行准备、授权部署、HTTP 核验与登记；默认入口和现有定时任务未自动切换。海报继续由 Codex 按下述默认交付环节完成，端到端入口尚未自动调用 ImageGen。

## 新页面固定包含自动听音定位

`build_weekly_app.py --weekly-job <job目录> --out <新目录>` 在构建同步正式页面时，自动调用 `build_fingerprint_index.mjs`，无需另外手工生成索引或修改 `weekly.json`。同步试播仍使用 `--review-preview --sync-preview`，生成指纹不改变其待审状态。

1. 校验 job 中原始完整录制的路径与 SHA-256，以及操作员已确认的起止范围；不能用中文配音或裁剪后却未换算时间的原声替代。
2. Node.js 调用 FFmpeg 提取该范围，在本机计算频谱地标指纹；不调用语言模型、ASR 或 TTS。公开包只保存特征索引，不复制原声或麦克风录音。
3. 将索引绑定到来源 SHA、绝对证道窗口、页面 ID 和同步中文音轨 SHA，按索引内容哈希命名，写入 `weekly.json` 与构建文件清单。来源、范围或音轨变化须重新构建。
4. 发行校验检查新页面的定位要求、索引内容和哈希、同源 URL、浏览器运行文件、音轨时长与来源绑定；缺失或损坏时停止构建／发行。历史页保留原能力，不凭新规则宣称已经拥有指纹。
5. 用户在 HTTPS 页面主动启动听音并授权麦克风，设备采集约 10 秒，用本地 Worker 匹配同一录制。可靠且未过期的结果补偿等待时间，自动定位并播放中文音轨；浏览器阻止播放时保留手动按钮。无可靠匹配时不跳转，可重新采集或手动定位。

构建通过 `weekly_audio_fingerprint.py` 连接底层索引脚本。新页记录版本化 `automaticAudioAlignment`（`sermon-automatic-audio-alignment-v1`），构建报告保留 `automaticAudioAlignmentPages`，发行合并时继续保留这些要求；`ready` 仅表示可用索引已生成且绑定校验通过。

尚未生成同步音轨的 `--review-preview` 是自然语速试听候选，会明确记录定位不可用；它不能作为已经具备自动听音定位的新页面完成交付。完整同步页面缺少原声、依赖（Node.js / FFmpeg）或有效指纹时，构建直接失败，不静默跳过。构建和发布检查不等于真实手机麦克风或礼拜现场验收；用户许可、不同录制、变速和噪声等使用边界见[现场声音定位](sermon-app-field-alignment.zh.md)。

## 一次性建立发行清单

从当前线上对应的本地完整发行包开始。`build-report.json`、`public/` 文件和反馈目录均须通过现有契约与哈希检查。先验证线上内容，再登记已发布基线：

```bash
python3 experiments/sermon-dubbing-poc/verify_weekly_release.py \
  --release /absolute/path/to/current-release \
  --origin https://ai-for-god-sermon-audio.web.app \
  --out artifacts/weekly-release/current-http-verification.json

python3 experiments/sermon-dubbing-poc/weekly_release.py bootstrap \
  --registry artifacts/weekly-release/registry \
  --release /absolute/path/to/current-release \
  --origin https://ai-for-god-sermon-audio.web.app \
  --verification artifacts/weekly-release/current-http-verification.json
```

不传 verification 时，只登记为 `baseline_registered_local`，不能称为线上验证通过。重复 bootstrap 拒绝覆盖。清单及媒体保存在 ignored artifacts 中。

## 准备新一周

用已有 `build_weekly_app.py` 生成本周候选包，再合入登记过的内容：

```bash
python3 experiments/sermon-dubbing-poc/weekly_release.py prepare \
  --registry artifacts/weekly-release/registry \
  --candidate /absolute/path/to/new-week-candidate \
  --out artifacts/weekly-release/new-release
```

查看新包的 `release-plan.json`。它列出 added、updated、unchanged、removed，不允许删除历史页。已有页面内容发生变化时，必须在 prepare 命令中用 `--replace-page <page-id>` 明确选择，多个页面可重复传入；同源重建也遵守这一规则，防止候选包的历史占位页覆盖旧音频。替换后保留候选页的审核状态，不自动升级批准。

该命令复用登记版本的 UI、声音库、反馈开关与其他设置，保留旧哈希媒体地址，并为合并后的全部页重建反馈目录。候选包中附带的页面代码更新需走单独 UI 发布流程；候选声音库与登记版本不一致时拒绝合并，声音库变更须单独审阅发布。

**Production 站点已有 `multilingual-v2.json` 时，不直接部署这个 legacy-only 包。** 旧发行器不会把多语言目录和正式资源纳入它的严格清单；`deploy_firebase.py --execute` 会先读取 Production v2 catalog 并默认拒绝覆盖。将这份已准备的 legacy release 与当前已通过 Production HTTP 核验的完整多语言候选合成一个新候选：

```bash
.venv/bin/python tools/ops/run.py adapters.legacy.refresh_multilingual_hosting_with_legacy \
  --base-candidate /absolute/path/to/current-production-multilingual-candidate \
  --legacy-release /absolute/path/to/prepared-legacy-release \
  --prior-http-verification /absolute/path/to/previous-production-http-verification.json \
  --out /absolute/path/to/next-production-hosting-candidate
```

组装器核对旧三语文件与 Firebase 配置哈希、新 legacy 包及其发行计划、旧周次全集、反馈配置和旧 UI；只更新 `weekly.json`，并加入新的哈希媒体与下载。新候选再按[分支与 Firebase 环境流程](development-branch-and-firebase-environments.zh.md#每周内容与代码发布顺序)执行 Production 预检、部署和 HTTP 核验，并向 `run_multilingual_cd.py` 传入同一个 `--legacy-release`。反馈开启时，统一入口先按既有 `deploy_feedback.py` 准备／部署新 API 目录，再部署 Hosting；其收据状态仍为 `deployed_verification_pending`，须独立核验 API，Hosting 的 HTTP 成功不能代替。明确回退到完整 legacy 快照时，原部署器才可使用 `--allow-multilingual-rollback`；该选项是有意移除三语目录，不用于普通周更。

输出目录必须是新目录，不能位于 registry 或 candidate 内。准备过程不推进 registry head。`build-report.json` 与发行计划绑定候选输入、上一版本及上一代 generation，避免并发候选覆盖较新的发行记录。

## 发布与核验

使用既有发布程序及对应站点的已有授权。若启用反馈功能，须按既有反馈部署流程同步新包中的 `feedback-catalog.json`；四层 v4 周次用 `tools/ops/build_language_listening_catalog.py` 生成来源目录并按线上参数重新部署反馈函数（见[Layer 4 发布入口](layer4-four-product-public-delivery.zh.md#封存发布与端点)），不同步则该周的反馈和收听统计都返回 400。本模块不自动修改反馈服务、发布 Hosting 或授权消息推送。发布后还要跑一次浏览器冒烟 `tools/ops/smoke_published_page.py`：三语页面都要对上各自发布包的音频、标题和字幕，没有脚本错误和必需资源加载失败，页面自己的反馈会话全部返回 200，才算页面可见。

发布后立即执行：

```bash
python3 experiments/sermon-dubbing-poc/verify_weekly_release.py \
  --release artifacts/weekly-release/new-release \
  --origin https://ai-for-god-sermon-audio.web.app \
  --out artifacts/weekly-release/new-http-verification.json

python3 experiments/sermon-dubbing-poc/weekly_release.py record-published \
  --registry artifacts/weekly-release/registry \
  --release artifacts/weekly-release/new-release \
  --verification artifacts/weekly-release/new-http-verification.json
```

核验覆盖全部公开文件的实际 GET、大小与 SHA-256，并对每个 MP3 检查 HTTP 206、Content-Range 和首段字节。完整读取可能产生站点流量费用。失败会写报告并返回非零状态，不得继续登记成功。核验器限制总下载字节、总时长和单次请求时长，并拒绝跨来源或降级跳转。

登记命令要求完整文件与 Range 检查均通过，且绑定本次 build-report、站点和当前 registry head。成功状态为 `published_http_verified`，不等于真机或现场验收。重复登记同一已验证版本保持幂等。

随后验证 App 刷新能列出新内容、来源与审核提示正确、下载及离线读取可用。新内容的现场同步另行验收；HTTP 报告始终明确标注客户端未测试，不能代替此步骤。

## 每周海报交付

今后所有每周、临时（ad hoc）、历史周次重做及单语补图，统一采用用户已确认的[单行标题格式规范](tongxing-weekly-poster-format.zh.md)：2:3 竖版、按完整标题宽度缩放的书卷风格单行标题、系统字体正文、两个独立二维码和完整免责声明。唯一的新海报入口是 `tools/ops/run.py delivery.posters.build`；只做一种语言也使用 `--locales`。`build_sermon_poster.py`／`render_sermon_poster.swift` 仅用于复现既有 `weekly.json` 旧格式，不再作为任何新交付或临时打样的备选入口。

海报生成是 Layer 4 页面发布后的收尾步骤，默认先完成发行计划内各语言的页面与逐语言 HTTP 核验，再制作对应语言海报（周六自动流程会在听审期间提前起草概念和绘制主视觉，上线后核对再合成，见[周六自动开工](weekly-auto-production.zh.md)）；详细顺序见 [Layer 4 收尾](multilingual-production-interfaces.zh.md#layer-4-收尾先三语页面再三语海报)。页面的设备／现场验收独立记录。每周海报默认交付，无需重复提出；图片不自动上传站点或向外部渠道发送。

从精确 `pageId` 的 v3／v4 catalog、已发布内容与发行包读取标题、系列、日期、讲员、经文和审核状态；不能按“最新一周”或文件夹名猜测。先按[内容 brief 流程](tongxing-weekly-poster-content-brief.zh.md)核对本篇画面依据，由内置 ImageGen 生成无文字主视觉，并保存实际 prompt。渲染器负责单行标题、正文、官方 App Store 徽章与双二维码，不让图像模型绘制文字或二维码。正式网页码完整绑定 `?week=<pageId>&contentLang=<locale>&lang=<interfaceLang>`；App 下载码使用正式商店身份。

用户明确要求主标题只写讲题、而发布包 `title` 又以 ` · <scripture>` 重复经文时，使用 `--title-without-repeated-scripture`；只改变海报显示标题，经文栏及发布包原题保留。后缀必须与同语言正式经文字段完全一致，否则入口失败。使用新输出目录保留前版收据；重做上传时保留旧图片，只把本周公告指向新图。

最终逐语言检查 `poster.png` 与 `poster-preview.png` 中两个二维码的完整 URL、标题不裁切、元数据、免责声明、徽章与留白；浏览器核对对应页面、语言和音轨。目视通过后用同参数追加 `--visual-reviewed`，只记录 Codex 的机器目视 QA，`humanApproval` 保持 `false`。交付每语言图片和 `poster-receipt.json`，分别报告页面发布、海报 QA、上传及真机结果。

### 多语言已发布页面海报（周更与临时制作的统一入口）

对于 v3 或 v4 目录中的多语言正式页面，使用 `tools/ops/run.py delivery.posters.build`，从同一发布目录中按 page ID 读取每个 locale 的已发布包和完整文稿，沿用发布包里的标题、系列、日期、讲员与经文。发布目录有 `multilingual-v4.json` 时读 v4；机器质检的语言仍须有同语言的发布包披露文案；海报保留完整的 AI 内容及独立项目免责声明，不显示单独的审核状态横幅；机器质检语言在信息区显示本地化的质检／未经人工审核说明。完整披露继续在正式页面及发布包中呈现。中文、韩语和西班牙语各交付 1200 × 1800 PNG、600 × 900 预览及收据，复用同一 ImageGen 主视觉。新渲染器使用书卷风格标题与系统字体正文、官方语言徽章、正式 App Store 下载码和本周网页码，最终两尺寸各验证两个码。传入绑定原始来源和中文文稿的 `--english-reference` 时，同时自动排版英语参考海报；它的 `targetLocale` 保持 zh-Hans，manifest 标为不适用 App announcement。该适配器不改变旧中文周次的海报路径。

```bash
# 页面先发布并 HTTP 验证；不传 art 时准备来源绑定的各语言 brief。
.venv/bin/python tools/ops/run.py delivery.posters.build \
  --release artifacts/weekly-release/new-release \
  --page-id '<本周完整 pageId>' \
  --origin https://ai-for-god-sermon-audio.web.app \
  --out artifacts/sermon-poster/YYYY-MM-DD/multilingual

# ImageGen 主视觉完成后：自动合成三语；加入英语参考 JSON 则合成四语。
.venv/bin/python tools/ops/run.py delivery.posters.build \
  --release artifacts/weekly-release/new-release \
  --page-id '<本周完整 pageId>' \
  --origin https://ai-for-god-sermon-audio.web.app \
  --english-reference /path/to/english-reference.json \
  --art /path/to/shared-art.png \
  --art-prompt /path/to/exact-imagegen-prompt.txt \
  --out artifacts/sermon-poster/YYYY-MM-DD/four-locale
```

默认只为本页实际发布的语言生成海报，按 release plan 的语言范围收尾（例如只发布中文的单语计划只需中文海报）；用 `--locales zh-Hans,ko` 可显式缩小范围。当前海报文案承诺收听与合成音频，所以按 `audio_unavailable` 发布的纯文字语言不生成海报：用 `--locales` 排除它，该语言海报记为待完成，直到有纯文字海报文案。正式海报只接受正式 origin `https://ai-for-god-sermon-audio.web.app`；Beta／Dev 打样须加 `--non-production-proof`，scope、manifest 和输出状态都会标为非正式。

英语参考 JSON 必须含 `pageId`、`sourceIdentitySha256`、`contentSha256`（精确绑定中文来源和文稿），以及已核对的 `title`、`series`、`scripture` 英文文案。标题不能由渲染器凭空翻译。准备和渲染必须使用同一语言范围和输出目录；添加英语时使用新的四语目录或从准备阶段就传该参数。

官方徽章首次从 Apple 获取并缓存；收据保存徽章、主视觉、prompt、生成器与模板 SHA。修改其中任一项、改动已存图片或更换语言范围会拒绝覆盖，要求新目录。查看每语言两尺寸后，以完全相同命令追加 `--visual-reviewed` 记录机器目视 QA；manifest 列出内容语言和 App announcement 适用性。上传继续使用既有带环境绑定与完整文件保留的发布流程，英语参考图单独上传、不创建英语内容包。

网页版二维码固定指向原 App 根路径：`?week=<pageId>&contentLang=<zh-Hans|ko|es>&lang=<zh|ko|es>`。`contentLang` 选择文稿及音轨，`lang` 明确选择界面语言；两者独立。客户端允许有效 `lang` 参数优先于浏览器记住的语言，无有效参数时保持原有偏好。最终 PNG 与预览仍须独立解码，且浏览器核验正确周次、内容语言、界面语言和音轨。

主视觉仍由 Codex 按当周内容 brief 调用内置 ImageGen 生成一次；CLI 自动完成多语合成与最终二维码检查，不自行调用付费图像 API或发送海报。续跑时复用已验证主视觉和发行包；若页面或链接变化，重新绑定并核验最终图，保留旧版证据。

临时制作、历史周次重做或仅补某一种语言：复用该周已验证的 v3／v4 发布目录，明确 `--page-id`，用 `--locales zh-Hans`（或实际所需语言）限定范围。下例以中文单语补图为例；三次调用的来源、页面、语言、origin 和输出目录相同，渲染与目视记录共用同一主视觉及 prompt：

```bash
.venv/bin/python tools/ops/run.py delivery.posters.build --release /path/to/verified-release \
  --page-id '<精确 pageId>' --locales zh-Hans \
  --origin https://ai-for-god-sermon-audio.web.app \
  --out artifacts/sermon-poster/YYYY-MM-DD/ad-hoc-zh-v1
# 按来源 brief 完成无文字主视觉及实际 prompt 后：
.venv/bin/python tools/ops/run.py delivery.posters.build --release /path/to/verified-release \
  --page-id '<精确 pageId>' --locales zh-Hans \
  --origin https://ai-for-god-sermon-audio.web.app \
  --art /path/to/shared-art.png --art-prompt /path/to/actual-imagegen-prompt.txt \
  --out artifacts/sermon-poster/YYYY-MM-DD/ad-hoc-zh-v1
# 检查成品两尺寸后，重复第二条命令并追加 --visual-reviewed。
```

主视觉若与该周内容相符且来源/prompt 已核验即可复用；模板、发行包、目标链接或主视觉变化时另开输出目录，保留旧收据。没有可核验的已发布内容包时，先补齐内容身份和页面 HTTP 证据；只可记录为草图／非正式打样，不以旧单语脚本绕过本模板或宣称正式交付。Beta／Dev 打样按上方 `--non-production-proof` 标记。

## 历史与恢复

`registry/releases/<release-id>/` 保留每版完整内容和媒体，`registry.json` 保留版本顺序。上一版本由 release-plan 的 `rollbackReleaseId` 指明。回退前应明确选择该快照，经已有发布入口重新部署并重新核验；本版没有自动回退或删除历史的命令。

准备失败只清理本次临时目录，不修改当前 head。并发期间 head 变化会使旧候选的登记失败；使用新 head 重新 prepare。核验旧收据不能代替实际发布后的新检查。

音频指纹索引现通过 `sermon-audio-fingerprint-binding-v1` 接入：只接收同源、哈希命名的 `/fingerprints/<sha16>-landmarks.json`，并核对源视频 SHA、页面、证道窗口、同步中文音轨 SHA 和数值特征结构；不发布原声或采集音频。历史页及指纹文件随发行快照保留，未绑定或损坏的索引会阻止发布。浏览器匹配使用同源 Worker；使用限制见 [现场声音定位](sermon-app-field-alignment.zh.md)。旧的 `track.alignment` 外部索引接口仍不支持。

## 验证命令

```bash
python3 -m unittest discover -s experiments/sermon-dubbing-poc -p 'test_weekly_release.py'
python3 -m unittest discover -s experiments/sermon-dubbing-poc -p 'test_verify_weekly_release.py'
python3 -m unittest discover -s experiments/sermon-dubbing-poc -p 'test_build_weekly_app.py'
```

前两组测试使用合成文件与可控 HTTP 响应，覆盖历史保留、来源冲突、哈希/路径、验证失败、并发登记与恢复。真实网络验证、App 验收及生产发布分别记录。

## Supervisor 与费用边界

发行清单与 HTTP 核验仍是普通程序，本身不增加模型调用。当前上游生产 Supervisor 默认 Codex CLI，使用 `gpt-6-luna / medium / fast`，以最小状态白名单选择现有确定性生产工具，保持人工审批、租约及发布校验。2026-09-11 接入的 Agents API 仅供历史原会话按冻结身份恢复，不是新任务默认后端。具体切换状态见 [生产 runbook](codex-local-production-runbook.zh.md) 与 [Supervisor 设计](sermon-production-supervisor-agent.zh.md)。配音候选审核及本章的 Firebase 发行流程仍需各自的有效收据，不能用 Agent 会话完成代替。

此前在 Codex 对话中完成的上层处理，使用的是所选 Codex 登录/计费方式。脚本内部单独调用的转写、翻译等 API 仍有自己的费用。历史 Agents API 会话的上层 Agent 模型调用也按 API 计费，不能视为已经包含在 ChatGPT 订阅里；当前 Codex CLI 费用按实际登录与计费方式记录，下游 API 仍单独计费。

费用口径为全部模型调用的输入、缓存、输出（含 reasoning）之和，再加实际使用的工具、沙箱与第三方服务。多轮工具结果、子 Agent 和重试都会贡献用量；任务不是按“每篇页面”固定收费。使用 `environment: none` 和本机函数可避免托管沙箱这一项，但模型 token 与底层生产成本仍存在。

以下是 2026-09-10 查得的 Astra 内容模型历史算例，不适用于当前 Luna Supervisor 或内容生产计价：每百万 tokens 普通输入 $10、缓存读取 $1、缓存写入 $12.50、输出 $50。超过 272K 输入的单次请求有长上下文加价，其他运行模式也可能有不同价格。简单算例：累计 100K 普通输入与 10K 输出，在没有缓存写入、工具、沙箱和其他加价的条件下约 $1.50。这不是本项目每周实测费用或账单承诺。

Agents API turn usage 为 best-effort，可为 null，且不单列 cache-write count；费用报告必须保留 unknown 并与 Platform 账单核对，不能把未知记为零。实测会话既出现已知 token 计数，也出现 null；最终费用须对账。

来源：[Agents API 计费](https://developers.openai.com/api/docs/guides/agents-api/overview)、[用量口径与限制](https://developers.openai.com/api/docs/guides/agents-api/observability)、[Astra 价格](https://developers.openai.com/api/docs/models/gpt-6-astra)、[Codex 计费](https://learn.chatgpt.com/docs/pricing)。

### 单中文周次（v4 stage manifest）

用户明确只发布中文时，可使用 `sermon-multilingual-v3-stage-manifest-v4`：`single_zh_bucket_video_v1` 包含 8 个新增 Hosting 资产、1 个 catalog 更新及 1 个不可变视频对象；`single_zh_full_video_v1` 包含 9 个新增 Hosting 资产及 1 个 catalog 更新。同语言候选和正式音频包仍须人审，全文、字幕、音轨、Release、听音定位指纹、英文对照与对齐索引均须精确绑定。完整正式站基线合并保留旧周和旧语言，不将单中文 manifest 用于三语周次。旧 manifest 不原地迁移；从已有已审包重新生成 v4 清单。

`build_full_video_app_release.py prepare --locales zh-Hans` 支持单中文准备；`--source-date-label` 可使用中性的日期标题，不替尚未核实的篇名和讲员生成批准。`verify` 与 `seal` 按准备包的实际语言数量验证，设备和现场验收继续保持独立字段。`assemble_multilingual_v3_update.py` 消费 v4 清单并核验所有新增资产及历史字节保留；后续仍需实际部署与 HTTP/Range 回读。

单周播放片段与母版原声指纹使用不同的时间原点时，全文可附加版本化 `sourceWindow`（`schemaVersion=sermon-original-recording-window-v1`、母版 `mediaSha256`、批准的 `startSeconds/endSeconds`）。构建器将它与源包窗口逐项比较；Web App 将它保存为 `sourceFingerprintWindow`，仅用于指纹来源绑定，播放与字幕仍从片段零点开始。历史内容未带此块时保持原有零点校验。页面元数据暂未确认时，日期标签使用明确的待补充说明，以兼容已有客户端必填字段，不猜测讲员或篇名。

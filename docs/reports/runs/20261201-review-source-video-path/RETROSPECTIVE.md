# 复盘：20261201-review-source-video-path

开发与本地演练：把每周原始视频接到 Firebase 审核页，只用一份文件、一个相对路径，云同步只上传一次。不是生产发布：没有向审核站上传、没有部署。

## 结论先行

- 原始视频在本机制作来源目录里本来只有一份（`<生产名>-source/source/episode.mp4`）。开工确认页和英文表页现在都用同一个相对路径 `source/episode.mp4` 指向它，`Store.asset` 从来源目录解析，不再要求每个页面各放一份。
- 两个页面都能在浏览器里直接播放这份原始视频（实测时长 1853.076 s，播放位置前进到 1.1–1.4 s，`readyState=4`，无媒体错误）。
- 云同步按内容哈希命名对象：两个 gate 引用同一路径时只上传一次，两个页面的 assets 记录指向同一个 `objects/<sha256>.mp4`；测试覆盖了这条路径。
- 约 1 GB 的上传是这期第一次推送到云端时一次性的；上传完成前云端页面不会出现，所以不会出现“页面在、视频 404”的中间态。

## 改了什么

| 文件 | 改动 |
|---|---|
| `tools/ops/review_gates.py` | `Store.asset` 增加来源目录回退：相对路径以 `source/` 开头时解析到 production 的 `sourceRun/source/`，并限制不能逃出 `source/`；页面媒体目录优先 |
| `tools/ops/weekly_auto.py` | 开工确认 data 的 `source.video` 和英文表 data 的 `video` 都写 `source/episode.mp4`（文件存在时） |
| `apps/review-web/decisions.html` / `.mjs` | 来源卡片增加 `<video controls preload="metadata">`，有路径时播放同一来源文件 |
| `apps/review-web/english.html` / `.mjs` | 来源卡片同样播放原始视频 |
| 文档 | 审核页上云、审核页与通知、周更自动流程说明“一份原片、同一路径、只上传一次” |

## 验证

| 检查 | 结果 |
|---|---|
| `pytest tests/test_review_gate_server.py tests/test_review_cloud_sync.py tests/test_review_web_pages.py tests/test_weekly_auto.py --deselect tests/test_weekly_auto.py::test_an_unclear_paid_result_stops_paid_work_until_it_is_reconciled` | **103 passed** |
| `node --test tests/review-web.test.mjs tests/review-web-passages.test.mjs` | **10 passed**；`node --check` 三个页面模块通过 |
| 来源回退与越界 | 新测试：`source/episode.mp4` 解析到来源目录；`source/../source.json`、越界路径、缺失文件都被拒绝 |
| 只上传一次 | 新测试：同一路径出现在两个 gate，`put_object` 只被调用一次，两份 gate assets 指向同一个对象 |
| 页面播放（本地审核服务，2026-11-28 那一期的真实源片，production 副本） | 开工确认页与英文表页的 `<video>` 都指向 `files/<production>/<gate>/source/episode.mp4`，`duration=1853.076`，播放后 `currentTime≈1.2s`、`readyState=4`，无媒体错误；Range 请求返回 206 |

本地演练的 production 在 `/tmp/review-source-video-rehearsal/`（忽略目录，可删）；真实 2026-11-28 production 与其源片没有被改写。

## 观察与风险

- **上传量与流量。** 原始视频约 1.0 GB，私有桶 60 天保留期意味着持续几周会累积数 GB；审核人每播放一次会产生相应出网流量。本轮没有向真实桶上传，也没有测手机蜂窝网络播放。
- **首次镜像变慢。** 云同步先上传媒体、再写 gate，因此这期的开工确认在云端要等约 1 GB 传完才出现（取决于上行带宽）；本机页面不受影响。
- **非 fast-start 的 MP4。** 本地 Chrome 在只加载元数据时仍发出大量 Range 请求（约 460 次，含少量中断重试），说明这份源片不是 fast-start 排布；GCS 上的实际请求数和播放体验还没有实测。若要优化，应另做一次转封装（会产生第二份文件，需重新界定“原始视频”的身份），本轮没有做。
- 现有已发布的 11-28 production 的 gate 数据没有 `video` 字段；这一改动对下一期新开的 gate 生效，不回溯改写旧记录。

## 边界与未做

- 没有向 `ai-for-god-sermon-review.web.app` 或私有桶上传，没有触发云同步，没有验证签名 URL 与云端 CSP 下的实际播放。
- 没有改函数、数据库或桶策略；上传路径沿用现有 `objects/<sha256>.<ext>`。
- 没有在手机上验证；没有测上传耗时与审阅人流量账单。

## 下一步

1. 下一期真实周产：确认云端开工确认页出现时视频已在，手机可直接播放；记录 1 GB 上传耗时。
2. 观察一周的出网流量；若过大，再讨论是否改为审核用低码率代理（并明确它不是原始视频）。
3. 若云端页面播放确实受非 fast-start 影响，再评估是否单独生成 fast-start 副本，并把副本与原始文件的身份分开记录。

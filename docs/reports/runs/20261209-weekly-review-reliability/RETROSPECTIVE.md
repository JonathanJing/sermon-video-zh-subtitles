# 周更自动生产与多人审核修复验收

2026-12-09（太平洋时间）。验证对象是修复提交 `6bc924c98`。此次交付覆盖审查报告的 7 项 P1 和 8 项 P2。生产服务使用本机临时存储，身份、音频、Drive、模型调用与 Hosting 部署结果均由合成测试提供。 [原审查 #1708](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/1708) · [修复 #1709](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/1709)

## HTML 审核页与多人协作

- 同一版的本机 HTTP 与云回传共用跨进程受理锁。测试用两个独立进程并发提交，也在决定、结果和修订写入处注入中断。已受理的原决定仍唯一，原文件版本与结果均可读回。 [存储测试](https://github.com/JonathanJing/sermon-video-zh-subtitles/blob/6bc924c9876d62f5a3ea2e58ee0c5109cb7c886e/tests/test_review_gate_server.py)
- 草稿按账户、标签页和版本隔离。提交以当前会话核对加载时的身份，断线重试保持同一个请求和提交键。测试模拟响应丢失，确认实际云 API 核心只接受一次原决定。 [页面回归](https://github.com/JonathanJing/sermon-video-zh-subtitles/blob/6bc924c9876d62f5a3ea2e58ee0c5109cb7c886e/tests/review-web-decisions.test.mjs)
- 云端领取后的决定继续占用原版本，权威回执优先。客户端用原编号查询历史回执，并在另一个人提交或任务换版时更新旧页状态。 [云核心测试](https://github.com/JonathanJing/sermon-video-zh-subtitles/blob/6bc924c9876d62f5a3ea2e58ee0c5109cb7c886e/services/review/test/core.test.mjs) · [同步测试](https://github.com/JonathanJing/sermon-video-zh-subtitles/blob/6bc924c9876d62f5a3ea2e58ee0c5109cb7c886e/tests/test_review_cloud_sync.py)
- 英文批准或退回应用临时中断时保留审核绑定。定时任务保持原失败状态。操作员重试后，同一决定可以应用，页面可继续跟踪同一编号。 [应用恢复测试](https://github.com/JonathanJing/sermon-video-zh-subtitles/blob/6bc924c9876d62f5a3ea2e58ee0c5109cb7c886e/tests/test_weekly_auto_decision_recovery.py)
- Chrome 使用仓库 HTML 和实际本机 HTTP 审核服务验证四个场景。两个标签页各自保存并成功恢复。换账号后旧提交返回 `reviewer_changed`。两位审核人同时提交得到一个 202 和一个 409。快速换版后原页仍显示自己的已应用回执。 [浏览器证据摘要](verification/summary.json)

## 自动生产线

- Drive 监控重启后从已保存的原周时间补写失败的触发器，保留通知送达状态。自动入口先判定文件资格，过期或无效文件不会占用本周生产，既有坏记录可从保留原证据的恢复记录继续。 [监控回归](https://github.com/JonathanJing/sermon-video-zh-subtitles/blob/6bc924c9876d62f5a3ea2e58ee0c5109cb7c886e/tests/test_drive_upload_watch.py) · [周更入口回归](https://github.com/JonathanJing/sermon-video-zh-subtitles/blob/6bc924c9876d62f5a3ea2e58ee0c5109cb7c886e/tests/test_weekly_auto.py)
- 付费账本的检查、预留和结算使用跨周锁。两独立进程同时申请 40 美元且上限为 50 美元时仅一笔成功。跨周和归档后的命令可以对账，旧账本有多个未结项时按原编号逐笔核对。 [周更预算回归](https://github.com/JonathanJing/sermon-video-zh-subtitles/blob/6bc924c9876d62f5a3ea2e58ee0c5109cb7c886e/tests/test_weekly_auto.py) · [旧账本回归](https://github.com/JonathanJing/sermon-video-zh-subtitles/blob/6bc924c9876d62f5a3ea2e58ee0c5109cb7c886e/tests/test_weekly_auto_decision_recovery.py)
- L2 续跑核对全部语种的输入和预检收据。另用实际 `sfa.py start` 和三语合成句表验证，预检失败后再次执行可恢复，已存韩语译文保持原字节。 [周更三语回归](https://github.com/JonathanJing/sermon-video-zh-subtitles/blob/6bc924c9876d62f5a3ea2e58ee0c5109cb7c886e/tests/test_weekly_auto_tracks.py) · [启动契约回归](https://github.com/JonathanJing/sermon-video-zh-subtitles/blob/6bc924c9876d62f5a3ea2e58ee0c5109cb7c886e/tests/test_sentence_first_start.py)
- L3 同步改写以候选和口播稿绑定恢复，在清理旧合轨前留下重配状态。远端渲染确认终止后，显式重试才会发起新任务，并复用已验证句子。传输断开、身份不符和原任务结果未知继续按各自的恢复规则处理。 [同步恢复](https://github.com/JonathanJing/sermon-video-zh-subtitles/blob/6bc924c9876d62f5a3ea2e58ee0c5109cb7c886e/tests/test_weekly_auto_tracks.py) · [远端渲染回归](https://github.com/JonathanJing/sermon-video-zh-subtitles/blob/6bc924c9876d62f5a3ea2e58ee0c5109cb7c886e/tests/test_weekly_auto_tts_remote.py)
- 阅读版 PDF 的 QA、快照准备和 HTTP 回读分别留证。失败模拟下核心页面按原授权完成两次部署并打开设备确认。单独重试重新生成本地 PDF 和下载清单。第二次部署的结果不明时，测试确认不会改用另一份快照再部署。 [发布回归](https://github.com/JonathanJing/sermon-video-zh-subtitles/blob/6bc924c9876d62f5a3ea2e58ee0c5109cb7c886e/tests/test_weekly_auto_publish.py) · [回读回归](https://github.com/JonathanJing/sermon-video-zh-subtitles/blob/6bc924c9876d62f5a3ea2e58ee0c5109cb7c886e/tests/test_sfa_publish_reading_pdf.py)

## 运行结果与验收边界

- 定向 Python 回归的通过数、用时和跳过原因见结构化摘要。Node 22 审核测试和 Chrome 四个场景通过。初次集成发现的轻量状态和旧存档测试期望已更新，并在修复提交上重跑定向套件。 [结果与证据哈希](verification/summary.json)
- 此轮使用合成数据，没有付费派发。真实两台 Mac 的配音、Firebase 的 Google 双账号、手机和生产发布验收留待部署阶段。代码合并和部署状态以修复 PR 为准。 [修复 #1709](https://github.com/JonathanJing/sermon-video-zh-subtitles/pull/1709)

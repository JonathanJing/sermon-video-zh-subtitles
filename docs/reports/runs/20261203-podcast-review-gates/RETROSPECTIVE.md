# 复盘：20261203-podcast-review-gates

开发与演练：给播客路线补上英文表、整轨（每语）和发布授权三个审核门，让多人审核可以在托管页完成。不是生产发布。

## 结论

- `sfa_review.py` 现在能开 `l1.english-review`、`l3.review.<locale>`、`l4.publish.authorization`，与讲员确认共用同一个审核存储、页面、决定合同和收据目录。
- 英文表决定写回所有共享句表的语言（改字/并句/删句），并句删句另写 `review/english-rebuild-required.json`，切片和口播稿由代理重建；整轨退回写 `repair-requests/<locale>-<decisionId>.json`；发布授权只写收据，部署仍由代理执行。播客页不要求同步、对齐、研读手册和海报。
- 用 2026-11-08 播客三语 run 的硬链接副本建了 rehearsal production：英文表 883 句、中文整轨 3080.77 s / 883 句、发布授权 1 次部署都能打开；英文/整轨/发布三页在浏览器无致命错误，逐句媒体 Range 206；通过审核服务提交整轨“通过”和发布“授权”后，两个 gate 变 `applied` 并写出收据。

## 验证

- `pytest tests/test_sfa_review.py tests/test_review_gate_server.py tests/test_review_cloud_sync.py tests/test_review_web_pages.py` → 93 passed。
- 浏览器：`english.html` 883 行；`track.html` 883 行、无 fatal、媒体 206；`publish.html` 1/3 部署、无 fatal。
- 审核服务 API：整轨通过、发布授权各提交一次，状态 `applied`，收据在 rehearsal 的 `receipts/`。

## 边界

- 演练用副本，没有动 11-08 原件；没有走云端镜像与手机。
- 英文表的并句/删句不自动重建切片和口播稿；整轨退回不自动改句重配；发布授权不自动部署。这三步仍由代理按决定/收据执行。
- 发布意图 JSON（intent/page/preconditions/deliverables/deployments/afterPublish）目前由代理准备，没有 schema 校验器。

## 下一步

1. 部署后更新生产 worktree 并重启 cloud-sync/review。
2. 跑本期 Layer 1（OpenAI ASR + 说话人区分），再按顺序开讲员确认、英文表、整轨、发布授权。

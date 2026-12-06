# 复盘：20261201-podcast-speakers-review-flow

2026-12-01（PT）开发与验证：把双人播客的讲员确认接到已有的审核页流程，打开 `l1.speakers`。交付类型：**开发与演练，不是生产发布**；没有部署页面、没有推送云端审核库、没有人工听审结论。

## 结论先行

- 播客生产现在可以登记成审核存储里的一个 production（`artifacts/weekly-auto/<production>/`），用与周六周更相同的页面、决定、通知和收据合同打开 `l1.speakers`。
- 决定由审核服务按 production 的 `kind` 拉起 `tools/ops/sfa_review.py apply`；它核对句表、区分片段、标签映射和逐句标签四个哈希，写回**每一种共享该句表的语言**的 `sentences.jsonl`，并写 `sentence-first-speaker-mapping-v1` 收据。
- 真实路径演练用 2026-11-08 播客三语 run 的**副本**（不是原件）：页面渲染、媒体 Range、决定提交、自动应用、收据、索引层级都通过；演练注册时带 `--rehearsal`，收据 `humanApproval=false`、`rehearsal=true`。
- 边界：托管审核站未推送，手机与第二个 Google 账号未实测；播客的英文表、整轨听审和发布授权仍在对话里给结论；已应用的讲员确认不能在本工具里直接重开。

## 交付内容

| 文件 | 改动 |
|---|---|
| `tools/ops/sfa_review.py`（新） | 播客审核驱动：`register`（登记 production、kickoff、runs、区分片段与映射）、`open speakers`（生成页面数据、复制样例与待确认切片、打开 `l1.speakers`）、`apply`（应用决定并写收据）、`status`；通知可记录，`--notify` 才发送 |
| `tools/ops/review_gate_server.py` | `apply_driver` 按 production 的 `kind` 选择 `sfa_review.py` 或 `weekly_auto.py`；审核服务与云端同步共用 |
| `tools/ops/review_gates.py` | 播客 production 的层进度按它自己声明的 stage 计算（`l1.speakers` 而不是周更的 prompt/transcribe 集合） |
| `apps/review-web/gate.mjs` | 修复 `renderResult` 第三参数与 i18n 的 `sent()` 同名遮蔽；此前任何带 `nextStage` 的已生效决定都会让页面报 `sent is not a function` |
| `tests/test_sfa_review.py`（新） | 页面数据合同、决定写回三语、收据、stale、要求修改、各语言句表不一致、`apply_driver` 分派、重复打开、dry-run、已应用不重开 |
| 文档 | 审核页与通知、双人播客规范、逐句优先 runbook、backlog（`DEV-POD-001`） |

## 验证

| 检查 | 结果 |
|---|---|
| `pytest tests/test_sfa_review.py tests/test_review_gate_server.py tests/test_review_cloud_sync.py tests/test_review_web_pages.py tests/test_production_notices.py` | **121 passed** |
| `node --test tests/review-web.test.mjs tests/review-web-passages.test.mjs` | **10 passed** |
| `python -m py_compile`（三个改动的 Python 工具） | pass |
| `git diff --check` | pass |
| 真实路径演练 | `register --rehearsal` → `open speakers` → 本地审核服务 `127.0.0.1:8793` → `GET /api/gates`、`GET /api/gate`、`GET /files/...`（Range 206）→ `POST /api/decisions` → 服务自动拉起 `sfa_review.py apply` → gate `applied`、索引 `l1=done` |
| 收据与写回 | 收据 `humanApproval=false`、`rehearsal=true`、`reviewScope=speaker_mapping`、`sentencesToCheck=21`、改 1 句 / 按机器建议 20 句；三语 `sentences.jsonl` 写后逐字节相同；`speakerReview` 从 21 句移除 |
| 浏览器 | `speakers.html` 显示两个标签、每位讲员的样本与待确认的 21 句；提交后显示“决定已提交 / 已生效（生成演练文件，不算人工批准）/ 下一步”，无 console 错误 |

演练证据在忽略目录 `artifacts/podcast-review-flow-rehearsal/`：production `20261108-jesus-is-just-podcast`、收据 `receipts/l1.speakers-d-20261202T040630-8a87947f.json`（sha256 前缀 `93d6273734736178`）。原始 run 与媒体没有改写。

## 错误

| 现象 | 原因 | 发现时机 | 处理 |
|---|---|---|---|
| 已生效的审核页报“这一页暂时打不开 sent is not a function” | `gate.mjs` 的 `renderResult(gate, last, sent)` 第三参数遮蔽了从 `i18n.mjs` 导入的 `sent()`；带 `nextStage` 的决定一渲染就抛错 | 演练中刷新已应用页面 | 参数改名为 `submitted`，重新加载页面与收据均正常；现有 Node 测试不覆盖 DOM，未新增浏览器回归测试 |

另：`tests/test_weekly_auto.py::test_an_unclear_paid_result_stops_paid_work_until_it_is_reconciled` 在本分支失败；在干净的 `origin/dev` worktree 上同样失败，与本次改动无关，未处理。

## 未做与边界

- 没有向 `ai-for-god-sermon-review.web.app` 推送任何 production 或决定，也没有用 Google 账号登录；云端函数、手机和第二个账号仍未实测。
- 没有对真实播客 run 应用决定；没有重新翻译、配音或发布；通知只写进 production 记录，没有发送到 Bark/邮件。
- 播客的英文表批准、整轨听审、发布授权仍未接驱动器；本工具只接 `l1.speakers`。
- 已应用的讲员确认不提供原地重开；要改结论需要新机制（当前会按已应用处理）。逐句标签证据绑定 run 绝对路径，移动 production 会让该证据哈希变化。

## 下一步

1. 第一场真实双人播客：`register`（不带 `--rehearsal`）→ `open speakers`，在手机上完成一次确认，收据进运行报告。
2. 审核站已部署（2026-11-30）：把播客 production 交给 `review_cloud_sync.py` 推送，核对手机页面与决定回传。
3. 按同一模式接英文表、整轨和发布授权；每次只接一步，并保留对话授权路径。

# review-web：人工审核页

生产到了要等人的步骤时打开的页面，每个步骤一页。设计和每一页的内容见[人工审核页与通知](../../docs/design/review-gates-and-notifications.zh.md)。

| 文件 | 步骤 |
|---|---|
| `index.html` | 本周审核总览 |
| `decisions.html` | 开工确认（`l0.decisions`） |
| `english.html` | 英文表批准（`l1.english-review`） |
| `speakers.html` | 讲员确认（`l1.speakers`，双人才有） |
| `track.html` | 整轨听审（`l3.review.<locale>`） |
| `publish.html` | 发布授权（`l4.publish.authorization`） |
| `confirm.html` | 发布后确认（`l4.device-confirm`） |

每页一个同名的 `.mjs`。`gate.mjs` 是共用部分：读取任务、显示它绑定的版本、保存草稿、提交决定、播放音频。`coverage.mjs` 计算整轨实际听过多少，`passages.mjs` 按与生产机相同的规则读开工确认页上填的经文段，`theme.js` 在绘制前套用深浅色并选定界面语言，`i18n.mjs` 提供中英两种文字。没有构建步骤，也没有第三方依赖。

## 预览

```bash
python3 -m http.server 8797 --bind 127.0.0.1 -d apps/review-web
```

打开 `http://127.0.0.1:8797/index.html?demo=1`。带 `demo` 参数时读 `demo/` 下的合成数据，音频用提示音代替，提交不发请求，只显示将要提交的内容。

## 语言：中文和英文

每页右上角有语言按钮（中文界面显示 `EN`，英文界面显示 `中文`）。第一次打开默认中文（2026-11-30 用户决定），英文要自己点。点过按钮之后，选择记在这台设备上（`localStorage` 的 `sermon-review-lang`），之后每一页都沿用。链接里加 `?lang=en` 或 `?lang=zh` 可以直接指定，并同样会被记住。切换会重新载入页面；草稿本来就保存在设备上，已经标的内容不会丢。

- **HTML 里的文字**：中文直接写在元素里，英文写在同一个元素的 `data-en` 上；`placeholder`、`aria-label` 这类属性用 `data-en-placeholder`、`data-en-aria-label`。
- **模块里的文字**：一律写成 `t("中文", "English")`，两种文字挨在一起，改一处时另一处就在眼前。
- **生产机下发的文字**：驱动用 `review_gates.T("中文", "English")` 写给审核者看的每一段文字。`T` 在别处就是普通的中文字符串（日志、通知、比较都不变）；写进页面要读的 JSON 时，会在原字段旁边多出一个 `<字段>En`（例如 `summary` / `summaryEn`，列表则是等长的 `changesEn`）。页面用 `sent(对象, "字段")` 读取：英文界面取 `…En`，没有就按原样显示。
- **没有英文的内容**是内容本身，不是界面文字：人名、讲题、系列名、经文出处、证道原文和译文、审核者手写的原因和备注、模型写的说明（海报概念、逐句备注、改句说明）、配置里的来源署名。此外，流程中途停下时显示的基础设施报错（下载、转写、配音等）只有中文，那是给操作者排查用的；提交决定之后的拒绝原因有英文。
- 语言只影响显示。提交的决定（确认项的 key、payload）与语言无关。

`tests/test_review_web_pages.py` 会检查每一处中文都带着英文：HTML 里漏了 `data-en`、模块里出现不在 `t()` 里的中文、演示数据里的驱动文字缺 `…En`，测试都会失败。驱动一侧由 `tests/test_weekly_auto*.py` 检查：各步骤实际生成的页面数据里，除上面列的内容字段外，每段中文都有英文（`weekly_auto_helpers.missing_english`）。`…En` 字段是 `sermon-review-gate-v1` / `sermon-review-index-v1` 里的可选字段，旧记录没有也照常显示。

## 用语

这些页面不止一个人看：有人审英文表，有人各听一种语言的音轨，有人授权发布。改文字时守住下面几条，中英文同样适用。

1. **「你」只指此刻在这一页操作的人。** 之前的版本、之前的决定可能出自另一位审核者，所以写「上一版标了 3 句」「上一版的结论」，不写「你上一版标了」。总览写「等待审核」，不写「等你」。
2. **确认项只让人确认自己能确认的事。** 授权发布的人不一定亲自听过每条音轨，所以写「发布的是审核通过的版本」，不写「我审过的版本」；只有确实是本人所见所为的才用「我」（设备确认、海报）。
3. **先说人话，再给术语。** 页面正文说「制作系统」「审核记录」「确认文件没有变化」「翻译范围」「发布检查」；哈希、绑定的文件版本放在折叠的「技术信息」里。请人做事时用「请」，出错时说明下一步该怎么办、找谁。
4. **机器产物和人工结论始终分开说。** 「由机器生成，还没有人审核过」「机器核对不等于人工审核」「演练不算人工批准」「设备上的确认不代表现场验收」这几句的意思不能因为改措辞而变弱。
5. **按钮和步骤名称保持稳定。** 「按此开工」「批准英文表」「确认讲员」「通过这条音轨」「授权发布」「确认无误」「批准并上传」在通知和设计文档里也出现，要改就一起改。

## 与生产机的接口

不带 `demo` 参数的页面通过下表中的同源接口与 [`tools/ops/review_gate_server.py`](../../tools/ops/review_gate_server.py) 通信。

| 请求 | 返回或提交 |
|---|---|
| `GET api/gates?production=<名称>` | 总览，[`sermon-review-index-v1`](../../schemas/sermon-review-index-v1.schema.json) |
| `GET api/gate?production=<名称>&gate=<步骤>` | 一个审核任务，[`sermon-review-gate-v1`](../../schemas/sermon-review-gate-v1.schema.json)。媒体文件在 `assetsBase` 下。页面检查最新状态时用 `statusOnly=1`，省去逐条内容 |
| `POST api/decisions` | 一个决定，[`sermon-review-decision-v1`](../../schemas/sermon-review-decision-v1.schema.json)。服务核对页面上的审核身份与当前会话，返回已保存的决定摘要 |
| `GET api/decision?production=<名称>&gate=<步骤>&decisionId=<编号>` | 按编号查询原决定的审核人、版本、结论和处理状态，步骤打开新版后仍可查询 |

页面提交的是决定，不是收据：生产机核对决定里的哈希与当前文件一致后才生成收据。媒体接口需要支持 Range 请求，否则 iPhone 上音频可能无法播放或拖动。

草稿按审核账号和内容版本隔离。同一账号打开多个标签页时，各页分别保存，并在检测到其他标签页写入时提示核对。网络断开或服务器没有返回可核对的摘要时，同一标签页保留这次提交的原始内容，重试沿用同一个提交编号。步骤关闭或换版时，页面会保留草稿并停止继续提交旧版。

## 改页面时

遵守 [Web 前端现代化策略](../../docs/web-frontend-modernization-policy.zh.md)：不写内联样式、内联脚本和内联事件；不引用外部域名的资源；深色优先。`tests/test_review_web_pages.py` 会检查这些，并用 schema 校验演示数据；也会检查每处中文都带英文、用语没有假定只有一位审核者；`tests/review-web.test.mjs` 测听审覆盖率的计算，`tests/review-web-passages.test.mjs` 测经文段的读法与生产机一致。

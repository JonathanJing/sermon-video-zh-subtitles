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

每页一个同名的 `.mjs`。`gate.mjs` 是共用部分：读取任务、显示它绑定的版本、保存草稿、提交决定、播放音频。`events.mjs` 把审核者的每个动作存成一条审核事件并读回所有人的事件，`fold.mjs` 从事件算出这一步的共享状态（与生产机 `tools/ops/review_fold.py` 是同一个函数的两份实现）。`listening.mjs` 把整轨播放变成一段段上报的收听区间（听过多少、算不算整轨由 `fold.mjs` 从所有人的区间算），`reviewers.mjs` 是英文表和整轨页共用的审核者名单、保存状态和「我审完了」，`passages.mjs` 按与生产机相同的规则读开工确认页上填的经文段，`theme.js` 在绘制前套用深浅色并选定界面语言，`i18n.mjs` 提供中英两种文字。没有构建步骤，也没有第三方依赖。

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

不带 `demo` 参数时，页面用相对地址访问同源的三个接口，由 [`tools/ops/review_gate_server.py`](../../tools/ops/review_gate_server.py) 提供：

| 请求 | 返回或提交 |
|---|---|
| `GET api/gates?production=<名称>` | 总览，[`sermon-review-index-v1`](../../schemas/sermon-review-index-v1.schema.json) |
| `GET api/gate?production=<名称>&gate=<步骤>` | 一个审核任务，[`sermon-review-gate-v1`](../../schemas/sermon-review-gate-v1.schema.json)；媒体文件在任务的 `assetsBase` 下 |
| `POST api/decisions` | 一个决定，[`sermon-review-decision-v1`](../../schemas/sermon-review-decision-v1.schema.json)；返回决定编号、提交人和处理状态 |

| `POST api/events` | 一批审核事件（[`sermon-review-event-v1`](../../schemas/sermon-review-event-v1.schema.json)），`{production, gate, events}`；返回存下的和拒收的事件编号。只有身份和格式会让事件被拒收，步骤已提交、出了新版本都照存 |
| `GET api/events?production=<名称>&gate=<步骤>&cursor=<游标>` | 游标之后所有审核者的事件，带审核人代号和内容键；`more` 为真时接着读 |

页面提交的是决定，不是收据：生产机核对决定里的哈希与当前文件一致后才生成收据。媒体接口需要支持 Range 请求，否则 iPhone 上音频可能无法播放或拖动。

## 逐步保存与多人同时审核

步骤数据里带 `events.enabled` 时（现在是英文表、整轨听审、开工确认、发布后确认，由 `config/weekly-sermon-auto.json` 的 `review.events.kinds` 决定），页面不再攒一次大提交：

- 每个动作（同意、改字、删除、并入上一句、回答读经、标疑问、「我审完了」）立刻成为一条事件，先放进这台设备的待发队列，再发给生产机；断网时留在设备上，恢复后自动补发，换设备打开能看到自己和别人已经做的。
- 页面每 5 秒读一次所有人的事件，用 `fold.mjs` 算出每句的状态：没人动过、一致、待定（同一句有不同意见）、已裁决。有待定的句子时不能批准。
- 批准仍是一个决定。它带上页面算出的结果；生产机用自己的事件重新算一遍，不一致就返回 `state_changed` 并指出差在哪几句，页面与生产机的状态函数版本不同则返回 `page_outdated`。还有人没点「我审完了」时，批准人要在对话框里明确确认。
- 整轨听审上，播放随听随报：页面每听满 10 秒、暂停、拖动、变速或播完时发一条收听区间（哪条音轨、从几秒到几秒、几倍速、怎么量的）；手机熄屏期间浏览器播了而页面没看到的部分，回到前台时按浏览器的记录补报并标明依据。几位审核者听过的区间合在一起算，页面分两层显示「所有审核者合计」和「其中我听了」，可以筛「没人听过」的句子，也可以一键从下一段没人按 1 倍速听过的地方接着播。合计满 98% 记为整轨，审核记录写明是几位合计、每人各听了多少、有没有人单独听完。问题标记逐条保存，别人标的会显示是谁标的；负责人（名单上有 `resolve` 或 `owner` 角色）可以搁置一条标记。句子重新配音后，上一版听过而没有重配的句子不用再听。
- 开工确认上，每一项决定（形态、语言、同步、发布、讲员、每种语言的讲题、标题格式、翻译范围、本期经文、交付范围）是一条回答，改了立刻保存；文字框在离开时保存。两个人在同一项上选得不一样时不能开工，页面列出各人选的，由其中一人改选或由有裁决角色的人定。回答的键里带着页面给出的默认值：标题表或默认配置改了之后，只有变了的那一项要重新确认，上次的选择已经填好，其他回答照旧。
- 发布后确认上，每种语言的每一项是一条回答（「正常」或「有问题」，问题带说明），几个人可以各看一种语言，页面显示每一项是谁看的；没有人看的项目提交时仍记为 `default_ok`。有一项标了问题，或两个人对同一项结果不同，就不能提交「确认无误」。
- 发布授权没有接审核事件，仍是负责人的一次决定。已批准的步骤在批准之后又收到意见时，页面把它们列为「批准之后收到的意见」，逐项勾选之后才能授权；决定带上勾过的清单（`acknowledgedLateOpinions`），生产机不收没有勾全的授权（`late_opinions_unacknowledged`）。
- 事件不是收据，也不批准任何东西：`humanApproval` 仍只出现在生产机核对之后写的收据里。

两个入口用的是同一套页面：经 Tailscale 直接到生产机，或经托管站点（`services/review`）。托管站点先把事件存下，站上的审核者之间立刻互相可见；生产机的同步器把它们收进自己的日志（审核人代号、内容键和顺序都在这里确定），再把记录写回。生产机还没收到的事件，页面拿到的是「暂存」副本（`provisional`），等生产机的记录到了就换掉。托管入口要在 `review-cloud.json` 里写 `"reviewEvents": true` 才启用，见[审核站点的部署说明](../../infra/firebase/review/README.zh.md)。

设计见[多人同时审核：审核事件、共享状态与批准](../../docs/design/multi-reviewer-review-events.zh.md)。

## 改页面时

遵守 [Web 前端现代化策略](../../docs/web-frontend-modernization-policy.zh.md)：不写内联样式、内联脚本和内联事件；不引用外部域名的资源；深色优先。`tests/test_review_web_pages.py` 会检查这些，并用 schema 校验演示数据；也会检查每处中文都带英文、用语没有假定只有一位审核者；`tests/review-listening.test.mjs` 测收听区间的上报，`tests/review-web.test.mjs` 测没有审核事件的步骤上单人听审规则不变，`tests/review-web-passages.test.mjs` 测经文段的读法与生产机一致。改 `fold.mjs` 必须同时改 `tools/ops/review_fold.py` 并提高两边的 `FOLD_VERSION`：`tests/test_review_fold.py` 用同一份样例（`tests/fixtures/review-fold/cases.json`）比较两份实现的输出。`tests/test_review_web_browser.py` 在真实浏览器里让两位审核者同时审一张英文表，本机入口和托管入口各走一遍（需要 node 和 Playwright，没有就跳过）。

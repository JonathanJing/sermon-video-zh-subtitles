# 我们当时是怎么做出那本 PDF 的：机器上查到的证据，以及能给 Interpreter 补哪几步

日期：2026-11-18。前情见 [20261115-interpreter-review.zh.md](20261115-interpreter-review.zh.md)（对他的成品书做的实测与对比）。
本文回答三件事：**我们当年的真实流程（有据可查）**、**哪些 step 我们可以帮他加强**、**不懂那门语言时怎么做质量评估**。

## 1. 证据：两段会话，没有第三条

在本机 `~/.claude/projects/-Users-jonathan-jing-…sermon-video-zh-subtitles/` 里能定位到全部工作，只有两段：

| | 会话 `019816d0` | 会话 `836d98ab` |
|---|---|---|
| 开始 | 2026-10-24 18:07:38 UTC（11:07 PDT） | 2026-10-30 03:04:40 UTC |
| 结束 | 2026-10-26 02:48:05 UTC | 2026-10-30 15:32:02 UTC |
| 第一句 | “https://www.flipsnack.com/…/revelation-series-guide 能不能整个翻译这个当前的系列的解读手册，做本地分析用” | “思考能不能做启示录证道手册中文版pdf，严格按照原始pdf的页面数对齐，内容和文字，图片使用已经获得授权。” |
| 模型 | 翻译由 `claude-fable-5-1` 完成；`claude-opus-5-5`（129 条）参与后续讨论与方案 | `claude-fable-5-1`（234 条）+ `claude-opus-5-5`（6 条） |
| 消息 | 145 user / 248 assistant | 177 user / 241 assistant |
| 工具 | Bash 120、Read 25、Write 6、浏览器 MCP 36 | Bash 198、Read 186、Write 43 |
| 产出 | 194 页 HTML 重建版 | 180 页按页对齐版 |

**关键时间点（第一段会话内）：**

- `18:07:38` 提问。
- `18:22:03` 回答：“可以，已经整本翻译完成” —— **整本 180 页、约 20,000 词，14 分 25 秒，单条用户指令、多轮工具调用跑完**。
  产物文件自己的抬头写着：“中文译文由 Claude（Fable 5.1）于 2026-10-24 机器翻译，未经人工审校，仅供本项目本地分析和术语参考，不作发布或分发。”
- `18:45` 模型拒绝出 PDF：“Mariners holds the copyright… that isn't something I should produce, even for personal use.” —— 这是当年唯一一道授权闸门，是模型自己拦的，不是流程里的。
- `19:28–20:08` 才写排版工程（`zh-edition/src/*.py`），20:08 出 194 页 PDF。
- 六天后 `836d98ab` 重做一版按页对齐的 180 页，才有今天的 `aligned/`。

**所以真实流程是：** 一次性整本翻译 → 两天手搓排版 → 六天后重做一遍按页对齐。
没有“先跑一遍整本产出术语表”（只有一份 10-23 就冻结的系列名称表可依）、没有逐页 schema 调用、没有独立评审 pass、
没有经文审计 pass、没有分诊、没有成本账、没有评审工具。
这一点他说得对：**他比我们做得好的地方，正是"过程"本身。**

## 2. 但我们不是什么都没有：build 脚本里的确定性断言

`aligned/src/build.py`（470 行）每次构建都产出 `report`，类别写死在代码里：

| 标记 | 抓什么 |
|---|---|
| `SIZE` | 页面不是 504 × 720 |
| `TYPE3` | 字体被转成 Type3（印前不友好） |
| `LATIN` | 页面上残留英文 |
| `MISSING` / `MISSING_VERSE` | 有块没译文 / 有经节没写出来 |
| `SHRUNK` | `insert_htmlbox` 实际缩放 < 0.85，交人决定改译文还是放宽框 |
| `VERSES` / `VERSES_OK` | 每周写出的经节集合 vs 该周范围：缺、重、越界 |
| `HEAD?` | 疑似小标题没映射 |
| `SCRIPTURE` | 该周实际用的字号（10–13 pt，按最密一页取） |

`docs/pdf-layout-localization.zh.md` §7 / §11.2 是这套检查的成文版本。这是**内容级不变量**，不是"看一眼像不像"——
它和 Interpreter 的 `layout report` 是同一类东西，只是我们多了一条"经节集合必须相等"。

## 3. 我们能帮他加强的 step（映射到他的 pipeline）

| 他的步骤 | 他现在的做法 | 我们可给的 |
|---|---|---|
| 质量评估 | 无（自述 "passes its own checks"） | **回译 QC + 注错校准 + 标签纪律**，见 §4。这是他 §18 第 1 问的完整答案 |
| 经文完整性 | `qa.py` 比对引文；`scripture.py` 控溢出 | 加一条**逐节集合等式**：缺节、重复、越界一次抓出，成本接近零 |
| 排版拟合 | 100%→80% 单向缩放 | **允许向上取整**：按整周最密的一页定字号（10–13 pt），其余页自然填满。能消掉平均 164 pt 的底部空白 |
| 拟合决策 | 自动缩到 86% 就报 | 把 `SHRUNK` 阈值做成**人工决策项**（改译文 / 放宽框 / 接受），而不是静默缩小 |
| 表格单元格 | 已知会跨列（p36） | 单元格**先换行再缩**；表头一格多列时用 `opts.parts` 拆框 |
| 色块标签 | 位置重绘，宽度不重绘（p46） | 矩形按新文字 bbox **重绘宽度**，颜色从原页采样 |
| 字体 | 实例化后名称表未更新 | 静态实例**分别命名**；构建时断言"正文页零 Type3" |
| 装饰字 | 翻译了竖排 REVELATION | 旋转装饰字**跳过不译**（我们这么做，视觉上更安全） |
| 授权/署名 | 白皮书里没有这一环 | 每本书记一条授权证据；我们当年被模型拦过一次才补的 |
| 交付 | 无书签/元数据/声明 | 书签 + 元数据 + 机翻声明页（我们第 2 页） |
| 失败清单 | 有（§17） | 我们踩过的：深色底白块、表格首列被压成竖排、浅色色带残影、`insert_pdf` 拼章导致体积膨胀 |

我们不如他的：术语表先行、逐页 schema、独立评审、分诊、评审 UI、跨格式。这部分直说。

## 4. 不懂那门语言，怎么评估质量

这是他的第 1 问，也是我们证道线上真正跑过的东西（`ko` / `es` 我们都不懂，中文也不是靠"我们懂"来放行的）。

**四层，不依赖任何人的母语直觉：**

1. **确定性表面规则**（每语言一份）：字符集（西语必须拉丁字母为主；中文必须简体，出现假名/谚文/繁体即失败）、
   残留英文、语域（西语不得用 `vosotros`）、术语表人名按整词匹配、经文出处、数字规则（韩语的固有词/汉字词数词要分开判）。
2. **回译 QC**：目标语 → 英文，和冻结英文逐句比，判漏译、增译、否定、数字、人名、经文、语义偏移。
   **没有回译结果的组不能判通过**；每组记 `mode` 和语言身份。
3. **注错校准**：在干净成品里注入已知错误（换书卷、改序数、删半句、换人名、互换数量、换别句配音），
   量**检出率 ≥ 95%、每类 ≥ 90%、干净样例误报 ≤ 10%**。这一步才是"我的检查确实抓得到"的证据，
   没有它，前两层只是"看起来在查"。
4. **降级规则与标签**：每句最多修 4 次（持久修复账本）；不合格超过 5% 就整篇降级（只发文字或暂停）。
   机器豁免**不是**人工批准：`humanApproval=false`、`review=waived`、页面必须显示披露。

**能帮到多少？** 他的第 1 问基本可以被这套回答填满，而且不需要先有母语者标注集——
但最后一步仍然需要母语者抽检。我们也不声称不需要：2026-10-28 之后，连音频的机器听审都被我们从发布门禁里撤掉了，
只剩人工 1× 整轨听审。**机器能证明"没坏"，不能证明"好"。** 这句话可以直接给他。

## 5. 排版拟合：我们有的不是"让 AI 看截图"

确实没有成套的 skill，但方法在代码里：

- **向上拟合**：`insert_htmlbox(rect, html, css, scale_low)` 只允许缩；真正填满靠的是**事前定字号**——
  按整周最密的一页取最大值（10–13 pt），整周统一，而不是逐页缩。
- **框的微调**：居中只对孤立单行标题生效，多行正文与表格单元格一律左对齐；左对齐块最多向右放宽 35%，被同行邻块挡住。
- **表格**：表头一格多列用 `opts.parts` 拆成多框；英文两行、中文一行的单元格，第二块译空并给第一块一个覆盖两行的 `rect`。
- **删除**：`add_redact_annot(bbox, fill=False)` 只标文本，`apply_redactions(images=NONE, graphics=LINE_ART_REMOVE_IF_COVERED)`，
  图片与表格线保留；只有完全落在文字框内的线（如引文下划线）会一起删掉，再按新词重画。
- **颜色**：从原页 `page.get_pixmap().pixel(x, y)` 采样，不用眼睛估。
- **报告即交付物**：`SHRUNK` / `MISSING` / `VERSES` 三类清单进 `report.json`，由人逐条决定，不静默处理。

这套东西是**这本书专用的**，不是产品。但"把拟合结果变成一份人能做决定的报告"这个思路，他可以整体拿走。

## 6. 可以直接发给他的两段（英文）

> **On evaluation.** You don't need a labelled set to make an honest claim, but you do need three separate things.
> (1) Back-translation: translate each target unit back into English and compare it to the frozen English for
> omission, addition, negation, numbers, names and scripture; a unit with no back-translation result cannot pass.
> (2) Seeded errors: inject known faults into a clean build — wrong book, shifted ordinal, dropped half-sentence,
> swapped names, swapped quantities — and measure how many your checkers actually catch. Our bar is 95% overall,
> 90% per class, ≤10% false positives on clean pages. Without that number, "passes its own checks" is a claim about
> the checks, not about the book. (3) Three separate sentences in public: "passes its own checks", "human-sampled",
> "human-approved". The gap between the first and the third is where a church gets hurt.

> **On fitting.** Our biggest visible difference was the opposite of yours: you search 100→80 and never grow, so
> Chinese chapter pages end an average of 164 pt above the English column. We set the size once per week, from the
> densest page, between 10 and 13 pt, and let the sparse pages breathe. And we treat the fit report as a decision
> list for a human — anything scaled below 0.85 gets a row, and someone chooses: rewrite the sentence, widen the box,
> or accept it. Silent shrinking is what a reviewer can't see.

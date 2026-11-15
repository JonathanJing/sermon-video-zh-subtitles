# Interpreter 白皮书与两本译书：本地复核、与我们的启示录手册对照、回信角度

日期：2026-11-15。对象：Justin Herman 的 Interpreter（技术白皮书 30 页 + 180 页《启示录》手册的西班牙语、简体中文两本成品书）。
本地副本在 `artifacts/external/interpreter/`（不进 Git，原书内容与图片版权归 Mariners Church，仅本地研读）。对照对象是我们自己的同一本书：
`artifacts/reference/revelation-series-guide/aligned/out/revelation-series-guide.zh-Hans.aligned.pdf`（180 页按页对齐中文版）与
`zh-edition`（HTML 重建线路，194 页）。

先给结论：**这是同一本书，两条独立管线走到了同一个终点（180 页、504 × 720 pt、逐页对应）**。他们的白皮书基本诚实，自报的弱点也都真实存在；成品书在
“结构保真”上做得很扎实，在“排版收尾”和“交付层”上有可以立刻修的具体缺陷。我们的版本在字号、经文页填充、字体命名、元数据与译本声明上更好；
他们的评审工具、提问层（Turing）和跨格式引擎我们没有。所以这不是谁替代谁，而是互补——回信应当按“独立复核 + 可复现的改进项 + 我们想要什么”来写。

## 1. 材料与复现

| 文件 | 页数 | 尺寸 | 大小 | 生成方式 |
|---|---|---|---|---|
| `Interpreter - Technical Overview.pdf` | 30 | 612 × 792 pt | 4.8 MB | HeadlessChrome / Skia 打印 |
| `Revelation Guide - Spanish (Interpreter).pdf` | 180 | 504 × 720 pt | 9.0 MB | PyMuPDF 原位替换 |
| `Revelation Guide - Simplified Chinese (Interpreter).pdf` | 180 | 504 × 720 pt | 13.0 MB | 同上 |
| 英文原书 `~/Downloads/Revelation Series Guide.pdf` | 180 | 504 × 720 pt | 128 MB | InDesign 导出 |

我们两本对照产物：`aligned/out/revelation-series-guide.zh-Hans.aligned.pdf`（180 页，15.3 MB）、
`revelation-series-guide.zh-Hans.pdf`（194 页，HTML 重建）。复核脚本用 `.venv/bin/python` + PyMuPDF，页面渲染图在
`artifacts/external/interpreter/shots/`。

## 2. 白皮书读后：它其实是什么

一句话：**PDF 进、PDF 出、只换字**。删掉原文字形（redaction，只删文本、保图像与图形），用开源替身字体按原框重绘；
图片里烧死的标题用 HSV 掩膜 + Telea 修补 + 重新排字。翻译用 Claude（Opus 5.5）分五轮：术语表 → 逐页翻译 → 独立评审 →
经文审计 → 术语审计 → 分诊提问，合并优先级 `draft < review < terms < scripture < triage fixes < 人工`。

几个值得学的设计：

- **术语表先跑一遍整本**（424 条，56 条标记待人工确认），后续每页都带着它。成本 $3.61，很划算。
- **只让后续 pass 出“修正”**，不出重写，每次改动都可审计，成本低。
- **确定性检查只标记、模型只改被标记的行**，把最贵的 pass 限制在少数页。
- **分诊层把人从 773 条机检标记收敛到 50 个能回答的问题**，这是整个设计里最聪明的部分。
- **“学习”= 人工批准的规则写回 prompt**，不训练、不微调，按教会 + 语言隔离。这个说法很诚实。

它明确说了不做什么：不碰音频、不做竖排/RTL、扫描件直接拒收、评审前不声称母语者验收。

## 3. 成品书实测（不采信自述）

### 3.1 结构保真：确实做到了

- 页数 180 = 180，页面尺寸一致，图像对象数 77 = 77。
- **经文页逐节保真满分**：12 周共 31 个经文页，每页实际出现的经节集合与英文原版**完全一致**（含章末那个“整章”标记），零差异。
  这条最容易被无声做坏，他们做得干净。
- 表格（p36）三列结构、底纹、分隔线都在；经文引用里的书卷名（但以理书 / 以西结书 / 马太福音）都换了中文。
- 正文里引用和合本的部分逐字核对 2:4、2:9、2:14、2:20、3:10、3:16 六处引用，**全部合于和合本 1919**。

### 3.2 排版收尾：几个可量化的真缺陷

**(a) 经文页底部大片留白。** 中文比英文短，而他们的缩放只允许 100% → 80%（只缩不放），
31 个经文页里，中文栏目末尾平均比英文**短 164 pt**（约 11 行），最差两页短 322 / 323 pt（p53、p133，接近半栏空白）。
西语版几乎贴合（p133 只短 51 pt）。我们同一本书平均短 64 pt，最差 234 pt（p89）。这是“按页保真”换来的代价，但他们没把代价补回来。

**(b) 字号整体小一档。** 正文 9.1 pt（原书 9.8），经文 10.0 pt（原书 10.8）；CSS 里写着“中文从 93% 起算”。
我们正文保持 9.8，经文按周在 10.0–11.7 之间取最大可放下的值。视觉上他们的中文整本比原书“轻”一点。

**(c) 色块标签条没有跟着文字改宽。** p46 的三个米色标签条，中/西/英三本的矩形坐标**完全相同**（右边缘 193.3 pt），
英文文字右边缘 190.1 pt、西语 189.2 pt（刚好贴合），**中文文字只到 116.6 pt，条子多出 77 pt**。
白皮书说“色块会随单元重绘”——位置会，宽度不会。这是设计师一眼能看出来的那类问题。

**(d) 字体实例化后没重建名称表。** 中文正文/标题/加粗全部嵌成同一个名字 `Noto Sans SC Thin`，
实际字重分别是 300 / 400 / 500 / 700 / 900；衬线体一律叫 `Noto Serif SC ExtraLight`，实际是 400 和 700。
轮廓是对的，但任何按名字判断字重的人或印前检查都会被误导（我看图时也被误导过一次）。
我们用的是分别命名的静态实例，没有这个问题。

**(e) 缺字回退。** 有 4 个字落到 `Droid Sans Fallback`，共 5 个字体对象：p24「通」、p92「伴」、p105「［］」、p172「峰」。
说明子集化算字符集合的时点在最终合并之前，后加的修订把新字带进了文本却没进字体子集。西语版 0 处。

**(f) 图片内嵌标题偏小。** 封面中文标题 54 pt、西语 64 pt；周首页主标题中文 33 pt、西语 40 pt（长标题降到 27）。
字重是够的（装了 900 的实例），但“缩到最长一行放得下”这条规则让中文主标题的视觉重量明显低于原版与西语版。

**(g) 经文来源带来的两处痕迹。** 和合本正文来自 getbible.net 数据集：
`1:15` 写作「炉中**锻链**光明的铜」（应为「锻炼」，和合本 1919 是「锻炼」）。这是唯一一处与和合本不符的字；
正文里引用的 2:9、2:14、2:20、3:10、3:16、2:4 逐字核对均合于和合本，经文审计这层是有效的。
另外每处「神」前都带一个 U+3000（「就是　神赐给他」「拜　神」「“　神的大筵席”」），至少 74 处。后者可能是该数据集保留的“敬空”传统，
也可能是数字化痕迹——这条不该由我们下结论，应当由教会按他们实际印的和合本定。

**(h) 交付层。** 无 PDF 书签、无元数据、无机器翻译声明页。前两项原书也没有（原书 0 书签、无 metadata），
所以这不算 bug 而是“可加价值”；但**译本状态声明**不同——他们白皮书自己说“不应该让只被模型读过的圣经相关材料进入出版”，
成品书里却没有这句话。我们的第 2 页就是那一页（机翻声明 + 经文译本 + 版权归属 + 非官方）。

### 3.3 我们自己的同类缺陷（对照要诚实）

- `p175` 附录仍留着未译的 `New Creation / Millennial view`；`p168` 留 `recapitulate`；`p20` 留 `preter`；`p138/139` 留 `vs`。
- 经文页底部留白我们也有，平均 64 pt，最差 234 pt（p89）——同一个根因，只是程度轻。
- HTML 重建那条路线把 180 页变成了 194 页，页码交叉引用全部要改；按页对齐这条路线是后来才补的。
- 我们这本书的翻译成本没有逐次记 token，跟他们的 $0.13/页/语种不是一个口径，不能直接比。

## 4. 与我们的启示录手册翻译对照

| 维度 | Interpreter（中文） | 我们（aligned 中文） |
|---|---|---|
| 页数 / 尺寸 / 页页对应 | 180 / 504×720 / 是 | 180 / 504×720 / 是 |
| 经文逐节落页 | 31 页（30 页带节号）零差异 | 同一路线，逐周校验经节集合 |
| 经文译本 | getbible CUV（带回退痕迹） | 仓库内和合本 1919 JSON |
| 经文页填充 | 平均短 164 pt，最差 323 pt | 平均短 64 pt，最差 234 pt |
| 正文字号 | 9.1（原书 9.8） | 9.8（与原书一致） |
| 经文页码/字号 | 10.0 固定 | 按周 10.0–11.7 |
| 字体 | 静态实例但名称表未更新 | 分别命名，Type0，无 Type3 |
| 缺字回退 | 4 字 / 5 页 | 0 |
| 残留英文 | 104 词（多为专名） | 116 词（含少量未译术语） |
| 书签 / 元数据 / 译本声明 | 无 / 无 / 无 | 44 条 / 有 / 第 2 页 |
| 评审工具 | 有，已上线（点词改、中文分词、409 防冲突、Turing 提问） | 书没有；字幕有独立评审工具 |
| 跨格式引擎 | IDML / OOXML / EPUB / 图片，样本跑通 | 只做这本书 + 四层证道生产 |
| 成本 | $0.13/页/语种，两本 $48.37 | 未逐次记账，不可比 |

**他们比我们强的**：评审界面与修订回灌（`apply_review.py` 的字符偏移映射回到带标签 HTML，标签不丢）、
分诊提问层、术语表先行的整本扫描、跨格式适配器、现场价格与公开站点。

**我们比他们强的**：按周自适应字号把经文页填满、字体工程干净（命名 + 子集 + 零 Type3 + 零回退）、
交付层（书签/元数据/机翻声明/版权归属）、和合本文本来源干净、以及整条证道生产线的四层证据纪律
（哈希绑定、人审状态不可冒用、机器审阅 ≠ 人审）。

**我们都还没解决的**：没有人审质量证据。他们自己列在第一条；“零母语者完成一页”这句话，我们这边同样成立。

## 5. 回信角度

按“先给价值、再要东西、最后划边界”排：

1. **确认同源 + 交一份独立复核。** 告诉他们我们在做同一本书、同样落在 180 页，并给出上面的实测数字。
   他信里说“如果你已经做得更好，我更想知道”——这就是他真正想要的答案，比客套有用得多。
2. **给五个能当天改的技术点**：经文页允许放大（按整周最密一页定 100%–118%）；
   色块矩形按新文字 bbox 重绘；实例化后重建 name 表；子集化放到合并之后（或加“每个单元用到的字都在字体里”的断言）；
   表格单元格换行优先于缩放。每条都带上页码和数字，他能直接复现。
3. **回答他第 1 个问题（评估）。** 这是他最想要的：不需要大标注集，用分层小样本（每周首页 / 经文页 / 表格页各抽 N 页）
   + 双人独立打分 + 只声明“通过自身检查”与“人工抽检通过”的区别；机器审阅不能写成人工批准。这套我们仓库里已经有成文规则，
   可以直接给他参考。
4. **提醒一个交付风险，但别当老师。** 他白皮书的立场和成品书不一致：书里没有机翻声明页。教会拿去印，责任在教会。
   我们可以说自己那本第 2 页是怎么写的（机翻声明 + 经文译本 + 版权 + 非官方），让他自己决定。
5. **提互补接口。** 他产出的是 `book.json`（en / tx / notes 逐单元）；我们做的是每周证道的四层生产与 App 阅读页，
   需要的正好是“结构化区块 + 来源 + 审校状态”。一周 = 手册 + 证道 + 字幕 + 音频，这个组合对教会才是完整的。
6. **说清我们想要他的什么**：点词即改 + `Intl.Segmenter` 中文分词 + 偏移回灌 + 并发冲突拒绝，这四件我们书这边没有。
7. **划边界。** 我们是个人项目、非教会官方，不能继承别人的人审状态，也不会把“机器通过自检”说成“已审核”。
   这句要放在信里，避免对方以为我们在同一个市场上竞争。

## 6. 英文回信草稿（可直接改）

> Subject: Re: Interpreter — read it, and I ran the same book through our pipeline
>
> Justin — thank you for sending this. I read the 30 pages, and then I did the obvious thing: I opened both books next to the English original and measured them, because that is the only way I know to be useful to you.
>
> Short version: it holds up. Page count, page size, image count, and — the part I expected to break — verse placement. All thirty chapter pages carry exactly the same verses as the English, page for page. That is the hardest thing to get right and you got it.
>
> We have been building the same book in Chinese, page-aligned, from the same InDesign PDF. So here is what the comparison showed, in the order I would fix it:
>
> 1. **Chinese chapter pages stop short.** Scaling runs 100→80% only. Across the 31 chapter pages the Chinese column ends an average of 164 pt above the English one; two pages are ~320 pt short, about half a column of white. If you let the search run 100→118% and pick the size from the *densest* page of each chapter run (uniform per week), that white space goes away. This was the single biggest visual difference between your book and ours.
> 2. **Label bars keep the English width.** Page 46: the three beige bars have identical coordinates in all three books (right edge 193.3 pt). English text ends at 190, Spanish at 189 — Chinese at 116. The bar is 77 pt too long. You already repaint them on move; they need to be re-fitted on width too.
> 3. **Font names.** Every Chinese weight in the PDF is called `Noto Sans SC Thin` (actually 300/400/500/700/900), and every serif is `Noto Serif SC ExtraLight` (actually 400/700). The outlines are right; the name table just wasn't regenerated after instancing. Anyone doing a prepress check on that file will be misled — I was, until I extracted the fonts.
> 4. **Four characters fell back.** 通 (p24), 伴 (p92), ［］ (p105), 峰 (p172) land in Droid Sans Fallback, which means the subset was computed before the final merge. Subset after merge, or assert that every character in every unit is in the font.
> 5. **CUV import.** 1:15 reads 锻链 where the CUV has 锻炼. And every 神 carries a U+3000 before it (~74 places), including after an opening quote. If that is the 敬空 convention from the edition the church prints, keep it; if it came from the dataset, it is worth a pass.
>
> Two things on the delivery side, which you can ignore if the files are only for review: no bookmarks, no metadata, and no machine-translation statement. The original has none either, so it is not a bug — but your own line, that no church should publish Scripture-adjacent material only a model has read, is the one thing the PDF itself doesn't say. We put it on page 2: machine translation, no human review, which CUV edition, copyright, not an official publication. Cheaper than a lawsuit, and it costs one page.
>
> Your question 1 is the one I would spend the next month on. You do not need a big labelled set. Stratify: a few pages per section type, two independent native reviewers, and then keep three sentences strictly apart — "passes its own checks", "human-sampled", "human-approved". The gap between the first and the third is where a church gets hurt, and it is also where your Turing questions are already doing the real work.
>
> What we would want from you: click-to-edit with `Intl.Segmenter` for Chinese word boundaries, offsets that map back into tagged markup without losing tags, and the 409 on overlapping edits. We have that for subtitles, not for the book.
>
> One boundary, so nothing is ambiguous: this is a personal project, not affiliated with the church, and we do not publish anything at the church's review status. If a series page ever combines your book with our weekly sermon work, each artifact has to carry its own provenance.
>
> Happy to send you the layout report from our build, or to walk through page 46 and page 133 together. And if you want a second pair of eyes on the Turing questions themselves, that is the part I would most enjoy arguing about.

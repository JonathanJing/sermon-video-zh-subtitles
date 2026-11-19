# 回信草稿 v4（英文，配 package 一起发）

> v4 相比 v3 的变化：开头加致歉与 12/6 上线背景（含 GTA 6 那句），把"他的文档很流程化、我们受借鉴"放到第二段并写具体，
> 第三段交代"我们的过程其实更糙 → 所以我去量了一遍"，然后才是 package 与三条发现。附件即 `interpreter-handoff-20261118.zip`。

---

**Subject:** Re: Interpreter — sorry for the slow reply, plus a package from the other side

Justin —

Sorry this took so long. We are mid-crunch on a project that has to be live for users before December 6, so everybody on
the team is running in circles right now. Definitely not for GTA 6.

I read all thirty pages. What struck me is that it is a **process** document, not a tool demo — the term-list pass before
anything else, the rule that every later pass may only return fixes, the triage layer that turns hundreds of machine flags
into fifty questions a volunteer can actually answer. That last one is the best idea in the document and the one I would
copy first. Plenty of people could have shipped a prompt and called it a pipeline; you wrote down the decisions instead.

The uncomfortable part is that our edition of the same book was not built that way. It was one long conversation, a lot of
luck, and two days of hand-layout. So while I was going through your two books I did the only thing I actually know how to
do: measured them against the English original. That turned into a package — our real process (including the parts where it
was worse than yours), the standards we ended up holding ourselves to, and the places I would look at first if I were you.

**The package — 16 files, ~80 KB.** Start with `01`, four pages. `02` is our full playbook. `07b` is the one I would open
first: all 31 chapter pages, sorted by how much empty column each one has.

What I found, in order of how visible it is:

1. **The Chinese chapter pages stop short.** Your search runs 100→80 % only, so a translation that needs *less* space is
   never set larger. Mean gap 164 pt against the English column; p133 and p53 are over 320 — nearly half a column. The
   Spanish book in the same pipeline averages 28 pt, which is the tell: the rule is fine, it just cannot grow.
2. **Label bars keep the English width.** Page 46: all three beige rects are byte-identical to the English, and the Chinese
   text is 77 pt narrower than its bar. Position is repainted; width is not.
3. **Font names.** Every Chinese weight in the PDF is named `Noto Sans SC Thin` — 300 through 900. The outlines are correct;
   the name table just was not regenerated after instancing. It misled me until I extracted the fonts.

Two questions:

- When do you expect the first real reviewer round? Section 17 says no fluent reviewer has finished a page, and that single
  fact changes what the document can claim.
- Do you want a **unit-level comparison** — your translation, ours and the English side by side for the same page? It is the
  closest thing to a usable evaluation either of us has, and it is half done on our side.

One boundary, so nothing is ambiguous: this is a personal project, not affiliated with the church, and our Chinese edition is
machine translation with a disclosure page too. I am not holding up a standard — just a second measurement.

Talk soon — and good luck with the launch.

— Jonathan

---

## 发送前检查

- [ ] 12/6 的表述与真实计划一致；如果日期可能变，改成 "before early December"
- [ ] zip 32–38 KB，可直接邮件附；或放 Drive 给链接
- [ ] `01` 里的数字与 `07b` 一致（164 pt / 322.9 / 321.7）
- [ ] 三条发现都能在 `01` 或 `07b` 里被他自己验证
- [ ] 若他要「逐单元三栏对比」，收到 `units.json` 后再承诺排期，别在信里给时间

## 语气取舍说明

- **致歉只占两句**：一句说原因（12/6 上线），一句自嘲（GTA 6）。再多就变成解释自己。
- **夸奖要具体到章节**：术语表先行、只出修正、分诊层——这三点是文档里真正稀缺的设计，说明我们读了，不是客套。
- **"我们的过程更糙"必须写**：这是全信最有力的地方。它把"我来给你提意见"变成"我拿同一道题做过一遍，成绩不如你，但我量了"。
- **三条发现按"看得见"排序**：留白 → 色块 → 字体名。前两条是设计师一眼能看到的，第三条是技术债。

# 回信草稿 v5（英文，配 package 一起发）

> v5 相比 v4 的变化：**从"给三条建议"改成"一个痛点 + 两条 takeaway + 志愿审阅"**。
> 判断：他们做得已经很好，再列建议会显得指手画脚；而我们能提供的、他真正缺的东西是**母语审阅**。
> 技术发现只留最显眼的一条（经文页留白），其余都在 package 里，他愿意看再看。

---

**Subject:** Re: Interpreter — sorry for the slow reply, plus an offer

Justin —

Sorry this took so long. We are mid-crunch on a project that has to be live for users before December 6, so everybody on
the team is running in circles right now. Definitely not for GTA 6.

I read all thirty pages. It is a **process** document, not a tool demo — the term-list pass before anything else, the rule
that every later pass may only return fixes, the triage layer that turns hundreds of machine flags into fifty questions a
volunteer can answer. That last one is the best idea in there, and we took notes on it.

Here is the thing I keep coming back to: your section 17 is honest, and the first item on it is the only one I cannot
imagine engineering around — *no fluent reviewer has finished a page*. Everything else on that list has a technical fix.
That one needs a person.

**So let me be one.** I am a native Chinese speaker, and I have read this book more closely than almost anyone: we
translated all 180 pages of it, page by page, and I have been through the English and the Chinese side by side more times
than I would like to admit. Set up a sandbox copy of the Chinese review, send me the link, and I will go through it and
leave notes — in Chinese where it is a wording question, in English where it is a decision you need to make. No deadline on
your side; I will work through it between now and whenever you need it.

Two things we learned the hard way, for what they are worth:

1. **If you ever need page-for-page identity, do not rebuild in HTML.** Our first build turned 180 pages into 194, and every
   cross-reference broke. Redacting the source glyphs and setting the translation into the same boxes is the only route that
   keeps the page count — and the verse-per-page placement, which you already have.
2. **The fit has to be allowed to grow.** Your search runs 100→80 % only, so a Chinese chapter that needs less space is never
   set larger. On page 133 the Chinese column ends 323 pt above the English one — nearly half a page of white. The Spanish
   book in the same pipeline averages 28 pt, which is the tell: the rule is fine, it just cannot grow.

I wrote the rest down rather than putting it in this email — our real process (including the parts where it was worse than
yours), the standards we ended up holding ourselves to, and the page-level measurements. `01` is four pages, `07b` is the
data. Read it if it is useful, ignore it if it is not; the offer above stands either way.

One boundary, so nothing is ambiguous: this is a personal project, not affiliated with the church, and our Chinese edition
is machine translation with a disclosure page too. I am not holding up a standard — just offering a pair of eyes that
happens to be fluent.

Good luck with the launch. Send the sandbox link whenever it exists.

— Jonathan

---

## 发送前检查

- [ ] 12/6 与真实计划一致；可能变就写 "early December"
- [ ] 志愿审阅的承诺是"在两次交付之间推进"，不要给自己钉死日期
- [ ] 明确说"沙盒副本"，不要动他们真实的 review
- [ ] zip 38 KB 可直附；`01` / `07b` 的文件名与包内一致
- [ ] p133 的 323 pt 在 `07b` 第一行，他能立刻验证

## 语气取舍说明

- **建议只留两条，且都写成"我们踩过的坑"**，不写成"你应该"。第一条是路线选择（教训），第二条是他自己的数据里最显眼的一处。
- **痛点选的是他自己写下的那一条**（§17 第一条），不是我们挑的。这样既不冒犯，又正好是我们能补的。
- **志愿者提议放在正中间**，因为它比 package 更有价值；后面那句 "the offer above stands either way" 把 package 降级成可选项，不给他必须读完的压力。
- **删掉的**：色块宽度、字体名、字符回退、声明页——全在 package 里，不在信里出现。他若读了自然会看到。
- **保留边界段**：我们是机翻 + 声明页，不是更高标准。这句让"我来审你"不变成居高临下。

# 回信草稿 v3（英文，配 package 一起发）

> 变化：v2 说"附一份文档"，现在是"附一个 13 文件的小 package"；正文只留三条 + 两个问题；
> 明确指向 `01` 和 `07`（CSV）两个文件。附件即 `artifacts/handoff/interpreter-handoff-20261118.zip`。

---

**Subject:** Re: Interpreter — we ran the same book through ours, and wrote it down

Justin —

I read all thirty pages, then did the obvious thing: opened both books next to the English original and measured
them. Then I got self-conscious about sending opinions without evidence, so I wrote it up properly and put it in one
folder.

The short version: it holds up where it matters most. All thirty chapter pages carry exactly the same verses as the
English, page for page. That is the thing I expected to break, and it didn't.

**The package (13 files, ~60 KB).** Start with `01` — four pages: how we actually produced our edition, the seven
standards we ended up holding ourselves to, and ten things from our build you can take. `02` is the full playbook,
`03`–`05` are the typography template, the font notes and the build assertions. `07b` is the 31 chapter pages only, sorted worst-first; `07` is all 180 pages.

If you only look at one thing, make it `07b`. It lists, for all 180 pages, where the English column ends, where each
Chinese column ends, the type size used, and the gap. Filter to the 31 chapter pages and sort by gap — your worst pages
come to the top. Mean gap is 164 pt; p133 and p53 are just over 320 pt, nearly half a column.

The three fixes I would do first:

1. **Let the fit grow above 100 %.** Your search runs 100→80 only. Set the size once per chapter run from the *densest*
   page, 10–13 pt, uniform per week, and the white space goes away. (Ours averages 64 pt, and we still have work to do.)
2. **Refit the label bars to the new text width**, not just the new position. Page 46: all three beige rects are
   identical to the English, and the Chinese text is 77 pt narrower than its bar.
3. **Regenerate the font name table after instancing.** Every Chinese weight in your PDF is named `Noto Sans SC Thin` —
   300, 400, 500, 700 and 900 all carry the same name, so anyone doing a prepress check is misled. I was, until I
   extracted the fonts.

Two questions:

- When do you expect the first real reviewer round? Section 17 says no fluent reviewer has finished a page, and that one
  fact changes what the document can claim.
- Do you want a **unit-level comparison** — your translation, ours and the English side by side for the same page? It is
  the closest thing to a usable evaluation either of us has, and it's half done on our side.

One boundary, so nothing is ambiguous: this is a personal project, not affiliated with the church, and our Chinese edition
is machine translation with a disclosure page too. I'm not holding up a standard — just a second measurement.

Happy to walk through page 46 and page 133 together whenever it's useful.

— Jonathan

---

## 发送前检查

- [ ] zip 里没有原书 PDF、页面图或我们的译文（确认只有 `.md` / `.css` / `.csv`）
- [ ] `01` 里的数字与 `07` 的 CSV 一致
- [ ] 收件人能看到 Drive/附件；zip 32 KB，可直接邮件附
- [ ] 若他要「逐单元三栏对比」，再向他要 `units.json`，不要主动承诺工作量

// l0.decisions: the frozen kickoff decisions (runbook §0), prefilled from the weekly defaults.
import { $, h, t, list, quoted, keyed, loadGate, showFatal, setupDecision, createDraft, createClipPlayer, playButton, fmtClock, fmtDuration, short, fmtWhen, LOCALE_NAMES } from "./gate.mjs";
import { readPassages } from "./passages.mjs";

let gate, data, decision, draft;
const state = { values: {}, titles: {}, format: "title_only", window: { start: 0, end: 0 }, deliverables: [], passages: "" };
// The week's reading: prefilled from the title table, read here the way the Mac will read it.
const declared = () => (data.passages ? readPassages(state.passages, data.passages.books) : null);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const locales = () => state.values.locales || [];
const speakerOption = () => data.choices.find(c => c.key === "speakerId").options.find(o => o.value === state.values.speakerId);

// English for what the production machine sends in Chinese, by its stable key. Names of people, the
// basis it gives for a default and the schedule stay as sent.
const CHOICE_EN = { form: "Format", locales: "Languages", sync: "Sync", publish: "Publishing", speakerId: "Speaker" };
const OPTION_EN = { full: "Full sermon", clip: "10-minute clip", "zh-Hans": "Chinese", ko: "Korean", es: "Spanish",
  synced: "Synced to the video", independent: "Stand-alone audio", production_page: "Public page", dev_review: "Dev review only", none: "No page" };
const HELP_EN = {
  clip: "Clips can't be processed automatically yet; choosing this pauses for manual work.",
  synced: "Each sentence is placed at the time of its English original. When it does not fit, silences are trimmed first, then the sentence is sped up to at most 1.15×, and only as a last resort are a few words cut.",
  independent: "Natural pace with nothing condensed; the dub runs longer than the original and does not follow the picture.",
  production_page: "Published as human_reviewed: someone has to listen to every full track and review its translation.",
};
const DELIVERABLE_EN = { 1: "Page + assets in three languages (page/content/audio/captions)", 2: "Release package", 3: "Catalog (multilingual-v5/v4/v3)",
  4: "English reference /english-reference/<pageId>.json", 5: "Live alignment (sidecar + per-language fingerprint index)", 6: "Study guide entry", 7: "Statistics catalog" };
const choiceName = choice => keyed(CHOICE_EN, choice.key, choice.label);
const optionName = option => keyed(OPTION_EN, option.value, option.label);
const optionHelp = option => (option.help ? keyed(HELP_EN, option.value, option.help) : null);

function renderChoices() {
  $("choices").replaceChildren(...data.choices.map(choice => {
    const value = state.values[choice.key];
    const changed = !same(value, choice.value);
    const buttons = choice.options.map(option => {
      const pressed = choice.multi ? value.includes(option.value) : value === option.value;
      const notes = [];
      if (choice.key === "speakerId") {
        const missing = locales().filter(l => !(option.locales || []).includes(l));
        const names = list(missing.map(l => LOCALE_NAMES[l] || l));
        if (missing.length) notes.push(t(`不支持${names}`, `No ${names}`));
        if (!option.checkpointReady) notes.push(t("声音文件还没准备好", "Voice file not ready"));
      }
      return h("button", { type: "button", "aria-pressed": String(pressed), disabled: gate.state !== "open",
        dataset: { key: choice.key, value: option.value }, title: optionHelp(option) },
        optionName(option), notes.length ? h("span", { class: "flag bad", text: notes.join(" · ") }) : null);
    });
    const picked = choice.options.filter(o => (choice.multi ? value.includes(o.value) : value === o.value) && o.help);
    return h("article", { class: `row${changed ? " flagged" : ""}` },
      h("div", { class: "row-head" }, h("strong", { text: choiceName(choice) }),
        h("span", { class: `flag ${changed ? "good" : ""}`, text: changed ? t("你改过", "Changed") : t("默认", "Default") })),
      h("div", { class: "seg", role: "group", "aria-label": choiceName(choice) }, buttons),
      picked.map(o => h("p", { class: "secondary", text: optionHelp(o) })),
      choice.evidence ? h("p", { class: "secondary", text: t(`依据：${choice.evidence}`, `Basis: ${choice.evidence}`) }) : null);
  }));
}

function renderTitles() {
  const title = data.title, missing = t("未识别", "Not detected");
  $("title-basis").textContent = title.basis === "title_table" ? t(`标题表第 ${title.week} 周`, `Title table, week ${title.week}`)
    : t("标题表里没有，请填写", "Not in the title table — please fill in");
  $("title-basis").className = `flag ${title.basis === "title_table" ? "" : "bad"}`;
  $("title-facts").replaceChildren(
    h("dt", { text: t("英文原标题", "Original English title") }), h("dd", { lang: "en", text: title.english || missing }),
    h("dt", { text: t("经文", "Scripture") }), h("dd", { text: title.scripture || missing }),
    h("dt", { text: t("系列", "Series") }), h("dd", { text: (title.series && title.series["zh-Hans"]) || missing }));
  $("titles").replaceChildren(...locales().map(locale => h("label", { class: "field" },
    h("span", { text: t(`${LOCALE_NAMES[locale] || locale}讲题`, `${LOCALE_NAMES[locale] || locale} title`) }),
    h("input", { type: "text", lang: locale, value: state.titles[locale] || "", disabled: gate.state !== "open", dataset: { titleLocale: locale } }))));
  for (const button of $("title-format").querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(button.dataset.format === state.format));
    button.disabled = gate.state !== "open";
  }
}

function renderPassages() {
  const offered = data.passages;
  $("passages-card").hidden = !offered;
  if (!offered) return;                       // a task opened before this field existed
  const read = declared(), changed = !same(read.understood, offered.value) || read.unparsed.length > 0;
  $("passages-basis").textContent = changed ? t("你改过", "Changed")
    : ({ title_table: t("标题表", "Title table"), unparsed: t("标题表里的没能识别", "Title table entry not recognized") })[offered.basis] || t("标题表里没有", "Not in the title table");
  $("passages-basis").className = `flag ${changed ? "good" : ""}`;
  const lines = [];
  if (read.unparsed.length) lines.push(t(`没能识别${quoted(read.unparsed)}。请按「启 21:9–21」或「Revelation 21:9-21」的格式填写，或者删掉。`,
    `Could not read ${quoted(read.unparsed)}. Please write it like “Revelation 21:9-21”, or remove it.`));
  if (read.chapters.length) lines.push(t(`会在这些章里查找读经：${list(read.chapters)}（读经常常跨章，所以各自的下一章也会一起看）。`,
    `Readings will be looked for in: ${list(read.chapters)} (a reading often runs into the next chapter, so that is checked too).`));
  else if (!read.unparsed.length) lines.push(t("没有填写：只识别讲员自己说出出处的读经。", "Left empty: only readings whose reference the speaker says aloud are recognized."));
  if (offered.unparsed.length && !changed) lines.push(t(`标题表里写的是${quoted(offered.unparsed)}，系统没能识别；如有需要，请在这里填写。`,
    `The title table says ${quoted(offered.unparsed)}, which could not be read; fill it in here if needed.`));
  if (!offered.detect) lines.push(t("读经识别目前在配置里是关闭的，这里填写的内容只作记录。", "Scripture detection is switched off in the configuration; what is entered here is only kept as a record."));
  $("passages-read").textContent = lines.join(" ");
  $("passages-read").dataset.blocked = String(read.unparsed.length > 0);
}

function renderWindow() {
  const { start, end } = state.window;
  $("window-start").value = start;
  $("window-end").value = end;
  const whole = start === 0 && Math.abs(end - data.window.mediaDuration) < 0.01;
  $("window-note").textContent = t(`当前范围 ${fmtClock(start)}–${fmtClock(end)}，共 ${fmtDuration(end - start)}${whole ? "（整个文件）" : "（已调整）"}。文件全长 ${fmtDuration(data.window.mediaDuration)}。`,
    `Current range ${fmtClock(start)}–${fmtClock(end)}, ${fmtDuration(end - start)} in total (${whole ? "whole file" : "adjusted"}). The file is ${fmtDuration(data.window.mediaDuration)} long.`);
}

function renderDeliverables() {
  $("deliverables").replaceChildren(...state.deliverables.map(item => h("article", { class: `row${item.deliver ? "" : " flagged"}` },
    h("div", { class: "row-head" }, h("strong", { text: `${item.n}. ${keyed(DELIVERABLE_EN, item.n, item.label)}` })),
    h("div", { class: "seg" },
      h("button", { type: "button", class: "small", "aria-pressed": String(item.deliver), disabled: gate.state !== "open", dataset: { n: item.n, deliver: "1" }, text: t("本轮交付", "Deliver") }),
      h("button", { type: "button", class: "small", "aria-pressed": String(!item.deliver), disabled: gate.state !== "open", dataset: { n: item.n, deliver: "0" }, text: t("本轮不交付", "Skip this round") })),
    item.deliver ? null : h("input", { type: "text", placeholder: t("不交付的原因", "Reason for skipping"), value: item.reason || "",
      "aria-label": t(`第 ${item.n} 项不交付的原因`, `Reason for skipping item ${item.n}`), dataset: { reasonFor: item.n } }))));
}

function save() { draft.save({ ...state, decision: decision ? decision.state() : null }); }

function collect(verdict) {
  const option = speakerOption(), picked = locales();
  const publishing = state.values.publish !== "none";
  const { start, end } = state.window;
  let blocked = null;
  if (!picked.length) blocked = t("请至少选一种语言", "Please choose at least one language");
  else if (!option) blocked = t("请选择讲员", "Please choose the speaker");
  else if (picked.some(l => !(option.locales || []).includes(l))) blocked = t(`${option.label} 的声音不支持所选的某种语言；请换一位讲员，或去掉那种语言`,
    `${option.label}'s voice does not support one of the selected languages. Choose another speaker, or remove that language`);
  else if (!option.checkpointReady) blocked = t(`${option.label} 的声音文件还没有放到制作系统上`, `${option.label}'s voice file is not on the production system yet`);
  else if (publishing && picked.some(l => !(state.titles[l] || "").trim())) blocked = t("每种要发布的语言都需要填写讲题", "Every language being published needs a title");
  else if (!(start >= 0 && end > start && end <= data.window.mediaDuration + 0.01)) blocked = t("翻译范围的起止时间不对，请检查", "The start and end of the range do not look right — please check");
  else if (state.deliverables.some(d => !d.deliver && !(d.reason || "").trim())) blocked = t("这一轮不交付的项目，请写明原因", "Please give a reason for each item left out this round");
  const read = declared();
  if (!blocked && read && read.unparsed.length) blocked = t(`经文段${quoted(read.unparsed)}没能识别，请修改或删掉`, `Could not read the passage ${quoted(read.unparsed)}. Please correct or remove it`);
  const changed = data.choices.filter(c => !same(state.values[c.key], c.value)).map(c => c.key);
  if (!same(state.titles, data.title.titles) || state.format !== data.title.format) changed.push("title");
  if (!(start === data.window.start && end === data.window.end)) changed.push("window");
  if (state.deliverables.some(d => !d.deliver)) changed.push("deliverables");
  if (read && !same(read.understood, data.passages.value)) changed.push("passages");
  const label = key => { const c = data.choices.find(x => x.key === key); const v = state.values[key];
    return list(c.options.filter(o => (c.multi ? v.includes(o.value) : v === o.value)).map(optionName)); };
  const listen = Math.round((end - start) * 1.28 / 60) * picked.length;
  const delivered = state.deliverables.filter(d => d.deliver).length;
  const changedName = key => ({ title: t("标题", "title"), window: t("翻译范围", "range"), deliverables: t("交付范围", "deliverables"), passages: t("本期经文", "passage") })[key]
    || choiceName(data.choices.find(c => c.key === key));
  return {
    blocked,
    payload: { decisions: state.values, title: { basis: changed.includes("title") ? "approved_exception" : data.title.basis,
        english: data.title.english, format: state.format, titles: Object.fromEntries(picked.map(l => [l, (state.titles[l] || "").trim()])) },
      window: { start, end }, deliverables: state.deliverables.map(d => ({ n: d.n, deliver: d.deliver, reason: d.deliver ? null : d.reason })),
      ...(read ? { passages: read.understood } : {}),
      changedFromDefaults: changed },
    summary: [
      verdict === "approved" ? t("按以下决定开工，之后不再更改", "Start production with these decisions; they stay fixed afterwards")
        : t("暂不开工，先处理备注里提到的问题", "Hold the start until the issue in the note is sorted out"),
      `${label("form")} · ${label("locales")} · ${label("sync")} · ${label("publish")}`,
      t(`讲员 ${label("speakerId")} · 讲题「${state.titles[picked[0]] || "未填"}」`, `Speaker ${label("speakerId")} · title “${state.titles[picked[0]] || "not filled in"}”`),
      t(`范围 ${fmtClock(start)}–${fmtClock(end)} · 七项中交付 ${delivered} 项`, `Range ${fmtClock(start)}–${fmtClock(end)} · delivering ${delivered} of the 7 items`),
      read ? (read.understood.length ? t(`本期经文：${read.understood.join("；")}`, `This week's passage: ${read.understood.join("; ")}`)
        : t("本期经文：没有填写，只识别讲员说出出处的读经", "This week's passage: none entered; only readings the speaker names aloud are recognized")) : null,
      changed.length ? t(`与默认不同：${list(changed.map(changedName))}`, `Changed from the defaults: ${list(changed.map(changedName))}`) : t("全部按默认值", "Everything at its default"),
      t(`之后听审合计大约 ${listen} 分钟（${picked.length} 条完整音轨）`, `Listening review later: about ${listen} minutes in total (${picked.length} full track${picked.length === 1 ? "" : "s"})`),
    ].filter(Boolean),
  };
}

async function main() {
  gate = await loadGate("decisions");
  data = gate.data;
  draft = createDraft(gate);
  const saved = draft.load();
  Object.assign(state, {
    values: Object.fromEntries(data.choices.map(c => [c.key, c.value])), titles: { ...data.title.titles }, format: data.title.format,
    window: { start: data.window.start, end: data.window.end }, deliverables: data.deliverables.map(d => ({ ...d })),
    passages: data.passages ? data.passages.value.join("；") : "" });
  if (saved) Object.assign(state, { values: saved.values, titles: saved.titles, format: saved.format, window: saved.window, deliverables: saved.deliverables,
    passages: typeof saved.passages === "string" ? saved.passages : state.passages });

  const source = data.source;
  $("source").replaceChildren(
    h("dt", { text: t("文件", "File") }), h("dd", {}, source.fileUrl ? h("a", { href: source.fileUrl, target: "_blank", rel: "noopener", text: source.fileName }) : source.fileName),
    h("dt", { text: t("大小与时长", "Size and length") }), h("dd", { text: `${(source.sizeBytes / 1e9).toFixed(2)} GB · ${fmtDuration(source.durationSeconds)}` }),
    h("dt", { text: t("上传时间", "Uploaded") }), h("dd", { text: fmtWhen(source.uploadedAt) }),
    h("dt", { text: t("文件指纹", "File checksum") }), h("dd", { class: "mono", title: source.sha256, text: short(source.sha256) }),
    h("dt", { text: t("来源署名", "Source attribution") }), h("dd", { text: source.attribution }),
    h("dt", { text: t("自动开工的依据", "Basis for the automatic start") }), h("dd", { text: source.authorization }));
  $("plan").replaceChildren(...data.plan.map(step => h("li", {}, h("span", { class: "mark", text: "·" }),
    h("span", {}, t(`${step.label}：${step.when}`, `${step.label}: ${step.when}`), h("small", { text: step.effort })))));
  $("window-tools").replaceChildren(playButton(data.window.head, t("▶ 开头 15 秒", "▶ First 15 s")), playButton(data.window.tail, t("▶ 结尾 15 秒", "▶ Last 15 s")));

  decision = setupDecision(gate, { collect, onChange: () => decision && save() });
  if (saved) decision.restore(saved.decision);
  const rerender = () => { renderChoices(); renderTitles(); renderPassages(); renderWindow(); renderDeliverables(); decision.refresh(); };
  rerender();
  $("passages").value = state.passages;
  $("passages").disabled = gate.state !== "open";
  $("passages").addEventListener("input", event => { state.passages = event.target.value; renderPassages(); decision.refresh(); });
  createClipPlayer(gate, $("clip"));

  $("choices").addEventListener("click", event => {
    const button = event.target.closest("button[data-key]");
    if (!button) return;
    const choice = data.choices.find(c => c.key === button.dataset.key), value = button.dataset.value;
    if (choice.multi) {
      const set = new Set(state.values[choice.key]);
      set.has(value) ? set.delete(value) : set.add(value);
      state.values[choice.key] = choice.options.map(o => o.value).filter(v => set.has(v));
    } else state.values[choice.key] = value;
    rerender();
  });
  $("titles").addEventListener("input", event => { state.titles[event.target.dataset.titleLocale] = event.target.value; decision.refresh(); });
  $("title-format").addEventListener("click", event => {
    const button = event.target.closest("button[data-format]");
    if (button) { state.format = button.dataset.format; renderTitles(); decision.refresh(); }
  });
  for (const [id, key] of [["window-start", "start"], ["window-end", "end"]]) {
    $(id).disabled = gate.state !== "open";
    $(id).addEventListener("change", event => { state.window[key] = Number(event.target.value); renderWindow(); decision.refresh(); });
  }
  $("deliverables").addEventListener("click", event => {
    const button = event.target.closest("button[data-n]");
    if (!button) return;
    state.deliverables.find(d => String(d.n) === button.dataset.n).deliver = button.dataset.deliver === "1";
    renderDeliverables(); decision.refresh();
  });
  $("deliverables").addEventListener("input", event => {
    const n = event.target.dataset.reasonFor;
    if (n) { state.deliverables.find(d => String(d.n) === n).reason = event.target.value; decision.refresh(); }
  });
}

main().catch(showFatal);

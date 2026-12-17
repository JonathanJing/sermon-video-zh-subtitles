// l0.decisions: the frozen kickoff decisions (runbook §0), prefilled from the weekly defaults.
//
// Each decision is one answer, saved the moment it is changed (events.mjs): several people can fill
// in different parts, and everyone sees who chose what. An answer is kept under a key that holds the
// value the page offered, so when the title table or a default changes only that answer is asked
// again. `state` is what the form shows; the shared answers are put into it as they arrive.
import { $, h, t, count, list, quoted, sent, demo, signIn, loadGate, showFatal, setupDecision, createDraft, createClipPlayer, playButton, fmtClock, fmtDuration, short, fmtWhen, mediaUrl, LOCALE_NAMES } from "./gate.mjs";
import { readPassages } from "./passages.mjs";
import { createReview } from "./events.mjs";
import { canon } from "./fold.mjs";
import { createPeople } from "./reviewers.mjs";

let gate, data, decision, draft, review, people, shared, closed = false;
const state = { values: {}, titles: {}, format: "title_only", window: { start: 0, end: 0 }, deliverables: [], passages: "" };
const open = () => gate.state === "open" && !closed;
const marked = new Map();     // field id -> what the service said about it when it refused a decision
// The week's reading: prefilled from the title table, read here the way the Mac will read it.
const declared = () => (data.passages ? readPassages(state.passages, data.passages.books) : null);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const locales = () => state.values.locales || [];
const speakerOption = () => data.choices.find(c => c.key === "speakerId").options.find(o => o.value === state.values.speakerId);

// ---- the form as answers: one per decision, in the shape the production system compares
// Each language's title is its own answer: a corrected title asks only that language again, and two
// people can each fix a language without that counting as choosing differently.
const titleLocales = () => data.choices.find(choice => choice.key === "locales").options.map(option => option.value);
const titleOf = id => (id.startsWith("title:") ? id.slice(6) : null);
const fieldIds = () => [...data.choices.map(choice => choice.key), ...titleLocales().map(locale => `title:${locale}`), "titleFormat", "window",
  ...(data.passages ? ["passages"] : []), "deliverables"];
function offered(id) {
  if (titleOf(id)) return data.title.titles[titleOf(id)] || "";
  if (id === "titleFormat") return data.title.format;
  if (id === "window") return { start: data.window.start, end: data.window.end };
  if (id === "passages") return data.passages.value;
  if (id === "deliverables") return data.deliverables.map(item => ({ n: item.n, deliver: true, reason: null }));
  return data.choices.find(choice => choice.key === id).value;
}
// What the form holds for one decision now; null while it cannot be saved (a passage that cannot be read yet).
function formValue(id) {
  if (titleOf(id)) return (state.titles[titleOf(id)] || "").trim();
  if (id === "titleFormat") return state.format;
  if (id === "window") return { start: state.window.start, end: state.window.end };
  if (id === "passages") { const read = declared(); return read.unparsed.length ? null : read.understood; }
  if (id === "deliverables") return state.deliverables.map(item => ({ n: item.n, deliver: item.deliver, reason: item.deliver ? null : (item.reason || "") }));
  return state.values[id];
}
function setForm(id, value) {
  if (titleOf(id)) state.titles[titleOf(id)] = value;
  else if (id === "titleFormat") state.format = value;
  else if (id === "window") state.window = { start: value.start, end: value.end };
  else if (id === "passages") state.passages = value.join("；");
  else if (id === "deliverables") state.deliverables = data.deliverables.map(item => ({ ...item, ...(value.find(entry => entry.n === item.n) || {}) }));
  else state.values[id] = value;
}
const field = id => shared.fields.find(entry => entry.id === id);
const myActor = () => people.myActor();
const said = stance => JSON.parse(stance.result);
const mine = id => field(id).answer.stances.find(stance => stance.actor === myActor()) || null;
const canSettle = () => Boolean(review.me && review.me.roles.some(role => role === "resolve" || role === "owner"));
const settled = entry => entry.answer.status === "agreed" || entry.answer.status === "resolved";
// The field whose text box is being typed in: what arrives from others does not overwrite it meanwhile.
function typingIn() {
  const active = document.activeElement;
  if (!active || !active.dataset) return null;
  if (active.dataset.titleLocale) return `title:${active.dataset.titleLocale}`;
  if (active.dataset.reasonFor) return "deliverables";
  return ({ passages: "passages", "window-start": "window", "window-end": "window" })[active.id] || null;
}

// Put the shared answers into the form. A decision in dispute keeps what this reviewer chose; one
// whose offer changed is filled with what was chosen for the earlier offer, and still has to be confirmed.
function applyShared() {
  const busy = typingIn();
  for (const entry of shared.fields) {
    if (entry.id === busy) continue;
    const own = entry.answer.stances.find(stance => stance.actor === myActor());
    const value = settled(entry) ? entry.value : entry.answer.status === "pending" ? (own ? said(own) : null)
      : entry.earlier && entry.earlier.value !== null ? entry.earlier.value : entry.default;
    if (value !== null && canon(value) !== canon(formValue(entry.id))) setForm(entry.id, value);
  }
}

// Save what the form now says for one decision. Going back to the offered value takes my answer
// back, unless someone else chose otherwise or the offer has to be confirmed: then it is an answer.
function commit(id, force = false) {
  const entry = field(id), value = formValue(id);
  if (!entry || value === null || !open()) return;
  marked.delete(id);
  const own = mine(id), others = entry.answer.stances.some(stance => stance.actor !== myActor());
  if (!force && own && canon(said(own)) === canon(value)) return;
  if (!force && canon(value) === canon(entry.default) && !others && !entry.earlier) {
    if (own) review.retract("field", entry.key, "answer");
    return;
  }
  review.act("field", entry.key, "answer", { value, seen: { fieldId: id } });
}

const choiceName = choice => sent(choice, "label");
const optionName = option => sent(option, "label");
const optionHelp = option => sent(option, "help") || null;

const fieldName = id => (titleOf(id) ? t(`${LOCALE_NAMES[titleOf(id)] || titleOf(id)}讲题`, `${LOCALE_NAMES[titleOf(id)] || titleOf(id)} title`) : null)
  || ({ title: t("标题", "title"), titleFormat: t("标题格式", "title format"), window: t("翻译范围", "range"), deliverables: t("交付范围", "deliverables"), passages: t("本期经文", "passage") })[id]
  || choiceName(data.choices.find(choice => choice.key === id));
function describe(id, value) {
  if (titleOf(id)) return value || t("未填", "not filled in");
  if (id === "titleFormat") return value === "title_only" ? t("只显示讲题", "sermon title only") : t("系列名 · 讲题", "series · sermon title");
  if (id === "window") return `${fmtClock(value.start)}–${fmtClock(value.end)}`;
  if (id === "passages") return value.length ? value.join("；") : t("不填", "none");
  if (id === "deliverables") return t(`交付 ${value.filter(item => item.deliver).length} 项`, `${value.filter(item => item.deliver).length} delivered`);
  const choice = data.choices.find(entry => entry.key === id), values = Array.isArray(value) ? value : [value];
  return list(choice.options.filter(option => values.includes(option.value)).map(optionName)) || String(value);
}

// What is to be said about one decision beyond its value: who chose it, a dispute, a changed offer.
function fieldNote(id) {
  const entry = field(id);
  if (!entry) return [];
  const lines = [];
  if (marked.has(id)) lines.push(h("p", { class: "small pending-note", text: marked.get(id) }));
  if (entry.answer.status === "pending") {
    const values = [...new Map(entry.answer.stances.map(stance => [stance.result, said(stance)])).values()];
    lines.push(h("p", { class: "other-mark", dataset: { fieldNote: id } },
      t(`选的不一样：${entry.answer.stances.map(stance => `${people.nameOf(stance.actor)}选「${describe(id, said(stance))}」`).join("；")}。定下来之前不能开工。`,
        `Different choices: ${entry.answer.stances.map(stance => `${people.nameOf(stance.actor)} chose “${describe(id, said(stance))}”`).join("; ")}. Production can't start until this is settled.`),
      open() ? values.map((value, index) => h("button", { type: "button", class: "link", dataset: { pick: id, index: String(index) },
        text: canSettle() ? t(`定为「${describe(id, value)}」`, `Settle on “${describe(id, value)}”`) : t(`我也选「${describe(id, value)}」`, `I choose “${describe(id, value)}” too`) })) : null));
  } else if (entry.answer.status === "untouched" && entry.earlier) {
    const last = entry.earlier.value;
    lines.push(h("p", { class: "other-mark", dataset: { fieldNote: id } },
      last !== null ? t(`这一项给出的默认值变了，需要重新确认。上次${list(entry.earlier.by.map(people.nameOf))}选的是「${describe(id, last)}」，已经填好；新的默认值是「${describe(id, entry.default)}」。`,
        `The value offered for this changed, so it has to be confirmed again. Last time ${list(entry.earlier.by.map(people.nameOf))} chose “${describe(id, last)}”, which is filled in; the new default is “${describe(id, entry.default)}”.`)
        : t(`这一项给出的默认值变了，需要重新确认。上次几位审核者选的不一样；现在填的是新的默认值「${describe(id, entry.default)}」。`,
          `The value offered for this changed, so it has to be confirmed again. Last time the reviewers chose differently; the new default “${describe(id, entry.default)}” is filled in.`),
      open() ? [h("button", { type: "button", class: "link", dataset: { confirmField: id }, text: t("确认用现在填的", "Confirm what is filled in") }),
        last !== null ? h("button", { type: "button", class: "link", dataset: { useDefault: id }, text: t("改用新的默认值", "Use the new default") }) : null] : null));
  } else if (review.live && settled(entry)) {
    lines.push(h("p", { class: "small muted", dataset: { fieldNote: id }, text: entry.answer.status === "resolved"
      ? t(`由${people.nameOf(entry.answer.resolvedBy)}定为「${describe(id, entry.value)}」`, `Settled by ${people.nameOf(entry.answer.resolvedBy)}: “${describe(id, entry.value)}”`)
      : t(`${list(entry.answer.by.map(people.nameOf))}选的`, `Chosen by ${list(entry.answer.by.map(people.nameOf))}`) }));
  } else if (entry.changed) {
    lines.push(h("p", { class: "small muted", dataset: { fieldNote: id }, text: t("这一项的默认值和上一版不同；之前没有人改过它。", "The default for this differs from the previous version; nobody had changed it.") }));
  }
  return lines;
}
function renderNotes() {
  $("note-title").replaceChildren(...[...locales().map(locale => `title:${locale}`), "titleFormat"].flatMap(id => fieldNote(id).map(line => {
    // several answers share this place: say which one a line is about
    if (!line.dataset.fieldNote) return line;
    line.prepend(h("strong", { text: t(`${fieldName(id)}：`, `${fieldName(id)}: `) }));
    return line;
  })));
  for (const id of ["window", "passages", "deliverables"]) if ($(`note-${id}`)) $(`note-${id}`).replaceChildren(...fieldNote(id));
}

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
      return h("button", { type: "button", "aria-pressed": String(pressed), disabled: !open(),
        dataset: { key: choice.key, value: option.value }, title: optionHelp(option) },
        optionName(option), notes.length ? h("span", { class: "flag bad", text: notes.join(" · ") }) : null);
    });
    const picked = choice.options.filter(o => (choice.multi ? value.includes(o.value) : value === o.value) && o.help);
    return h("article", { class: `row${changed ? " flagged" : ""}` },
      h("div", { class: "row-head" }, h("strong", { text: choiceName(choice) }),
        h("span", { class: `flag ${changed ? "good" : ""}`, text: changed ? t("已改", "Changed") : t("默认", "Default") })),
      h("div", { class: "seg", role: "group", "aria-label": choiceName(choice) }, buttons),
      fieldNote(choice.key),
      picked.map(o => h("p", { class: "secondary", text: optionHelp(o) })),
      choice.evidence ? h("p", { class: "secondary", text: t(`依据：${choice.evidence}`, `Basis: ${sent(choice, "evidence")}`) }) : null);
  }));
}

function renderTitles() {
  const title = data.title, missing = t("未识别", "Not detected");
  // A title is not needed to start: translation and dubbing do not use it, and the page waits for it
  // later. So a week without one is a note here, not something to fix before submitting.
  $("title-basis").textContent = title.basis === "title_table" ? t(`标题表第 ${title.week} 周`, `Title table, week ${title.week}`)
    : title.basis === "title_slot" ? t("本期标题记录", "This week's title record")
    : t("还没有，可以稍后补", "Not known yet — can be filled in later");
  $("title-basis").className = `flag ${title.basis === "missing" ? "warn" : ""}`;
  $("title-facts").replaceChildren(
    h("dt", { text: t("英文原标题", "Original English title") }), h("dd", { lang: "en", text: title.english || missing }),
    h("dt", { text: t("经文", "Scripture") }), h("dd", { text: title.scripture || missing }),
    h("dt", { text: t("系列", "Series") }), h("dd", { text: (title.series && title.series["zh-Hans"]) || missing }));
  $("titles").replaceChildren(...locales().map(locale => h("label", { class: "field" },
    h("span", { text: t(`${LOCALE_NAMES[locale] || locale}讲题`, `${LOCALE_NAMES[locale] || locale} title`) }),
    h("input", { type: "text", lang: locale, value: state.titles[locale] || "", disabled: !open(), dataset: { titleLocale: locale } }))));
  for (const button of $("title-format").querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(button.dataset.format === state.format));
    button.disabled = !open();
  }
}

function renderPassages() {
  const offered = data.passages;
  $("passages-card").hidden = !offered;
  if (!offered) return;                       // a task opened before this field existed
  const read = declared(), changed = !same(read.understood, offered.value) || read.unparsed.length > 0;
  $("passages-basis").textContent = changed ? t("已改", "Changed")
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
    h("div", { class: "row-head" }, h("strong", { text: `${item.n}. ${sent(data.deliverables.find(d => d.n === item.n) || item, "label")}` })),   // the label is the gate's, not the draft's
    h("div", { class: "seg" },
      h("button", { type: "button", class: "small", "aria-pressed": String(item.deliver), disabled: !open(), dataset: { n: item.n, deliver: "1" }, text: t("本轮交付", "Deliver") }),
      h("button", { type: "button", class: "small", "aria-pressed": String(!item.deliver), disabled: !open(), dataset: { n: item.n, deliver: "0" }, text: t("本轮不交付", "Skip this round") })),
    item.deliver ? null : h("input", { type: "text", placeholder: t("不交付的原因", "Reason for skipping"), value: item.reason || "", disabled: !open(),
      "aria-label": t(`第 ${item.n} 项不交付的原因`, `Reason for skipping item ${item.n}`), dataset: { reasonFor: item.n } }))));
}

function save() { draft.save({ ...state, decision: decision ? decision.state() : null }); }

// Draw the form again from `state`. A text box being typed in is left alone.
function rerender() {
  const busy = typingIn();
  renderChoices();
  if (!busy || !titleOf(busy)) renderTitles();
  renderPassages();
  if (busy !== "passages") { $("passages").value = state.passages; $("passages").disabled = !open(); }
  if (busy !== "window") { renderWindow(); $("window-start").disabled = !open(); $("window-end").disabled = !open(); }
  if (busy !== "deliverables") renderDeliverables();
  renderNotes();
  if (decision) decision.refresh();
}

function update() {
  shared = review.state();
  applyShared();
  rerender();
  people.render();
  people.follow();
}

// The service refused the decision and said what differs: show the current answers and point at those decisions.
async function onRefused(reply) {
  await review.sync();
  const details = reply.details || {};
  marked.clear();
  for (const entry of details.differences || []) {
    if (entry.kind === "field") marked.set(entry.id, t("提交时这一项刚有变化，请再看一眼", "This changed just as you submitted; please look again"));
  }
  for (const blocker of details.blockers || []) {
    const text = blocker.code === "field_changed" ? t("这一项的默认值变了，需要重新确认", "The default for this changed; it has to be confirmed again")
      : blocker.code === "not_offered" ? t("这一项记下的答案不在页面给出的选项里，请重新选一次", "The answer recorded for this is not one of the options offered here; please choose again")
      : t("这一项选的不一样，需要先定下来", "This was chosen differently and has to be settled first");
    for (const id of blocker.fields || []) marked.set(id, text);
  }
  update();
}

function collect(verdict, { acknowledged = false } = {}) {
  const option = speakerOption(), picked = locales();
  const publishing = state.values.publish !== "none";
  const { start, end } = state.window;
  const disputed = shared.fields.filter(entry => entry.answer.status === "pending");
  const asked = shared.fields.filter(entry => entry.answer.status === "untouched" && entry.earlier);
  // what the form shows and what is saved have to be the same thing before a decision can rest on it
  const unsaved = shared.fields.filter(entry => entry.answer.status !== "pending" && !(entry.answer.status === "untouched" && entry.earlier)
    && (formValue(entry.id) === null || canon(formValue(entry.id)) !== canon(entry.value)));
  const unfinished = review.live ? shared.participants.filter(person => !person.done && person.actor !== myActor()) : [];
  let blocked = null;
  if (closed) blocked = t("这一版现在不能提交，请刷新页面", "This version can no longer be submitted. Please refresh the page");
  else if (disputed.length) blocked = t(`有 ${disputed.length} 项选的不一样，需要先定下来：${list(disputed.map(entry => fieldName(entry.id)))}`,
    `${count(disputed.length, "decision")} chosen differently, to settle first: ${list(disputed.map(entry => fieldName(entry.id)))}`);
  else if (asked.length) blocked = t(`有 ${asked.length} 项的默认值变了，需要重新确认：${list(asked.map(entry => fieldName(entry.id)))}`,
    `The default changed for ${count(asked.length, "decision")}, to confirm again: ${list(asked.map(entry => fieldName(entry.id)))}`);
  else if (verdict === "approved" && unfinished.length && shared.policy.approveWhileOthersUnfinished === "block") blocked = t("还有审核者没有填完", "Other reviewers have not finished");
  else if (!picked.length) blocked = t("请至少选一种语言", "Please choose at least one language");
  else if (!option) blocked = t("请选择讲员", "Please choose the speaker");
  else if (picked.some(l => !(option.locales || []).includes(l))) blocked = t(`${option.label} 的声音不支持所选的某种语言；请换一位讲员，或去掉那种语言`,
    `${option.label}'s voice does not support one of the selected languages. Choose another speaker, or remove that language`);
  else if (!option.checkpointReady) blocked = t(`${option.label} 的声音文件还没有放到制作系统上`, `${option.label}'s voice file is not on the production system yet`);
  else if (!(start >= 0 && end > start && end <= data.window.mediaDuration + 0.01)) blocked = t("翻译范围的起止时间不对，请检查", "The start and end of the range do not look right — please check");
  else if (state.deliverables.some(d => !d.deliver && !(d.reason || "").trim())) blocked = t("这一轮不交付的项目，请写明原因", "Please give a reason for each item left out this round");
  const read = declared();
  if (!blocked && read && read.unparsed.length) blocked = t(`经文段${quoted(read.unparsed)}没能识别，请修改或删掉`, `Could not read the passage ${quoted(read.unparsed)}. Please correct or remove it`);
  if (!blocked && unsaved.length) blocked = t(`「${fieldName(unsaved[0].id)}」的修改还没有保存，请稍等`, `The change to “${fieldName(unsaved[0].id)}” is not saved yet; one moment`);
  const changed = data.choices.filter(c => !same(state.values[c.key], c.value)).map(c => c.key);
  if (!same(state.titles, data.title.titles) || state.format !== data.title.format) changed.push("title");
  if (!(start === data.window.start && end === data.window.end)) changed.push("window");
  if (state.deliverables.some(d => !d.deliver)) changed.push("deliverables");
  if (read && !same(read.understood, data.passages.value)) changed.push("passages");
  const label = key => { const c = data.choices.find(x => x.key === key); const v = state.values[key];
    return list(c.options.filter(o => (c.multi ? v.includes(o.value) : v === o.value)).map(optionName)); };
  const listen = Math.round((end - start) * 1.28 / 60) * picked.length;
  const delivered = state.deliverables.filter(d => d.deliver).length;
  const changedName = fieldName;
  const chosenBy = review.live ? shared.fields.filter(entry => settled(entry)).map(entry => t(`${fieldName(entry.id)}：${list((entry.answer.status === "resolved" ? [entry.answer.resolvedBy] : entry.answer.by).map(people.nameOf))}`,
    `${fieldName(entry.id)}: ${list((entry.answer.status === "resolved" ? [entry.answer.resolvedBy] : entry.answer.by).map(people.nameOf))}`)) : [];
  return {
    blocked,
    acknowledge: review.live && unfinished.length ? t("他们还没填完，我仍然要提交", "They have not finished; submit anyway") : null,
    payload: { decisions: state.values, title: { basis: changed.includes("title") ? "approved_exception" : data.title.basis,
        english: data.title.english, format: state.format, titles: Object.fromEntries(picked.map(l => [l, (state.titles[l] || "").trim()])) },
      window: { start, end }, deliverables: state.deliverables.map(d => ({ n: d.n, deliver: d.deliver, reason: d.deliver ? null : d.reason })),
      ...(read ? { passages: read.understood } : {}),
      changedFromDefaults: changed,
      ...(review.live ? { approval: { mode: "events", foldVersion: review.foldVersion, unfinished: unfinished.map(person => person.actor),
        approvedWithUnfinished: Boolean(acknowledged && unfinished.length), counts: shared.counts } } : {}) },
    summary: [
      verdict === "approved" ? t("按以下决定开工，之后不再更改", "Start production with these decisions; they stay fixed afterwards")
        : t("暂不开工，先处理备注里提到的问题", "Hold the start until the issue in the note is sorted out"),
      `${label("form")} · ${label("locales")} · ${label("sync")} · ${label("publish")}`,
      t(`讲员 ${label("speakerId")} · 讲题「${state.titles[picked[0]] || "未填"}」`, `Speaker ${label("speakerId")} · title “${state.titles[picked[0]] || "not filled in"}”`),
      publishing && picked.some(l => !(state.titles[l] || "").trim())
        ? t("讲题没有填全：现在可以开工，翻译和配音不受影响；页面要等讲题补上才会准备，发布前补好即可",
          "Not every title is filled in: production can start now and translation and dubbing are unaffected; the page is prepared once the titles are in, any time before publishing") : null,
      t(`范围 ${fmtClock(start)}–${fmtClock(end)} · 七项中交付 ${delivered} 项`, `Range ${fmtClock(start)}–${fmtClock(end)} · delivering ${delivered} of the 7 items`),
      read ? (read.understood.length ? t(`本期经文：${read.understood.join("；")}`, `This week's passage: ${read.understood.join("; ")}`)
        : t("本期经文：没有填写，只识别讲员说出出处的读经", "This week's passage: none entered; only readings the speaker names aloud are recognized")) : null,
      changed.length ? t(`与默认不同：${list(changed.map(changedName))}`, `Changed from the defaults: ${list(changed.map(changedName))}`) : t("全部按默认值", "Everything at its default"),
      chosenBy.length ? t(`谁选的：${chosenBy.join("；")}`, `Chosen by: ${chosenBy.join("; ")}`) : null,
      unfinished.length ? t(`还没填完：${list(unfinished.map(person => people.nameOf(person.actor)))}`, `Not finished yet: ${list(unfinished.map(person => people.nameOf(person.actor)))}`) : null,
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
  if (saved) Object.assign(state, { values: saved.values || state.values, titles: saved.titles || state.titles, format: saved.format || state.format,
    window: saved.window || state.window, deliverables: saved.deliverables || state.deliverables,
    passages: typeof saved.passages === "string" ? saved.passages : state.passages });
  // Without keys from the Mac (a demo, or a step that still takes one decision) the answers stay on this device.
  review = createReview(gate, { demo, onChange: () => { if (decision) update(); }, onSignIn: signIn,
    fields: fieldIds().map(id => ({ id, key: `local:${id}`, default: offered(id), required: false })) });
  shared = review.state();
  people = createPeople({ gate, review, shared: () => shared, open, close: () => { closed = true; }, isClosed: () => closed,
    onClosed: () => { rerender(); people.render(); },
    words: { keptHere: t("这一页的选择保存在这台设备上，提交时一并发出。", "What is chosen on this page is kept on this device and sent when the decision is submitted."),
      allSaved: t("每一项选择都已保存，其他审核者几秒内就能看到。", "Every choice is saved; other reviewers see it within seconds."),
      nobodyYet: t("还没有人改过默认值。", "Nobody has changed a default yet."),
      newVersion: revision => t(`开工决定已更新到第 ${revision} 版。已经选过的都保留着，只有默认值变了的那一项需要重新确认。`,
        `The kickoff decisions are now at version ${revision}. What was chosen is kept; only a decision whose default changed has to be confirmed again.`) } });
  applyShared();

  const source = data.source;
  const video = $("source-video");
  if (video) { if (source.video) { video.src = mediaUrl(gate, source.video); video.hidden = false; } else { video.hidden = true; } }
  $("source").replaceChildren(
    h("dt", { text: t("文件", "File") }), h("dd", {}, source.fileUrl ? h("a", { href: source.fileUrl, target: "_blank", rel: "noopener", text: source.fileName }) : source.fileName),
    h("dt", { text: t("大小与时长", "Size and length") }), h("dd", { text: `${(source.sizeBytes / 1e9).toFixed(2)} GB · ${fmtDuration(source.durationSeconds)}` }),
    h("dt", { text: t("上传时间", "Uploaded") }), h("dd", { text: fmtWhen(source.uploadedAt) }),
    h("dt", { text: t("文件指纹", "File checksum") }), h("dd", { class: "mono", title: source.sha256, text: short(source.sha256) }),
    h("dt", { text: t("来源署名", "Source attribution") }), h("dd", { text: source.attribution }),
    h("dt", { text: t("自动开工的依据", "Basis for the automatic start") }), h("dd", { text: sent(source, "authorization") }));
  $("plan").replaceChildren(...data.plan.map(step => h("li", {}, h("span", { class: "mark", text: "·" }),
    h("span", {}, t(`${step.label}：${step.when}`, `${sent(step, "label")}: ${sent(step, "when")}`), h("small", { text: sent(step, "effort") })))));
  $("window-tools").replaceChildren(playButton(data.window.head, t("▶ 开头 15 秒", "▶ First 15 s")), playButton(data.window.tail, t("▶ 结尾 15 秒", "▶ Last 15 s")));

  decision = setupDecision(gate, { collect, draft, onRefused, onChange: () => decision && save(),
    onSubmitted: () => { closed = true; review.clearLocal(); } });
  if (saved) decision.restore(saved.decision);
  rerender();
  people.render();
  review.start();
  people.bind();
  $("passages").addEventListener("input", event => { state.passages = event.target.value; renderPassages(); decision.refresh(); });
  $("passages").addEventListener("change", () => { commit("passages"); });
  createClipPlayer(gate, $("clip"));
  // settling a dispute, confirming a changed offer
  document.querySelector("main").addEventListener("click", event => {
    const pick = event.target.closest("button[data-pick]"), confirm = event.target.closest("button[data-confirm-field]"), reset = event.target.closest("button[data-use-default]");
    if (!open() || !(pick || confirm || reset)) return;
    if (pick) {
      const entry = field(pick.dataset.pick);
      const value = [...new Map(entry.answer.stances.map(stance => [stance.result, said(stance)])).values()][Number(pick.dataset.index)];
      if (canSettle()) review.act("field", entry.key, "resolve", { dimension: "answer", result: { value }, seen: { fieldId: entry.id },
        covers: entry.answer.stances.filter(stance => stance.result !== canon(value)).map(stance => stance.eventId) });
      else review.act("field", entry.key, "answer", { value, seen: { fieldId: entry.id } });
    } else if (confirm) commit(confirm.dataset.confirmField, true);
    else { setForm(reset.dataset.useDefault, field(reset.dataset.useDefault).default); commit(reset.dataset.useDefault, true); }
  });

  $("choices").addEventListener("click", event => {
    const button = event.target.closest("button[data-key]");
    if (!button) return;
    const choice = data.choices.find(c => c.key === button.dataset.key), value = button.dataset.value;
    if (choice.multi) {
      const set = new Set(state.values[choice.key]);
      set.has(value) ? set.delete(value) : set.add(value);
      state.values[choice.key] = choice.options.map(o => o.value).filter(v => set.has(v));
    } else state.values[choice.key] = value;
    commit(choice.key);
    rerender();
  });
  // a text box is saved when it is left, not on every key
  $("titles").addEventListener("input", event => { state.titles[event.target.dataset.titleLocale] = event.target.value; decision.refresh(); });
  $("titles").addEventListener("change", event => { if (event.target.dataset.titleLocale) commit(`title:${event.target.dataset.titleLocale}`); });
  $("title-format").addEventListener("click", event => {
    const button = event.target.closest("button[data-format]");
    if (button) { state.format = button.dataset.format; commit("titleFormat"); rerender(); }
  });
  for (const [id, key] of [["window-start", "start"], ["window-end", "end"]]) {
    $(id).addEventListener("change", event => { state.window[key] = Number(event.target.value); commit("window"); renderWindow(); decision.refresh(); });
  }
  $("deliverables").addEventListener("click", event => {
    const button = event.target.closest("button[data-n]");
    if (!button) return;
    state.deliverables.find(d => String(d.n) === button.dataset.n).deliver = button.dataset.deliver === "1";
    // "skip" is saved once it has its reason; "deliver" at once
    if (button.dataset.deliver === "1") commit("deliverables");
    renderDeliverables(); decision.refresh();
  });
  $("deliverables").addEventListener("input", event => {
    const n = event.target.dataset.reasonFor;
    if (n) { state.deliverables.find(d => String(d.n) === n).reason = event.target.value; decision.refresh(); }
  });
  $("deliverables").addEventListener("change", event => { if (event.target.dataset.reasonFor) commit("deliverables"); });
  document.querySelector("main").addEventListener("focusout", () => setTimeout(() => { if (!typingIn() && decision) update(); }, 0));
  window.addEventListener("pagehide", () => { if (review.waiting()) review.sync(); });
}

main().catch(showFatal);

// l4.device-confirm: after publishing, reviewers open each language on their own devices.
// This is device evidence. It is recorded apart from the HTTP checks and is not venue acceptance.
//
// Each item of each language is one answer, saved the moment it is given (events.mjs), so several
// people can take a language each and everyone sees who looked at what. An item nobody answered is
// recorded as "default_ok" (normal by default), apart from one somebody looked at and marked.
import { $, h, t, count, list, sent, demo, signIn, loadGate, showFatal, setupDecision, createDraft, fmtWhen, LOCALE_NAMES } from "./gate.mjs";
import { createReview } from "./events.mjs";
import { createPeople } from "./reviewers.mjs";

let gate, data, review, people, decision, draft, shared, closed = false, renderLater = false;
const typing = new Map();    // field id -> the note being typed, until it is saved
const marked = new Map();    // field id -> what the service said about it when it refused a decision
const open = () => gate.state === "open" && !closed;
const itemName = item => sent(item, "label");
const fieldId = (locale, item) => `${locale.locale}:${item.key}`;
const valueName = value => (value === "ok" ? t("正常", "fine") : value === "problem" ? t("有问题", "problem") : String(value));
const localeName = code => LOCALE_NAMES[code] || code;
const myActor = () => people.myActor();
const said = stance => JSON.parse(stance.result);

// Without keys from the Mac (a demo, or a step that still takes one decision) the answers stay on this device.
const localFields = () => data.locales.flatMap(locale => data.items.map(item => (
  { id: fieldId(locale, item), key: `local:${fieldId(locale, item)}`, default: "default_ok", required: false })));

function device() {
  return { userAgent: navigator.userAgent, viewport: `${window.innerWidth}x${window.innerHeight}`,
    standalone: Boolean(window.matchMedia && window.matchMedia("(display-mode: standalone)").matches), language: navigator.language };
}

const field = id => shared.fields.find(entry => entry.id === id);
const mine = id => field(id).answer.stances.find(stance => stance.actor === myActor()) || null;
function noteOf(eventId) {
  const record = review.records().find(entry => entry.event.eventId === eventId);
  return (record && record.event.note) || "";
}
const canSettle = () => Boolean(review.me && review.me.roles.some(role => role === "resolve" || role === "owner"));

function renderItem(locale, item) {
  const id = fieldId(locale, item), entry = field(id), own = mine(id), value = own ? said(own) : null;
  const pending = entry.answer.status === "pending";
  // who looked and what they saw: on a step with one person this is just their own mark
  const lines = review.live ? entry.answer.stances.map(stance => {
    const note = noteOf(stance.eventId);
    return `${people.nameOf(stance.actor)}${t("：", ": ")}${valueName(said(stance))}${note ? t(`（${note}）`, ` (${note})`) : ""}`;
  }) : [];
  const typed = typing.has(id) ? typing.get(id) : own ? noteOf(own.eventId) : "";
  return h("div", { class: "confirm-item", id: `item-${id.replace(":", "-")}`, dataset: { status: entry.answer.status, value: entry.value === null ? "" : String(entry.value) } },
    h("div", { class: "row-tools" },
      h("span", {}, itemName(item), item.required ? h("span", { class: "flag", text: t("重点看", "Key item") }) : null),
      h("button", { type: "button", class: "small push", "aria-pressed": String(value === "ok"), disabled: !open(),
        "aria-label": t(`${item.label}正常`, `Fine: ${itemName(item)}`), dataset: { item: id, value: "ok" },
        text: value === "ok" ? t("✓ 正常", "✓ Fine") : t("正常", "Fine") }),
      h("button", { type: "button", class: "small issue-toggle", "aria-pressed": String(value === "problem"), disabled: !open(),
        "aria-label": t(`${item.label}有问题`, `Problem with: ${itemName(item)}`), dataset: { item: id, value: "problem" },
        text: value === "problem" ? t("✕ 有问题", "✕ Problem") : t("有问题", "Problem") })),
    lines.length ? h("p", { class: "small muted looked", text: lines.join(t("；", "; ")) }) : null,
    pending ? h("p", { class: "other-mark" }, t("看到的结果不一致，定下来之前不能提交「确认无误」。", "The results differ; “All good” can't be submitted until this is settled."),
      canSettle() && open() ? [h("button", { type: "button", class: "link", dataset: { settle: id, value: "ok" }, text: t("定为正常", "Settle as fine") }),
        h("button", { type: "button", class: "link", dataset: { settle: id, value: "problem" }, text: t("定为有问题", "Settle as a problem") })] : null) : null,
    marked.has(id) ? h("p", { class: "small pending-note", text: marked.get(id) }) : null,
    // The note box appears once this item is marked, so an all-normal check stays short.
    value === "problem" ? h("input", { type: "text", placeholder: t("请写下看到的情况", "Describe what you saw"), value: typed, disabled: !open(),
      "aria-label": t(`${localeName(locale.locale)}「${item.label}」的问题说明`, `Problem note for ${localeName(locale.locale)}: ${itemName(item)}`),
      dataset: { noteFor: id } }) : null);
}

function render() {
  renderLater = false;
  $("locales").replaceChildren(...data.locales.map(locale => h("article", { class: "row" },
    h("div", { class: "row-head" }, h("strong", { text: localeName(locale.locale) })),
    h("p", {}, h("a", { href: locale.url, target: "_blank", rel: "noopener", text: t("打开网页", "Open the web page") }),
      locale.appUrl ? [" · ", h("a", { href: locale.appUrl, target: "_blank", rel: "noopener", text: t("在 App 里打开", "Open in the app") })] : null),
    data.items.map(item => renderItem(locale, item)))));
}

function update() {
  shared = review.state();
  // a note being typed is not thrown away by someone else's answer arriving: draw again when the box is left
  const active = document.activeElement;
  if (active && active.dataset && active.dataset.noteFor) renderLater = true; else render();
  people.render();
  if (decision) decision.refresh();
  people.follow();
}

function answer(id, value, note = "") {
  typing.delete(id);
  marked.delete(id);
  review.act("field", field(id).key, "answer", { value, ...(note ? { note } : {}), seen: { fieldId: id, device: device() } });
}

function collect(verdict, { acknowledged = false } = {}) {
  const fields = shared.fields, total = fields.length;
  const problems = fields.filter(entry => entry.value === "problem"), pending = fields.filter(entry => entry.answer.status === "pending");
  const looked = fields.filter(entry => entry.answer.status !== "untouched").length;
  const unfinished = review.live ? shared.participants.filter(person => !person.done && person.actor !== myActor()) : [];
  let blocked = null;
  if (closed) blocked = t("这一版现在不能提交，请刷新页面", "This version can no longer be submitted. Please refresh the page");
  else if (pending.length) blocked = t(`有 ${pending.length} 项看到的结果不一致，需要先定下来`, `${count(pending.length, "item")} with differing results to settle first`);
  else if (problems.length) blocked = t(`有 ${problems.length} 项标了「有问题」，请用「报告问题」提交`,
    `${count(problems.length, "item")} marked as a problem. Please submit with “Report a problem”`);
  else if (verdict === "approved" && unfinished.length && shared.policy.approveWhileOthersUnfinished === "block") blocked = t("还有审核者没有看完", "Other reviewers have not finished");
  const item = key => data.items.find(entry => entry.key === key);
  const notes = locale => problems.filter(entry => entry.id.startsWith(`${locale}:`)).flatMap(entry => entry.answer.stances
    .filter(stance => said(stance) === "problem" && noteOf(stance.eventId))
    .map(stance => `${itemName(item(entry.id.slice(locale.length + 1)))}${t("：", ": ")}${noteOf(stance.eventId)}`
      + (review.live ? t(`（${people.nameOf(stance.actor)}）`, ` (${people.nameOf(stance.actor)})`) : ""))).join(t("；", "; "));
  // a result still in dispute is sent as such; the service compares only what is settled
  const valueOf = entry => (entry.answer.status === "pending" ? "disputed" : entry.value);
  const byLocale = Object.fromEntries(data.locales.map(locale => [locale.locale, {
    items: Object.fromEntries(data.items.map(entry => [entry.key, valueOf(field(fieldId(locale, entry)))])), note: notes(locale.locale) }]));
  const approval = review.live
    ? { mode: "events", foldVersion: review.foldVersion, unfinished: unfinished.map(person => person.actor),
      approvedWithUnfinished: Boolean(acknowledged && unfinished.length), counts: shared.counts, items: total, problemItems: problems.length }
    : { mode: "default_approve_unmarked", items: total, problemItems: problems.length };
  const lookedBy = review.live ? data.locales.map(locale => {
    const names = [...new Set(fields.filter(entry => entry.id.startsWith(`${locale.locale}:`)).flatMap(entry => entry.answer.stances.map(stance => people.nameOf(stance.actor))))];
    return names.length ? t(`${localeName(locale.locale)}：${list(names)} 看过`, `${localeName(locale.locale)}: looked at by ${list(names)}`)
      : t(`${localeName(locale.locale)}：没有人标过，全部按默认正常`, `${localeName(locale.locale)}: nobody marked anything; all normal by default`);
  }) : [];
  return {
    blocked, hasIssues: problems.length > 0,
    ready: looked ? t(`已看过 ${looked} 项；没标的 ${total - looked} 项按正常记录`, `${count(looked, "item")} looked at; the other ${total - looked} will be recorded as normal`)
      : t(`没标问题的 ${total} 项按正常记录`, `${count(total, "unmarked item")} will be recorded as normal`),
    acknowledge: review.live && unfinished.length ? t("他们还没看完，我仍然要提交", "They have not finished; submit anyway") : null,
    payload: { pageId: data.pageId, locales: byLocale, device: device(), approval },
    summary: [
      verdict === "approved" ? (review.live ? t("确认：各人在自己的设备上看到的都正常", "Confirmed: everything looked normal on each reviewer's own device")
        : t("确认：在这台设备上看到的都正常", "Confirmed: everything looked normal on this device")) : t("报告问题", "Report a problem"),
      t(`共 ${total} 项：标了有问题 ${problems.length} 项，标了正常 ${looked - problems.length - pending.length} 项，其余 ${total - looked} 项按默认正常`,
        `${count(total, "item")}: ${problems.length} marked as a problem, ${looked - problems.length - pending.length} marked as fine, the other ${total - looked} normal by default`),
      ...lookedBy,
      t("默认正常的项目在审核记录里记为 default_ok，与有人看过并标了结果的项目分开", "Items that are normal by default are recorded as default_ok, apart from the ones somebody looked at and marked"),
      unfinished.length ? t(`还没看完：${list(unfinished.map(person => people.nameOf(person.actor)))}`, `Not finished yet: ${list(unfinished.map(person => people.nameOf(person.actor)))}`) : null,
      t("这是设备上的确认，不代表现场使用的验收", "This is a check on a device, not venue acceptance"),
    ].filter(Boolean),
  };
}

// The service refused the decision and said what differs: show the current answers and point at those items.
async function onRefused(reply) {
  await review.sync();
  const details = reply.details || {};
  marked.clear();
  for (const entry of details.differences || []) {
    if (entry.kind === "field") marked.set(entry.id, t("提交时这一项刚有变化，请再看一眼", "This item changed just as you submitted; please look again"));
  }
  for (const blocker of details.blockers || []) {
    const text = blocker.code === "problem_marked" ? t("这一项标了「有问题」", "This item is marked as a problem")
      : blocker.code === "not_offered" ? t("这一项记下的结果不是「正常」或「有问题」，请重新选一次", "The result recorded for this item is neither “fine” nor “problem”; please choose again")
      : t("这一项看到的结果不一致", "The results for this item differ");
    for (const id of blocker.fields || []) marked.set(id, text);
  }
  update();
}

async function main() {
  gate = await loadGate("confirm");
  data = gate.data;
  draft = createDraft(gate);
  const saved = draft.load();
  review = createReview(gate, { demo, fields: localFields(), onChange: () => { if (decision) update(); }, onSignIn: signIn });
  shared = review.state();
  people = createPeople({ gate, review, shared: () => shared, open, close: () => { closed = true; }, isClosed: () => closed,
    onClosed: () => { render(); people.render(); decision.refresh(); },
    words: { keptHere: t("这一页标的结果保存在这台设备上，提交时一并发出。", "What is marked on this page is kept on this device and sent when the decision is submitted."),
      allSaved: t("标的结果都已保存，其他审核者几秒内就能看到。", "What was marked is saved; other reviewers see it within seconds."),
      nobodyYet: t("还没有人标过结果。可以几个人各看一种语言。", "Nobody has marked anything yet. Several people can take a language each."),
      newVersion: revision => t(`这一步已更新到第 ${revision} 版，请刷新页面。`, `This step is now at version ${revision}. Please refresh the page.`) } });
  const published = data.published;
  $("published").replaceChildren(
    h("dt", { text: t("页面", "Page") }), h("dd", { class: "mono", text: data.pageId }),
    h("dt", { text: t("部署完成", "Deployed at") }), h("dd", { text: fmtWhen(published.deployedAt) }),
    h("dt", { text: t("发布检查", "Release checks") }), h("dd", { text: sent(published, "gate") }),
    h("dt", { text: t("浏览器自动检查", "Automated browser check") }), h("dd", { text: sent(published, "smoke") }),
    h("dt", { text: t("现场验收", "Venue acceptance") }), h("dd", { text: t("没有做；不在这一页的范围内", "Not done; outside the scope of this page") }));
  const missing = sent(data, "notDelivered") || [];          // what this publish intent left out: said here so nobody assumes it is live
  $("not-delivered-block").hidden = !missing.length;
  $("not-delivered").replaceChildren(...missing.map(text => h("li", {}, h("span", { class: "mark", text: "·" }), h("span", { text }))));
  const info = device();
  $("device").replaceChildren(
    h("dt", { text: t("浏览器", "Browser") }), h("dd", { class: "small", text: info.userAgent }),
    h("dt", { text: t("窗口", "Window") }), h("dd", { text: `${info.viewport}${info.standalone ? t(" · 从主屏幕打开", " · opened from the home screen") : ""}` }));
  decision = setupDecision(gate, { collect, draft, onRefused, onChange: () => decision && draft.save({ decision: decision.state() }),
    onSubmitted: () => { closed = true; review.clearLocal(); } });
  if (saved) decision.restore(saved.decision);
  update();
  review.start();
  people.bind();

  $("locales").addEventListener("click", event => {
    if (!open()) return;
    const button = event.target.closest("button[data-item]"), settle = event.target.closest("button[data-settle]");
    if (button) {
      const id = button.dataset.item, own = mine(id);
      // pressing my own answer again takes it back; anything else is my answer now
      if (own && said(own) === button.dataset.value) { marked.delete(id); review.retract("field", field(id).key, "answer"); }
      else answer(id, button.dataset.value, button.dataset.value === "problem" ? (typing.get(id) || "") : "");
    } else if (settle) {
      const id = settle.dataset.settle, value = settle.dataset.value;
      review.act("field", field(id).key, "resolve", { dimension: "answer", result: { value }, seen: { fieldId: id },
        covers: field(id).answer.stances.filter(stance => said(stance) !== value).map(stance => stance.eventId) });
    }
  });
  $("locales").addEventListener("input", event => {
    const id = event.target.dataset.noteFor;
    if (id) typing.set(id, event.target.value);
  });
  // the note is saved when the box is left, as the answer it belongs to
  $("locales").addEventListener("change", event => {
    const id = event.target.dataset.noteFor;
    if (id && open()) answer(id, "problem", event.target.value.trim());
  });
  $("locales").addEventListener("focusout", () => { if (renderLater) setTimeout(() => { if (renderLater) update(); }, 0); });
  window.addEventListener("pagehide", () => { if (review.waiting()) review.sync(); });
}

main().catch(showFatal);

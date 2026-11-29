// l4.device-confirm: after publishing, the reviewer opens each language on their own device.
// This is device evidence. It is recorded apart from the HTTP checks and is not venue acceptance.
import { $, h, loadGate, showFatal, setupDecision, createDraft, fmtWhen, LOCALE_NAMES } from "./gate.mjs";

let gate, data, decision, draft;
// items: "<locale>:<key>" -> "problem" | "ok". Only problems are marked, except the items the gate marks
// required (playback, subtitles following): those need one tap on 正常, since seeing them work on this
// device is what the step is for. Any other unmarked item is recorded as "default_ok".
const state = { items: {}, notes: {} };

function render() {
  $("locales").replaceChildren(...data.locales.map(locale => h("article", { class: "row" },
    h("div", { class: "row-head" }, h("strong", { text: LOCALE_NAMES[locale.locale] || locale.locale })),
    h("p", {}, h("a", { href: locale.url, target: "_blank", rel: "noopener", text: "打开网页" }),
      locale.appUrl ? [" · ", h("a", { href: locale.appUrl, target: "_blank", rel: "noopener", text: "在 App 里打开" })] : null),
    data.items.map(item => {
      const key = `${locale.locale}:${item.key}`;
      const problem = state.items[key] === "problem", ok = state.items[key] === "ok";
      return h("div", { class: "row-tools" },
        h("span", {}, item.label, item.required ? h("span", { class: "flag warn", text: "必看" }) : null),
        item.required ? h("button", { type: "button", class: "small push", "aria-pressed": String(ok), disabled: gate.state !== "open",
          "aria-label": `${item.label}正常`, dataset: { item: key, value: "ok" }, text: ok ? "✓ 正常" : "正常" }) : null,
        h("button", { type: "button", class: `small issue-toggle${item.required ? "" : " push"}`, "aria-pressed": String(problem), disabled: gate.state !== "open",
          "aria-label": `${item.label}有问题`, dataset: { item: key, value: "problem" }, text: problem ? "✕ 有问题" : "有问题" }));
    }),
    // The note box appears once something in this language is marked, so an all-normal check stays short.
    !(data.items.some(item => state.items[`${locale.locale}:${item.key}`] === "problem") || (state.notes[locale.locale] || "").trim()) ? null
      : h("input", { type: "text", placeholder: "写下看到了什么", value: state.notes[locale.locale] || "", disabled: gate.state !== "open",
      "aria-label": `${LOCALE_NAMES[locale.locale] || locale.locale}的问题说明`, dataset: { noteLocale: locale.locale } }))));
}

function device() {
  return { userAgent: navigator.userAgent, viewport: `${window.innerWidth}x${window.innerHeight}`,
    standalone: Boolean(window.matchMedia && window.matchMedia("(display-mode: standalone)").matches), language: navigator.language };
}

function collect(verdict) {
  const problems = Object.entries(state.items).filter(([, value]) => value === "problem").map(([key]) => key);
  const total = data.locales.length * data.items.length;
  const missing = data.locales.flatMap(locale => data.items.filter(item => item.required && !state.items[`${locale.locale}:${item.key}`])
    .map(item => `${LOCALE_NAMES[locale.locale] || locale.locale}的「${item.label}」`));
  const required = data.locales.length * data.items.filter(item => item.required).length;
  let blocked = null;
  if (problems.length) blocked = `有 ${problems.length} 项标了有问题，请用「报告问题」提交`;
  else if (missing.length) blocked = `必看项还没点正常：${missing[0]}${missing.length > 1 ? ` 等 ${missing.length} 项` : ""}`;
  return {
    blocked, hasIssues: problems.length > 0,
    ready: `必看 ${required} 项已点正常，其余 ${total - required} 项按默认正常`,
    payload: { pageId: data.pageId, locales: Object.fromEntries(data.locales.map(locale => [locale.locale, {
      items: Object.fromEntries(data.items.map(item => [item.key, state.items[`${locale.locale}:${item.key}`] || (item.required ? "not_checked" : "default_ok")])),
      note: (state.notes[locale.locale] || "").trim() }])), device: device(),
      approval: { mode: "default_approve_unmarked", items: total, problemItems: problems.length } },
    summary: [
      verdict === "approved" ? "确认：在这台设备上看到的都正常" : "报告问题",
      `共 ${total} 项：必看 ${required} 项逐项点过，标了有问题 ${problems.length} 项，其余按默认正常`,
      "默认正常的项目在收据里记为 default_ok，和标了问题的分开",
      "这是设备上的确认，不代表现场使用的验收",
    ],
  };
}

async function main() {
  gate = await loadGate("confirm");
  data = gate.data;
  draft = createDraft(gate);
  const saved = draft.load();
  if (saved) Object.assign(state, { items: saved.items || {}, notes: saved.notes || {} });
  const published = data.published;
  $("published").replaceChildren(
    h("dt", { text: "页面" }), h("dd", { class: "mono", text: data.pageId }),
    h("dt", { text: "部署完成" }), h("dd", { text: fmtWhen(published.deployedAt) }),
    h("dt", { text: "发布门禁" }), h("dd", { text: published.gate }),
    h("dt", { text: "浏览器冒烟" }), h("dd", { text: published.smoke }),
    h("dt", { text: "现场验收" }), h("dd", { text: "没有做，不在这一页的范围内" }));
  const missing = data.notDelivered || [];          // what this publish intent left out: said here so nobody assumes it is live
  $("not-delivered-block").hidden = !missing.length;
  $("not-delivered").replaceChildren(...missing.map(text => h("li", {}, h("span", { class: "mark", text: "·" }), h("span", { text }))));
  const info = device();
  $("device").replaceChildren(
    h("dt", { text: "浏览器" }), h("dd", { class: "small", text: info.userAgent }),
    h("dt", { text: "窗口" }), h("dd", { text: `${info.viewport}${info.standalone ? " · 从主屏幕打开" : ""}` }));
  const save = () => draft.save({ ...state, decision: decision ? decision.state() : null });
  decision = setupDecision(gate, { collect, onChange: () => decision && save() });
  if (saved) decision.restore(saved.decision);
  render(); decision.refresh();
  $("locales").addEventListener("click", event => {
    const button = event.target.closest("button[data-item]");
    if (!button) return;
    const { item, value } = button.dataset;
    if (state.items[item] === value) delete state.items[item]; else state.items[item] = value;
    render(); decision.refresh();
  });
  $("locales").addEventListener("input", event => {
    const locale = event.target.dataset.noteLocale;
    if (locale) { state.notes[locale] = event.target.value; decision.refresh(); }
  });
}

main().catch(showFatal);

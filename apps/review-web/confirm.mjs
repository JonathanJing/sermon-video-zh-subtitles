// l4.device-confirm: after publishing, the reviewer opens each language on their own device.
// This is device evidence. It is recorded apart from the HTTP checks and is not venue acceptance.
import { $, h, t, count, keyed, loadGate, showFatal, setupDecision, createDraft, fmtWhen, LOCALE_NAMES } from "./gate.mjs";

let gate, data, decision, draft;
// items: "<locale>:<key>" -> "problem". Only problems are marked; an unmarked item is recorded as
// "default_ok" (normal by default), which the receipt keeps apart from an item marked by hand.
const state = { items: {}, notes: {} };
// English for the checklist the production machine sends in Chinese, by item key.
const ITEM_EN = { plays: "Audio plays", captions: "Captions follow the audio", english: "The English reference shows", app: "The page appears in the app" };
const itemName = item => keyed(ITEM_EN, item.key, item.label);

function render() {
  $("locales").replaceChildren(...data.locales.map(locale => h("article", { class: "row" },
    h("div", { class: "row-head" }, h("strong", { text: LOCALE_NAMES[locale.locale] || locale.locale })),
    h("p", {}, h("a", { href: locale.url, target: "_blank", rel: "noopener", text: t("打开网页", "Open the web page") }),
      locale.appUrl ? [" · ", h("a", { href: locale.appUrl, target: "_blank", rel: "noopener", text: t("在 App 里打开", "Open in the app") })] : null),
    data.items.map(item => {
      const key = `${locale.locale}:${item.key}`;
      const problem = state.items[key] === "problem";
      return h("div", { class: "row-tools" },
        h("span", {}, itemName(item), item.required ? h("span", { class: "flag", text: t("重点看", "Key item") }) : null),
        h("button", { type: "button", class: "small issue-toggle push", "aria-pressed": String(problem), disabled: gate.state !== "open",
          "aria-label": t(`${item.label}有问题`, `Problem with: ${itemName(item)}`), dataset: { item: key, value: "problem" },
          text: problem ? t("✕ 有问题", "✕ Problem") : t("有问题", "Problem") }));
    }),
    // The note box appears once something in this language is marked, so an all-normal check stays short.
    !(data.items.some(item => state.items[`${locale.locale}:${item.key}`] === "problem") || (state.notes[locale.locale] || "").trim()) ? null
      : h("input", { type: "text", placeholder: t("请写下看到的情况", "Describe what you saw"), value: state.notes[locale.locale] || "", disabled: gate.state !== "open",
      "aria-label": t(`${LOCALE_NAMES[locale.locale] || locale.locale}的问题说明`, `Problem note for ${LOCALE_NAMES[locale.locale] || locale.locale}`),
      dataset: { noteLocale: locale.locale } }))));
}

function device() {
  return { userAgent: navigator.userAgent, viewport: `${window.innerWidth}x${window.innerHeight}`,
    standalone: Boolean(window.matchMedia && window.matchMedia("(display-mode: standalone)").matches), language: navigator.language };
}

function collect(verdict) {
  const problems = Object.entries(state.items).filter(([, value]) => value === "problem").map(([key]) => key);
  const total = data.locales.length * data.items.length;
  let blocked = null;
  if (problems.length) blocked = t(`有 ${problems.length} 项标了「有问题」，请用「报告问题」提交`,
    `${count(problems.length, "item")} marked as a problem. Please submit with “Report a problem”`);
  return {
    blocked, hasIssues: problems.length > 0,
    ready: t(`没标问题的 ${total} 项按正常记录`, `${count(total, "unmarked item")} will be recorded as normal`),
    payload: { pageId: data.pageId, locales: Object.fromEntries(data.locales.map(locale => [locale.locale, {
      items: Object.fromEntries(data.items.map(item => [item.key, state.items[`${locale.locale}:${item.key}`] === "problem" ? "problem" : "default_ok"])),
      note: (state.notes[locale.locale] || "").trim() }])), device: device(),
      approval: { mode: "default_approve_unmarked", items: total, problemItems: problems.length } },
    summary: [
      verdict === "approved" ? t("确认：在这台设备上看到的都正常", "Confirmed: everything looked normal on this device") : t("报告问题", "Report a problem"),
      t(`共 ${total} 项：标了有问题 ${problems.length} 项，其余 ${total - problems.length} 项按默认正常`,
        `${count(total, "item")}: ${problems.length} marked as a problem, the other ${total - problems.length} normal by default`),
      t("默认正常的项目在审核记录里记为 default_ok，与标了问题的项目分开", "Items that are normal by default are recorded as default_ok, apart from the ones marked as a problem"),
      t("这是设备上的确认，不代表现场使用的验收", "This is a check on a device, not venue acceptance"),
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
    h("dt", { text: t("页面", "Page") }), h("dd", { class: "mono", text: data.pageId }),
    h("dt", { text: t("部署完成", "Deployed at") }), h("dd", { text: fmtWhen(published.deployedAt) }),
    h("dt", { text: t("发布检查", "Release checks") }), h("dd", { text: published.gate }),
    h("dt", { text: t("浏览器自动检查", "Automated browser check") }), h("dd", { text: published.smoke }),
    h("dt", { text: t("现场验收", "Venue acceptance") }), h("dd", { text: t("没有做；不在这一页的范围内", "Not done; outside the scope of this page") }));
  const missing = data.notDelivered || [];          // what this publish intent left out: said here so nobody assumes it is live
  $("not-delivered-block").hidden = !missing.length;
  $("not-delivered").replaceChildren(...missing.map(text => h("li", {}, h("span", { class: "mark", text: "·" }), h("span", { text }))));
  const info = device();
  $("device").replaceChildren(
    h("dt", { text: t("浏览器", "Browser") }), h("dd", { class: "small", text: info.userAgent }),
    h("dt", { text: t("窗口", "Window") }), h("dd", { text: `${info.viewport}${info.standalone ? t(" · 从主屏幕打开", " · opened from the home screen") : ""}` }));
  const save = () => draft.save({ ...state, decision: decision ? decision.state() : null });
  decision = setupDecision(gate, { collect, onChange: () => decision && save() });
  if (saved) decision.restore(saved.decision);
  render(); decision.refresh();
  $("locales").addEventListener("click", event => {
    const button = event.target.closest("button[data-item]");
    if (!button) return;
    if (state.items[button.dataset.item] === "problem") delete state.items[button.dataset.item]; else state.items[button.dataset.item] = "problem";
    render(); decision.refresh();
  });
  $("locales").addEventListener("input", event => {
    const locale = event.target.dataset.noteLocale;
    if (locale) { state.notes[locale] = event.target.value; decision.refresh(); }
  });
}

main().catch(showFatal);

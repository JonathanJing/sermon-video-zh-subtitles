// Two languages, one set of pages. theme.js picks the language before the first paint and leaves it
// on <html data-lang>; this module only reads it. Chinese is the text written in the HTML. English
// sits right next to it: in data-en / data-en-<attribute> on the same element, and in t(zh, en)
// pairs in the modules, so nobody can change one wording without seeing the other.
const root = typeof document === "undefined" ? null : document.documentElement;

export const lang = root && root.dataset.lang === "en" ? "en" : "zh";
export const t = (zh, en) => (lang === "en" ? en : zh);
export const dateLocale = t("zh-CN", "en-US");

// "中文、韩语" / "Chinese, Korean"
export const list = items => items.join(t("、", ", "));
// "「a」「b」" / "“a”, “b”"
export const quoted = items => t(`「${items.join("」「")}」`, items.map(item => `“${item}”`).join(", "));
// English only: "1 sentence", "3 sentences"
export const count = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

// Text the production machine sends is Chinese, with its English beside it in a field named <key>En
// (tools/ops/review_gates.py). sent(step, "summary") reads whichever fits; a list has a list as its twin.
// What has no twin (a person's name, a sermon title, a note a model or a reviewer wrote) is shown as sent.
export const sent = (from, key) => (from ? (lang === "en" && from[`${key}En`]) || from[key] : undefined);

export function applyStatic(scope = document) {
  if (lang !== "en") return;
  for (const element of scope.querySelectorAll("*")) {
    for (const { name, value } of Array.from(element.attributes)) {
      if (name.startsWith("data-en-")) element.setAttribute(name.slice(8), value);
    }
    if (!element.hasAttribute("data-en")) continue;
    // Only the element's own first line of text is replaced, so a nested <small> keeps its own pair.
    const own = Array.from(element.childNodes).find(node => node.nodeType === 3 && node.nodeValue.trim());
    if (own) own.nodeValue = element.dataset.en; else element.prepend(element.dataset.en);
  }
}

if (root) {
  applyStatic();
  root.dataset.i18n = "ready";
}

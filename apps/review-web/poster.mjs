// l4.poster: pick one of the composed posters, or send them all back. Approving is the instruction
// to upload the chosen one; nothing is uploaded before that, and nothing is ever sent anywhere else.
import { $, h, t, count, sent, demo, loadGate, showFatal, setupDecision, createDraft, LOCALE_NAMES } from "./gate.mjs";

let gate, data, decision, draft;
const state = { choice: null, next: "redraw" };
const NEXT = { redraw: t("同一个概念重画", "redraw the same concept"), redesign: t("换概念重新设计", "design a new concept"), skip: t("本周不发海报", "no poster this week") };
const TIER = { title: t("标题", "title"), scripture: t("经文", "Scripture"), teaching: t("讲解", "teaching"), illustration: t("例子", "illustration") };

// A real page shows the composed PNG; the demo has no files, so it draws a labelled placeholder.
function imageUrl(path, label) {
  if (!demo) return (gate.assetsBase || "") + path;
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 300"><rect width="200" height="300" fill="#2b3a37"/>`
    + `<text x="100" y="150" fill="#cfe3dd" font-size="18" text-anchor="middle">${label}</text></svg>`;
  return "data:image/svg+xml;utf8," + encodeURIComponent(svg);
}

function candidateElement(candidate) {
  const chosen = state.choice === candidate.id;
  return h("article", { class: `row${chosen ? " current" : ""}`, dataset: { id: candidate.id } },
    h("div", { class: "row-head" }, h("strong", { text: sent(candidate, "label") }),
      candidate.lint ? h("span", { class: `flag ${candidate.lint.ok ? "" : "warn"}`, text: sent(candidate.lint, "text") }) : null,
      h("span", { class: `flag ${candidate.qrOk ? "good" : "bad"}`, text: candidate.qrOk ? t("二维码已解码核对", "QR codes decoded and checked") : t("二维码没有核对通过", "QR codes failed the check") })),
    h("div", { class: "posters" }, candidate.locales.map(item => h("figure", {},
      h("a", { href: imageUrl(item.poster, item.locale), target: "_blank", rel: "noopener" },
        h("img", { src: imageUrl(item.preview, item.locale), alt: t(`${LOCALE_NAMES[item.locale] || item.locale}海报`, `${LOCALE_NAMES[item.locale] || item.locale} poster`), loading: "lazy", width: "600", height: "900" })),
      h("figcaption", { text: LOCALE_NAMES[item.locale] || item.locale })))),
    h("div", { class: "row-tools" },
      h("button", { type: "button", class: "small", "data-choose": candidate.id, "aria-pressed": String(chosen), disabled: gate.state !== "open", text: chosen ? t("已选这一张", "Chosen") : t("选这一张", "Choose this one") })));
}

function render() {
  $("candidates").replaceChildren(...data.candidates.map(candidateElement));
  for (const button of $("next").querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(button.dataset.next === state.next));
    button.disabled = gate.state !== "open";
  }
}

function collect(verdict) {
  const candidate = data.candidates.find(item => item.id === state.choice);
  let blocked = null;
  if (verdict === "approved" && !candidate) blocked = t("请先选一张海报", "Please choose a poster first");
  else if (verdict === "approved" && !candidate.qrOk) blocked = t("这一张的二维码没有核对通过，不能上传", "This poster's QR codes failed the check, so it can't be uploaded");
  return {
    blocked, hasIssues: false,
    payload: verdict === "approved"
      ? { pageId: data.pageId, round: data.round, choice: candidate ? candidate.id : null, artSha256: candidate ? candidate.artSha256 : null }
      : { pageId: data.pageId, round: data.round, next: state.next },
    summary: verdict === "approved"
      ? [t(`批准并上传：${candidate ? candidate.label : ""}`, `Approve and upload: ${candidate ? sent(candidate, "label") : ""}`),
        t(`上传 ${data.upload.files.length} 个文件到 ${data.origin}`, `Upload ${count(data.upload.files.length, "file")} to ${data.origin}`),
        t("海报会出现在 App 的公告里", "The poster will appear in the app's announcements"), t("不会发到聊天或邮件", "Nothing is sent to chat or email")]
      : [t(`这 ${data.candidates.length} 张都不用`, `None of these ${data.candidates.length} will be used`), t(`接下来：${NEXT[state.next]}`, `Next: ${NEXT[state.next]}`),
        state.next === "skip" ? t("本周不会有海报上线", "No poster will go live this week") : t("新的候选海报做好后，会再请审核", "New candidates will come back for review"),
        t("什么都不会上传", "Nothing will be uploaded")],
  };
}

async function main() {
  gate = await loadGate("poster");
  data = gate.data;
  draft = createDraft(gate);
  const saved = draft.load();
  if (saved) Object.assign(state, { choice: saved.choice || null, next: saved.next || "redraw" });
  $("page-facts").replaceChildren(
    h("dt", { text: t("页面", "Page") }), h("dd", { class: "mono", text: data.pageId }),
    h("dt", { text: t("标题", "Title") }), h("dd", { text: data.title }),
    h("dt", { text: t("站点", "Site") }), h("dd", { class: "small mono", text: data.origin }));
  const concept = data.design.chosen;
  $("concept").replaceChildren(
    h("dt", { text: t("概念", "Concept") }), h("dd", { text: concept.concept }),
    h("dt", { text: t("画面主体", "Main subject") }), h("dd", { text: concept.primarySubject }),
    h("dt", { text: t("立足点", "Anchored in") }), h("dd", { text: t(`${TIER[concept.anchorTier] || concept.anchorTier}里的「${concept.anchorTerm}」`,
      `“${concept.anchorTerm}” in the ${TIER[concept.anchorTier] || concept.anchorTier}`) }),
    h("dt", { text: t("为什么选它", "Why this one") }), h("dd", { text: data.design.why }),
    h("dt", { text: t("机器打分", "Machine score") }), h("dd", { text: t(`${concept.total} 分（由起草模型自行打分，不是审核结论）`,
      `${concept.total} (scored by the drafting model itself; not a review conclusion)`) }));
  // The concept may have been drafted while the tracks were reviewed, before the page was published.
  // The quotes below are always the published sentences; one that was reworded in between says so.
  const origin = $("concept-origin");
  origin.hidden = !data.design.draftedBeforePublication;
  if (data.design.draftedBeforePublication) {
    origin.textContent = t("这个概念和主视觉是在音轨等听审的时候做的，当时用的是还没发布的译文。页面上线后已经和发布的文稿逐句核对，下面列的都是已发布的句子。",
      "This concept and its artwork were made while the tracks were waiting for review, from the translation before it was published. After the page went live they were checked against the published transcript sentence by sentence; the sentences below are the published ones.");
  }
  $("evidence").replaceChildren(...concept.evidence.map(row => h("li", {},
    h("span", { class: "mark", text: "·" }), h("span", {}, row.quote, h("small", { text: `${TIER[row.tier] || row.tier} · ${row.textGroupId}` }),
      row.draftedQuote ? h("small", { text: t(`这一句在听审时改过字。起草概念时是：${row.draftedQuote}`, `This sentence was reworded in review. When the concept was drafted it read: ${row.draftedQuote}`) }) : null))));
  $("other-concepts").replaceChildren(...data.design.others.map(item => h("li", {},
    h("span", { class: "mark", text: "·" }), h("span", {}, item.concept, h("small", { text: t(`${item.total} 分${item.rejected ? ` · 没有选用的原因：${item.rejected}` : ""}`, `${item.total}${item.rejected ? ` · not chosen because: ${item.rejected}` : ""}`) })))));
  $("round").textContent = t(`第 ${data.round} 轮`, `Round ${data.round}`);
  $("upload-note").textContent = sent(data.upload, "note");
  $("upload-files").replaceChildren(...sent(data.upload, "files").map(path => h("li", {}, h("span", { class: "mark", text: "·" }), h("span", { class: "small mono", text: path }))));
  const save = () => draft.save({ ...state, decision: decision ? decision.state() : null });
  decision = setupDecision(gate, { collect, draft, onChange: () => decision && save() });
  if (saved) decision.restore(saved.decision);
  render(); decision.refresh();
  $("candidates").addEventListener("click", event => {
    const button = event.target.closest("button[data-choose]");
    if (!button) return;
    state.choice = state.choice === button.dataset.choose ? null : button.dataset.choose;
    render(); save(); decision.refresh();
  });
  $("next").addEventListener("click", event => {
    const button = event.target.closest("button[data-next]");
    if (!button) return;
    state.next = button.dataset.next;
    render(); save(); decision.refresh();
  });
}

main().catch(showFatal);

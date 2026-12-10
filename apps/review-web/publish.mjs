// l4.publish.authorization: authorize one publish intent and the deployments it lists.
// Machine checks are shown as machine checks; the authorization is the only human fact here.
import { $, h, t, count, list, sent, loadGate, showFatal, setupDecision, createDraft, fmtWhen, pageHref, LOCALE_NAMES } from "./gate.mjs";

let gate, data, decision;
const MAX_DEPLOYMENTS = 3;
// Opinions that reached an approved step after its approval (data.lateOpinions). Each has to be
// ticked here before publishing can be authorized; the authorization records which ones were seen.
const seenLate = new Set();
const late = () => data.lateOpinions || [];
const STEP_PAGES = { decisions: "decisions.html", english: "english.html", track: "track.html" };

function renderLate() {
  $("late-card").hidden = !late().length;
  $("late-count").textContent = t(`${late().length} 项`, count(late().length, "item"));
  $("late-opinions").replaceChildren(...late().map(item => h("article", { class: "row flagged" },
    h("div", { class: "row-head" }, h("strong", { text: sent(item, "label") }),
      h("span", { class: "flag warn", text: t(`${item.count} 条意见`, count(item.count, "opinion")) })),
    h("p", { class: "secondary", text: t(`${list(item.by)} 在批准之后提出，最近一条在 ${fmtWhen(item.lastAt)}。`,
      `Raised by ${list(item.by)} after the approval; the latest at ${fmtWhen(item.lastAt)}.`) }),
    STEP_PAGES[item.kind] ? h("p", {}, h("a", { href: pageHref(STEP_PAGES[item.kind], item.gateId, gate.production), target: "_blank", rel: "noopener",
      text: t("打开那一步查看这些意见", "Open that step to read them") })) : null,
    h("label", { class: "check" },
      h("input", { type: "checkbox", checked: seenLate.has(item.key), disabled: gate.state !== "open", dataset: { late: item.key } }),
      h("span", { text: t("我看过了，按已批准的内容发布", "I have read this; publish the approved version") })))));
}
const checkName = item => sent(item, "label");
const deliverableName = item => sent(item, "label");

function statusItem(ok, title, detail) {
  return h("li", { dataset: { ok: ok === null ? "" : String(ok) } },
    h("span", { class: "mark", text: ok === null ? "·" : ok ? "✓" : "✕" }),
    h("span", {}, title, detail ? h("small", { text: detail }) : null));
}

function collect(verdict) {
  const failing = data.preconditions.filter(item => item.ok === false);
  const notReady = data.deliverables.filter(item => item.deliver && item.state !== "ready");
  let blocked = null;
  if (failing.length) blocked = t(`发布前的检查有 ${failing.length} 项没有通过：${checkName(failing[0])}`,
    `${count(failing.length, "pre-publish check")} did not pass: ${checkName(failing[0])}`);
  else if (data.deployments.length > MAX_DEPLOYMENTS) blocked = t(`计划了 ${data.deployments.length} 次部署，超过 ${MAX_DEPLOYMENTS} 次的上限；请先核对部署清单`,
    `${data.deployments.length} deployments are planned, over the limit of ${MAX_DEPLOYMENTS}. Please check the deployment list first`);
  else if (notReady.length) blocked = t(`要交付的「${deliverableName(notReady[0])}」还没有准备好`, `“${deliverableName(notReady[0])}” is to be delivered but is not ready yet`);
  const unseen = late().filter(item => !seenLate.has(item.key));
  if (!blocked && unseen.length) blocked = t(`有 ${unseen.length} 项批准之后收到的意见还没有勾选`, `${count(unseen.length, "late opinion")} not ticked yet`);
  const other = data.deployments.filter(d => d.touchesOtherPages);
  const delivering = data.deliverables.filter(d => d.deliver).length;
  return {
    blocked, hasIssues: false,
    payload: { intentId: data.intent.id, pageId: data.intent.pageId, environment: data.intent.environment,
      authorizedDeployments: verdict === "approved" ? data.deployments.map(d => d.n) : [],
      acknowledgedOtherPageChanges: other.map(d => d.n), maxDeployments: MAX_DEPLOYMENTS,
      acknowledgedLateOpinions: verdict === "approved" ? late().filter(item => seenLate.has(item.key)).map(item => item.key) : [] },
    summary: [
      verdict === "approved" ? t(`授权发布 ${data.intent.pageId} 到 ${data.intent.environment}`, `Authorize publishing ${data.intent.pageId} to ${data.intent.environment}`)
        : t("暂不发布，不会进行任何部署", "Hold: nothing will be deployed"),
      t(`发布编号 ${data.intent.id}：${data.deployments.length} 次部署`, `Release ${data.intent.id}: ${count(data.deployments.length, "deployment")}`),
      ...data.deployments.map(d => t(`第 ${d.n} 次：${d.label}${d.touchesOtherPages ? "（会改动其他页面）" : ""}`, `No. ${d.n}: ${sent(d, "label")}${d.touchesOtherPages ? " (changes other pages)" : ""}`)),
      t(`七项中交付 ${delivering} 项，不交付 ${data.deliverables.length - delivering} 项`, `Delivering ${delivering} of the seven items, skipping ${data.deliverables.length - delivering}`),
      late().length && verdict === "approved" ? t(`批准之后收到的 ${late().length} 项意见已看过，发布的是已批准的内容`,
        `${count(late().length, "late opinion")} read; what is published is the approved version`) : null,
      verdict === "approved" ? t("授权后会自动部署、核对并运行发布检查；之后还需要有人在手机上确认", "After authorization, deployment, verification and the release checks run automatically; someone then confirms on a phone")
        : t("已经准备好的文件会保留，等待之后的授权", "The prepared files are kept until publishing is authorized"),
    ].filter(Boolean),
  };
}

async function main() {
  gate = await loadGate("publish");
  data = gate.data;
  const intent = data.intent, page = data.page;
  $("intent").replaceChildren(
    h("dt", { text: t("发布编号", "Release ID") }), h("dd", { class: "mono", text: intent.id }),
    h("dt", { text: t("页面", "Page") }), h("dd", { class: "mono", text: intent.pageId }),
    h("dt", { text: t("环境", "Environment") }), h("dd", { text: `${intent.environment} · ${intent.origin}` }),
    h("dt", { text: t("性质", "Type") }), h("dd", { text: sent(intent, "kindLabel") }),
    h("dt", { text: t("准备完成", "Prepared at") }), h("dd", { text: fmtWhen(intent.preparedAt) }));
  $("meta-facts").replaceChildren(
    h("dt", { text: t("日期", "Date") }), h("dd", { text: page.date }),
    h("dt", { text: t("讲员", "Speaker") }), h("dd", { text: page.speaker }),
    h("dt", { text: t("标题核对", "Title check") }), h("dd", { text: sent(page.titleCheck, "detail") }),
    h("dt", { text: t("审核标注", "Review label") }), h("dd", { text: sent(page, "reviewLabel") }));
  $("meta").replaceChildren(...page.locales.map(item => h("article", { class: "row", lang: item.locale },
    h("div", { class: "row-head" }, h("strong", { text: LOCALE_NAMES[item.locale] || item.locale }), h("span", { class: "flag", text: item.category })),
    h("p", { class: "text", text: item.title }),
    h("p", { class: "secondary", text: `${item.series} · ${item.scripture}` }),
    h("p", { class: "secondary", text: item.badge }),
    h("p", { class: "secondary", text: item.note }),
    h("p", { class: "small mono", text: item.url }))));
  $("preconditions").replaceChildren(...data.preconditions.map(item => statusItem(item.ok, checkName(item), sent(item, "detail"))));
  $("deliverables").replaceChildren(...data.deliverables.map(item => statusItem(item.deliver ? item.state === "ready" : null,
    `${item.n}. ${deliverableName(item)}`, item.deliver
      ? t(`本轮交付 · ${item.state === "ready" ? "已准备好" : "还没有准备好"} · 证据：${item.evidence}`, `Delivering · ${item.state === "ready" ? "ready" : "not ready yet"} · evidence: ${sent(item, "evidence")}`)
      : t(`本轮不交付：${item.reason}`, `Skipped this round: ${sent(item, "reason")}`))));
  $("deploy-count").textContent = t(`${data.deployments.length} / ${MAX_DEPLOYMENTS} 次`, `${data.deployments.length} / ${MAX_DEPLOYMENTS}`);
  $("deploy-count").className = `flag ${data.deployments.length > MAX_DEPLOYMENTS ? "bad" : ""}`;
  $("deployments").replaceChildren(...data.deployments.map(item => h("article", { class: `row${item.touchesOtherPages ? " flagged" : ""}` },
    h("div", { class: "row-head" }, h("strong", { text: t(`第 ${item.n} 次：${item.label}`, `No. ${item.n}: ${sent(item, "label")}`) }),
      item.touchesOtherPages ? h("span", { class: "flag warn", text: t("会改动其他页面", "Changes other pages") }) : null),
    h("p", { class: "secondary", text: sent(item, "changes").join(t("；", "; ")) }),
    item.touchesOtherPages ? h("p", { class: "text", text: sent(item, "otherPagesNote") }) : null,
    h("p", { class: "small muted", text: t(`部署后核对：${item.verify}`, `Checked after deployment: ${sent(item, "verify")}`) }))));
  $("after").replaceChildren(...sent(data, "afterPublish").map(text => statusItem(null, text)));
  $("other-pages-check").hidden = !data.deployments.some(d => d.touchesOtherPages);

  const draft = createDraft(gate), saved = draft.load();
  const keep = () => draft.save({ decision: decision.state(), seenLate: [...seenLate] });
  for (const key of (saved && saved.seenLate) || []) if (late().some(item => item.key === key)) seenLate.add(key);
  decision = setupDecision(gate, { collect, draft, onChange: () => decision && keep() });
  if (saved) decision.restore(saved.decision);
  renderLate();
  decision.refresh();
  $("late-opinions").addEventListener("change", event => {
    const key = event.target.dataset.late;
    if (!key) return;
    if (event.target.checked) seenLate.add(key); else seenLate.delete(key);
    keep();
    decision.refresh();
  });
}

main().catch(showFatal);

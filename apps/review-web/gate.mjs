// Shared by every review page: load the gate, show what it binds to, keep a draft,
// submit one decision. A page never writes a receipt; it posts a decision that names the
// gate revision and the hashes it showed, and the Mac validates those before anything continues.

import { t, dateLocale, sent } from "./i18n.mjs";
import { bindingKey, createDraft, decisionJournal, newKey, reviewerIdentity } from "./draft.mjs";
export { createDraft };
export { lang, t, list, quoted, count, sent } from "./i18n.mjs";

export const params = new URLSearchParams(location.search);
export const demo = params.has("demo");
export const $ = id => document.getElementById(id);

export const LOCALE_NAMES = { "zh-Hans": t("中文", "Chinese"), ko: t("韩语", "Korean"), es: t("西班牙语", "Spanish"), en: t("英文", "English") };

// Wording rule for every page (README.zh.md): several reviewers read these pages, so "你 / you" is only
// used for what the person on this page is doing right now. Anything decided earlier, possibly by someone
// else, is described without it. Machine output and human conclusions are always named apart.
export const STATE_TEXT = {
  pending: [t("还没到这一步", "Not ready yet"), t("内容还在准备中，暂时不需要处理。", "Still being prepared. Nothing to do for now.")],
  open: [t("等待审核", "Ready for review"), t("下面的内容由机器生成，还没有人审核过。", "Everything below is machine-generated and has not been reviewed by a person yet.")],
  submitted: [t("决定已提交", "Decision submitted"), t("决定已保存。制作系统确认文件没有变化之后，它才会生效并生成审核记录。", "The decision is saved. It takes effect, and a review record is written, once the production system confirms the files have not changed.")],
  applied: [t("已生效", "Applied"), t("制作系统已确认文件没有变化，并生成了审核记录。", "The production system confirmed the files had not changed and wrote the review record.")],
  changes_requested: [t("已退回修改", "Changes requested"), t("审核者要求修改。改好之后会出新版本，届时再请审核。", "A reviewer asked for changes. A new version will come back for review once they are made.")],
  stale: [t("这一版已过期", "This version is out of date"), t("这一页展示的文件已经更新，这一版不能再提交。请回到总览打开新版本。", "The files shown here have changed, so this version can no longer be submitted. Please go back to the overview and open the new version.")],
  skipped: [t("本期不需要", "Not needed this week"), t("这一期不需要这一步。", "This step is not needed this week.")],
};


// Element builder. Attributes only: no style, no inline handlers (CSP style-src/script-src 'self').
export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "text") el.textContent = value;
    else if (key === "dataset") Object.assign(el.dataset, value);
    else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (value === true) el.setAttribute(key, "");
    else el.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}

export function fmtClock(seconds) {
  const s = Math.max(0, Math.floor(seconds || 0));
  const pad = n => String(n).padStart(2, "0");
  return s >= 3600 ? `${Math.floor(s / 3600)}:${pad(Math.floor(s / 60) % 60)}:${pad(s % 60)}` : `${pad(Math.floor(s / 60))}:${pad(s % 60)}`;
}

export function fmtDuration(seconds) {
  const s = Math.round(seconds || 0);
  return s >= 60 ? t(`${Math.floor(s / 60)} 分 ${s % 60} 秒`, `${Math.floor(s / 60)} min ${s % 60} s`) : t(`${s} 秒`, `${s} s`);
}

export const short = sha => (sha ? String(sha).slice(0, 12) : "—");

export function fmtWhen(iso) {
  if (!iso) return "—";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? String(iso) : date.toLocaleString(dateLocale, { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

// Links between pages keep the production and the demo switch.
export function pageHref(page, gateId, production = params.get("production")) {
  const query = new URLSearchParams();
  if (demo) query.set("demo", "1");
  else {
    if (production) query.set("production", production);
    if (gateId) query.set("gate", gateId);
  }
  const text = query.toString();
  return text ? `${page}?${text}` : page;
}

// On the hosted site (Firebase) the API answers 401 until the reviewer signs in with Google;
// the Mac's own service never does, so this only ever fires there.
export function signIn() {
  location.assign(signInHref());
}
const signInHref = () => `auth/login?next=${encodeURIComponent(location.pathname + location.search)}`;

// What the service says when it refuses, by its error code. Its own message is Chinese and written for
// the operator, so a reviewer gets these instead; an unknown code falls back to the message as sent.
const REFUSALS = {
  login_required: () => t("请先用 Google 账号登录。", "Please sign in with your Google account first."),
  not_a_reviewer: () => t("这个 Google 账号不在审核者名单里。如果需要参与审核，请联系制作负责人。", "This Google account is not on the reviewer list. If you should be reviewing, please contact the production lead."),
  reviewer_required: () => t("页面没有识别出审核账号，请刷新页面。", "This page could not identify the reviewer. Please reload it."),
  reviewer_changed: () => t("当前登录账号已更换。草稿仍归原审核账号，请刷新页面重新进入。", "The signed-in account changed. The draft still belongs to the original reviewer. Reload the page to continue."),
  idempotency_conflict: () => t("此提交编号已有不同的决定。请刷新页面核对已有结果。", "This submission already has a different decision. Reload the page to check the recorded result."),
  stale: () => t("这一页展示的版本已经更新，请刷新页面后再审核新版本。", "The version shown here has been replaced. Please refresh the page and review the new one."),
  not_open: () => t("这一步现在不能提交：可能已经有另一位审核者提交了决定，或者这一步已经结束。请回到总览查看。", "This step can't take a decision right now: another reviewer may already have submitted one, or the step has closed. Please check the overview."),
  unavailable: () => t("审核服务暂时不可用，请稍后再试。", "The review service is temporarily unavailable. Please try again in a moment."),
  no_production: () => t("现在还没有进行中的制作。", "No production is under way yet."),
  unknown_production: () => t("没有找到这一期制作，请确认链接是否完整。", "This production was not found. Please check that the link is complete."),
  unknown_gate: () => t("没有找到这一步审核，请从总览重新进入。", "This review step was not found. Please open it again from the overview."),
  state_changed: () => t("在提交的这一刻，审核内容有了变化（例如另一位审核者刚改了一句）。没有提交任何东西；变化的地方已在页面上标出，请看过之后再提交。",
    "The review changed at the moment of submitting (another reviewer may just have edited a sentence). Nothing was submitted; what changed is marked on the page. Please look at it and submit again."),
  page_outdated: () => t("这个页面的版本比制作系统旧。已做的审核都已保存，请刷新页面后再提交。", "This page is older than the production system. Everything reviewed so far is saved; please refresh the page and submit again."),
  late_opinions_unacknowledged: () => t("已批准的步骤刚刚又收到了新的审核意见。没有提交任何东西，请刷新页面，把新列出的意见看过并勾选之后再授权。",
    "An approved step has just received a new review opinion. Nothing was submitted; please refresh the page, read and tick the newly listed opinion, then authorize."),
  events_disabled: () => t("这一步没有启用逐步保存，请刷新页面。", "Step-by-step saving is not on for this step. Please refresh the page."),
};
const refusal = (reply, fallback) => (REFUSALS[reply && reply.code] ? REFUSALS[reply.code]() : (reply && reply.message) || fallback);

class ReviewRequestError extends Error {
  constructor(response, reply, fallback) {
    super(refusal(reply, fallback));
    this.status = response.status;
    this.code = reply?.code || (response.status === 401 ? "login_required" : "");
    this.reply = reply;                                     // a page may show what the service says differs
  }
}

const timeout = ms => AbortSignal.timeout?.(ms);

async function getJson(url, { background = false } = {}) {
  const response = await fetch(url, { cache: "no-store", signal: background ? timeout(12000) : undefined });
  if (response.status === 401 && !demo && !background) signIn();
  if (!response.ok) {
    const reply = await response.json().catch(() => null);
    throw new ReviewRequestError(response, reply, t(`暂时读取不到内容，请稍后刷新重试；如果一直不行，请告诉制作负责人。（HTTP ${response.status} · ${url}）`,
      `The content could not be loaded. Please refresh in a moment; if it keeps happening, let the production lead know. (HTTP ${response.status} · ${url})`));
  }
  return response.json();
}

export function showFatal(error) {
  const strip = $("label-strip");
  if (strip) {
    strip.dataset.state = "error";
    strip.replaceChildren(h("strong", { text: t("这一页暂时打不开", "This page can't be opened right now") }), String(error.message || error));
  }
  const actions = $("actions");
  if (actions) actions.hidden = true;
}

export async function loadIndex() {
  const query = params.get("production") ? `?production=${encodeURIComponent(params.get("production"))}` : "";
  return getJson(demo ? "demo/index.json" : `api/gates${query}`);
}

export async function loadGate(kind) {
  const url = demo ? `demo/${kind}.json`
    : `api/gate?production=${encodeURIComponent(params.get("production") || "")}&gate=${encodeURIComponent(params.get("gate") || "")}`;
  const gate = await getJson(url);
  if (gate.schemaVersion !== "sermon-review-gate-v1") throw new Error(t(`这一页还不支持这个版本的审核任务（${gate.schemaVersion}）。请刷新页面，或联系制作负责人。`,
    `This page does not support this version of the review step (${gate.schemaVersion}). Please refresh, or contact the production lead.`));
  if (gate.kind !== kind) throw new Error(t(`这个链接对应的是另一种审核步骤（${gate.kind}），请从总览重新进入。`,
    `This link belongs to a different kind of step (${gate.kind}). Please open it from the overview.`));
  renderShell(gate);
  return gate;
}

// Ask the Mac again what state this step is in (someone else may have decided it), and show it.
export async function refreshGate(gate) {
  const fresh = await getJson(`api/gate?production=${encodeURIComponent(gate.production)}&gate=${encodeURIComponent(gate.gateId)}`);
  gate.state = fresh.state;
  gate.lastDecision = fresh.lastDecision;
  renderState(gate);
  if (fresh.lastDecision && fresh.revision === gate.revision) renderResult(gate, fresh.lastDecision);
  return fresh;
}

export function renderState(gate) {
  const strip = $("label-strip");
  if (!strip) return;
  const [title, detail] = STATE_TEXT[gate.state] || [gate.state, ""];
  const rehearsal = Boolean(gate.labels && gate.labels.rehearsal);
  const prefix = `${demo ? t("演示 · ", "Demo · ") : ""}${rehearsal ? t("演练 · ", "Rehearsal · ") : ""}`;
  strip.dataset.state = gate.state;
  // Waiting for a person is the one state that asks for an action: say so at the top of the
  // page and put the way to the decision bar in the same line.
  if (gate.state === "open") {
    strip.classList.add("needs-review");
    const waited = gate.openedAt ? t(` ${fmtWhen(gate.openedAt)} 起等待。`, ` Waiting since ${fmtWhen(gate.openedAt)}.`) : "";
    strip.replaceChildren(
      h("strong", { text: `${prefix}${t("需要审核", "Review needed")}` }),
      h("span", { text: t(`这一步还没有结论；没有结论，流程不会往下走。${waited}`,
        `This step has no decision yet; production does not continue without one.${waited}`) }),
      h("a", { class: "strip-go", href: "#actions", text: t("去下结论 ›", "Go to the decision ›") }));
    return;
  }
  strip.classList.remove("needs-review");
  const shown = rehearsal && gate.state === "applied"
    ? t("制作系统已确认文件没有变化，并生成了演练文件。", "The production system confirmed the files had not changed and wrote the rehearsal files.") : detail;
  strip.replaceChildren(h("strong", { text: `${prefix}${title}` }),
    rehearsal ? `${shown} ${t("这是演练：提交的决定不算任何人工批准。", "This is a rehearsal: a decision submitted here does not count as human approval.")}` : shown);
}

function renderShell(gate) {
  const back = $("back");
  if (back) back.href = pageHref("index.html");
  const episode = gate.episode || {};
  const parts = [episode.sunday, episode.title, episode.speaker, gate.locale ? LOCALE_NAMES[gate.locale] || gate.locale : null];
  if ($("episode")) $("episode").textContent = parts.filter(Boolean).join(" · ");
  renderState(gate);
  const bindings = $("bindings");
  if (bindings) {
    const viewer = gate.viewer || {};
    const source = { tailscale: t("Tailscale 身份", "Tailscale identity"), google: t("Google 账号", "Google account") }[viewer.source]
      || viewer.source || t("本机", "this computer");
    const who = viewer.login ? t(`${viewer.name || viewer.login}（${source}）`, `${viewer.name || viewer.login} (${source})`) : t("未识别", "Not identified");
    bindings.replaceChildren(
      h("dt", { text: t("当前审核者", "Reviewing as") }), h("dd", { text: who }),
      h("dt", { text: t("审核步骤", "Step") }), h("dd", { class: "mono", text: t(`${gate.gateId} · 第 ${gate.revision} 版`, `${gate.gateId} · version ${gate.revision}`) }),
      ...Object.entries(gate.bindings || {}).flatMap(([name, value]) => [
        h("dt", { class: "mono", text: name }), h("dd", { class: "mono", title: String(value), text: short(value) })]));
  }
  if (gate.lastDecision) renderResult(gate, gate.lastDecision);
}

// What happened to a submitted decision. Submitted, applied and next-step-started are
// separate facts; the page shows each one on its own line and never merges them into "done".
export function renderResult(gate, last, submitted) {
  const box = $("result");
  if (!box) return;
  box.hidden = false;
  const outcome = last.outcome || "queued";
  const failed = outcome === "rejected_stale" || outcome === "failed";
  const applied = outcome === "applied";
  const verdictText = last.verdict === "approved" ? t("同意", "approved") : t("要求修改", "changes requested");
  const who = last.reviewer || t("提交人未识别", "submitter not identified");
  const record = gate.labels && gate.labels.rehearsal
    ? t("演练文件（不是审核记录，不算人工批准）", "the rehearsal files (not a review record, and not human approval)") : t("审核记录", "the review record");
  const steps = [
    ["true", t(`决定已提交：${verdictText} · ${who} · ${fmtWhen(last.submittedAt)}`, `Decision submitted: ${verdictText} · ${who} · ${fmtWhen(last.submittedAt)}`)],
    [failed ? "failed" : String(applied), failed
      ? (outcome === "rejected_stale" ? t("没有生效：文件已经更新，这一版作废，没有产生任何批准", "Not applied: the files changed, so this version is void and nothing was approved")
        : t(`处理失败：${last.message || "请联系制作负责人查看日志"}`, `Processing failed: ${sent(last, "message") || "please ask the production lead to check the logs"}`))
      : (applied ? t(`已生效：制作系统确认文件没有变化，并生成了${record}`, `Applied: the production system confirmed the files had not changed and wrote ${record}`)
          + (last.receiptSha256 ? ` ${short(last.receiptSha256)}` : "")
        : t("等待制作系统确认文件没有变化", "Waiting for the production system to confirm the files have not changed"))],
    [String(Boolean(last.nextStage)), last.nextStage ? t(`下一步：${last.nextStage}`, `Next: ${sent(last, "nextStage")}`) : t("下一步还没有开始", "The next step has not started yet")],
  ];
  const list = h("ol", { class: "steps" }, steps.map(([done, text]) => h("li", { dataset: { done }, text })));
  const children = [h("h2", { text: demo ? t("演示：这是将要提交的决定（没有真的发送）", "Demo: this is the decision that would be sent (nothing was sent)") : t("提交结果", "What happened to the decision") })];
  const revision = last.revision ?? gate.revision;
  if (!demo) children.push(list, h("p", { class: "small muted", text: t(`第 ${revision} 版 · 决定编号 ${last.decisionId || "—"}`,
    `Version ${revision} · Decision ID ${last.decisionId || "—"}`) }));
  if (submitted) children.push(h("pre", { class: "json", text: JSON.stringify(submitted, null, 2) }));
  box.replaceChildren(...children);
}

// The same decision, apart from the acknowledgement given in the dialog and the moment it was built.
function sameDecision(a, b) {
  const strip = text => {
    const decision = JSON.parse(text);
    if (decision.payload && decision.payload.approval) delete decision.payload.approval.approvedWithUnfinished;
    return JSON.stringify({ verdict: decision.verdict, checks: decision.checks, payload: decision.payload, note: decision.note });
  };
  return strip(a) === strip(b);
}

function freezeDecision(gate, body) {
  return JSON.stringify({
    schemaVersion: "sermon-review-decision-v1",
    gateId: gate.gateId, kind: gate.kind, production: gate.production, locale: gate.locale ?? null,
    revision: gate.revision, bindings: gate.bindings || {},
    verdict: body.verdict, checks: body.checks || {}, payload: body.payload || {}, note: body.note || "",
    idempotencyKey: newKey(),
    client: { ...(body.client || {}), submittedAt: new Date().toISOString(), userAgent: navigator.userAgent,
      viewer: reviewerIdentity(gate.viewer) },
  });
}

async function sendDecision(body) {
  const response = await fetch("api/decisions", {
    method: "POST", headers: { "Content-Type": "application/json" }, body, signal: timeout(35000) });
  const reply = await response.json().catch(() => null);
  if (!response.ok) throw new ReviewRequestError(response, reply, t(`审核服务返回 HTTP ${response.status}。`, `The review service returned HTTP ${response.status}.`));
  return reply;
}

const settled = ({ outcome, retryable }) => outcome === "applied" || outcome === "rejected_stale" || (outcome === "failed" && retryable === false);
function isReceipt(reply) {
  return typeof reply?.decisionId === "string" && Boolean(reply.decisionId)
    && Number.isInteger(reply.revision) && ["approved", "changes_requested"].includes(reply.verdict)
    && typeof reply.reviewer === "string" && typeof reply.submittedAt === "string"
    && ["queued", "applied", "rejected_stale", "failed"].includes(reply.outcome);
}

// The decision bar every gate page ends with.
//   collect(verdict, { acknowledged }) -> { payload, client?, summary: [lines or elements], blocked?: "why approving is not possible",
//     ready?: "hint when it is", acknowledge?: "what has to be confirmed in the dialog before sending" }
//   onRefused(reply) is told what the service answered when it refused the decision, so the page can mark what differs.
// What approving confirms is listed as [data-affirm] items: approving is the one action that confirms
// all of the visible ones (nothing has to be ticked first), and the decision records each as true.
// Requesting changes records them as false. Checkboxes inside #checks are still honoured if a page has any.
export function setupDecision(gate, { collect, draft, onChange, onRefused, onSubmitted }) {
  const approve = $("approve"), reject = $("request-changes"), note = $("note"), hint = $("hint");
  const dialog = $("confirm-dialog"), sendButton = $("confirm-send"), back = $("confirm-cancel"), errorText = $("submit-error");
  const status = h("p", { role: "status" });
  errorText.before(status);
  $("result").setAttribute("aria-live", "polite");
  const draftStatus = h("p", { class: "hint", role: "status" });
  draftStatus.hidden = true;
  hint.after(draftStatus);
  draft.onPeerSave(() => {
    if (!draftStatus.hidden) return;
    draftStatus.hidden = false;
    draftStatus.textContent = t("此账号在另一个标签页也保存了本版草稿。两份草稿各自保存，提交前请核对。", "This account saved a draft of this version in another tab. The drafts are separate. Check both before submitting.");
  });
  const boxes = Array.from(document.querySelectorAll("#checks input[type=checkbox][data-check]"));
  const identity = reviewerIdentity(gate.viewer);
  const journal = decisionJournal(gate);
  const saved = demo ? null : journal.load();
  let attempt = saved?.attempt ?? null;
  let receipt = isReceipt(saved?.receipt) ? saved.receipt : null;
  let shownPeerDecision = JSON.stringify(gate.lastDecision);
  let proposal = null, busy = false, invalid = "", acknowledged = false, timer, polling = false;
  const gateQuery = new URLSearchParams({ production: gate.production, gate: gate.gateId }).toString();
  const latestHref = () => pageHref(location.pathname, gate.gateId, gate.production);
  const overviewHref = () => pageHref("index.html", null, gate.production);
  const visible = element => !element.closest("[hidden]");

  function checks(verdict = "approved") {
    const affirms = Array.from(document.querySelectorAll("[data-affirm]")).filter(visible)
      .map(item => [item.dataset.affirm, verdict === "approved"]);
    return Object.fromEntries([...affirms, ...boxes.filter(visible).map(box => [box.dataset.check, box.checked])]);
  }

  function refresh(save = true) {
    const editable = gate.state === "open" && !invalid && !attempt;
    const unticked = boxes.filter(box => !box.checked && visible(box)).length;
    const result = editable ? collect("approved", { acknowledged }) : null;
    const blocked = result?.blocked || (invalid ? REFUSALS[invalid]() : "");
    approve.disabled = !editable || Boolean(blocked) || unticked > 0;
    reject.disabled = !editable;
    hint.dataset.blocked = String(Boolean(blocked || (editable && unticked)));
    hint.textContent = blocked || (!editable ? t("这一版现在不能提交", "This version can no longer be submitted")
      : unticked ? t(`还有 ${unticked} 项确认没有勾选`, `${unticked} confirmation(s) not ticked yet`) : result?.ready || "");
    $("actions").dataset.closed = String(!editable);
    if (save && editable) onChange?.();
  }

  function disableEditing() {
    for (const control of document.querySelectorAll("main input, main textarea, main select, main button:not(.play)")) {
      control.disabled = true;
    }
    refresh(false);
  }

  function invalidate(code) {
    if (invalid === code) return;
    if (gate.state === "open") onChange?.();
    invalid = code;
    gate.state = "stale";
    disableEditing();
    const strip = $("label-strip");
    strip.dataset.state = code === "stale" ? "stale" : "error";
    strip.classList.remove("needs-review");
    strip.replaceChildren(h("strong", { text: REFUSALS[code]() }), " ",
      h("a", { class: "strip-go", href: code === "login_required" ? signInHref() : latestHref(),
        text: code === "login_required" ? t("登录", "Sign in") : t("重新打开审核页", "Reopen review page") }));
    if (dialog.open && !attempt && !busy) dialog.close();
  }

  function showAttempt() {
    $("confirm-title").textContent = attempt.verdict === "approved"
      ? t("确认上一次批准提交", "Check the previous approval submission")
      : t("确认上一次退回提交", "Check the previous changes request");
    $("confirm-summary").replaceChildren(h("li", { text: t(`第 ${attempt.revision} 版。重试会发送原来的决定。`,
      `Version ${attempt.revision}. Retrying sends the original decision.`) }));
    sendButton.textContent = t("重试原决定", "Retry original decision");
    back.textContent = t("返回总览", "Back to overview");
    if (!dialog.open) dialog.showModal();
  }

  const defaultSendText = sendButton.textContent;
  const defaultBackText = back.textContent;
  function open(verdict) {
    if (dialog.open || (verdict === "approved" ? approve.disabled : reject.disabled)) return;
    acknowledged = false;                                   // nothing is confirmed until the dialog says so
    const result = collect(verdict, { acknowledged });
    if (verdict === "changes_requested" && !note.value.trim() && !result.hasIssues) {
      hint.textContent = t("请先在备注里写明原因或需要改的地方（也可以在具体条目上标出问题），然后再提交", "Before submitting, please give the reason or what needs changing in the note (or mark the problem on the item itself)");
      note.focus();
      return;
    }
    proposal = { verdict, revision: gate.revision, body: freezeDecision(gate, {
      verdict, checks: result.checks || checks(verdict), payload: result.payload, note: note.value.trim(), client: result.client,
    }) };
    $("confirm-title").textContent = verdict === "approved" ? approve.textContent.trim() : reject.textContent.trim();
    $("confirm-summary").replaceChildren(...result.summary.map(line => h("li", {}, line)));
    // Something the person has to confirm in so many words before this can be sent (for example:
    // other reviewers have not finished). One press, shown in the dialog, recorded in the decision.
    const ask = $("confirm-acknowledge");
    if (ask) {
      ask.hidden = !result.acknowledge;
      ask.textContent = result.acknowledge || "";
      ask.setAttribute("aria-pressed", "false");
    }
    errorText.textContent = "";
    status.textContent = "";
    sendButton.textContent = defaultSendText;
    back.textContent = defaultBackText;
    sendButton.disabled = Boolean(result.acknowledge);
    dialog.showModal();
  }

  const saveJournal = () => journal.save({ attempt, receipt });
  function showReceipt(reply) {
    receipt = reply;
    saveJournal();
    renderResult(gate, receipt);
  }

  async function send() {
    if (busy || (!attempt && (!proposal || invalid || gate.state !== "open"))) return;
    if (!attempt) {
      // The acknowledgement is given in the dialog, after the body was frozen: the decision is built again
      // with the answer, so what is sent says whether this person confirmed it. Anything else that changed
      // since the dialog opened (another reviewer's edit) was not shown in it and is not sent: the dialog
      // closes and the page shows the change.
      const answer = collect(proposal.verdict, { acknowledged });
      const body = freezeDecision(gate, {
        verdict: proposal.verdict, checks: answer.checks || checks(proposal.verdict), payload: answer.payload, note: note.value.trim(), client: answer.client,
      });
      if (!sameDecision(body, proposal.body)) {
        proposal = null;
        dialog.close();
        hint.dataset.blocked = "true";
        hint.textContent = REFUSALS.state_changed();
        refresh(false);
        return;
      }
      proposal = { verdict: proposal.verdict, revision: proposal.revision, body };
    }
    const sending = attempt || proposal;
    if (demo) {
      dialog.close();
      gate.state = "submitted";
      disableEditing();
      renderResult(gate, { verdict: sending.verdict, revision: sending.revision }, JSON.parse(sending.body));
      $("result").scrollIntoView({ behavior: "smooth" });
      return;
    }
    attempt = sending;
    const savedRequest = saveJournal();
    busy = true;
    sendButton.disabled = true;
    back.disabled = true;
    errorText.textContent = "";
    status.textContent = t("正在提交决定……", "Submitting the decision…");
    try {
      const reply = await sendDecision(sending.body);
      if (!isReceipt(reply) || reply.revision !== sending.revision || reply.verdict !== sending.verdict) throw new Error();
      attempt = null;
      proposal = null;
      dialog.close();
      if (reply.revision === gate.revision) {
        draft.clear();
        if (!invalid && gate.state === "open") {
          gate.state = "submitted";
          renderState(gate);
        }
        disableEditing();
      } else {
        refresh(false);
      }
      showReceipt(reply);
      $("result").scrollIntoView({ behavior: "smooth" });
      if (onSubmitted) onSubmitted(reply);
    } catch (error) {
      if (onRefused && error.reply) onRefused(error.reply);
      const code = error.code;
      if (code === "login_required" || code === "reviewer_changed") {
        showAttempt();
        invalidate(code);
        errorText.replaceChildren(REFUSALS[code](), " ", h("a", { href: code === "login_required" ? signInHref() : latestHref(),
          text: code === "login_required" ? t("登录", "Sign in") : t("重新打开审核页", "Reopen review page") }));
      } else if (error.status >= 400 && error.status < 500 && ![408, 429].includes(error.status)) {
        attempt = null;
        saveJournal();
        errorText.textContent = String(error.message || error);
        const sameRevision = sending.revision === gate.revision;
        if ((sameRevision && ["stale", "not_open"].includes(code)) || ["reviewer_required", "idempotency_conflict"].includes(code)) {
          dialog.close();
          invalidate(code);
        } else {
          refresh(false);
        }
      } else {
        showAttempt();
        errorText.textContent = t("暂时无法确认服务是否已收到决定，请重试原决定。", "The service may have received the decision. Retry the original decision.");
        if (!savedRequest) errorText.append(" ", t("请保持此标签页打开，以便重试。", "Keep this tab open so you can retry."));
        refresh(false);
      }
    } finally {
      status.textContent = "";
      busy = false;
      // A dialog still waiting for the person to say they confirmed something keeps the send button off.
      sendButton.disabled = Boolean(collect(sending.verdict, { acknowledged }).acknowledge) && !acknowledged;
      back.disabled = false;
      schedulePoll(0);
    }
  }

  function syncGate(fresh) {
    if (JSON.stringify(reviewerIdentity(fresh.viewer)) !== JSON.stringify(identity)) {
      invalidate("reviewer_changed");
      return;
    }
    if (fresh.revision !== gate.revision || bindingKey(fresh.bindings) !== bindingKey(gate.bindings)) {
      invalidate("stale");
      return;
    }
    if (invalid) return;
    if (fresh.state === "open" && gate.state !== "open") {
      if (!(receipt && receipt.revision === gate.revision && !settled(receipt))) invalidate("not_open");
      return;
    }
    if (fresh.state !== gate.state) {
      if (gate.state === "open") onChange?.();
      gate.state = fresh.state;
      renderState(gate);
      if (gate.state !== "open") {
        disableEditing();
        if (dialog.open && !attempt) dialog.close();
      }
    }
    if (!receipt && fresh.lastDecision) {
      const signature = JSON.stringify(fresh.lastDecision);
      if (signature !== shownPeerDecision) {
        shownPeerDecision = signature;
        renderResult(gate, fresh.lastDecision);
      }
    }
  }

  async function poll() {
    if (polling || busy) return;
    polling = true;
    const pendingId = receipt && !settled(receipt) ? receipt.decisionId : null;
    try {
      const [gateRead, decisionRead] = await Promise.allSettled([
        getJson(`api/gate?${gateQuery}&statusOnly=1`, { background: true }),
        pendingId ? getJson(`api/decision?${gateQuery}&decisionId=${encodeURIComponent(pendingId)}`, { background: true }) : null,
      ]);
      if (busy) return;
      if (gateRead.status === "fulfilled" && gateRead.value) syncGate(gateRead.value);
      else if (gateRead.reason?.status === 401) invalidate("login_required");
      if (["reviewer_changed", "login_required"].includes(invalid)) return;
      if (decisionRead.status === "fulfilled") {
        const reply = decisionRead.value;
        if (pendingId && isReceipt(reply) && reply.decisionId === pendingId && receipt.decisionId === pendingId
          && reply.revision === receipt.revision && reply.verdict === receipt.verdict && JSON.stringify(reply) !== JSON.stringify(receipt)) {
          showReceipt(reply);
        }
      }
    } finally {
      polling = false;
      schedulePoll(gate.state === "open" || receipt?.outcome === "queued" ? 5000 : 15000);
    }
  }

  function schedulePoll(delay) {
    clearTimeout(timer);
    if (demo || document.hidden || ["reviewer_changed", "login_required", "reviewer_required"].includes(invalid)) return;
    if (invalid === "stale" && (!receipt || settled(receipt) || receipt.outcome === "failed")) return;
    timer = setTimeout(poll, delay);
  }

  for (const box of boxes) box.addEventListener("change", () => refresh());
  note.addEventListener("input", () => refresh());
  approve.addEventListener("click", () => open("approved"));
  reject.addEventListener("click", () => open("changes_requested"));
  sendButton.addEventListener("click", send);
  if ($("confirm-acknowledge")) $("confirm-acknowledge").addEventListener("click", event => {
    acknowledged = !acknowledged;
    event.currentTarget.setAttribute("aria-pressed", String(acknowledged));
    sendButton.disabled = !acknowledged;
  });
  back.addEventListener("click", () => {
    if (busy) return;
    if (attempt) location.assign(overviewHref());
    else dialog.close();
  });
  dialog.addEventListener("cancel", event => { if (busy || attempt) event.preventDefault(); });
  document.addEventListener("visibilitychange", () => schedulePoll(0));
  if (gate.state !== "open") for (const control of document.querySelectorAll("#checks input, #note")) control.disabled = true;
  if (receipt) renderResult(gate, receipt);
  if (!demo && !identity) invalidate("reviewer_required");
  if (attempt) showAttempt();
  refresh();
  schedulePoll(5000);
  return {
    refresh, checks,
    state() { return { checks: Object.fromEntries(boxes.map(box => [box.dataset.check, box.checked])), note: note.value }; },
    restore(savedDraft) {
      if (!savedDraft) return;
      for (const box of boxes) box.checked = Boolean(savedDraft.checks && savedDraft.checks[box.dataset.check]);
      note.value = savedDraft.note || "";
      refresh();
    },
  };
}

// A short tone stands in for audio in demo mode, so the controls can be tried without recordings.
const tones = new Map();
export function toneUrl(seconds = 0.6, hz = 440) {
  const id = `${seconds}:${hz}`;
  if (tones.has(id)) return tones.get(id);
  const rate = 8000, count = Math.floor(rate * seconds);
  const buffer = new ArrayBuffer(44 + count * 2), view = new DataView(buffer);
  const write = (offset, text) => [...text].forEach((c, i) => view.setUint8(offset + i, c.charCodeAt(0)));
  write(0, "RIFF"); view.setUint32(4, 36 + count * 2, true); write(8, "WAVEfmt ");
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, rate, true); view.setUint32(28, rate * 2, true); view.setUint16(32, 2, true);
  view.setUint16(34, 16, true); write(36, "data"); view.setUint32(40, count * 2, true);
  for (let i = 0; i < count; i += 1) {
    const fade = Math.min(1, i / 400, (count - i) / 400);
    view.setInt16(44 + i * 2, Math.sin((i / rate) * 2 * Math.PI * hz) * 5000 * fade, true);
  }
  const url = URL.createObjectURL(new Blob([buffer], { type: "audio/wav" }));
  tones.set(id, url);
  return url;
}

export function mediaUrl(gate, path, { seconds = 0.6, hz = 440 } = {}) {
  return demo ? toneUrl(seconds, hz) : (gate.assetsBase || "") + path;
}

// One audio element for every per-row play button on a page. Buttons carry data-audio
// (a path under the gate's assets) and optionally data-hz for the demo tone.
export function createClipPlayer(gate, audio, { onPlayed } = {}) {
  let button = null, queue = [];
  function reset() {
    if (button) { button.setAttribute("aria-pressed", "false"); button.textContent = button.dataset.label || "▶"; }
    button = null;
  }
  function start(target, paths) {
    audio.pause();
    reset();
    button = target;
    queue = paths.slice(1);
    button.dataset.label = button.dataset.label || button.textContent;
    button.setAttribute("aria-pressed", "true");
    button.textContent = "■";
    audio.src = mediaUrl(gate, paths[0], { hz: Number(target.dataset.hz) || 440 });
    audio.play().catch(reset);
  }
  audio.addEventListener("ended", () => {
    if (queue.length && button) {
      audio.src = mediaUrl(gate, queue.shift(), { hz: 660 });
      audio.play().catch(reset);
      return;
    }
    const done = button;
    reset();
    if (done && onPlayed) onPlayed(done);
  });
  document.addEventListener("click", event => {
    const target = event.target.closest("button.play[data-audio]");
    if (!target) return;
    if (target === button) { audio.pause(); reset(); return; }
    start(target, target.dataset.audio.split("|"));
  });
  return { stop() { audio.pause(); reset(); } };
}

export function playButton(path, label = "▶", title = t("播放", "Play")) {
  return h("button", { type: "button", class: "play small", "data-audio": path, "aria-pressed": "false", title, text: label });
}

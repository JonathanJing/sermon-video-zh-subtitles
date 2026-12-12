// Shared by every review page: load the gate, show what it binds to, keep a draft,
// submit one decision. A page never writes a receipt; it posts a decision that names the
// gate revision and the hashes it showed, and the Mac validates those before anything continues.

import { t, dateLocale, sent } from "./i18n.mjs";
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
  location.assign(`auth/login?next=${encodeURIComponent(location.pathname + location.search)}`);
}

// What the service says when it refuses, by its error code. Its own message is Chinese and written for
// the operator, so a reviewer gets these instead; an unknown code falls back to the message as sent.
const REFUSALS = {
  login_required: () => t("请先用 Google 账号登录。", "Please sign in with your Google account first."),
  not_a_reviewer: () => t("这个 Google 账号不在审核者名单里。如果需要参与审核，请联系制作负责人。", "This Google account is not on the reviewer list. If you should be reviewing, please contact the production lead."),
  stale: () => t("这一页展示的版本已经更新，请刷新页面后再审核新版本。", "The version shown here has been replaced. Please refresh the page and review the new one."),
  not_open: () => t("这一步现在不能提交：可能已经有另一位审核者提交了决定，或者这一步已经结束。请回到总览查看。", "This step can't take a decision right now: another reviewer may already have submitted one, or the step has closed. Please check the overview."),
  reviewer_required: () => t("页面没有识别出审核账号，请刷新页面。", "This page could not identify the reviewer. Please reload it."),
  reviewer_changed: () => t("当前登录账号已更换。草稿仍归原审核账号，请刷新页面重新进入。", "The signed-in account changed. The draft still belongs to the original reviewer. Reload the page to continue."),
  unavailable: () => t("审核服务暂时不可用，请稍后再试。", "The review service is temporarily unavailable. Please try again in a moment."),
  no_production: () => t("现在还没有进行中的制作。", "No production is under way yet."),
  unknown_production: () => t("没有找到这一期制作，请确认链接是否完整。", "This production was not found. Please check that the link is complete."),
  unknown_gate: () => t("没有找到这一步审核，请从总览重新进入。", "This review step was not found. Please open it again from the overview."),
};
const refusal = (reply, fallback) => (REFUSALS[reply && reply.code] ? REFUSALS[reply.code]() : (reply && reply.message) || fallback);

async function getJson(url) {
  const response = await fetch(url, { cache: "no-store" });
  if (response.status === 401 && !demo) { signIn(); throw new Error(t("请先用 Google 账号登录，正在为你跳转……", "Please sign in with Google. Redirecting…")); }
  if (!response.ok) {
    const reply = await response.json().catch(() => null);
    throw new Error(refusal(reply, t(`暂时读取不到内容，请稍后刷新重试；如果一直不行，请告诉制作负责人。（HTTP ${response.status} · ${url}）`,
      `The content could not be loaded. Please refresh in a moment; if it keeps happening, let the production lead know. (HTTP ${response.status} · ${url})`)));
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
        : REFUSALS[last.code] ? t(`没有生效：${REFUSALS[last.code]()}`, `Not applied: ${REFUSALS[last.code]()}`)
        : t(`处理失败：${last.message || "请联系制作负责人查看日志"}`, `Processing failed: ${sent(last, "message") || "please ask the production lead to check the logs"}`))
      : (applied ? t(`已生效：制作系统确认文件没有变化，并生成了${record}`, `Applied: the production system confirmed the files had not changed and wrote ${record}`)
          + (last.receiptSha256 ? ` ${short(last.receiptSha256)}` : "")
        : t("等待制作系统确认文件没有变化", "Waiting for the production system to confirm the files have not changed"))],
    [String(Boolean(last.nextStage)), last.nextStage ? t(`下一步：${last.nextStage}`, `Next: ${sent(last, "nextStage")}`) : t("下一步还没有开始", "The next step has not started yet")],
  ];
  const list = h("ol", { class: "steps" }, steps.map(([done, text]) => h("li", { dataset: { done }, text })));
  const children = [h("h2", { text: demo ? t("演示：这是将要提交的决定（没有真的发送）", "Demo: this is the decision that would be sent (nothing was sent)") : t("提交结果", "What happened to the decision") })];
  if (!demo) children.push(list, h("p", { class: "small muted", text: t(`决定编号 ${last.decisionId || "—"}`, `Decision ID ${last.decisionId || "—"}`) }));
  if (submitted) children.push(h("pre", { class: "json", text: JSON.stringify(submitted, null, 2) }));
  box.replaceChildren(...children);
}

// Draft: what the reviewer has done so far on this device, for this exact revision.
export function createDraft(gate) {
  const who = gate.viewer && gate.viewer.login ? `${gate.viewer.source}:${gate.viewer.login}` : "";
  const key = `sermon-review-draft:${gate.production}:${gate.gateId}:${gate.revision}:${JSON.stringify(gate.bindings || {})}:${who}`;
  return {
    load() { try { return JSON.parse(localStorage.getItem(key) || "null"); } catch { return null; } },
    save(value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* the form still works */ } },
    clear() { try { localStorage.removeItem(key); } catch { /* nothing to clear */ } },
  };
}

function newKey() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("");
}

export async function submitDecision(gate, body, idempotencyKey) {
  const decision = {
    schemaVersion: "sermon-review-decision-v1",
    gateId: gate.gateId, kind: gate.kind, production: gate.production, locale: gate.locale ?? null,
    revision: gate.revision, bindings: gate.bindings || {},
    verdict: body.verdict, checks: body.checks || {}, payload: body.payload || {}, note: body.note || "",
    idempotencyKey,
    client: { submittedAt: new Date().toISOString(), userAgent: navigator.userAgent,
      ...(gate.viewer && gate.viewer.login ? { viewer: { login: gate.viewer.login, source: gate.viewer.source } } : {}),
      ...(body.client || {}) },
  };
  if (demo) return { demo: true, decision };
  const response = await fetch("api/decisions", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(decision) });
  const reply = await response.json().catch(() => ({}));
  if (response.status === 401) { signIn(); throw new Error(t("登录已过期，正在跳转到 Google 登录。草稿已保存在这台设备上，不会丢。", "Your sign-in has expired. Redirecting to Google sign-in — your draft is saved on this device.")); }
  if (!response.ok) throw new Error(refusal(reply, t(`没有提交成功，请稍后再试。（HTTP ${response.status}）`, `The decision was not submitted. Please try again in a moment. (HTTP ${response.status})`)));
  return { ...reply, decision };
}

// The decision bar every gate page ends with.
//   collect(verdict) -> { payload, client?, summary: [lines], blocked?: "why approving is not possible", ready?: "hint when it is" }
// What approving confirms is listed as [data-affirm] items: approving is the one action that confirms
// all of the visible ones (nothing has to be ticked first), and the decision records each as true.
// Requesting changes records them as false. Checkboxes inside #checks are still honoured if a page has any.
export function setupDecision(gate, { collect, onChange }) {
  const approve = $("approve"), reject = $("request-changes"), note = $("note"), hint = $("hint");
  const dialog = $("confirm-dialog");
  const boxes = Array.from(document.querySelectorAll("#checks input[type=checkbox][data-check]"));
  const editable = gate.state === "open";
  let pendingVerdict = null, key = null, closed = false;

  // Another reviewer decided, the production machine opened a new version, or the signed-in account
  // changed: say so at the top, stop taking input, and keep what was typed on this device.
  function closeOut(reason) {
    if (closed) return;
    closed = true;
    for (const control of document.querySelectorAll("main input, main textarea, main select, main button:not(.play), #actions button")) control.disabled = true;
    if (dialog.open) dialog.close();
    const strip = $("label-strip");
    if (!strip) return;
    strip.classList.remove("needs-review");
    strip.dataset.state = "closed";
    strip.replaceChildren(h("strong", { text: REFUSALS[reason]() }), " ",
      h("a", { href: location.href, text: t("刷新页面", "Reload the page") }));
  }
  const sameViewer = (a, b) => ((a || {}).login || null) === ((b || {}).login || null) && ((a || {}).source || null) === ((b || {}).source || null);
  async function check() {
    if (closed || document.hidden || demo) return;
    let fresh;
    try {
      fresh = await getJson(`api/gate?production=${encodeURIComponent(gate.production)}&gate=${encodeURIComponent(gate.gateId)}`);
    } catch { return; }                                   // the Mac may be busy; ask again later
    if (!sameViewer(fresh.viewer, gate.viewer)) return closeOut("reviewer_changed");
    if (fresh.revision !== gate.revision || JSON.stringify(fresh.bindings || {}) !== JSON.stringify(gate.bindings || {})) return closeOut("stale");
    if (fresh.state !== "open") {
      gate.state = fresh.state;
      renderState(gate);
      if (fresh.lastDecision) renderResult(fresh, fresh.lastDecision);
      return closeOut("not_open");
    }
  }
  if (editable && !demo) {
    setInterval(check, 20000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) check(); });
  }

  const visible = element => !element.closest("[hidden]");
  function checks(verdict = "approved") {
    const affirms = Array.from(document.querySelectorAll("[data-affirm]")).filter(visible)
      .map(item => [item.dataset.affirm, verdict === "approved"]);
    return Object.fromEntries([...affirms, ...boxes.filter(visible).map(box => [box.dataset.check, box.checked])]);
  }
  function refresh() {
    const unticked = boxes.filter(box => !box.checked && visible(box)).length;
    const result = editable ? collect("approved") : null;
    const blocked = editable ? result.blocked : t("这一版现在不能提交", "This version can no longer be submitted");
    approve.disabled = !editable || Boolean(blocked) || unticked > 0;
    reject.disabled = !editable;
    hint.dataset.blocked = String(Boolean(editable && (blocked || unticked)));
    hint.textContent = blocked || (unticked ? t(`还有 ${unticked} 项确认没有勾选`, `${unticked} confirmation(s) not ticked yet`) : (result && result.ready) || "");
    if (onChange) onChange();
  }
  function open(verdict) {
    const result = collect(verdict);
    if (verdict === "changes_requested" && !note.value.trim() && !result.hasIssues) {
      hint.textContent = t("请先在备注里写明原因或需要改的地方（也可以在具体条目上标出问题），然后再提交", "Before submitting, please give the reason or what needs changing in the note (or mark the problem on the item itself)");
      note.focus();
      return;
    }
    pendingVerdict = verdict;
    key = key || newKey();
    $("confirm-title").textContent = verdict === "approved" ? approve.textContent.trim() : reject.textContent.trim();
    $("confirm-summary").replaceChildren(...result.summary.map(line => h("li", { text: line })));
    $("submit-error").textContent = "";
    dialog.showModal();
  }
  async function send() {
    const result = collect(pendingVerdict);
    $("confirm-send").disabled = true;
    closed = true;                                         // the watcher must not undo the result box below
    try {
      const reply = await submitDecision(gate, {
        verdict: pendingVerdict, checks: result.checks || checks(pendingVerdict), payload: result.payload, note: note.value.trim(), client: result.client }, key);
      dialog.close();
      gate.state = "submitted";
      if (!demo) renderState(gate);
      for (const control of document.querySelectorAll("main input, main textarea, main select, main button:not(.play), #actions button")) control.disabled = true;
      renderResult(gate, { decisionId: reply.decisionId, verdict: pendingVerdict, reviewer: reply.reviewer,
        submittedAt: reply.decision.client.submittedAt, outcome: reply.outcome || "queued" }, demo ? reply.decision : null);
      $("result").scrollIntoView({ behavior: "smooth" });
      if (!demo) { createDraft(gate).clear(); poll(); }
    } catch (error) {
      closed = false;
      $("submit-error").textContent = String(error.message || error);
    } finally {
      $("confirm-send").disabled = false;
    }
  }
  // After a real submit, ask the Mac what it did with the decision. The Mac's answer is about the
  // current version: when it has moved on to a new one, this version's decision was processed and
  // the new version is where review continues.
  function poll(attempt = 0) {
    if (attempt > 60) return;
    setTimeout(async () => {
      try {
        const fresh = await getJson(`api/gate?production=${encodeURIComponent(gate.production)}&gate=${encodeURIComponent(gate.gateId)}`);
        if (fresh.revision !== gate.revision) {
          const strip = $("label-strip");
          strip.dataset.state = "closed";
          strip.classList.remove("needs-review");
          strip.replaceChildren(h("strong", { text: t("这一版已处理完，新版本已打开", "This version is done; a new version is open") }), " ",
            h("a", { href: location.href, text: t("打开新版本", "Open the new version") }));
          return;
        }
        if (fresh.lastDecision) renderResult(fresh, fresh.lastDecision);
        if (fresh.state !== gate.state) { gate.state = fresh.state; renderState(gate); }
        if (fresh.lastDecision && ["applied", "rejected_stale", "failed"].includes(fresh.lastDecision.outcome)) return;
      } catch { /* the Mac may be busy; keep asking */ }
      poll(attempt + 1);
    }, 5000);
  }

  for (const box of boxes) box.addEventListener("change", refresh);
  note.addEventListener("input", refresh);
  approve.addEventListener("click", () => open("approved"));
  reject.addEventListener("click", () => open("changes_requested"));
  $("confirm-send").addEventListener("click", send);
  $("confirm-cancel").addEventListener("click", () => dialog.close());
  if (!editable) for (const control of document.querySelectorAll("#checks input, #note")) control.disabled = true;
  if (!editable) $("actions").dataset.closed = "true";
  refresh();
  return {
    refresh, checks,
    state() { return { checks: Object.fromEntries(boxes.map(box => [box.dataset.check, box.checked])), note: note.value }; },
    restore(saved) {
      if (!saved) return;
      for (const box of boxes) box.checked = Boolean(saved.checks && saved.checks[box.dataset.check]);
      note.value = saved.note || "";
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

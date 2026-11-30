// The hub: every step of this week's production that needs a person, and its state.
import { $, h, t, list, count, sent, demo, loadIndex, showFatal, pageHref, fmtWhen, STATE_TEXT, LOCALE_NAMES } from "./gate.mjs";

const PAGES = { decisions: "decisions.html", english: "english.html", speakers: "speakers.html", track: "track.html",
  publish: "publish.html", confirm: "confirm.html", poster: "poster.html" };

function ago(iso) {
  const seconds = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (seconds < 90) return t(`${seconds} 秒前`, `${seconds} s ago`);
  return seconds < 5400 ? t(`${Math.round(seconds / 60)} 分钟前`, `${Math.round(seconds / 60)} min ago`)
    : t(`${Math.round(seconds / 3600)} 小时前`, `${Math.round(seconds / 3600)} h ago`);
}

function render(index) {
  const episode = index.episode || {};
  $("episode").textContent = [episode.sunday, episode.title, episode.speaker].filter(Boolean).join(" · ");
  const open = index.gates.filter(gate => gate.state === "open");
  const strip = $("label-strip");
  strip.dataset.state = open.length ? "open" : "";
  strip.classList.toggle("needs-review", open.length > 0);
  const label = `${index.rehearsal ? t("演练 · ", "Rehearsal · ") : ""}${demo ? t("演示数据", "Demo data")
    : (open.length ? t(`需要审核 · ${open.length} 步`, `${count(open.length, "step")} need review`) : t("现在没有需要审核的步骤", "Nothing needs review right now"))}`;
  const first = open[0];
  strip.replaceChildren(h("strong", { text: label }),
    (open.length ? list(open.map(stepName)) : t("制作还在进行，或者这一期已经全部完成。", "Production is still running, or this week is finished."))
      + (index.rehearsal ? t(" 这是演练，提交的决定不算任何人工批准。", " This is a rehearsal: decisions submitted here do not count as human approval.") : ""),
    first ? h("a", { class: "strip-go", href: pageHref(PAGES[first.kind], first.gateId, index.production),
      text: t("去审核 ›", "Open review ›") }) : null);

  const worker = index.worker || {};
  const stale = !demo && worker.lastSeenAt && Date.now() - new Date(worker.lastSeenAt).getTime() > 120000;
  const seen = demo ? fmtWhen(worker.lastSeenAt) : ago(worker.lastSeenAt);
  $("heartbeat").textContent = worker.lastSeenAt ? t(`最近更新：${seen}`, `Last update: ${seen}`) : t("还没有收到进度", "No update received yet");
  $("now").replaceChildren(
    h("dt", { text: t("制作编号", "Production") }), h("dd", { class: "mono", text: index.production }),
    h("dt", { text: t("当前阶段", "Current stage") }), h("dd", { text: sent(worker, "stage") || "—" }),
    h("dt", { text: t("进度", "Progress") }), h("dd", { text: sent(worker, "detail") || "—" }),
    h("dt", { text: t("状态", "Status") }), h("dd", { text: stale
      ? t("超过 2 分钟没有收到进度，制作系统可能离线或卡住了", "No update for over 2 minutes; the production system may be offline or stuck") : (sent(worker, "state") || "—") }),
    ...(index.sync ? [h("dt", { text: t("云端同步", "Cloud sync") }), h("dd", { text: index.sync.lastSyncAt
      ? `${ago(index.sync.lastSyncAt)}${Date.now() - new Date(index.sync.lastSyncAt).getTime() > 180000
        ? t("（制作系统已超过 3 分钟没有同步；现在提交的决定会先保存，等它恢复后再处理）", " (the production system has not synced for over 3 minutes; a decision submitted now is saved and handled once it is back)") : ""}`
      : t("还没有同步过", "Not synced yet") })] : []));

  // Steps waiting for the reviewer come first, each with one big button; everything else folds into a compact list.
  const done = index.gates.filter(gate => ["applied", "skipped"].includes(gate.state)).length;
  $("waiting").textContent = open.length ? t(`${open.length} 步`, count(open.length, "step")) : "";
  $("overall").value = index.gates.length ? done / index.gates.length : 0;
  $("overall-text").textContent = t(`本期 ${index.gates.length} 步里已完成 ${done} 步`, `${done} of ${index.gates.length} steps done this week`);
  $("no-open").hidden = open.length > 0;
  $("gates").replaceChildren(...open.map(gate => gateItem(index, gate, true)));
  $("all-steps-summary").textContent = t(`全部步骤（${index.gates.length}）`, `All steps (${index.gates.length})`);
  $("all-gates").replaceChildren(...index.gates.map(gate => gateItem(index, gate, false)));
}

const stepName = gate => (gate.locale ? `${sent(gate, "title")} · ${LOCALE_NAMES[gate.locale] || gate.locale}` : sent(gate, "title"));

function gateItem(index, gate, big) {
  const [stateText] = STATE_TEXT[gate.state] || [gate.state];
  const clickable = gate.state !== "pending" && gate.state !== "skipped";
  const title = stepName(gate);
  const body = [
    h("span", { class: "gate-title", text: title }),
    h("span", { class: "gate-state", text: stateText }),
    h("span", { class: "gate-summary", text: [sent(gate, "summary"), gate.openedAt && gate.state === "open" ? t(`${fmtWhen(gate.openedAt)} 起等待审核`, `waiting since ${fmtWhen(gate.openedAt)}`) : null,
      gate.decidedAt ? t(`${fmtWhen(gate.decidedAt)} 提交`, `submitted ${fmtWhen(gate.decidedAt)}`) : null].filter(Boolean).join(" · ") }),
    big ? h("span", { class: "gate-go", text: t("去审核 ›", "Review ›") }) : null,
  ];
  return h("li", {}, clickable
    ? h("a", { class: "gate-item", dataset: { state: gate.state }, href: pageHref(PAGES[gate.kind], gate.gateId, index.production) }, body)
    : h("div", { class: "gate-item", dataset: { state: gate.state } }, body));
}

async function refresh() {
  render(await loadIndex());
}

refresh().catch(showFatal);
if (!demo) setInterval(() => refresh().catch(() => {}), 30000);

// The hub: every step of this week's production that needs a person, and its state.
import { $, h, demo, loadIndex, showFatal, pageHref, fmtWhen, STATE_TEXT, LOCALE_NAMES } from "./gate.mjs";
import { greeting } from "./who.mjs";

const PAGES = { decisions: "decisions.html", english: "english.html", speakers: "speakers.html", track: "track.html",
  publish: "publish.html", confirm: "confirm.html", poster: "poster.html" };

function ago(iso) {
  const seconds = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (seconds < 90) return `${seconds} 秒前`;
  return seconds < 5400 ? `${Math.round(seconds / 60)} 分钟前` : `${Math.round(seconds / 3600)} 小时前`;
}

function render(index) {
  const episode = index.episode || {};
  $("episode").textContent = [episode.sunday, episode.title, episode.speaker].filter(Boolean).join(" · ");
  const who = $("who");
  const greetingText = greeting(index.viewer);
  who.textContent = greetingText;
  who.hidden = !greetingText;
  const open = index.gates.filter(gate => gate.state === "open");
  const strip = $("label-strip");
  strip.dataset.state = open.length ? "open" : "";
  strip.classList.toggle("needs-review", open.length > 0);
  const label = `${index.rehearsal ? "演练 · " : ""}${demo ? "演示数据" : (open.length ? `需要你审核 · ${open.length} 步` : "现在没有等你的步骤")}`;
  const first = open[0];
  strip.replaceChildren(h("strong", { text: label }),
    (open.length ? open.map(gate => gate.title).join("、") : "机器在继续做，或这一期已经做完。")
      + (index.rehearsal ? " 这是演练，不产生任何人工批准。" : ""),
    first ? h("a", { class: "strip-go", href: pageHref(PAGES[first.kind], first.gateId, index.production), text: "去审核 ›" }) : null);

  const worker = index.worker || {};
  const stale = !demo && worker.lastSeenAt && Date.now() - new Date(worker.lastSeenAt).getTime() > 120000;
  $("heartbeat").textContent = worker.lastSeenAt ? `最近一次报告：${demo ? fmtWhen(worker.lastSeenAt) : ago(worker.lastSeenAt)}` : "没有收到报告";
  $("now").replaceChildren(
    h("dt", { text: "生产" }), h("dd", { class: "mono", text: index.production }),
    h("dt", { text: "当前阶段" }), h("dd", { text: worker.stage || "—" }),
    h("dt", { text: "进度" }), h("dd", { text: worker.detail || "—" }),
    h("dt", { text: "状态" }), h("dd", { text: stale ? "超过 2 分钟没有报告，生产机可能离线或卡住" : (worker.state || "—") }),
    ...(index.sync ? [h("dt", { text: "云端同步" }), h("dd", { text: index.sync.lastSyncAt
      ? `${ago(index.sync.lastSyncAt)}${Date.now() - new Date(index.sync.lastSyncAt).getTime() > 180000 ? "（生产机超过 3 分钟没有同步，提交的决定会排队等它上线）" : ""}`
      : "还没有同步过" })] : []));

  // Steps waiting for the reviewer come first, each with one big button; everything else folds into a compact list.
  const done = index.gates.filter(gate => ["applied", "skipped"].includes(gate.state)).length;
  $("waiting").textContent = open.length ? `${open.length} 步` : "";
  $("overall").value = index.gates.length ? done / index.gates.length : 0;
  $("overall-text").textContent = `本期 ${index.gates.length} 步里已完成 ${done} 步`;
  $("no-open").hidden = open.length > 0;
  $("gates").replaceChildren(...open.map(gate => gateItem(index, gate, true)));
  $("all-steps-summary").textContent = `全部步骤（${index.gates.length}）`;
  $("all-gates").replaceChildren(...index.gates.map(gate => gateItem(index, gate, false)));
}

function gateItem(index, gate, big) {
  const [stateText] = STATE_TEXT[gate.state] || [gate.state];
  const clickable = gate.state !== "pending" && gate.state !== "skipped";
  const title = gate.locale ? `${gate.title} · ${LOCALE_NAMES[gate.locale] || gate.locale}` : gate.title;
  const body = [
    h("span", { class: "gate-title", text: title }),
    h("span", { class: "gate-state", text: stateText }),
    h("span", { class: "gate-summary", text: [gate.summary, gate.openedAt && gate.state === "open" ? `${fmtWhen(gate.openedAt)} 起等你` : null,
      gate.decidedAt ? `${fmtWhen(gate.decidedAt)} 提交` : null].filter(Boolean).join(" · ") }),
    big ? h("span", { class: "gate-go", text: "去审核 ›" }) : null,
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

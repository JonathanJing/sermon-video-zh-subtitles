// The hub: every step of this week's production that needs a person, and its state.
import { $, h, t, list, count, sent, demo, loadIndex, showFatal, pageHref, fmtWhen, STATE_TEXT, LOCALE_NAMES } from "./gate.mjs";
import { dateLocale } from "./i18n.mjs";

const PAGES = { decisions: "decisions.html", english: "english.html", speakers: "speakers.html", track: "track.html",
  publish: "publish.html", confirm: "confirm.html", poster: "poster.html" };

// The four-layer contract, in order, and what each stage of this run is called. Labels only:
// which stage runs next is the driver's decision, and the hub reads it from production.json.
const LAYER_NAMES = {
  l0: t("来源与开工", "Source and kickoff"), l1: t("英文来源与锚点", "English source and anchors"),
  l2: t("目标语言文字", "Target-language text"), l3: t("音频与同步", "Audio and sync"), l4: t("发布", "Publishing"),
};
const STAGE_LABELS = {
  "source.accept": t("接收来源", "Receiving the source"), "source.download": t("下载来源", "Downloading the source"),
  "source.derive": t("提取音频", "Extracting the audio"), "gate.decisions": t("开工确认", "Kickoff confirmation"),
  "l1.prompt": t("转写提示词", "Transcription prompt"), "l1.transcribe": t("英文转写", "English transcription"),
  "l1.whisperx": t("词级时间轴", "Word-level timing"), "l1.anchor": t("拆分句段", "Splitting the sentences"),
  "l1.rows": t("英文表", "English transcript"), "gate.english": t("英文表批准", "English transcript approval"),
  "wait.review": t("等英文表结论", "Waiting for the English decision"),
  "l2.start": t("建运行目录", "Creating the run folders"), "l2.brief": t("本篇用词约定", "Wording for this sermon"),
  "l2.translate": t("三语翻译", "Translation into three languages"), "l2.audit": t("独立审计", "Independent audit"),
  "l2.speech": t("口播稿与精简", "Spoken script and shortening"),
  "wait.tracks": t("等三条音轨的听审", "Waiting for the three track reviews"), "l3.verdict": t("音轨结论", "Track decisions"),
  "handoff": t("收尾", "Wrapping up"), "l3.tts": t("配音", "Voicing"), "l3.repair": t("改句重配", "Rewording and re-voicing"),
  "l3.finish": t("配后处理", "Post-processing the audio"), "l3.sync": t("对齐画面", "Syncing to the picture"),
  "gate.track": t("整轨听审", "Full-track review"),
  "l4.config": t("页面配置", "Page configuration"), "l4.preflight": t("发布预检", "Publish preflight"),
  "l4.assets": t("页面资产", "Page assets"), "l4.fingerprint": t("声音指纹", "Audio fingerprint"),
  "l4.stage1": t("第一次部署", "First deployment"), "l4.stage2": t("第二次部署", "Second deployment"),
  "gate.publish": t("发布授权", "Publish authorization"), "wait.publish": t("等发布授权", "Waiting for publish authorization"),
  "poster.early_design": t("海报概念（提前起草）", "Poster concept (drafted ahead)"), "poster.early_artwork": t("海报主视觉（提前绘制）", "Poster key art (drawn ahead)"),
  "poster.design": t("海报概念", "Poster concept"), "poster.artwork": t("海报主视觉", "Poster key art"),
  "poster.compose": t("海报合成", "Composing the posters"), "gate.poster": t("海报挑选", "Poster choice"),
  "wait.poster": t("等海报结论", "Waiting for the poster decision"), "poster.publish": t("上传海报", "Uploading the posters"),
  "wait.confirm": t("等发布后确认", "Waiting for the after-publish check"),
};

function stageLabel(stage) {
  if (!stage) return "—";
  const base = stage.replace(/\.(zh-Hans|ko|es)$/, "");
  const locale = stage === base ? null : stage.slice(base.length + 1);
  return (STAGE_LABELS[base] || base) + (locale ? ` · ${LOCALE_NAMES[locale] || locale}` : "");
}

function minutesSince(iso) {
  const started = iso ? new Date(iso).getTime() : Number.NaN;
  return Number.isNaN(started) ? null : Math.max(0, Math.round((Date.now() - started) / 60000));
}

function renderProgress(index) {
  const progress = index.progress || {};
  const current = progress.current || {};
  const layers = Array.isArray(progress.layers) ? progress.layers : [];
  const locales = (Array.isArray(progress.locales) ? progress.locales : [])
    .filter(one => (one.sentences || 0) > 0 || (one.translated || 0) > 0 || (one.ttsDone || 0) > 0);
  const minutes = minutesSince(current.startedAt);
  const published = index.state === "published";
  const ended = ENDED_STATES.includes(index.state);
  $("layer-current").textContent = published ? t("所有层都做完了", "All layers are done")
    : ended ? t("这一期到此结束，没有发布。", "This run ended without publishing.")
    : current.stage
      ? t(`${String(current.layer || "").toUpperCase()} · ${LAYER_NAMES[current.layer] || current.layer} — 现在做：${stageLabel(current.stage)}`,
          `${String(current.layer || "").toUpperCase()} · ${LAYER_NAMES[current.layer] || current.layer} — now: ${stageLabel(current.stage)}`)
      : (index.stages && Object.keys(index.stages).length ? t("所有层都做完了", "All layers are done") : t("还没开始", "Not started yet"));
  $("layer-elapsed").textContent = published || ended || minutes === null ? "" : t(`这一步已进行约 ${minutes} 分钟`, `This step has been running for about ${minutes} min`);
  $("layers").replaceChildren(...layers.map(layer => h("li", { dataset: { state: layer.state || "pending" } },
    h("span", { class: "layer-id", text: String(layer.id || "").toUpperCase() }),
    h("span", { text: LAYER_NAMES[layer.id] || layer.id }),
    h("span", { class: "layer-mark", text: layer.state === "done" ? "✓" : layer.state === "running" ? "●" : "·" }))));
  $("locale-progress").replaceChildren(...locales.map(one => {
    const total = one.sentences || 0;
    const speech = one.speechRows || total;
    return h("div", { class: "row" },
      h("div", { class: "row-head" },
        h("span", { class: "id", text: LOCALE_NAMES[one.locale] || one.locale }),
        h("span", { text: t(`译文 ${one.translated || 0} / ${total} 句`, `${one.translated || 0} of ${total} sentences translated`) }),
        one.audited ? h("span", { class: "flag good", text: t("已审计", "Audited") }) : null),
      h("div", { class: "secondary", text: t(`口播稿 ${one.speechReady ? "✓" : "—"} · 配音 ${one.ttsDone || 0} / ${speech} 句`,
        `spoken script ${one.speechReady ? "✓" : "—"} · voiced ${one.ttsDone || 0} of ${speech} sentences`) }));
  }));
  const eta = index.eta || {};
  const parts = [];
  if (eta.stage && eta.stage.seconds != null) parts.push(t(`本步预计还需约 ${fmtMinutes(eta.stage.seconds)}（${eta.stage.basis || "按实测"}）`,
    `About ${fmtMinutes(eta.stage.seconds)} left in this step (${eta.stage.basis || "measured"})`));
  if (eta.nextGate && eta.nextGate.at) parts.push(t(`下一个审核页约 ${clockOf(eta.nextGate.at)}（${eta.nextGate.basis || "按实测"}）`,
    `Next review page around ${clockOf(eta.nextGate.at)} (${eta.nextGate.basis || "measured"})`));
  else if (eta.nextGate && eta.nextGate.unknown) parts.push(t(`下一步还无法估算：缺 ${eta.nextGate.unknown} 的实测样本`,
    `The next step cannot be estimated yet: no measured sample for ${eta.nextGate.unknown}`));
  $("eta").textContent = parts.join(" · ");
}

function clockOf(iso) {
  const when = iso ? new Date(iso) : null;
  return when && !Number.isNaN(when.getTime())
    ? when.toLocaleTimeString(dateLocale, { hour: "2-digit", minute: "2-digit", hour12: false }) : "—";
}

function fmtMinutes(seconds) {
  const value = Math.max(0, Math.round(seconds || 0));
  return value < 90 ? t(`${value} 秒`, `${value} s`) : t(`${Math.round(value / 60)} 分钟`, `${Math.round(value / 60)} min`);
}

function renderReviews(index) {
  const reviews = (index.reviews || []).filter(gate => (gate.rounds || []).length > 1
    || (gate.rounds || []).some(round => (round.decisions || []).length));
  $("history-note").textContent = reviews.length ? t(`共 ${reviews.length} 个审核门`, count(reviews.length, "review gate")) : "";
  $("reviews").replaceChildren(...reviews.map(gate => {
    const rounds = (gate.rounds || []).map(round => {
      const decisions = round.decisions || [];
      const steps = [];
      if (round.openedAt) steps.push(t(`${fmtWhen(round.openedAt)} 开出`, `opened ${fmtWhen(round.openedAt)}`));
      for (const one of decisions) {
        steps.push(t(`${fmtWhen(one.at)} ${one.verdict === "approved" ? "批准" : "退回"}`,
          `${fmtWhen(one.at)} ${one.verdict === "approved" ? "approved" : "sent back"}`)
          + (one.issueCount ? t(`（${one.issueCount} 句）`, ` (${one.issueCount} sentences)`) : "")
          + (one.reviewer ? ` · ${one.reviewer}` : ""));
      }
      return h("li", { dataset: { state: decisions.some(one => one.verdict === "changes_requested") ? "returned" : decisions.length ? "decided" : "open" } },
        h("span", { class: "round-id", text: t(`第 ${round.revision} 轮`, `Round ${round.revision}`) }),
        h("span", { text: steps.join(" → ") || t("还没提交", "No decision yet") }));
    });
    return h("div", { class: "row" },
      h("div", { class: "row-head" },
        h("span", { class: "id", text: gate.gateId }),
        h("span", { text: [sent(gate, "title"), gate.locale ? (LOCALE_NAMES[gate.locale] || gate.locale) : null].filter(Boolean).join(" · ") }),
        h("span", { class: "flag", text: (gate.current || {}).state || "" })),
      h("ol", { class: "rounds" }, ...rounds));
  }));
}

function renderTimeline(index) {
  const attempts = index.timeline || [];
  $("timeline").replaceChildren(...attempts.map(attempt => h("li", { dataset: { state: attempt.state } },
    h("span", { class: "stage", text: stageLabel(attempt.stage) }),
    attempt.attempt > 1 ? h("span", { class: "flag warn", text: t(`第 ${attempt.attempt} 次`, `attempt ${attempt.attempt}`) }) : null,
    h("span", { class: "times", text: `${clockOf(attempt.startedAt)} → ${attempt.finishedAt ? clockOf(attempt.finishedAt) : t("进行中", "in progress")}`
      + (attempt.seconds != null ? ` · ${fmtMinutes(attempt.seconds)}` : "") }))));
}

const ENDED_STATES = ["published", "rehearsal_complete", "layer1_ready", "tracks_ready"];
const ENDED_TEXT = {
  published: t("这一期已经全部完成。", "This week is finished."),
  rehearsal_complete: t("演练结束，没有发布。", "The rehearsal ended without publishing."),
  layer1_ready: t("Layer 1 已完成；翻译和发布没有自动进行。", "Layer 1 is done; translation and publishing were not automatic."),
  tracks_ready: t("三条音轨已审完；页面还没有发布。", "The three tracks are reviewed; the page has not been published yet."),
};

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
    (open.length ? list(open.map(stepName)) : ENDED_TEXT[index.state] || t("制作还在进行。", "Production is still running."))
      + (index.rehearsal ? t(" 这是演练，提交的决定不算任何人工批准。", " This is a rehearsal: decisions submitted here do not count as human approval.") : ""),
    ...(first ? [h("a", { class: "strip-go", href: pageHref(PAGES[first.kind], first.gateId, index.production),
      text: t("去审核 ›", "Open review ›") })] : []));

  const worker = index.worker || {};
  const finished = ENDED_STATES.includes(index.state);
  const stale = !demo && !finished && worker.lastSeenAt && Date.now() - new Date(worker.lastSeenAt).getTime() > 120000;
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

  renderProgress(index);
  renderReviews(index);
  renderTimeline(index);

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

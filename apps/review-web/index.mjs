// The hub: every step of this week's production that needs a person, and its state.
import { $, h, demo, loadIndex, showFatal, pageHref, fmtWhen, STATE_TEXT, LOCALE_NAMES } from "./gate.mjs";

const PAGES = { decisions: "decisions.html", english: "english.html", speakers: "speakers.html", track: "track.html",
  study: "study.html", publish: "publish.html", confirm: "confirm.html", poster: "poster.html" };

// The four-layer contract, in order, and what each stage of this run is called. Labels only:
// which stage runs next is the driver's decision, and the hub reads it from production.json.
const LAYER_NAMES = { l0: "来源与开工", l1: "英文来源与锚点", l2: "目标语言文字", l3: "音频与同步", l4: "发布" };
const STAGE_LABELS = {
  "source.accept": "接收来源", "source.download": "下载来源", "source.derive": "提取音频", "gate.decisions": "开工确认",
  "l1.prompt": "转写提示词", "l1.transcribe": "英文转写", "l1.whisperx": "词级时间轴", "l1.anchor": "拆分句段",
  "l1.rows": "英文表", "gate.english": "英文表批准", "wait.review": "等英文表结论",
  "l2.start": "建运行目录", "l2.brief": "本篇用词约定", "l2.translate": "三语翻译", "l2.audit": "独立审计",
  "l2.speech": "口播稿与精简", "wait.tracks": "等三条音轨的听审", "l3.verdict": "音轨结论", "handoff": "收尾",
  "l3.tts": "配音", "l3.repair": "改句重配", "l3.finish": "配后处理", "l3.sync": "对齐画面", "gate.track": "整轨听审",
  "l4.config": "页面配置", "l4.preflight": "发布预检", "l4.assets": "页面资产", "l4.fingerprint": "声音指纹",
  "l4.stage1": "第一次部署", "l4.stage2": "第二次部署", "gate.publish": "发布授权", "wait.publish": "等发布授权",
  "poster.design": "海报概念", "poster.artwork": "海报主视觉", "poster.compose": "海报合成", "gate.poster": "海报挑选",
  "wait.poster": "等海报结论", "poster.publish": "上传海报", "wait.confirm": "等发布后确认",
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
  const locales = Array.isArray(progress.locales) ? progress.locales : [];
  const minutes = minutesSince(current.startedAt);
  $("layer-current").textContent = current.stage
    ? `${String(current.layer || "").toUpperCase()} · ${LAYER_NAMES[current.layer] || current.layer} — 现在做：${stageLabel(current.stage)}`
    : (index.stages && Object.keys(index.stages).length ? "所有层都做完了" : "还没开始");
  $("layer-elapsed").textContent = minutes === null ? "" : `这一步已进行约 ${minutes} 分钟`;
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
        h("span", { text: `译文 ${one.translated || 0} / ${total} 句` }),
        one.audited ? h("span", { class: "flag good", text: "已审计" }) : null),
      h("div", { class: "secondary", text: `口播稿 ${one.speechReady ? "✓" : "—"} · 配音 ${one.ttsDone || 0} / ${speech} 句` }));
  }));
}

function ago(iso) {
  const seconds = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (seconds < 90) return `${seconds} 秒前`;
  return seconds < 5400 ? `${Math.round(seconds / 60)} 分钟前` : `${Math.round(seconds / 3600)} 小时前`;
}

function render(index) {
  const episode = index.episode || {};
  $("episode").textContent = [episode.sunday, episode.title, episode.speaker].filter(Boolean).join(" · ");
  const open = index.gates.filter(gate => gate.state === "open");
  const strip = $("label-strip");
  strip.dataset.state = open.length ? "open" : "";
  const label = `${index.rehearsal ? "演练 · " : ""}${demo ? "演示数据" : (open.length ? `有 ${open.length} 步在等你` : "现在没有等你的步骤")}`;
  strip.replaceChildren(h("strong", { text: label }),
    (open.length ? open.map(gate => gate.title).join("、") : "机器在继续做，或这一期已经做完。")
      + (index.rehearsal ? " 这是演练，不产生任何人工批准。" : ""));

  const worker = index.worker || {};
  const stale = !demo && worker.lastSeenAt && Date.now() - new Date(worker.lastSeenAt).getTime() > 120000;
  $("heartbeat").textContent = worker.lastSeenAt ? `最近一次报告：${demo ? fmtWhen(worker.lastSeenAt) : ago(worker.lastSeenAt)}` : "没有收到报告";
  $("now").replaceChildren(
    h("dt", { text: "生产" }), h("dd", { class: "mono", text: index.production }),
    h("dt", { text: "当前阶段" }), h("dd", { text: worker.stage || "—" }),
    h("dt", { text: "进度" }), h("dd", { text: worker.detail || "—" }),
    h("dt", { text: "状态" }), h("dd", { text: stale ? "超过 2 分钟没有报告，生产机可能离线或卡住" : (worker.state || "—") }));

  renderProgress(index);

  $("waiting").textContent = `共 ${index.gates.length} 步`;
  $("gates").replaceChildren(...index.gates.map(gate => {
    const [stateText] = STATE_TEXT[gate.state] || [gate.state];
    const clickable = gate.state !== "pending" && gate.state !== "skipped";
    const title = gate.locale ? `${gate.title} · ${LOCALE_NAMES[gate.locale] || gate.locale}` : gate.title;
    const body = [
      h("span", { class: "gate-title", text: title }),
      h("span", { class: "gate-state", text: stateText }),
      h("span", { class: "gate-summary", text: [gate.summary, gate.openedAt && gate.state === "open" ? `${fmtWhen(gate.openedAt)} 起等你` : null,
        gate.decidedAt ? `${fmtWhen(gate.decidedAt)} 提交` : null].filter(Boolean).join(" · ") }),
    ];
    return h("li", {}, clickable
      ? h("a", { class: "gate-item", dataset: { state: gate.state }, href: pageHref(PAGES[gate.kind], gate.gateId, index.production) }, body)
      : h("div", { class: "gate-item", dataset: { state: gate.state } }, body));
  }));
}

async function refresh() {
  render(await loadIndex());
}

refresh().catch(showFatal);
if (!demo) setInterval(() => refresh().catch(() => {}), 30000);

// l1.speakers: dual-speaker only. Confirm which diarization label is which speaker and
// settle every sentence the word vote could not assign with confidence (share < minShare).
import { $, h, loadGate, showFatal, setupDecision, createDraft, createClipPlayer, playButton, fmtClock, fmtDuration } from "./gate.mjs";

let gate, data, decision, draft;
// mapping and sentences hold only what the reviewer changed; anything else follows the machine's proposal.
const state = { mapping: {}, sentences: {}, heard: [] };
const mappedTo = item => state.mapping[item.label] || item.proposed;
const speakerOf = row => state.sentences[row.id] || row.proposed;
const nameOf = id => (data.speakers.find(s => s.id === id) || { name: id }).name;

function speakerButtons(current, attrs) {
  return h("div", { class: "seg push", role: "group" }, data.speakers.map(speaker => h("button", { type: "button", class: "small",
    "aria-pressed": String(current === speaker.id), disabled: gate.state !== "open", dataset: { ...attrs, speaker: speaker.id }, text: speaker.name })));
}
const choiceFlag = (changed) => h("span", { class: `flag ${changed ? "good" : ""}`, text: changed ? "你改过" : "按机器建议" });

function renderLabels() {
  $("labels").replaceChildren(...data.labels.map(item => h("article", { class: `row${state.mapping[item.label] ? " pass" : ""}` },
    h("div", { class: "row-head" }, h("strong", { class: "mono", text: item.label }),
      h("span", { text: `共 ${fmtDuration(item.seconds)}` }), choiceFlag(Boolean(state.mapping[item.label]))),
    item.samples.map(sample => h("div", { class: "row-tools" }, playButton(sample.audio, "▶", "听样本"),
      h("span", { class: "secondary", lang: "en", text: sample.english }))),
    speakerButtons(mappedTo(item), { label: item.label }))));
}

function renderRows() {
  const changed = data.toCheck.filter(row => state.sentences[row.id]).length;
  $("shown").textContent = `你改了 ${changed} / ${data.toCheck.length} 句`;
  $("rows-lead").textContent = `机器按词投票给每句定讲员；下面 ${data.toCheck.length} 句的一致度低于 ${data.minShare}，多半是短附和或两人同时说话。`;
  $("rows").replaceChildren(...data.toCheck.map(row => h("article", { class: `row${state.sentences[row.id] ? " pass" : " flagged"}`, dataset: { id: row.id } },
    h("div", { class: "row-head" }, h("span", { class: "id", text: row.id }), h("span", { text: fmtClock(row.start) }),
      h("span", { class: "flag warn", text: `一致度 ${row.share.toFixed(2)}` }), choiceFlag(Boolean(state.sentences[row.id]))),
    row.before ? h("p", { class: "secondary", lang: "en", text: `前一句：${row.before}` }) : null,
    h("p", { class: "text", lang: "en", text: row.english }),
    row.after ? h("p", { class: "secondary", lang: "en", text: `后一句：${row.after}` }) : null,
    h("div", { class: "row-tools" }, playButton(row.audio, "▶", "听这一句"), speakerButtons(speakerOf(row), { sentence: row.id })))));
}

function save() { draft.save({ ...state, decision: decision ? decision.state() : null }); }

function collect(verdict) {
  const mapping = Object.fromEntries(data.labels.map(item => [item.label, mappedTo(item)]));
  const sentences = Object.fromEntries(data.toCheck.map(row => [row.id, speakerOf(row)]));
  const changed = data.toCheck.filter(row => state.sentences[row.id] && state.sentences[row.id] !== row.proposed).length;
  const defaulted = data.toCheck.filter(row => !state.sentences[row.id]).length;
  const used = new Set(Object.values(mapping));
  let blocked = null;
  if (used.size < data.labels.length) blocked = "两个标签不能是同一位讲员";
  return {
    blocked, hasIssues: false,
    ready: defaulted ? `没改的 ${defaulted} 句按机器建议` : "",
    payload: { mapping, sentences, heardIds: state.heard,
      approval: { mode: "default_approve_unreviewed", units: data.toCheck.length, changedUnits: changed, defaultedUnits: defaulted,
        defaultedLabels: data.labels.filter(item => !state.mapping[item.label]).map(item => item.label) } },
    client: { bulkAccepted: defaulted, heard: state.heard.length },
    summary: [
      verdict === "approved" ? "确认讲员，之后按这个结果翻译和配音" : "不确认，退回修改",
      ...data.labels.map(item => `${item.label} 是 ${nameOf(mappedTo(item))}${state.mapping[item.label] ? "（你改过）" : "（机器建议）"}`),
      `存疑 ${data.toCheck.length} 句：你改了 ${changed} 句，按机器建议 ${defaulted} 句，听过 ${state.heard.length} 句`,
    ],
  };
}

async function main() {
  gate = await loadGate("speakers");
  data = gate.data;
  draft = createDraft(gate);
  const saved = draft.load();
  if (saved) Object.assign(state, { mapping: saved.mapping || {}, sentences: saved.sentences || {}, heard: saved.heard || [] });
  $("summary").replaceChildren(...data.bySpeaker.flatMap(row => [
    h("dt", { text: nameOf(row.speakerId) }), h("dd", { text: `${row.sentences} 句 · ${fmtDuration(row.seconds)}` })]),
    h("dt", { text: "全篇" }), h("dd", { text: `${data.sentenceCount} 句，其中 ${data.toCheck.length} 句要你确认` }));
  decision = setupDecision(gate, { collect, onChange: () => decision && save() });
  if (saved) decision.restore(saved.decision);
  renderLabels(); renderRows(); decision.refresh();

  createClipPlayer(gate, $("clip"), { onPlayed(button) {
    const row = button.closest(".row[data-id]");
    if (row && !state.heard.includes(row.dataset.id)) { state.heard.push(row.dataset.id); save(); }
  } });
  document.addEventListener("click", event => {
    const button = event.target.closest("button[data-speaker]");
    if (!button) return;
    // Picking the machine's own proposal again is the same as not touching it.
    if (button.dataset.label) {
      const item = data.labels.find(x => x.label === button.dataset.label);
      if (button.dataset.speaker === item.proposed) delete state.mapping[item.label]; else state.mapping[item.label] = button.dataset.speaker;
      renderLabels();
    } else {
      const row = data.toCheck.find(x => x.id === button.dataset.sentence);
      if (button.dataset.speaker === row.proposed) delete state.sentences[row.id]; else state.sentences[row.id] = button.dataset.speaker;
      renderRows();
    }
    decision.refresh();
  });
}

main().catch(showFatal);

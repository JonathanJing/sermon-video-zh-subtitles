// l1.speakers: dual-speaker only. Confirm which diarization label is which speaker and
// settle every sentence the word vote could not assign with confidence (share < minShare).
import { $, h, t, count, loadGate, showFatal, setupDecision, createDraft, createClipPlayer, playButton, fmtClock, fmtDuration } from "./gate.mjs";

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
const choiceFlag = (changed) => h("span", { class: `flag ${changed ? "good" : ""}`, text: changed ? t("你改过", "Changed") : t("按机器建议", "Machine suggestion") });

function renderLabels() {
  $("labels").replaceChildren(...data.labels.map(item => h("article", { class: `row${state.mapping[item.label] ? " pass" : ""}` },
    h("div", { class: "row-head" }, h("strong", { class: "mono", text: item.label }),
      h("span", { text: t(`共 ${fmtDuration(item.seconds)}`, `${fmtDuration(item.seconds)} in total`) }), choiceFlag(Boolean(state.mapping[item.label]))),
    item.samples.map(sample => h("div", { class: "row-tools" }, playButton(sample.audio, "▶", t("听样本", "Hear a sample")),
      h("span", { class: "secondary", lang: "en", text: sample.english }))),
    speakerButtons(mappedTo(item), { label: item.label }))));
}

function renderRows() {
  const changed = data.toCheck.filter(row => state.sentences[row.id]).length;
  $("shown").textContent = t(`改了 ${changed} / ${data.toCheck.length} 句`, `${changed} of ${data.toCheck.length} changed`);
  $("rows-lead").textContent = t(`机器根据每个词的归属来判断一句话是谁说的；下面 ${data.toCheck.length} 句的一致度低于 ${data.minShare}，多半是简短的附和，或两人同时说话。`,
    `The machine decides who said a sentence from who each word belongs to. The ${count(data.toCheck.length, "sentence")} below scored under ${data.minShare} agreement — mostly short interjections, or both people talking at once.`);
  $("rows").replaceChildren(...data.toCheck.map(row => h("article", { class: `row${state.sentences[row.id] ? " pass" : " flagged"}`, dataset: { id: row.id } },
    h("div", { class: "row-head" }, h("span", { class: "id", text: row.id }), h("span", { text: fmtClock(row.start) }),
      h("span", { class: "flag warn", text: t(`一致度 ${row.share.toFixed(2)}`, `Agreement ${row.share.toFixed(2)}`) }), choiceFlag(Boolean(state.sentences[row.id]))),
    row.before ? h("p", { class: "secondary", lang: "en", text: t(`前一句：${row.before}`, `Before: ${row.before}`) }) : null,
    h("p", { class: "text", lang: "en", text: row.english }),
    row.after ? h("p", { class: "secondary", lang: "en", text: t(`后一句：${row.after}`, `After: ${row.after}`) }) : null,
    h("div", { class: "row-tools" }, playButton(row.audio, "▶", t("听这一句", "Hear this sentence")), speakerButtons(speakerOf(row), { sentence: row.id })))));
}

function save() { draft.save({ ...state, decision: decision ? decision.state() : null }); }

function collect(verdict) {
  const mapping = Object.fromEntries(data.labels.map(item => [item.label, mappedTo(item)]));
  const sentences = Object.fromEntries(data.toCheck.map(row => [row.id, speakerOf(row)]));
  const changed = data.toCheck.filter(row => state.sentences[row.id] && state.sentences[row.id] !== row.proposed).length;
  const defaulted = data.toCheck.filter(row => !state.sentences[row.id]).length;
  const used = new Set(Object.values(mapping));
  let blocked = null;
  if (used.size < data.labels.length) blocked = t("两个标签不能是同一位讲员，请检查上面的对应关系", "Two labels can't be the same speaker — please check the matching above");
  return {
    blocked, hasIssues: false,
    ready: defaulted ? t(`没改的 ${defaulted} 句会按机器的建议通过`, `${count(defaulted, "unchanged sentence")} will follow the machine's suggestion`) : "",
    payload: { mapping, sentences, heardIds: state.heard,
      approval: { mode: "default_approve_unreviewed", units: data.toCheck.length, changedUnits: changed, defaultedUnits: defaulted,
        defaultedLabels: data.labels.filter(item => !state.mapping[item.label]).map(item => item.label) } },
    client: { bulkAccepted: defaulted, heard: state.heard.length },
    summary: [
      verdict === "approved" ? t("确认讲员，之后按这个结果翻译和配音", "Confirm the speakers; translation and dubbing follow this result")
        : t("不确认，退回修改", "Not confirmed — sent back for changes"),
      ...data.labels.map(item => t(`${item.label} 是 ${nameOf(mappedTo(item))}${state.mapping[item.label] ? "（你改过）" : "（机器建议）"}`,
        `${item.label} is ${nameOf(mappedTo(item))} (${state.mapping[item.label] ? "changed by you" : "machine suggestion"})`)),
      t(`不确定的 ${data.toCheck.length} 句：改了 ${changed} 句，按机器建议 ${defaulted} 句，听过 ${state.heard.length} 句`,
        `${count(data.toCheck.length, "unsure sentence")}: ${changed} changed, ${defaulted} left on the machine's suggestion, ${state.heard.length} heard`),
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
    h("dt", { text: nameOf(row.speakerId) }), h("dd", { text: t(`${row.sentences} 句 · ${fmtDuration(row.seconds)}`, `${count(row.sentences, "sentence")} · ${fmtDuration(row.seconds)}`) })]),
    h("dt", { text: t("全篇", "Whole recording") }), h("dd", { text: t(`共 ${data.sentenceCount} 句，其中 ${data.toCheck.length} 句需要确认`,
      `${count(data.sentenceCount, "sentence")}, ${data.toCheck.length} of them to check`) }));
  decision = setupDecision(gate, { collect, draft, onChange: () => decision && save() });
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

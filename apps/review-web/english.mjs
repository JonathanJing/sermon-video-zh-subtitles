// l1.english-review: approve the English sentence table (Layer 1) before translation starts.
import { $, h, t, list, count, sent, loadGate, showFatal, setupDecision, createDraft, createClipPlayer, playButton, fmtClock, fmtDuration, mediaUrl } from "./gate.mjs";

// "reviewer" marks a sentence a person edited on the previous version: possibly another reviewer, so it is not called "yours".
const FLAGS = { reviewer: [t("上一版人工改过", "Edited in the last review"), "good"], edited: [t("机器改过", "Machine-edited"), "warn"],
  disagree: [t("两遍不一致", "Passes disagree"), "warn"], boundary: [t("边界可疑", "Boundary uncertain"), "warn"],
  moved: [t("重对齐后边界移动", "Edge moved on re-alignment"), "warn"],
  number: [t("数字／经文", "Numbers / Scripture"), ""], long: [t("超过 12 秒", "Over 12 s"), ""],
  scripture: [t("读经", "Scripture"), "warn"] };
const seconds = value => `${value > 0 ? "+" : ""}${value.toFixed(2)}`;
const KINDS = { direct_quote: t("直接读经", "Direct reading"), partial_quote: t("片段引用", "Partial quote") };
const VERSIONS = t("中文用和合本，韩语用개역개정，西班牙语用 RVR60", "CUV for Chinese, 개역개정 (NKRV) for Korean, RVR60 for Spanish");
const state = { replace: {}, merge: new Set(), drop: new Set(), heard: new Set(), scripture: {}, filter: "all", query: "", editing: null };
let gate, rows, decision, draft, spans = [];

const answerName = value => (value === "confirmed" ? t("确认是读经", "It is a reading") : t("按原话处理", "Translate as spoken"));
const spanOf = row => row.scripture ? spans.find(span => span.spanId === row.scripture) : null;

// The first row of a scripture reading carries the reading: its reference, the verses per sentence and the answer.
function spanPanel(span) {
  const answer = state.scripture[span.spanId];
  const open = gate.state === "open";
  const button = (value, label) => h("button", { type: "button", class: "small", "data-act": `scripture-${value}`,
    "aria-pressed": String(answer === value), disabled: !open, text: label });
  const verses = span.verses.map(verse => t(`第 ${verse.verse} 节：${list(verse.sourceUnitIds)}${verse.wholeVerse ? "" : "（没有念完整）"}`,
    `v. ${verse.verse}: ${list(verse.sourceUnitIds)}${verse.wholeVerse ? "" : " (not read in full)"}`));
  return h("div", { class: "scripture-span", dataset: { span: span.spanId } },
    h("p", { class: "scripture-title" }, h("span", { class: "flag warn", text: KINDS[span.kind] || span.kind }), ` ${span.displayRef}`),
    h("p", { class: "secondary", text: verses.join(t("；", "; ")) }),
    span.reasons.length ? h("p", { class: "secondary", text: t(`请留意：${list(span.reasons)}`, `Please check: ${list(sent(span, "reasons"))}`) }) : null,
    span.kind === "direct_quote"
      ? h("p", { class: "secondary", text: span.recutNeeded
        ? t(`确认后，英文表会按经节重新切分（英文文字不变），并需要再批准一次；译文会逐节换成既有译本：${VERSIONS}。`,
          `Once confirmed, the transcript is re-split verse by verse (the English words stay the same) and needs approving once more. The translations then use published Bible versions verse by verse: ${VERSIONS}.`)
        : t(`确认后，译文会逐节换成既有译本：${VERSIONS}。`, `Once confirmed, the translations use published Bible versions verse by verse: ${VERSIONS}.`) })
      : h("p", { class: "secondary", text: t("没念完整的节只替换对得上整节的句子；没有完整句子的部分保留讲员原话，不会补成整节。",
        "A verse that was not read in full replaces only the sentences that match a whole verse; a part with no complete sentence keeps the speaker's words and is not filled in with the whole verse.") }),
    span.carried ? h("p", { class: "secondary", text: t(`上一版的结论：${answerName(span.carried)}`, `Decision on the previous version: ${answerName(span.carried)}`) }) : null,
    h("div", { class: "row-tools" }, button("confirmed", answerName("confirmed")), button("as_spoken", answerName("as_spoken"))));
}

const textOf = row => state.replace[row.id] ?? row.english;
const touched = row => row.id in state.replace || state.merge.has(row.id) || state.drop.has(row.id);

function matches(row) {
  const f = state.filter;
  if (f === "flagged" && !row.flags.length) return false;
  if (f === "mine" && !touched(row)) return false;
  if (f === "unheard" && !(row.flags.length && !state.heard.has(row.id))) return false;
  if (FLAGS[f] && !row.flags.includes(f)) return false;
  const q = state.query.trim().toLowerCase();
  return !q || row.id.toLowerCase().includes(q) || textOf(row).toLowerCase().includes(q);
}

function rowElement(row) {
  const index = rows.indexOf(row);
  const dropped = state.drop.has(row.id), merged = state.merge.has(row.id), mine = row.id in state.replace;
  const editing = state.editing === row.id && gate.state === "open";
  const flags = row.flags.map(f => h("span", { class: `flag ${FLAGS[f][1]}`, text: FLAGS[f][0] }));
  if (mine) flags.push(h("span", { class: "flag good", text: t("你改过", "Edited") }));
  if (merged) flags.push(h("span", { class: "flag good", text: t("并入上一句", "Merged into previous") }));
  if (dropped) flags.push(h("span", { class: "flag bad", text: t("删除", "Deleted") }));
  if (state.heard.has(row.id)) flags.push(h("span", { class: "flag", text: t("已听", "Heard") }));
  const act = (name, label, pressed) => h("button", { type: "button", class: "small", "data-act": name,
    "aria-pressed": pressed === undefined ? null : String(pressed), disabled: gate.state !== "open", text: label });
  return h("article", { class: `row${row.flags.length ? " flagged" : ""}${dropped ? " dropped" : ""}`, id: `row-${row.id}`, dataset: { id: row.id } },
    spanOf(row) && spanOf(row).sourceUnitIds[0] === row.id ? spanPanel(spanOf(row)) : null,
    h("div", { class: "row-head" },
      h("span", { class: "id", text: row.id }),
      h("span", { text: t(`${fmtClock(row.start)} · ${row.seconds.toFixed(1)} 秒`, `${fmtClock(row.start)} · ${row.seconds.toFixed(1)} s`) }), ...flags),
    editing ? h("textarea", { class: "edit", lang: "en", "aria-label": t(`${row.id} 的英文`, `English text of ${row.id}`), text: textOf(row) })
      : h("p", { class: "text", lang: "en", text: textOf(row) }),
    mine ? h("p", { class: "before", lang: "en", text: row.english }) : (row.before ? h("p", { class: "before", lang: "en", text: row.before }) : null),
    row.secondPass ? h("p", { class: "secondary", lang: "en", text: t(`第二遍转写：${row.secondPass}`, `Second pass: ${row.secondPass}`) }) : null,
    row.boundary ? h("p", { class: "secondary", text: t(`边界提示：${list(row.boundary)}；听一下句首句尾有没有切掉或多出字`,
      `Boundary hint: ${list(sent(row, "boundary"))}; listen for a clipped or extra word at the start or end`) }) : null,
    row.moved ? h("p", { class: "secondary", text: t(`改字后重新对齐：句首 ${seconds(row.moved.startShiftSeconds)} 秒、句尾 ${seconds(row.moved.endShiftSeconds)} 秒，请再听一下这句的边界`,
      `Aligned again after the edit: start ${seconds(row.moved.startShiftSeconds)} s, end ${seconds(row.moved.endShiftSeconds)} s; please listen to this sentence's edges again`) }) : null,
    h("div", { class: "row-tools" },
      playButton(row.audio, "▶", t("听这一句的原声", "Hear the original audio for this sentence")),
      editing ? [act("save", t("保存", "Save")), act("cancel", t("取消", "Cancel"))] : act("edit", t("改字", "Edit text")),
      row.secondPass && !editing ? act("use-second", t("采用第二遍", "Use second pass")) : null,
      index > 0 ? act("merge", t("并入上一句", "Merge into previous"), merged) : null,
      act("drop", t("删除", "Delete"), dropped),
      touched(row) ? act("reset", t("还原", "Undo")) : null));
}

function refreshRow(id) {
  const row = rows.find(r => r.id === id), old = $(`row-${id}`);
  if (row && old) old.replaceWith(rowElement(row));
}

function render() {
  const shown = rows.filter(matches);
  $("rows").replaceChildren(...shown.map(rowElement));
  $("shown").textContent = t(`显示 ${shown.length} / ${rows.length} 句`, `Showing ${shown.length} of ${rows.length}`);
}

function save() {
  draft.save({ replace: state.replace, merge: [...state.merge], drop: [...state.drop], heard: [...state.heard], scripture: state.scripture, decision: decision.state() });
}

function onRowAction(event) {
  const button = event.target.closest("button[data-act]");
  if (!button) return;
  const id = button.closest(".row").dataset.id, row = rows.find(r => r.id === id);
  const action = button.dataset.act;
  if (action === "edit") state.editing = id;
  else if (action === "cancel") state.editing = null;
  else if (action === "save") {
    const text = button.closest(".row").querySelector("textarea").value.replace(/\s+/g, " ").trim();
    if (text && text !== row.english) state.replace[id] = text; else delete state.replace[id];
    state.editing = null;
  } else if (action === "use-second") state.replace[id] = row.secondPass;
  else if (action === "merge") { state.merge.has(id) ? state.merge.delete(id) : state.merge.add(id); state.drop.delete(id); }
  else if (action === "drop") { state.drop.has(id) ? state.drop.delete(id) : state.drop.add(id); state.merge.delete(id); }
  else if (action === "reset") { delete state.replace[id]; state.merge.delete(id); state.drop.delete(id); }
  else if (action === "scripture-confirmed" || action === "scripture-as_spoken") {
    const value = action.slice("scripture-".length);
    state.scripture[row.scripture] === value ? delete state.scripture[row.scripture] : (state.scripture[row.scripture] = value);
  }
  refreshRow(id);
  if (action === "edit") $(`row-${id}`).querySelector("textarea").focus();
  save();
  decision.refresh();
}

function collect(verdict) {
  const order = rows.map(r => r.id);
  const merges = [...state.merge].sort((a, b) => order.indexOf(a) - order.indexOf(b));
  const drops = [...state.drop].sort((a, b) => order.indexOf(a) - order.indexOf(b));
  const replaced = Object.keys(state.replace).filter(id => !state.drop.has(id));
  const kept = rows.length - drops.length - merges.length;
  const flagged = rows.filter(r => r.flags.length);
  const unheard = flagged.filter(r => !state.heard.has(r.id)).length;
  let blocked = null;
  if (state.editing) blocked = t(`${state.editing} 还在编辑，请先保存或取消`, `${state.editing} is still being edited. Please save or cancel first`);
  else if (merges.some(id => state.drop.has(order[order.indexOf(id) - 1]))) blocked = t("有一句要并入上一句，但那一句已标为删除，请调整其中一处",
    "A sentence is set to merge into one that is marked for deletion. Please change one of the two");
  else if (kept < 1) blocked = t("不能把所有句子都删掉", "The transcript can't have every sentence deleted");
  const undecided = spans.filter(span => span.status === "pending" && !state.scripture[span.spanId]);
  if (!blocked && verdict === "approved" && undecided.length) blocked = t(`还有 ${undecided.length} 段读经需要选择处理方式：${list(undecided.map(span => span.displayRef))}`,
    `${count(undecided.length, "Scripture reading")} still need${undecided.length === 1 ? "s" : ""} a decision: ${list(undecided.map(span => span.displayRef))}`);
  const confirmed = spans.filter(span => state.scripture[span.spanId] === "confirmed");
  const recut = confirmed.some(span => span.kind === "direct_quote" && span.recutNeeded)
    || (confirmed.length > 0 && merges.length + drops.length > 0);
  const window = gate.data.summary.window;
  const looked = new Set([...state.heard, ...replaced, ...merges, ...drops]);
  const affirms = Array.from(document.querySelectorAll("#affirms [data-affirm]"), item => item.dataset.affirm);
  // Approving is one action: it confirms every item listed on the page. Sentences the reviewer
  // did not hear or edit are approved by default, and the decision says how many those are.
  const scope = { mode: "default_approve_unreviewed", units: rows.length, heardUnits: state.heard.size,
    editedUnits: replaced.length + merges.length + drops.length, lookedAtUnits: looked.size,
    flaggedUnits: flagged.length, flaggedUnheard: unheard };
  return {
    blocked,
    hasIssues: replaced.length + merges.length + drops.length > 0,
    checks: Object.fromEntries(affirms.map(name => [name, verdict === "approved"])),
    payload: { edits: { replace: Object.fromEntries(replaced.map(id => [id, state.replace[id]])), mergeWithPrevious: merges, drop: drops },
      heardUnitIds: order.filter(id => state.heard.has(id)), approval: scope,
      ...(gate.data.scripture ? { scripture: { scriptureJsonSha256: gate.data.scripture.scriptureJsonSha256, spans: { ...state.scripture } } } : {}) },
    client: { heardUnits: state.heard.size, flaggedUnits: flagged.length, flaggedUnheard: unheard },
    summary: [
      verdict === "approved" ? t(`批准英文表：修改后共 ${kept} 句`, `Approve the English transcript: ${count(kept, "sentence")} after edits`)
        : t("不批准，退回修改", "Not approved — sent back for changes"),
      t(`你的修改：改字 ${replaced.length} 句，并入上一句 ${merges.length} 句，删除 ${drops.length} 句`,
        `Your edits: ${replaced.length} reworded, ${merges.length} merged into the previous sentence, ${drops.length} deleted`),
      verdict === "approved"
        ? t(`你听过或改过 ${looked.size} 句；其余 ${rows.length - looked.size} 句没有逐句看，按默认通过`,
          `You heard or edited ${looked.size}; the other ${rows.length - looked.size} were not checked one by one and pass by default`)
        : t(`原声已听 ${state.heard.size} 句；有标记的 ${flagged.length} 句里还有 ${unheard} 句没听`,
          `Heard ${state.heard.size}; ${unheard} of the ${flagged.length} flagged sentences not heard yet`),
      verdict === "approved" ? t("批准即确认：来源正确、文字完整、声音和文字对得上、断句合理、范围正确",
          "Approving confirms: the source is right, the text is complete, audio and text line up, sentence breaks make sense, and the range is right")
        : t(`范围：${fmtClock(window.start)}–${fmtClock(window.end)}`, `Range: ${fmtClock(window.start)}–${fmtClock(window.end)}`),
      spans.length ? t(`读经：确认 ${confirmed.length} 段，按原话 ${spans.length - confirmed.length} 段（没选的按原话）`,
        `Scripture readings: ${confirmed.length} confirmed, ${spans.length - confirmed.length} translated as spoken (unanswered ones count as spoken)`) : null,
      verdict === "approved" && recut ? t("确认的读经会先按经节重新切分英文表，之后需要再批准一次；这一次还不会开始翻译",
          "Confirmed readings are re-split verse by verse first, and the transcript then needs approving once more. Translation does not start yet")
        : verdict === "approved" ? t("批准后开始各语言的翻译", "Translation into each language starts after approval")
          : t("退回期间不会开始翻译", "Translation does not start while changes are pending"),
    ].filter(Boolean),
  };
}

async function main() {
  gate = await loadGate("english");
  rows = gate.data.rows;
  spans = (gate.data.scripture && gate.data.scripture.spans) || [];
  draft = createDraft(gate);
  const summary = gate.data.summary, flaggedAs = name => rows.filter(r => r.flags.includes(name)).length;
  if (gate.data.video && $("source-video")) { $("source-video").src = mediaUrl(gate, gate.data.video); $("source-video").hidden = false; }
  $("facts").replaceChildren(
    h("dt", { text: t("来源文件", "Source file") }), h("dd", { text: summary.fileName || "—" }),
    h("dt", { text: t("时长", "Length") }), h("dd", { text: fmtDuration(summary.durationSeconds) }),
    h("dt", { text: t("句子", "Sentences") }), h("dd", { text: t(`共 ${rows.length} 句，覆盖 ${fmtClock(rows[0].start)}–${fmtClock(rows[rows.length - 1].end)}`,
      `${count(rows.length, "sentence")}, covering ${fmtClock(rows[0].start)}–${fmtClock(rows[rows.length - 1].end)}`) }),
    h("dt", { text: t("转写", "Transcription") }), h("dd", { text: sent(summary, "transcription") || "—" }),
    h("dt", { text: t("建议重点看", "Worth a close look") }), h("dd", { text: t(
      `机器改过 ${flaggedAs("edited")} 句 · 两遍不一致 ${flaggedAs("disagree")} 句 · 边界可疑 ${flaggedAs("boundary")} 句 · 重对齐后边界移动 ${flaggedAs("moved")} 句 · 数字／经文 ${flaggedAs("number")} 句 · 超过 12 秒 ${flaggedAs("long")} 句`,
      `${flaggedAs("edited")} machine-edited · ${flaggedAs("disagree")} where passes disagree · ${flaggedAs("boundary")} with an uncertain boundary · ${flaggedAs("moved")} whose edge moved on re-alignment · ${flaggedAs("number")} with numbers or Scripture · ${flaggedAs("long")} over 12 s`) }),
    ...(spans.length ? [h("dt", { text: t("读经", "Scripture readings") }), h("dd", { text: spans.map(span => `${KINDS[span.kind] || span.kind} ${span.displayRef}`).join(t("；", "; ")) })] : []));
  $("window-text").textContent = t(`登记的范围是 ${fmtClock(summary.window.start)}–${fmtClock(summary.window.end)}；范围之外的开头和结尾不翻译、不配音。`,
    `The registered range is ${fmtClock(summary.window.start)}–${fmtClock(summary.window.end)}; anything before or after it is not translated or dubbed.`);

  const saved = draft.load();
  if (saved) {
    state.replace = saved.replace || {};
    state.merge = new Set(saved.merge || []);
    state.drop = new Set(saved.drop || []);
    state.heard = new Set(saved.heard || []);
    state.scripture = saved.scripture || {};
  }
  for (const span of spans) if (span.carried && !(span.spanId in state.scripture)) state.scripture[span.spanId] = span.carried;
  decision = setupDecision(gate, { collect, draft, onChange: () => draft && decision && save() });
  if (saved) decision.restore(saved.decision);
  render();

  createClipPlayer(gate, $("clip"), { onPlayed(button) {
    const id = button.closest(".row").dataset.id;
    if (!state.heard.has(id)) { state.heard.add(id); refreshRow(id); save(); }
  } });
  $("rows").addEventListener("click", onRowAction);
  $("filters").addEventListener("click", event => {
    const button = event.target.closest("button[data-filter]");
    if (!button) return;
    state.filter = button.dataset.filter;
    for (const other of $("filters").querySelectorAll("button")) other.setAttribute("aria-pressed", String(other === button));
    render();
  });
  $("search").addEventListener("input", event => { state.query = event.target.value; render(); });
}

main().catch(showFatal);

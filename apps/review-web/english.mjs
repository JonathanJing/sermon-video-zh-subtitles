// l1.english-review: approve the English sentence table (Layer 1) before translation starts.
import { $, h, loadGate, showFatal, setupDecision, createDraft, createClipPlayer, playButton, fmtClock, fmtDuration } from "./gate.mjs";

const FLAGS = { reviewer: ["你上一版改的", "good"], edited: ["机器改过字", "warn"], disagree: ["两遍不一致", "warn"], number: ["含数字或经文", ""], long: ["超过 12 秒", ""], scripture: ["读经", "warn"] };
const KINDS = { direct_quote: "直接读经", partial_quote: "片段引用" };
const state = { replace: {}, merge: new Set(), drop: new Set(), heard: new Set(), scripture: {}, filter: "all", query: "", editing: null };
let gate, rows, decision, draft, spans = [];

const spanOf = row => row.scripture ? spans.find(span => span.spanId === row.scripture) : null;

// The first row of a scripture reading carries the reading: its reference, the verses per sentence and the answer.
function spanPanel(span) {
  const answer = state.scripture[span.spanId];
  const open = gate.state === "open";
  const button = (value, label) => h("button", { type: "button", class: "small", "data-act": `scripture-${value}`,
    "aria-pressed": String(answer === value), disabled: !open, text: label });
  const verses = span.verses.map(verse => `第 ${verse.verse} 节：${verse.sourceUnitIds.join("、")}${verse.wholeVerse ? "" : "（没念完整）"}`);
  return h("div", { class: "scripture-span", dataset: { span: span.spanId } },
    h("p", { class: "scripture-title" }, h("span", { class: "flag warn", text: KINDS[span.kind] || span.kind }), ` ${span.displayRef}`),
    h("p", { class: "secondary", text: verses.join("；") }),
    span.reasons.length ? h("p", { class: "secondary", text: `要看：${span.reasons.join("、")}` }) : null,
    span.kind === "direct_quote"
      ? h("p", { class: "secondary", text: span.recutNeeded ? "确认后英文表会按节重切（英文字不变），再请你批准一次；中文用和合本、韩语用개역개정、西语用 RVR60 逐节替换。"
        : "确认后中文用和合本、韩语用개역개정、西语用 RVR60 逐节替换。" })
      : h("p", { class: "secondary", text: "片段引用按讲员原话翻译，不替换经文。" }),
    span.carried ? h("p", { class: "secondary", text: `上一版你的结论：${span.carried === "confirmed" ? "确认是读经" : "按原话处理"}` }) : null,
    h("div", { class: "row-tools" }, button("confirmed", "确认是读经"), button("as_spoken", "按原话处理")));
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
  if (mine) flags.push(h("span", { class: "flag good", text: "你改过" }));
  if (merged) flags.push(h("span", { class: "flag good", text: "并入上一句" }));
  if (dropped) flags.push(h("span", { class: "flag bad", text: "删除" }));
  if (state.heard.has(row.id)) flags.push(h("span", { class: "flag", text: "已听" }));
  const act = (name, label, pressed) => h("button", { type: "button", class: "small", "data-act": name,
    "aria-pressed": pressed === undefined ? null : String(pressed), disabled: gate.state !== "open", text: label });
  return h("article", { class: `row${row.flags.length ? " flagged" : ""}${dropped ? " dropped" : ""}`, id: `row-${row.id}`, dataset: { id: row.id } },
    spanOf(row) && spanOf(row).sourceUnitIds[0] === row.id ? spanPanel(spanOf(row)) : null,
    h("div", { class: "row-head" },
      h("span", { class: "id", text: row.id }),
      h("span", { text: `${fmtClock(row.start)} · ${row.seconds.toFixed(1)} 秒` }), ...flags),
    editing ? h("textarea", { class: "edit", lang: "en", "aria-label": `${row.id} 的英文`, text: textOf(row) })
      : h("p", { class: "text", lang: "en", text: textOf(row) }),
    mine ? h("p", { class: "before", lang: "en", text: row.english }) : (row.before ? h("p", { class: "before", lang: "en", text: row.before }) : null),
    row.secondPass ? h("p", { class: "secondary", lang: "en", text: `第二遍转写：${row.secondPass}` }) : null,
    h("div", { class: "row-tools" },
      playButton(row.audio, "▶", "听这一句的原声"),
      editing ? [act("save", "保存"), act("cancel", "取消")] : act("edit", "改字"),
      row.secondPass && !editing ? act("use-second", "采用第二遍") : null,
      index > 0 ? act("merge", "并入上一句", merged) : null,
      act("drop", "删除", dropped),
      touched(row) ? act("reset", "还原") : null));
}

function refreshRow(id) {
  const row = rows.find(r => r.id === id), old = $(`row-${id}`);
  if (row && old) old.replaceWith(rowElement(row));
}

function render() {
  const list = rows.filter(matches);
  $("rows").replaceChildren(...list.map(rowElement));
  $("shown").textContent = `显示 ${list.length} / ${rows.length} 句`;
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
  if (state.editing) blocked = `${state.editing} 还在改字，先保存或取消`;
  else if (merges.some(id => state.drop.has(order[order.indexOf(id) - 1]))) blocked = "有一句要并入的上一句已标为删除";
  else if (kept < 1) blocked = "句表不能全部删除";
  const undecided = spans.filter(span => span.status === "pending" && !state.scripture[span.spanId]);
  if (!blocked && verdict === "approved" && undecided.length) blocked = `还有 ${undecided.length} 段读经没有结论：${undecided.map(span => span.displayRef).join("、")}`;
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
      verdict === "approved" ? `批准英文表：改完后共 ${kept} 句` : "不批准，退回修改",
      `你的修改：改字 ${replaced.length} 句，并入上一句 ${merges.length} 句，删除 ${drops.length} 句`,
      verdict === "approved"
        ? `你听过或改过 ${looked.size} 句；其余 ${rows.length - looked.size} 句没有逐句看，按默认通过`
        : `原声已听 ${state.heard.size} 句；有标记的 ${flagged.length} 句里还有 ${unheard} 句没听`,
      verdict === "approved" ? "批准即确认：来源正确、文字完整、声音和文字对得上、断句合理、窗口正确" : `窗口：${fmtClock(window.start)}–${fmtClock(window.end)}`,
      spans.length ? `读经：确认 ${confirmed.length} 段，按原话 ${spans.length - confirmed.length} 段（没选的按原话）` : null,
      verdict === "approved" && recut ? "确认的读经先按节重切英文表，再请你批准一次；这一次还不开始翻译"
        : verdict === "approved" ? "批准后开始三种语言的翻译" : "退回后不会开始翻译",
    ].filter(Boolean),
  };
}

async function main() {
  gate = await loadGate("english");
  rows = gate.data.rows;
  spans = (gate.data.scripture && gate.data.scripture.spans) || [];
  draft = createDraft(gate);
  const summary = gate.data.summary, count = name => rows.filter(r => r.flags.includes(name)).length;
  $("facts").replaceChildren(
    h("dt", { text: "来源文件" }), h("dd", { text: summary.fileName || "—" }),
    h("dt", { text: "媒体时长" }), h("dd", { text: fmtDuration(summary.durationSeconds) }),
    h("dt", { text: "句表" }), h("dd", { text: `${rows.length} 句，覆盖 ${fmtClock(rows[0].start)}–${fmtClock(rows[rows.length - 1].end)}` }),
    h("dt", { text: "转写（怎么来的）" }), h("dd", { text: summary.transcription || "—" }),
    h("dt", { text: "要重点看（机器提示，不一定有问题）" }), h("dd", { text: `机器替你改过 ${count("edited")} 句 · 两次转写不一样 ${count("disagree")} 句 · 含数字或经文 ${count("number")} 句 · 单句超过 12 秒 ${count("long")} 句` }),
    ...(spans.length ? [h("dt", { text: "读经" }), h("dd", { text: spans.map(span => `${KINDS[span.kind] || span.kind} ${span.displayRef}`).join("；") })] : []));
  $("window-text").textContent = `按整段媒体 ${fmtClock(summary.window.start)}–${fmtClock(summary.window.end)} 登记；句表之外的开头结尾不翻译、不配音。`;

  const saved = draft.load();
  if (saved) {
    state.replace = saved.replace || {};
    state.merge = new Set(saved.merge || []);
    state.drop = new Set(saved.drop || []);
    state.heard = new Set(saved.heard || []);
    state.scripture = saved.scripture || {};
  }
  for (const span of spans) if (span.carried && !(span.spanId in state.scripture)) state.scripture[span.spanId] = span.carried;
  decision = setupDecision(gate, { collect, onChange: () => draft && decision && save() });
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

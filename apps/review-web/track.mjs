// l3.review.<locale>: listen to one language's merged track and review its translation.
// The page measures what was actually played; the receipt's review mode comes from that.
import { $, h, t, list, count, sent, demo, loadGate, showFatal, setupDecision, createDraft, createClipPlayer, playButton, mediaUrl, fmtClock, fmtDuration, short, LOCALE_NAMES } from "./gate.mjs";
import { createCoverage, reviewMode } from "./coverage.mjs";

// The request a sentence was fixed for may have come from another reviewer, so the flags do not say "your request".
const FLAGS = { fixed: [t("已按要求修改", "Fixed as requested"), "good"], rerendered: [t("重新配音", "Re-dubbed"), "warn"], unclear: [t("要求没看懂", "Request unclear"), "bad"],
  revised: [t("复核改过", "Revised in review"), "warn"], condensed: [t("精简过", "Condensed"), "warn"], lag: [t("落后", "Lagging"), "warn"],
  speaker: [t("讲员存疑", "Speaker unsure"), "warn"], speed: [t("加速过", "Sped up"), ""], note: [t("有备注", "Has a note"), ""] };
const CHANGED = ["fixed", "rerendered", "unclear"];   // what the last request for changes did to a sentence
const TAGS = { translation: t("译文", "Translation"), reading: t("读音", "Pronunciation"), facts: t("数字／人名／经文", "Numbers / names / Scripture"),
  audio: t("音质", "Audio quality"), sync: t("不同步", "Out of sync"), other: t("其他", "Other") };
const subset = which => (which === "changed" ? t("这次改的", "changed") : t("有标记的", "flagged"));
const state = { marks: {}, clipHeard: new Set(), filter: "all", query: "", follow: true, declared: false, position: 0 };
let gate, data, rows, decision, draft, coverage, current = null, lastSave = 0;

const mark = id => state.marks[id] || (state.marks[id] = { verdict: null, tags: [], note: "" });
// Only problems are marked. A sentence without a mark passes by default when the track is approved.
const verdictOf = id => ((state.marks[id] || {}).verdict === "issue" ? "issue" : null);
const heard = row => state.clipHeard.has(row.id) || coverage.covers(row.start, row.start + row.dur);

// What the earlier request said: its words, else the kinds of problem that were ticked.
const asked = fix => fix.asked || list(fix.tags.map(tag => TAGS[tag] || tag)) || t("（没有写说明）", "(no explanation given)");

function matches(row) {
  const f = state.filter;
  if (f === "flagged" && !row.flags.length) return false;
  if (f === "unheard" && !(row.flags.length && !heard(row))) return false;
  if (f === "issue" && verdictOf(row.id) !== "issue") return false;
  if ((f === "condensed" || f === "lag") && !row.flags.includes(f)) return false;
  if (f === "changed" && !row.flags.some(flag => CHANGED.includes(flag))) return false;
  const q = state.query.trim().toLowerCase();
  return !q || [row.id, row.target, row.english].some(text => String(text).toLowerCase().includes(q));
}

function rowElement(row) {
  const verdict = verdictOf(row.id), entry = state.marks[row.id] || { tags: [], note: "" };
  const flags = row.flags.map(f => h("span", { class: `flag ${FLAGS[f][1]}`, text: f === "lag" && row.lag != null ? t(`落后 ${row.lag.toFixed(1)} 秒`, `${row.lag.toFixed(1)} s behind`) : FLAGS[f][0] }));
  if (heard(row)) flags.push(h("span", { class: "flag", text: t("已听", "Heard") }));
  const off = gate.state !== "open";
  const classes = ["row", row.flags.length ? "flagged" : "", verdict || "", current === row.id ? "current" : ""].filter(Boolean).join(" ");
  return h("article", { class: classes, id: `row-${row.id}`, dataset: { id: row.id } },
    h("div", { class: "row-head" }, h("span", { class: "id", text: row.id }),
      h("button", { type: "button", class: "link", "data-act": "seek", title: t("从这一句开始播放整条音轨", "Play the full track from this sentence"), text: `⇥ ${fmtClock(row.start)}` }),
      h("span", { text: t(`${row.dur.toFixed(1)} 秒`, `${row.dur.toFixed(1)} s`) }),
      row.speaker ? h("span", { text: row.speaker }) : null, ...flags),
    h("p", { class: "text", lang: data.locale, text: row.target }),
    h("p", { class: "secondary", lang: "en", text: row.english }),
    row.spoken && row.spoken !== row.target ? h("p", { class: "secondary", lang: data.locale, text: t(`实际口播：${row.spoken}`, `Spoken as: ${row.spoken}`) }) : null,
    row.note ? h("p", { class: "secondary", text: t(`备注：${row.note}`, `Note: ${row.note}`) }) : null,
    row.fix ? h("p", { class: "secondary", text: t(`上一版提出的修改：${asked(row.fix)}`, `Asked for on the previous version: ${asked(row.fix)}`) }) : null,
    row.fix && row.fix.before ? h("p", { class: "before", lang: data.locale, text: row.fix.before }) : null,
    row.fix && row.fix.did ? h("p", { class: "secondary", text: `${row.fix.action === "unclear" ? t("没有改", "Not changed") : t("这次的处理", "What was done")}${t("：", ": ")}${row.fix.did}` }) : null,
    h("div", { class: "row-tools" },
      playButton(row.dub, t("▶ 配音", "▶ Dub"), t("听这一句的配音", "Hear the dub for this sentence")),
      playButton(row.source, t("▶ 原声", "▶ Original"), t("听这一句的英文原声", "Hear the original English")),
      playButton(`${row.source}|${row.dub}`, t("▶ 对照", "▶ Both"), t("先听原声，再听配音", "Original first, then the dub")),
      h("button", { type: "button", class: "small issue-toggle push", "data-act": "issue", "aria-pressed": String(verdict === "issue"), disabled: off,
        text: verdict === "issue" ? t("✕ 已标问题", "✕ Problem marked") : t("标问题", "Mark problem") })),
    verdict === "issue" ? h("div", { class: "issue-box" },
      h("div", { class: "chips", role: "group", "aria-label": t("问题类型", "Kind of problem") },
        Object.entries(TAGS).map(([tag, label]) => h("button", { type: "button", "data-tag": tag, "aria-pressed": String(entry.tags.includes(tag)), disabled: off, text: label }))),
      h("input", { type: "text", class: "issue-note", placeholder: t("哪里不对？希望改成什么？", "What is wrong, and what should it be?"), value: entry.note, disabled: off,
        "aria-label": t(`${row.id} 的问题说明`, `Problem note for ${row.id}`) })) : null);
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

// After a repair, a reviewer who heard the earlier version in full (or all of its flagged sentences) only
// has to hear what changed; the receipt says so ("changed_only") and names the earlier version.
const changedOnly = () => Boolean(data.previous) && ["whole_track", "flagged_only"].includes(data.previous.listeningMode);

function listening() {
  const summary = coverage.summary();
  const required = rows.filter(changedOnly() ? r => r.flags.some(flag => CHANGED.includes(flag)) : r => r.flags.length);
  const mode = reviewMode({ shareAt1x: summary.shareAt1x, flaggedIds: required.map(r => r.id),
    heardIds: rows.filter(heard).map(r => r.id), declaredWholeTrackElsewhere: state.declared });
  return { ...summary, mode: changedOnly() && mode.mode === "flagged_only" ? "changed_only" : mode.mode, basis: mode.basis,
    flaggedSentences: required.length, flaggedUnheard: mode.missingFlagged.length, requiredSet: changedOnly() ? "changed" : "flagged",
    earlierRevision: changedOnly() ? { revision: data.previous.revision, mode: data.previous.listeningMode } : null,
    heardSentences: rows.filter(heard).length, declaredWholeTrackElsewhere: state.declared };
}

function renderCoverage() {
  const info = listening();
  $("coverage").value = info.shareAt1x;
  const percent = Math.round(info.shareAt1x * 100);
  $("coverage-short").textContent = t(`1 倍速已听 ${percent}%`, `${percent}% heard at 1×`)
    + (info.mode === "partial" ? t(` · 标记句还差 ${info.flaggedUnheard} 句`, ` · ${info.flaggedUnheard} flagged left`) : "");
  const modeText = { whole_track: info.basis === "declared" ? t("整轨（审核者声明）", "full track (your statement)") : t("整轨", "full track"),
    flagged_only: t("只听标记", "flagged only"), changed_only: t("只听这次改的（上一版已经听过）", "changes only (the previous version was already heard)"),
    partial: t(`还不够：${subset(info.requiredSet)} ${info.flaggedSentences} 句里还有 ${info.flaggedUnheard} 句没听`,
      `not enough yet (${info.flaggedUnheard} of the ${info.flaggedSentences} ${subset(info.requiredSet)} sentences not heard)`) }[info.mode];
  const other = info.heardSecondsAnySpeed - info.heardSecondsAt1x;
  $("coverage-text").textContent = t(`已按 1 倍速听 ${fmtClock(info.heardSecondsAt1x)} / ${fmtClock(info.trackSeconds)}（${percent}%）`
      + `${other > 0 ? `，另有 ${fmtClock(other)} 是变速听的` : ""}。听审方式：${modeText}。`,
    `Heard ${fmtClock(info.heardSecondsAt1x)} of ${fmtClock(info.trackSeconds)} at 1× speed (${percent}%)`
      + `${other > 0 ? `, plus ${fmtClock(other)} at another speed` : ""}. Counted as: ${modeText}.`);
}

function save(force) {
  if (!force && Date.now() - lastSave < 10000) return;
  lastSave = Date.now();
  draft.save({ marks: state.marks, clipHeard: [...state.clipHeard], declared: state.declared, position: state.position,
    coverage: coverage.snapshot(), decision: decision ? decision.state() : null });
}

function highlight(position) {
  let found = null;
  for (const row of rows) { if (row.start <= position) found = row; else break; }
  const id = found && position < found.start + Math.max(found.dur, 0.5) + 1 ? found.id : null;
  if (id === current) return;
  const previous = current;
  current = id;
  if (previous) refreshRow(previous);
  if (id) {
    refreshRow(id);
    if (state.follow && $(`row-${id}`)) $(`row-${id}`).scrollIntoView({ block: "center", behavior: "smooth" });
  }
}

function collect(verdict) {
  const info = listening();
  const issues = rows.filter(r => verdictOf(r.id) === "issue");
  const passed = rows.length - issues.length;
  let blocked = null;
  if (issues.length) blocked = t(`有 ${issues.length} 句标了问题，所以不能直接通过：请选择「退回修改」，或者取消这些标记`,
    `${count(issues.length, "sentence")} marked with a problem, so the track can't be approved as it is. Request changes, or clear those marks`);
  else if (info.mode === "partial") blocked = t(`${subset(info.requiredSet)}句子还有 ${info.flaggedUnheard} 句没听；请先听完这些句子，或以 1 倍速听完整条音轨，然后再通过`,
    `${info.flaggedUnheard} ${subset(info.requiredSet)} sentence${info.flaggedUnheard === 1 ? "" : "s"} not heard yet. Hear them, or play the whole track at 1×, before approving`);
  const marks = Object.fromEntries(Object.entries(state.marks).filter(([, m]) => m.verdict === "issue").map(([id, m]) => [id, m]));
  const modeText = { whole_track: info.basis === "declared" ? t("整轨（审核者声明已在别处听完）", "full track (you stated you heard it elsewhere)") : t("整轨（页面记录）", "full track (measured by the page)"),
    flagged_only: t("只听标记", "flagged only"), changed_only: t("只听这次改的（上一版已经听过）", "changes only (the previous version was already heard)"), partial: t("不完整", "incomplete") }[info.mode];
  const language = LOCALE_NAMES[data.locale] || data.locale;
  return {
    blocked, hasIssues: issues.length > 0,
    ready: t(`没标问题的 ${passed} 句按默认通过`, `${count(passed, "unmarked sentence")} pass${passed === 1 ? "es" : ""} by default`),
    payload: { locale: data.locale, rows: marks, issueIds: issues.map(r => r.id), listening: info,
      approval: { mode: "default_approve_unmarked", units: rows.length, issueUnits: issues.length, heardUnits: info.heardSentences } },
    client: { reviewMode: info.mode },
    summary: [
      verdict === "approved" ? t(`${language}音轨通过`, `${language} track approved`) : t(`${language}音轨退回修改`, `${language} track sent back for changes`),
      t(`听审方式：${modeText}；按 1 倍速听了 ${fmtClock(info.heardSecondsAt1x)} / ${fmtClock(info.trackSeconds)}`,
        `Counted as: ${modeText}; heard ${fmtClock(info.heardSecondsAt1x)} of ${fmtClock(info.trackSeconds)} at 1× speed`),
      t(`逐句：标了问题 ${issues.length} 句，其余 ${passed} 句${verdict === "approved" ? "按默认通过" : "不改"}；听过 ${info.heardSentences} / ${rows.length} 句`,
        `Sentences: ${issues.length} marked with a problem, the other ${passed} ${verdict === "approved" ? "pass by default" : "stay as they are"}; ${info.heardSentences} of ${rows.length} heard`),
      issues.length ? t(`要改的句子：${list(issues.slice(0, 8).map(r => r.id))}${issues.length > 8 ? " 等" : ""}`, `To fix: ${list(issues.slice(0, 8).map(r => r.id))}${issues.length > 8 ? " and more" : ""}`)
        : t("没有标问题的句子", "No sentence is marked with a problem"),
      verdict === "approved" ? t("审核记录只对这一版音轨有效；之后如果重新配音，需要重新听审", "The review record covers this exact version of the track; if it is re-dubbed later, it has to be reviewed again")
        : t("修改后只重新配音这些句子，届时再请审核", "Only these sentences are re-dubbed, and the track then comes back for review"),
    ],
  };
}

async function main() {
  gate = await loadGate("track");
  data = gate.data;
  rows = data.rows;
  draft = createDraft(gate);
  coverage = createCoverage(data.track.seconds);
  const saved = draft.load();
  if (saved) {
    state.marks = saved.marks || {};
    state.clipHeard = new Set(saved.clipHeard || []);
    state.declared = Boolean(saved.declared);
    state.position = saved.position || 0;
    coverage.restore(saved.coverage);
  }
  const sync = data.sync, flaggedCount = rows.filter(r => r.flags.length).length;
  $("track-facts").replaceChildren(
    h("dt", { text: t("语言", "Language") }), h("dd", { text: LOCALE_NAMES[data.locale] || data.locale }),
    h("dt", { text: t("时长", "Length") }), h("dd", { text: t(`${fmtDuration(data.track.seconds)}，共 ${rows.length} 句，${flaggedCount} 句有标记`,
      `${fmtDuration(data.track.seconds)}, ${count(rows.length, "sentence")}, ${flaggedCount} flagged`) }),
    h("dt", { text: t("同步", "Sync") }), h("dd", { text: sync.mode === "synced"
      ? t(`跟视频同步；最大落后 ${sync.maxLagSeconds.toFixed(1)} 秒，超过 8 秒的 ${sync.over8s} 句`,
        `Synced to the video; largest lag ${sync.maxLagSeconds.toFixed(1)} s, ${count(sync.over8s, "sentence")} over 8 s`)
      : t("独立音轨，不跟视频同步", "Stand-alone audio, not synced to the video") }),
    h("dt", { text: t("配音", "Voice") }), h("dd", { text: sent(data.track, "voice") || "—" }),
    h("dt", { text: t("音轨指纹", "Track checksum") }), h("dd", { class: "mono", title: data.track.trackWavSha256, text: short(data.track.trackWavSha256) }));
  const previous = data.previous;
  if (previous) {
    const did = name => previous[name].length;
    $("previous").hidden = false;
    // Whoever marked the previous version may not be the person reading this, so it is not "you marked".
    $("previous").textContent = t(`这是第 ${gate.revision} 版。上一版共标了 ${previous.issues} 句问题：按要求改字 ${did("fixed")} 句，`
      + `重新配音 ${did("rerendered")} 句（改过字的句子，以及和它同一批合成的句子，都会重新配音）${did("unclear") ? `，另有 ${did("unclear")} 句没看懂要求、没有改` : ""}。`
      + "其余句子的文字和声音都与上一版相同。点「这次改的」可以只听这些句子。",
      `This is version ${gate.revision}. ${count(previous.issues, "sentence")} ${previous.issues === 1 ? "was" : "were"} marked on the previous version: ${did("fixed")} reworded as requested, `
      + `${did("rerendered")} re-dubbed (a reworded sentence is re-dubbed together with the others in its batch)${did("unclear") ? `, and ${did("unclear")} left unchanged because the request was unclear` : ""}. `
      + "Every other sentence has the same text and audio as before. Tap “Changed this time” to hear only these.");
    $("filters").querySelector('[data-filter="changed"]').hidden = false;
  }
  $("sync-check").hidden = sync.mode !== "synced";
  $("declared").checked = state.declared;
  $("declared").disabled = gate.state !== "open";

  const track = $("track");
  track.src = mediaUrl(gate, data.track.audio, { seconds: data.track.seconds, hz: 330 });
  if (data.track.video && !demo) { $("video-card").hidden = false; $("video").src = mediaUrl(gate, data.track.video); }

  decision = setupDecision(gate, { collect, draft, onChange: () => decision && save(true) });
  if (saved) decision.restore(saved.decision);
  render(); renderCoverage();

  const clips = createClipPlayer(gate, $("clip"), { onPlayed(button) {
    const id = button.closest(".row").dataset.id;
    if (!button.dataset.audio.endsWith(rows.find(r => r.id === id).dub)) return;   // source only does not count
    state.clipHeard.add(id); refreshRow(id); renderCoverage(); decision.refresh(); save(true);
  } });
  track.addEventListener("play", () => clips.stop());
  $("clip").addEventListener("play", () => track.pause());
  track.addEventListener("timeupdate", () => {
    coverage.tick(track.currentTime, track.playbackRate);
    state.position = track.currentTime;
    highlight(track.currentTime);
    renderCoverage();
    save(false);
  });
  for (const name of ["pause", "seeking", "ended"]) track.addEventListener(name, () => { coverage.stop(); decision.refresh(); save(true); });
  $("resume").addEventListener("click", () => { track.currentTime = state.position; track.play(); });
  $("follow").addEventListener("click", event => {
    state.follow = !state.follow;
    event.target.setAttribute("aria-pressed", String(state.follow));
  });
  $("declared").addEventListener("change", event => { state.declared = event.target.checked; renderCoverage(); decision.refresh(); save(true); });

  $("rows").addEventListener("click", event => {
    const row = event.target.closest(".row");
    if (!row) return;
    const id = row.dataset.id, action = event.target.closest("button[data-act]"), tag = event.target.closest("button[data-tag]");
    if (action && action.dataset.act === "seek") { track.currentTime = rows.find(r => r.id === id).start; track.play(); return; }
    if (action) { const entry = mark(id); entry.verdict = entry.verdict === "issue" ? null : "issue"; }
    else if (tag) { const entry = mark(id); entry.tags = entry.tags.includes(tag.dataset.tag) ? entry.tags.filter(t => t !== tag.dataset.tag) : [...entry.tags, tag.dataset.tag]; }
    else return;
    refreshRow(id); decision.refresh(); save(true);
  });
  $("rows").addEventListener("input", event => {
    if (!event.target.classList.contains("issue-note")) return;
    mark(event.target.closest(".row").dataset.id).note = event.target.value;
    save(false);
  });
  $("filters").addEventListener("click", event => {
    const button = event.target.closest("button[data-filter]");
    if (!button) return;
    state.filter = button.dataset.filter;
    for (const other of $("filters").querySelectorAll("button")) other.setAttribute("aria-pressed", String(other === button));
    render();
  });
  $("search").addEventListener("input", event => { state.query = event.target.value; render(); });
  // One tap to the next flagged sentence nobody has heard yet, so the phone does not have to be scrolled by hand.
  let cursor = -1;
  $("next-unheard").addEventListener("click", () => {
    const required = changedOnly() ? r => r.flags.some(flag => CHANGED.includes(flag)) : r => r.flags.length;
    const todo = rows.filter(r => required(r) && !heard(r));
    if (!todo.length) { $("next-unheard").textContent = t("有标记的句子都听过了", "All flagged sentences heard"); return; }
    const after = todo.find(r => r.start > cursor) || todo[0];
    if (!rows.filter(matches).includes(after)) {
      state.filter = "all"; state.query = ""; $("search").value = "";
      for (const other of $("filters").querySelectorAll("button")) other.setAttribute("aria-pressed", String(other.dataset.filter === "all"));
      render();
    }
    cursor = after.start;
    $(`row-${after.id}`).scrollIntoView({ block: "center", behavior: "smooth" });
    $(`row-${after.id}`).classList.add("current");
  });
  window.addEventListener("pagehide", () => save(true));
}

main().catch(showFatal);

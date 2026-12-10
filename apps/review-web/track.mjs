// l3.review.<locale>: listen to one language's merged track and review its translation.
//
// Several reviewers may be on this page at once. What each one plays is reported in stretches as it
// is played, and a problem marked on a sentence is saved at once; the page shows everyone's listening
// added up (fold.mjs, the same function the Mac runs), so reviewers can share a track without
// agreeing first who hears which part. The decision at the bottom carries that state back, and the
// Mac compares it with its own: the review record's listening is what was measured, never chosen.
import { $, h, t, list, count, sent, demo, loadGate, showFatal, setupDecision, createDraft, createClipPlayer, playButton, mediaUrl, fmtClock, fmtDuration, fmtWhen, short,
  signIn, LOCALE_NAMES } from "./gate.mjs";
import { createReview } from "./events.mjs";
import { createListenTracker, playedRanges } from "./listening.mjs";
import { createPeople } from "./reviewers.mjs";

// The request a sentence was fixed for may have come from another reviewer, so the flags do not say "your request".
const FLAGS = { fixed: [t("已按要求修改", "Fixed as requested"), "good"], rerendered: [t("重新配音", "Re-dubbed"), "warn"], unclear: [t("要求没看懂", "Request unclear"), "bad"],
  revised: [t("复核改过", "Revised in review"), "warn"], condensed: [t("精简过", "Condensed"), "warn"], lag: [t("落后", "Lagging"), "warn"],
  speaker: [t("讲员存疑", "Speaker unsure"), "warn"], speed: [t("加速过", "Sped up"), ""], note: [t("有备注", "Has a note"), ""] };
const CHANGED = ["fixed", "rerendered", "unclear"];   // what the last request for changes did to a sentence
const TAGS = { translation: t("译文", "Translation"), reading: t("读音", "Pronunciation"), facts: t("数字／人名／经文", "Numbers / names / Scripture"),
  audio: t("音质", "Audio quality"), sync: t("不同步", "Out of sync"), other: t("其他", "Other") };
const subset = which => (which === "changed" ? t("这次改的", "changed") : t("有标记的", "flagged"));
const view = { filter: "all", query: "", follow: true, position: 0, shown: null, typing: new Map(), marked: new Map() };
// `shared` is what the page shows: everyone's saved events plus the stretch being played right now.
// `saved` is the same without that stretch: what the decision is built from, and what the Mac computes.
let gate, data, rows, review, tracker, people, decision, draft, shared, saved, byId = new Map(), current = null, closed = false, lastShown = 0;
const signatures = new Map();

const myActor = () => (review.me ? review.me.actor : null);
const open = () => gate.state === "open" && !closed;
const tableRow = row => review.table.rows[rows.indexOf(row)];
const canResolve = () => review.live && review.me && review.me.roles.some(role => role === "resolve" || role === "owner");
const tagNames = tags => list(tags.map(tag => TAGS[tag] || tag));

// What the earlier request said: its words, else the kinds of problem that were ticked.
const asked = fix => fix.asked || tagNames(fix.tags) || t("（没有写说明）", "(no explanation given)");

function refreshShared() {
  const playing = tracker && review.me && open() ? tracker.current() : null;
  saved = review.state();
  shared = playing ? review.state([review.wrap({ eventId: "stretch-being-played", subject: { type: "audio", key: review.table.track.key },
    act: "listen", listen: playing, client: { at: new Date().toISOString() } })]) : saved;
  byId = new Map(shared.rows.map(row => [row.id, row]));
}

// My open mark on a sentence, and everything else marked on it.
function marksOf(row) {
  const all = byId.get(row.id).issues;
  const mine = all.find(mark => mark.actor === myActor() && !mark.addressed) || null;
  return { mine, others: all.filter(mark => mark !== mine && !mark.addressed), addressed: all.filter(mark => mark.addressed) };
}

function matches(row) {
  const f = view.filter, folded = byId.get(row.id);
  if (f === "flagged" && !row.flags.length) return false;
  if (f === "unheard" && !(row.flags.length && !folded.heard)) return false;
  if (f === "nobody" && folded.heard) return false;
  if (f === "issue" && folded.issue !== "open") return false;
  if ((f === "condensed" || f === "lag") && !row.flags.includes(f)) return false;
  if (f === "changed" && !row.flags.some(flag => CHANGED.includes(flag))) return false;
  const q = view.query.trim().toLowerCase();
  return !q || [row.id, row.target, row.english].some(text => String(text).toLowerCase().includes(q));
}

// Who heard this sentence, in the words the row shows. Heard by several together and by none of them
// alone (they handed over inside it) is said as exactly that.
function heardText(folded) {
  if (!folded.heard) return null;
  if (!review.live) return t("已听", "Heard");
  const names = folded.heardBy.map(people.nameOf);
  if (!names.length) return t("合计听过", "Heard (combined)");
  return folded.heardBy.includes(myActor()) && names.length === 1 ? t("我已听", "Heard by me") : t(`${list(names)} 已听`, `Heard by ${list(names)}`);
}

const signature = row => JSON.stringify([byId.get(row.id), current === row.id, open(), view.marked.get(row.id) || null]);

function rowElement(row) {
  const folded = byId.get(row.id), { mine, others, addressed } = marksOf(row);
  const flags = row.flags.map(f => h("span", { class: `flag ${FLAGS[f][1]}`, text: f === "lag" && row.lag != null ? t(`落后 ${row.lag.toFixed(1)} 秒`, `${row.lag.toFixed(1)} s behind`) : FLAGS[f][0] }));
  const heardLabel = heardText(folded);
  if (heardLabel) flags.push(h("span", { class: "flag", "data-heard": "true", text: heardLabel }));
  const off = !open();
  const classes = ["row", row.flags.length ? "flagged" : "", folded.issue === "open" ? "issue" : "", current === row.id ? "current" : ""].filter(Boolean).join(" ");
  const typed = view.typing.get(row.id);
  const said = mark => `${tagNames(mark.tags) || t("没有选类型", "no kind chosen")}${mark.note ? t(`：${mark.note}`, `: ${mark.note}`) : ""}`;
  return h("article", { class: classes, id: `row-${row.id}`, dataset: { id: row.id } },
    h("div", { class: "row-head" }, h("span", { class: "id", text: row.id }),
      h("button", { type: "button", class: "link", "data-act": "seek", title: t("从这一句开始播放整条音轨", "Play the full track from this sentence"), text: `⇥ ${fmtClock(row.start)}` }),
      h("span", { text: t(`${row.dur.toFixed(1)} 秒`, `${row.dur.toFixed(1)} s`) }),
      row.speaker ? h("span", { text: row.speaker }) : null, ...flags),
    view.marked.has(row.id) ? h("p", { class: "small pending-note", text: view.marked.get(row.id) }) : null,
    h("p", { class: "text", lang: data.locale, text: row.target }),
    h("p", { class: "secondary", lang: "en", text: row.english }),
    row.spoken && row.spoken !== row.target ? h("p", { class: "secondary", lang: data.locale, text: t(`实际口播：${row.spoken}`, `Spoken as: ${row.spoken}`) }) : null,
    row.note ? h("p", { class: "secondary", text: t(`备注：${row.note}`, `Note: ${row.note}`) }) : null,
    row.fix ? h("p", { class: "secondary", text: t(`上一版提出的修改：${asked(row.fix)}`, `Asked for on the previous version: ${asked(row.fix)}`) }) : null,
    row.fix && row.fix.before ? h("p", { class: "before", lang: data.locale, text: row.fix.before }) : null,
    row.fix && row.fix.did ? h("p", { class: "secondary", text: `${row.fix.action === "unclear" ? t("没有改", "Not changed") : t("这次的处理", "What was done")}${t("：", ": ")}${row.fix.did}` }) : null,
    // A mark made on audio that has since been made again: it no longer blocks, and it is still shown.
    ...(row.fix ? [] : addressed.map(mark => h("p", { class: "secondary", text: t(`${people.nameOf(mark.actor)} 在重新配音之前标过问题：${said(mark)}`,
      `${people.nameOf(mark.actor)} marked a problem before this was re-dubbed: ${said(mark)}`) }))),
    ...others.map(mark => h("p", { class: "other-mark", dataset: { event: mark.eventId } },
      h("strong", { text: t(`${people.nameOf(mark.actor)} 标了问题`, `${people.nameOf(mark.actor)} marked a problem`) }), t(`：${said(mark)}`, `: ${said(mark)}`),
      canResolve() ? h("button", { type: "button", class: "link", "data-act": "dismiss", "data-event": mark.eventId, disabled: off,
        title: t("这条标记不处理；记录里会留下是谁决定的", "Set this mark aside; the record keeps who decided"), text: t("不处理这条", "Set aside") }) : null)),
    h("div", { class: "row-tools" },
      playButton(row.dub, t("▶ 配音", "▶ Dub"), t("听这一句的配音", "Hear the dub for this sentence")),
      playButton(row.source, t("▶ 原声", "▶ Original"), t("听这一句的英文原声", "Hear the original English")),
      playButton(`${row.source}|${row.dub}`, t("▶ 对照", "▶ Both"), t("先听原声，再听配音", "Original first, then the dub")),
      h("button", { type: "button", class: "small issue-toggle push", "data-act": "issue", "aria-pressed": String(Boolean(mine)), disabled: off,
        text: mine ? t("✕ 已标问题", "✕ Problem marked") : t("标问题", "Mark problem") })),
    mine ? h("div", { class: "issue-box" },
      h("div", { class: "chips", role: "group", "aria-label": t("问题类型", "Kind of problem") },
        Object.entries(TAGS).map(([tag, label]) => h("button", { type: "button", "data-tag": tag, "aria-pressed": String(mine.tags.includes(tag)), disabled: off, text: label }))),
      h("input", { type: "text", class: "issue-note", placeholder: t("哪里不对？希望改成什么？", "What is wrong, and what should it be?"), value: typed ?? mine.note, disabled: off,
        "aria-label": t(`${row.id} 的问题说明`, `Problem note for ${row.id}`) })) : null);
}

// Rows are replaced one by one, and only when what they show changed: a long table is not rebuilt
// every time somebody plays ten more seconds, and a note being typed is left alone until it is saved.
function renderRows(force = false) {
  const shown = rows.filter(matches), ids = shown.map(row => row.id).join(" ");
  const focused = document.activeElement && document.activeElement.classList.contains("issue-note") ? document.activeElement.closest(".row").dataset.id : null;
  if (force || (ids !== view.shown && !focused)) {
    $("rows").replaceChildren(...shown.map(rowElement));
    view.shown = ids;
    signatures.clear();
    for (const row of shown) signatures.set(row.id, signature(row));
    $("shown").textContent = t(`显示 ${shown.length} / ${rows.length} 句`, `Showing ${shown.length} of ${rows.length}`);
    return;
  }
  for (const row of shown) {
    const now = signature(row), old = $(`row-${row.id}`);
    if (!old || row.id === focused || signatures.get(row.id) === now) continue;
    old.replaceWith(rowElement(row));
    signatures.set(row.id, now);
  }
}

function modeText(info, long = false) {
  const names = actors => list(actors.map(people.nameOf));
  if (info.mode === "whole_track" && info.basis === "declared") {
    return review.live ? t(`整轨（${names(info.declaredBy)} 声明已在别处听完，不是页面记录到的）`, `full track (${names(info.declaredBy)} stated hearing it elsewhere; not measured by the page)`)
      : long ? t("整轨（审核者声明已在别处听完）", "full track (you stated you heard it elsewhere)") : t("整轨（审核者声明）", "full track (your statement)");
  }
  if (info.mode === "whole_track") {
    if (!review.live) return long ? t("整轨（页面记录）", "full track (measured by the page)") : t("整轨", "full track");
    return info.scope === "combined"
      ? t(`整轨（${info.reviewers.length} 位审核者合计，没有人单独听完）`, `full track (${count(info.reviewers.length, "reviewer")} together; nobody heard all of it alone)`)
      : t(`整轨（${names(info.wholeTrackAlone)} 听完）`, `full track (heard in full by ${names(info.wholeTrackAlone)})`);
  }
  if (info.mode === "flagged_only") return t("只听标记", "flagged only");
  if (info.mode === "changed_only") return t("只听这次改的（上一版已经听过）", "changes only (the previous version was already heard)");
  return long ? t("不完整", "incomplete") : t(`还不够：${subset(info.requiredSet)} ${info.flaggedSentences} 句里还有 ${info.flaggedUnheard} 句没听`,
    `not enough yet (${info.flaggedUnheard} of the ${info.flaggedSentences} ${subset(info.requiredSet)} sentences not heard)`);
}

function renderCoverage() {
  const info = shared.listening, total = info.trackSeconds || 1;
  const mine = info.reviewers.find(entry => entry.actor === myActor());
  const share = info.heardSecondsAt1x / total, percent = Math.round(share * 100);
  const several = review.live && info.reviewers.some(entry => entry.actor !== myActor());
  $("coverage").value = share;
  $("coverage-short").textContent = (several ? t(`所有审核者合计 1 倍速已听 ${percent}%`, `${percent}% heard at 1× by everyone together`) : t(`1 倍速已听 ${percent}%`, `${percent}% heard at 1×`))
    + (info.mode === "partial" ? t(` · 标记句还差 ${info.flaggedUnheard} 句`, ` · ${info.flaggedUnheard} flagged left`) : "");
  // Two layers: everyone's listening added up, and my own share of it.
  $("mine-line").hidden = !several;
  if (several) {
    const own = mine ? mine.secondsAt1x : 0;
    $("coverage-mine").value = own / total;
    $("coverage-mine-short").textContent = t(`其中我听了 ${Math.round(own / total * 100)}%`, `${Math.round(own / total * 100)}% of it by me`);
  }
  const other = info.heardSecondsAnySpeed - info.heardSecondsAt1x;
  const who = several ? t(`${info.reviewers.length} 位审核者合计`, `${count(info.reviewers.length, "reviewer")} together have `) : "";
  $("coverage-text").textContent = t(`${who}已按 1 倍速听 ${fmtClock(info.heardSecondsAt1x)} / ${fmtClock(info.trackSeconds)}（${percent}%）`
      + `${other > 0 ? `，另有 ${fmtClock(other)} 是变速听的` : ""}。听审方式：${modeText(info)}。`,
    `${who || ""}${who ? "heard" : "Heard"} ${fmtClock(info.heardSecondsAt1x)} of ${fmtClock(info.trackSeconds)} at 1× speed (${percent}%)`
      + `${other > 0 ? `, plus ${fmtClock(other)} at another speed` : ""}. Counted as: ${modeText(info)}.`);
  const lines = !several ? [] : info.reviewers.map(entry => h("li", {}, h("strong", { text: people.nameOf(entry.actor) }),
    t(` 1 倍速 ${fmtClock(entry.secondsAt1x)} · 听过 ${entry.sentencesHeard} 句`, ` ${fmtClock(entry.secondsAt1x)} at 1× · ${count(entry.sentencesHeard, "sentence")} heard`)));
  $("listeners").replaceChildren(...lines);
  $("listeners").hidden = !lines.length;
}

function highlight(position) {
  let found = null;
  for (const row of rows) { if (row.start <= position) found = row; else break; }
  const id = found && position < found.start + Math.max(found.dur, 0.5) + 1 ? found.id : null;
  if (id === current) return;
  current = id;
  renderRows();
  if (id && view.follow && $(`row-${id}`)) $(`row-${id}`).scrollIntoView({ block: "center", behavior: "smooth" });
}

function update() {
  refreshShared();
  renderRows();
  renderCoverage();
  people.render();
  $("declared").checked = review.standing("gate", "declare:heard_elsewhere").length > 0;
  $("declared").disabled = !open();
  if (decision) decision.refresh();
  people.follow();
}

function saveDraft() {
  draft.save({ position: view.position, decision: decision ? decision.state() : null });
}

// The listening as a step without review events has always sent it: one page, one reviewer.
function oneReviewerListening(info) {
  const total = info.trackSeconds;
  return { trackSeconds: total, heardSecondsAt1x: info.heardSecondsAt1x, heardSecondsAnySpeed: info.heardSecondsAnySpeed,
    shareAt1x: total ? info.heardSecondsAt1x / total : 0, shareAnySpeed: total ? info.heardSecondsAnySpeed / total : 0, playbackRates: info.playbackRates,
    mode: info.mode, basis: info.basis, flaggedSentences: info.flaggedSentences, flaggedUnheard: info.flaggedUnheard, requiredSet: info.requiredSet,
    earlierRevision: info.earlierMode ? { revision: data.previous.revision, mode: info.earlierMode } : null,
    heardSentences: info.heardSentences, declaredWholeTrackElsewhere: info.declaredBy.length > 0 };
}

function collect(verdict, { acknowledged = false } = {}) {
  const info = saved.listening, issueIds = saved.issueIds, marks = saved.marks;
  const passed = rows.length - issueIds.length;
  const unfinished = review.live ? saved.participants.filter(person => !person.done && person.actor !== myActor()) : [];
  const waiting = review.waiting();
  let blocked = null;
  if (closed) blocked = t("这一版现在不能提交，请刷新页面", "This version can no longer be submitted. Please refresh the page");
  else if (waiting) blocked = t(`还有 ${waiting} 条记录没有保存到制作系统，请稍等`, `${count(waiting, "record")} not saved to the production system yet. Please wait a moment`);
  else if (review.live && !review.me) blocked = t("这个账号不在审核者名单里，不能提交决定", "This account is not on the reviewer list and can't submit a decision");
  else if (issueIds.length) blocked = t(`有 ${issueIds.length} 句标了问题，所以不能直接通过：请选择「退回修改」，或者取消这些标记`,
    `${count(issueIds.length, "sentence")} marked with a problem, so the track can't be approved as it is. Request changes, or clear those marks`);
  else if (saved.blockers.some(blocker => blocker.code === "listening_partial")) blocked = t(`${subset(info.requiredSet)}句子还有 ${info.flaggedUnheard} 句没有人听过；请先听完这些句子，或以 1 倍速听完整条音轨，然后再通过`,
    `${info.flaggedUnheard} ${subset(info.requiredSet)} sentence${info.flaggedUnheard === 1 ? "" : "s"} not heard by anyone yet. Hear them, or play the whole track at 1×, before approving`);
  else if (verdict === "approved" && unfinished.length && saved.policy.approveWhileOthersUnfinished === "block") blocked = t("还有审核者没有审完", "Other reviewers have not finished");
  const language = LOCALE_NAMES[data.locale] || data.locale;
  const whose = id => (review.live ? list([...new Set(byId.get(id).issues.filter(mark => !mark.addressed).map(mark => people.nameOf(mark.actor)))]) : "");
  // On a step that saves review events the decision carries the shared state back and the Mac compares
  // it with its own. On a step that still takes one decision it is what gets applied, as before.
  const payload = review.live
    ? { locale: data.locale, rows: marks, issueIds: [...issueIds], listening: info,
      approval: { mode: "events", foldVersion: review.foldVersion, unfinished: unfinished.map(person => person.actor),
        approvedWithUnfinished: Boolean(acknowledged && unfinished.length), counts: saved.counts, units: rows.length, issueUnits: issueIds.length, heardUnits: info.heardSentences } }
    : { locale: data.locale, rows: Object.fromEntries(issueIds.map(id => [id, { verdict: "issue", tags: marks[id].tags, note: marks[id].note }])), issueIds: [...issueIds],
      listening: oneReviewerListening(info),
      approval: { mode: "default_approve_unmarked", units: rows.length, issueUnits: issueIds.length, heardUnits: info.heardSentences } };
  const several = review.live && info.reviewers.length > 1;
  return {
    blocked, hasIssues: issueIds.length > 0,
    ready: t(`没标问题的 ${passed} 句按默认通过`, `${count(passed, "unmarked sentence")} pass${passed === 1 ? "es" : ""} by default`),
    acknowledge: review.live && unfinished.length ? t("他们还没审完，我仍然要提交", "They have not finished; submit anyway") : null,
    payload,
    client: { reviewMode: info.mode },
    summary: [
      verdict === "approved" ? t(`${language}音轨通过`, `${language} track approved`) : t(`${language}音轨退回修改`, `${language} track sent back for changes`),
      t(`听审方式：${modeText(info, true)}；${several ? "合计" : ""}按 1 倍速听了 ${fmtClock(info.heardSecondsAt1x)} / ${fmtClock(info.trackSeconds)}`,
        `Counted as: ${modeText(info, true)}; ${several ? "together " : ""}heard ${fmtClock(info.heardSecondsAt1x)} of ${fmtClock(info.trackSeconds)} at 1× speed`),
      several ? t(`各人按 1 倍速听的：${info.reviewers.map(entry => `${people.nameOf(entry.actor)} ${fmtClock(entry.secondsAt1x)}`).join("、")}`,
        `At 1× each: ${info.reviewers.map(entry => `${people.nameOf(entry.actor)} ${fmtClock(entry.secondsAt1x)}`).join(", ")}`) : null,
      t(`逐句：标了问题 ${issueIds.length} 句，其余 ${passed} 句${verdict === "approved" ? "按默认通过" : "不改"}；听过 ${info.heardSentences} / ${rows.length} 句`,
        `Sentences: ${issueIds.length} marked with a problem, the other ${passed} ${verdict === "approved" ? "pass by default" : "stay as they are"}; ${info.heardSentences} of ${rows.length} heard`),
      issueIds.length ? t(`要改的句子：${list(issueIds.slice(0, 8).map(id => (whose(id) ? `${id}（${whose(id)}）` : id)))}${issueIds.length > 8 ? " 等" : ""}`,
          `To fix: ${list(issueIds.slice(0, 8).map(id => (whose(id) ? `${id} (${whose(id)})` : id)))}${issueIds.length > 8 ? " and more" : ""}`)
        : t("没有标问题的句子", "No sentence is marked with a problem"),
      unfinished.length ? t(`还没审完：${unfinished.map(person => `${people.nameOf(person.actor)}（最近操作 ${fmtWhen(person.lastAt)}）`).join("、")}`,
        `Not finished yet: ${unfinished.map(person => `${people.nameOf(person.actor)} (last action ${fmtWhen(person.lastAt)})`).join(", ")}`) : null,
      verdict === "approved" ? t("审核记录只对这一版音轨有效；之后如果重新配音，需要重新听审", "The review record covers this exact version of the track; if it is re-dubbed later, it has to be reviewed again")
        : t("修改后只重新配音这些句子，届时再请审核", "Only these sentences are re-dubbed, and the track then comes back for review"),
    ].filter(Boolean),
  };
}

// The service refused the decision and said what differs: show the current state and point at those sentences.
async function onRefused(reply) {
  await review.sync();
  const details = reply.details || {}, known = new Set(rows.map(row => row.id));
  view.marked.clear();
  const changed = t("提交时这一句的标记刚有变化，请再看一眼", "The marks on this sentence changed just as you submitted; please look again");
  for (const item of details.differences || []) {
    if (item.kind === "issue" && known.has(item.id)) view.marked.set(item.id, changed);
    if (item.kind === "issues") for (const id of [...(item.expected || []), ...(item.got || [])]) if (!((item.expected || []).includes(id) && (item.got || []).includes(id))) view.marked.set(id, changed);
  }
  for (const blocker of details.blockers || []) {
    const text = blocker.code === "issues_open" ? t("这一句标了问题", "This sentence is marked with a problem") : t("这一句还没有人听过", "Nobody has heard this sentence yet");
    for (const id of blocker.rows || []) view.marked.set(id, text);
  }
  update();
}

// Mark, change or take back my own problem mark on a sentence. Each is saved at once.
function setMark(row, change) {
  const { mine } = marksOf(row), key = tableRow(row).key;
  const next = { tags: mine ? mine.tags : [], note: view.typing.get(row.id) ?? (mine ? mine.note : ""), ...change };
  view.typing.delete(row.id);
  view.marked.delete(row.id);
  // The mark names the audio it was made on: when that audio is made again the mark stops blocking.
  review.act("text", key, "issue", { value: { tags: [...next.tags].sort(), note: next.note.trim(), dubKey: tableRow(row).dubKey }, seen: { rowId: row.id } });
}

function onRowClick(event, track) {
  const element = event.target.closest(".row");
  if (!element) return;
  const row = rows.find(r => r.id === element.dataset.id), action = event.target.closest("button[data-act]"), tag = event.target.closest("button[data-tag]");
  if (action && action.dataset.act === "seek") { track.currentTime = row.start; track.play(); return; }
  if (!open() || (!action && !tag)) return;
  const { mine } = marksOf(row), key = tableRow(row).key;
  if (action && action.dataset.act === "issue") {
    if (mine) { view.typing.delete(row.id); review.retract("text", key, "issue"); } else setMark(row, {});
  } else if (action && action.dataset.act === "dismiss") {
    // One resolution per sentence: it lists every mark this person has set aside on it.
    const before = review.records().filter(record => record.actor === myActor() && record.event.act === "resolve" && record.event.subject.key === key
      && review.standing(key, "resolve:text").includes(record.event.eventId)).flatMap(record => record.event.covers || []);
    review.act("text", key, "resolve", { dimension: "text", result: { issue: "dismiss" }, covers: [...new Set([...before, action.dataset.event])], seen: { rowId: row.id } });
  } else if (tag && mine) {
    setMark(row, { tags: mine.tags.includes(tag.dataset.tag) ? mine.tags.filter(name => name !== tag.dataset.tag) : [...mine.tags, tag.dataset.tag] });
  }
}

async function main() {
  gate = await loadGate("track");
  data = gate.data;
  rows = data.rows;
  draft = createDraft(gate);
  review = createReview(gate, { demo, onChange: () => { if (decision) update(); }, onSignIn: signIn });
  // What is played becomes a fact at once, for as long as the step is open: one event per stretch.
  tracker = createListenTracker({ send: stretch => { if (open()) review.act("audio", review.table.track.key, "listen", { listen: stretch }); } });
  refreshShared();
  people = createPeople({ gate, review, shared: () => shared, open, close: () => { closed = true; }, isClosed: () => closed,
    onClosed: () => { renderRows(true); people.render(); decision.refresh(); },
    words: { keptHere: t("这一页听过的部分和标记保存在这台设备上，提交时一并发出。", "What is heard and marked on this page is kept on this device and sent when the decision is submitted."),
      allSaved: t("听过的部分和标记都已保存，其他审核者几秒内就能看到。", "What was heard and marked is saved; other reviewers see it within seconds."),
      nobodyYet: t("还没有人听过或标过这条音轨。", "Nobody has listened to or marked this track yet."),
      newVersion: revision => t(`这条音轨已更新到第 ${revision} 版。听过的部分都保留着：没有重新配音的句子不用再听。`,
        `The track is now at version ${revision}. What was heard is kept: sentences that were not re-dubbed don't have to be heard again.`) } });
  const stored = draft.load();
  if (stored) view.position = stored.position || 0;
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
      + "其余句子的文字和声音都与上一版相同，上一版听过的不用再听。点「这次改的」可以只听这些句子。",
      `This is version ${gate.revision}. ${count(previous.issues, "sentence")} ${previous.issues === 1 ? "was" : "were"} marked on the previous version: ${did("fixed")} reworded as requested, `
      + `${did("rerendered")} re-dubbed (a reworded sentence is re-dubbed together with the others in its batch)${did("unclear") ? `, and ${did("unclear")} left unchanged because the request was unclear` : ""}. `
      + "Every other sentence has the same text and audio as before, and what was heard then does not have to be heard again. Tap “Changed this time” to hear only these.");
    $("filters").querySelector('[data-filter="changed"]').hidden = false;
  }
  $("sync-check").hidden = sync.mode !== "synced";

  const track = $("track");
  track.src = mediaUrl(gate, data.track.audio, { seconds: data.track.seconds, hz: 330 });
  if (data.track.video && !demo) { $("video-card").hidden = false; $("video").src = mediaUrl(gate, data.track.video); }

  decision = setupDecision(gate, { collect, draft, onRefused, onChange: () => decision && saveDraft(),
    onSubmitted: () => { closed = true; review.clearLocal(); } });
  if (stored) decision.restore(stored.decision);
  update();
  review.start();
  people.bind();

  const clips = createClipPlayer(gate, $("clip"), { onPlayed(button) {
    const id = button.closest(".row").dataset.id, row = rows.find(r => r.id === id);
    if (!button.dataset.audio.endsWith(row.dub) || !open()) return;   // source only does not count
    // The sentence on its own counts as that sentence heard, not as seconds of the track.
    if (!byId.get(id).heardBy.includes(myActor())) review.act("audio", tableRow(row).dubKey, "listen", { listen: { from: 0, to: Math.max(0.1, row.dur), rate: 1, basis: "clip" }, seen: { rowId: id } });
  } });
  track.addEventListener("play", () => clips.stop());
  $("clip").addEventListener("play", () => track.pause());
  track.addEventListener("timeupdate", () => {
    tracker.tick(track.currentTime, track.playbackRate);
    view.position = track.currentTime;
    highlight(track.currentTime);
    if (Date.now() - lastShown < 1000) return;          // what is being played right now, shown once a second
    lastShown = Date.now();
    refreshShared();
    renderRows();
    renderCoverage();
  });
  // The stretch ends where the playing stopped. What the browser played while the page could not
  // watch (a phone with its screen off) is then read from the browser and reported as such.
  const settle = () => { tracker.stop(); tracker.reconcile(playedRanges(track)); saveDraft(); };
  for (const name of ["seeking", "ratechange"]) track.addEventListener(name, () => tracker.stop());
  for (const name of ["pause", "ended"]) track.addEventListener(name, settle);
  document.addEventListener("visibilitychange", () => { if (document.hidden) tracker.stop(); else tracker.reconcile(playedRanges(track)); });
  // Pressing a decision button stops the track first, so the decision is about everything that was played.
  for (const id of ["approve", "request-changes"]) $(id).addEventListener("click", () => { if (!track.paused) track.pause(); tracker.stop(); }, true);
  $("resume").addEventListener("click", () => { track.currentTime = view.position; track.play(); });
  $("follow").addEventListener("click", event => {
    view.follow = !view.follow;
    event.target.setAttribute("aria-pressed", String(view.follow));
  });
  $("declared").addEventListener("change", event => {
    if (!open()) return;
    if (event.target.checked) review.act("gate", "gate", "declare", { declare: "heard_elsewhere" });
    else review.retract("gate", "gate", "declare:heard_elsewhere");
  });

  $("rows").addEventListener("click", event => onRowClick(event, track));
  // A note is saved when the field is left, not on every key; until then it stays where it was typed.
  $("rows").addEventListener("input", event => {
    if (event.target.classList.contains("issue-note")) view.typing.set(event.target.closest(".row").dataset.id, event.target.value);
  });
  $("rows").addEventListener("change", event => {
    if (!event.target.classList.contains("issue-note") || !open()) return;
    const row = rows.find(r => r.id === event.target.closest(".row").dataset.id);
    if (marksOf(row).mine) setMark(row, { note: event.target.value });
  });
  $("filters").addEventListener("click", event => {
    const button = event.target.closest("button[data-filter]");
    if (!button) return;
    view.filter = button.dataset.filter;
    for (const other of $("filters").querySelectorAll("button")) other.setAttribute("aria-pressed", String(other === button));
    renderRows(true);
  });
  $("search").addEventListener("input", event => { view.query = event.target.value; renderRows(true); });
  const showAll = row => {
    if (rows.filter(matches).includes(row)) return;
    view.filter = "all"; view.query = ""; $("search").value = "";
    for (const other of $("filters").querySelectorAll("button")) other.setAttribute("aria-pressed", String(other.dataset.filter === "all"));
    renderRows(true);
  };
  // One tap to the next flagged sentence nobody has heard yet, so the phone does not have to be scrolled by hand.
  let cursor = -1;
  $("next-unheard").addEventListener("click", () => {
    const todo = rows.filter(row => byId.get(row.id).required && !byId.get(row.id).heard);
    if (!todo.length) { $("next-unheard").textContent = t("要听的句子都有人听过了", "Every sentence that has to be heard was heard"); return; }
    const after = todo.find(row => row.start > cursor) || todo[0];
    showAll(after);
    cursor = after.start;
    $(`row-${after.id}`).scrollIntoView({ block: "center", behavior: "smooth" });
    $(`row-${after.id}`).classList.add("current");
  });
  // Several reviewers can share a track without agreeing who hears what: play from the next part nobody has heard at 1×.
  $("next-gap").addEventListener("click", () => {
    const gaps = rows.filter(row => !byId.get(row.id).heardAt1x);
    if (!gaps.length) { $("next-gap").textContent = t("整条音轨都有人按 1 倍速听过了", "The whole track has been heard at 1×"); return; }
    const next = gaps.find(row => row.start >= track.currentTime - 0.5 && row.id !== current) || gaps[0];
    showAll(next);
    track.currentTime = next.start;
    track.play();
  });
  window.addEventListener("pagehide", () => { settle(); if (review.waiting()) review.sync(); });
  // Leaving with records that have not reached the Mac: they stay on this device and go out next time it is opened.
  window.addEventListener("beforeunload", event => { if (review.live && review.waiting()) { review.sync(); event.preventDefault(); } });
}

main().catch(showFatal);

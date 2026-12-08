// l1.english-review: approve the English sentence table (Layer 1) before translation starts.
//
// Several reviewers may be on this page at once. Everything a reviewer does (a new wording, an
// agreement, a cut, an answer on a reading) is saved as it happens and shown to the others within
// seconds; the table below is the shared state computed from everyone's actions (fold.mjs). The
// decision at the bottom carries that state back, and the Mac compares it with its own.
import { $, h, t, list, count, sent, demo, loadGate, showFatal, setupDecision, createClipPlayer, playButton, fmtClock, fmtDuration, fmtWhen,
  mediaUrl, signIn, refreshGate } from "./gate.mjs";
import { createReview } from "./events.mjs";

// "reviewer" marks a sentence a person edited on the previous version: possibly another reviewer, so it is not called "yours".
const FLAGS = { reviewer: [t("上一版人工改过", "Edited in the last review"), "good"], edited: [t("机器改过", "Machine-edited"), "warn"],
  disagree: [t("两遍不一致", "Passes disagree"), "warn"], number: [t("数字／经文", "Numbers / Scripture"), ""], long: [t("超过 12 秒", "Over 12 s"), ""],
  scripture: [t("读经", "Scripture"), "warn"] };
const KINDS = { direct_quote: t("直接读经", "Direct reading"), partial_quote: t("片段引用", "Partial quote") };
const VERSIONS = t("中文用和合本，韩语用개역개정，西班牙语用 RVR60", "CUV for Chinese, 개역개정 (NKRV) for Korean, RVR60 for Spanish");
const PENDING = {
  disagree: t("意见不一致", "Reviewers disagree"),
  self_conflict: t("同一位审核者在两台设备上给了不同的意见，请本人选一个", "One reviewer gave different answers on two devices; they need to pick one"),
  flag: t("有疑问，还没有结论", "Flagged, not settled yet"),
  unknown_target: t("正在同步", "Syncing"),
  resolve_conflict: t("两个裁决不一致", "Two resolutions disagree"),
};
// What stops an approval, by the code the shared state gives. Each names the sentences or readings it is about.
const BLOCKERS = {
  pending_text: n => t(`${n} 句的文字还没有一致意见`, `${count(n, "sentence")} with no agreed wording yet`),
  pending_cut: n => t(`${n} 句是删除、合并还是保留，意见不一致`, `${count(n, "sentence")} where reviewers disagree on deleting, merging or keeping`),
  machine_changed: n => t(`${n} 句在审核之后被机器改过，需要有人确认`, `${count(n, "sentence")} changed by the machine after review; someone needs to confirm`),
  derived_unconfirmed: n => t(`${n} 句是按经节切出来的，需要有人确认一次`, `${count(n, "sentence")} cut out at a verse; someone needs to confirm once`),
  span_unanswered: n => t(`${n} 段读经还没有选择处理方式`, `${count(n, "Scripture reading")} with no answer yet`),
  span_pending: n => t(`${n} 段读经的处理方式意见不一致`, `${count(n, "Scripture reading")} where reviewers disagree`),
  join_first: () => t("第一句不能并入上一句", "The first sentence can't be merged into a previous one"),
  join_into_removed: () => t("有一句要并入上一句，但那一句已标为删除，请调整其中一处", "A sentence is set to merge into one that is marked for deletion. Please change one of the two"),
  nothing_left: () => t("不能把所有句子都删掉", "The transcript can't have every sentence deleted"),
  recut_word_count: () => t("确认读经后要按经节切开这一句，所以这一句改字不能增减词数（可以改拼写和标点）",
    "Confirming the reading cuts this sentence at the verses, so its wording can't gain or lose words (spelling and punctuation are fine)"),
  recut_merge_removed: () => t("确认读经后这两句要合成一节，所以其中一句不能删除", "Confirming the reading joins these two sentences into one verse, so neither can be deleted"),
  recut_removed: () => t("确认读经后要按经节切开这一句，所以它不能删除", "Confirming the reading cuts this sentence at the verses, so it can't be deleted"),
  others_unfinished: () => t("还有审核者没有审完", "Other reviewers have not finished"),
  unfinished_not_confirmed: () => t("还有审核者没有审完，需要明确确认才能提交", "Other reviewers have not finished; this needs an explicit confirmation"),
};
const view = { filter: "all", query: "", editing: null, marked: new Map() };
let gate, rows, spans = [], review, decision, shared, byId = new Map(), spanById = new Map(), heard = new Set(), closed = false;

const answerName = value => (value === "confirmed" ? t("确认是读经", "It is a reading") : t("按原话处理", "Translate as spoken"));
const spanOf = row => (row.scripture ? spans.find(span => span.spanId === row.scripture) : null);
const keyOf = row => review.table.rows[rows.indexOf(row)].key;
const spanKey = span => review.table.spans[spans.indexOf(span)].key;
const audioKey = row => row.audioKey || `local-audio:${row.id}`;
const myActor = () => (review.me ? review.me.actor : null);
const open = () => gate.state === "open" && !closed;

// A reviewer's name as the page shows it: the roster's name, else the name they signed in with.
function nameOf(actor) {
  if (actor === myActor()) return t("我", "me");
  const roster = (gate.events && gate.events.names) || {};
  if (roster[actor]) return roster[actor];
  const person = shared.participants.find(p => p.actor === actor);
  return (person && person.name) || actor;
}
const names = actors => list(actors.map(nameOf));
const mine = (stances, key = "actor") => stances.filter(stance => stance[key] === myActor());
const others = actors => actors.filter(actor => actor !== myActor());

function textShown(row) {
  const text = byId.get(row.id).text;
  return text.resultText ?? row.english;
}

// The first row of a scripture reading carries the reading: its reference, the verses per sentence and the answer.
function spanPanel(span) {
  const folded = spanById.get(span.spanId), answer = folded.answer;
  const my = mine(answer.stances)[0];
  const myValue = my ? JSON.parse(my.result) : null;
  const button = (value, label) => h("button", { type: "button", class: "small", "data-act": `scripture-${value}`,
    "aria-pressed": String(myValue === value), disabled: !open(), text: label });
  const verses = span.verses.map(verse => t(`第 ${verse.verse} 节：${list(verse.sourceUnitIds)}${verse.wholeVerse ? "" : "（没有念完整）"}`,
    `v. ${verse.verse}: ${list(verse.sourceUnitIds)}${verse.wholeVerse ? "" : " (not read in full)"}`));
  const said = answer.stances.map(stance => t(`${nameOf(stance.actor)}：${answerName(JSON.parse(stance.result))}`, `${nameOf(stance.actor)}: ${answerName(JSON.parse(stance.result))}`));
  const canResolve = answer.status === "pending" && review.me && review.me.roles.some(role => role === "resolve" || role === "owner");
  return h("div", { class: "scripture-span", dataset: { span: span.spanId, status: answer.status } },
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
    said.length ? h("p", { class: answer.status === "pending" ? "secondary pending-note" : "secondary",
      text: (answer.status === "pending" ? t("意见不一致 · ", "Reviewers disagree · ") : answer.status === "resolved" ? t(`已裁决（${nameOf(answer.resolvedBy)}）· `, `Resolved (${nameOf(answer.resolvedBy)}) · `) : "") + said.join(t("；", "; ")) }) : null,
    folded.blocked.length ? h("p", { class: "secondary pending-note", text: list([...new Set(folded.blocked)].map(code => BLOCKERS[code](1))) }) : null,
    h("div", { class: "row-tools" }, button("confirmed", answerName("confirmed")), button("as_spoken", answerName("as_spoken")),
      canResolve ? [h("button", { type: "button", class: "small", "data-act": "settle-confirmed", text: t("裁决：是读经", "Resolve: it is a reading") }),
        h("button", { type: "button", class: "small", "data-act": "settle-as_spoken", text: t("裁决：按原话", "Resolve: as spoken") })] : null));
}

function attention(row) {
  const folded = byId.get(row.id);
  return folded.text.status === "pending" || folded.cut.status === "pending" || folded.blocked.length > 0 || folded.text.status === "machine_changed"
    || (folded.text.status === "derived" && folded.lineage && folded.lineage.kind === "split" && shared.policy.derivedSplit === "confirm");
}
const touchedBy = (row, test) => {
  const folded = byId.get(row.id);
  return [...folded.text.stances, ...folded.cut.stances.filter(stance => !stance.implicit)].some(stance => test(stance.actor));
};

function matches(row) {
  const f = view.filter;
  if (f === "flagged" && !row.flags.length) return false;
  if (f === "mine" && !touchedBy(row, actor => actor === myActor())) return false;
  if (f === "others" && !touchedBy(row, actor => actor !== myActor())) return false;
  if (f === "pending" && !attention(row)) return false;
  if (f === "unheard" && !(row.flags.length && !heard.has(row.id))) return false;
  if (FLAGS[f] && !row.flags.includes(f)) return false;
  const q = view.query.trim().toLowerCase();
  return !q || row.id.toLowerCase().includes(q) || textShown(row).toLowerCase().includes(q);
}

// One candidate wording of a sentence that reviewers do not agree on yet.
function candidate(row, item, canResolve) {
  const target = item.base ? "base" : item.proposalIds[0];
  const agreed = item.by.includes(myActor());
  return h("div", { class: "candidate", dataset: { target } },
    h("p", { class: "text", lang: "en", text: item.text }),
    h("p", { class: "secondary", text: (item.base ? t("原文", "As transcribed") : t("改字", "Reworded")) + (item.by.length ? ` · ${names(item.by)}` : "") }),
    h("div", { class: "row-tools" },
      h("button", { type: "button", class: "small", "data-act": "agree", "aria-pressed": String(agreed), disabled: !open(), text: t("同意这一版", "Agree with this one") }),
      canResolve ? h("button", { type: "button", class: "small", "data-act": "settle", disabled: !open(), text: t("裁决：用这一版", "Resolve: use this one") }) : null));
}

function rowElement(row) {
  const index = rows.indexOf(row), folded = byId.get(row.id), text = folded.text, cut = folded.cut;
  const removed = cut.status !== "pending" && cut.result === "remove", joined = cut.status !== "pending" && cut.result === "join";
  const replaced = (text.status === "agreed" || text.status === "resolved") && text.result !== folded.key;
  const editing = view.editing === row.id && open();
  const myCut = mine(cut.stances).find(stance => !stance.implicit);
  const iActed = touchedBy(row, actor => actor === myActor());
  const canResolve = Boolean(review.me) && review.me.roles.some(role => role === "resolve" || role === "owner");
  const flags = row.flags.map(f => h("span", { class: `flag ${FLAGS[f][1]}`, text: FLAGS[f][0] }));
  if (replaced) flags.push(h("span", { class: "flag good", text: t(`改字 · ${names(text.endorsers)}`, `Reworded · ${names(text.endorsers)}`) }));
  else if (text.status === "agreed" && text.endorsers.length) flags.push(h("span", { class: "flag", text: t(`已确认 · ${names(text.endorsers)}`, `Confirmed · ${names(text.endorsers)}`) }));
  if (text.status === "resolved") flags.push(h("span", { class: "flag good", text: t(`已裁决 · ${nameOf(text.resolvedBy)}`, `Resolved · ${nameOf(text.resolvedBy)}`) }));
  if (text.status === "pending") flags.push(h("span", { class: "flag bad", text: PENDING[text.reason] || PENDING.disagree }));
  if (text.status === "machine_changed") flags.push(h("span", { class: "flag bad", text: t("审核之后被机器改过，请确认", "Changed by the machine after review; please confirm") }));
  if (text.status === "derived") flags.push(h("span", { class: "flag warn", text: folded.lineage.kind === "split"
    ? t("按经节切出，文字没变，请确认一次", "Cut out at a verse, words unchanged; please confirm once") : t("由已审的句子合并而成", "Merged from reviewed sentences") }));
  if (joined) flags.push(h("span", { class: "flag good", text: t(`并入上一句 · ${names(cut.by)}`, `Merged into previous · ${names(cut.by)}`) }));
  if (removed) flags.push(h("span", { class: "flag bad", text: t(`删除 · ${names(cut.by)}`, `Deleted · ${names(cut.by)}`) }));
  if (cut.status === "pending") flags.push(h("span", { class: "flag bad", text: t(`删除／合并／保留意见不一致：${cut.stances.map(stance => `${nameOf(stance.actor)} ${CUTS[stance.result]}`).join("，")}`,
    `Reviewers disagree on the cut: ${cut.stances.map(stance => `${nameOf(stance.actor)} ${CUTS[stance.result]}`).join(", ")}`) }));
  for (const code of new Set(folded.blocked)) flags.push(h("span", { class: "flag bad", text: BLOCKERS[code](1) }));
  if (view.marked.has(row.id)) flags.push(h("span", { class: "flag bad", text: view.marked.get(row.id) }));
  if (heard.has(row.id)) flags.push(h("span", { class: "flag", text: t("已听", "Heard") }));
  const act = (name, label, pressed) => h("button", { type: "button", class: "small", "data-act": name,
    "aria-pressed": pressed === undefined ? null : String(pressed), disabled: !open(), text: label });
  const undecided = text.status === "pending" && text.candidates.length > 0;
  const notes = text.stances.filter(stance => stance.act === "flag").map(stance => {
    const record = review.records().find(item => item.event.eventId === stance.eventId);
    return t(`${nameOf(stance.actor)} 有疑问${record && record.event.note ? `：${record.event.note}` : ""}`, `${nameOf(stance.actor)} flagged this${record && record.event.note ? `: ${record.event.note}` : ""}`);
  });
  const needsConfirm = text.status === "derived" || text.status === "machine_changed";
  return h("article", { class: `row${row.flags.length ? " flagged" : ""}${removed ? " dropped" : ""}${attention(row) ? " attention" : ""}`, id: `row-${row.id}`,
    dataset: { id: row.id, text: text.status, cut: cut.status } },
    spanOf(row) && spanOf(row).sourceUnitIds[0] === row.id ? spanPanel(spanOf(row)) : null,
    h("div", { class: "row-head" },
      h("span", { class: "id", text: row.id }),
      h("span", { text: t(`${fmtClock(row.start)} · ${row.seconds.toFixed(1)} 秒`, `${fmtClock(row.start)} · ${row.seconds.toFixed(1)} s`) }), ...flags),
    editing ? h("textarea", { class: "edit", lang: "en", "aria-label": t(`${row.id} 的英文`, `English text of ${row.id}`), text: textShown(row) })
      : (undecided ? null : h("p", { class: "text", lang: "en", text: textShown(row) })),
    undecided && !editing ? h("div", { class: "candidates" }, text.candidates.map(item => candidate(row, item, canResolve))) : null,
    replaced ? h("p", { class: "before", lang: "en", text: row.english }) : (row.before ? h("p", { class: "before", lang: "en", text: row.before }) : null),
    notes.length ? h("p", { class: "secondary pending-note", text: notes.join(t("；", "; ")) }) : null,
    row.secondPass ? h("p", { class: "secondary", lang: "en", text: t(`第二遍转写：${row.secondPass}`, `Second pass: ${row.secondPass}`) }) : null,
    h("div", { class: "row-tools" },
      playButton(row.audio, "▶", t("听这一句的原声", "Hear the original audio for this sentence")),
      editing ? [act("save", t("保存", "Save")), act("cancel", t("取消", "Cancel"))] : act("edit", t("改字", "Edit text")),
      needsConfirm && !editing ? act("confirm", t("确认这一句", "Confirm this sentence")) : null,
      row.secondPass && !editing ? act("use-second", t("采用第二遍", "Use second pass")) : null,
      index > 0 ? act("merge", t("并入上一句", "Merge into previous"), Boolean(myCut && myCut.result === "join")) : null,
      act("drop", t("删除", "Delete"), Boolean(myCut && myCut.result === "remove")),
      cut.status === "pending" || (removed && !cut.by.includes(myActor())) ? act("keep", t("保留这一句", "Keep this sentence"), Boolean(myCut && myCut.result === "keep")) : null,
      act("flag", t("有疑问", "Flag"), mine(text.stances).some(stance => stance.act === "flag")),
      iActed ? act("reset", t("撤回我的意见", "Take back my input")) : null));
}
const CUTS = { remove: t("删除", "delete"), join: t("并入上一句", "merge"), keep: t("保留", "keep") };

function refreshShared() {
  shared = review.state();
  byId = new Map(shared.rows.map(row => [row.id, row]));
  spanById = new Map(shared.spans.map(span => [span.spanId, span]));
  // "Heard": the sentences whose original audio this reviewer played to the end, from their own listen events.
  const played = new Set(review.records().filter(record => record.actor === myActor() && record.event.act === "listen").map(record => record.event.subject.key));
  heard = new Set(rows.filter(row => played.has(audioKey(row))).map(row => row.id));
}

function renderRows() {
  const shown = rows.filter(matches);
  const editingText = view.editing && $(`row-${view.editing}`) ? $(`row-${view.editing}`).querySelector("textarea") : null;
  const typed = editingText ? editingText.value : null, focused = editingText && document.activeElement === editingText;
  $("rows").replaceChildren(...shown.map(rowElement));
  if (typed !== null && $(`row-${view.editing}`)) {           // someone else's change arrived while typing: keep what was typed
    const box = $(`row-${view.editing}`).querySelector("textarea");
    if (box) { box.value = typed; if (focused) box.focus(); }
  }
  $("shown").textContent = t(`显示 ${shown.length} / ${rows.length} 句`, `Showing ${shown.length} of ${rows.length}`);
}

// Who is on this step, what has been saved, and whether the step is still open.
function renderPeople() {
  const box = $("people");
  if (!box) return;
  const status = review.status, waiting = review.waiting();
  const me = shared.participants.find(person => person.actor === myActor());
  const lines = shared.participants.map(person => h("li", { dataset: { done: String(person.done) } },
    h("strong", { text: nameOf(person.actor) }),
    ` ${person.done ? t("已审完", "finished") : t("还在审", "still reviewing")} · ${t(`最近操作 ${fmtWhen(person.lastAt)}`, `last action ${fmtWhen(person.lastAt)}`)}`));
  const saved = !review.live ? t("这一页的修改保存在这台设备上，提交时一并发出。", "Edits on this page are kept on this device and sent when the decision is submitted.")
    : status.offline ? t(`连不上制作系统：${waiting} 条修改留在这台设备上，连上后自动保存。`, `Can't reach the production system: ${count(waiting, "change")} kept on this device and saved as soon as it is back.`)
      : waiting ? t(`正在保存 ${waiting} 条修改……`, `Saving ${count(waiting, "change")}…`)
        : t("所有修改都已保存，其他审核者几秒内就能看到。", "Everything is saved; other reviewers see it within seconds.");
  box.replaceChildren(...[
    h("p", { class: "small", id: "save-state", dataset: { waiting: String(waiting), offline: String(Boolean(status.offline)) }, text: saved }),
    review.live && !status.canStore ? h("p", { class: "small pending-note", text: t("这个浏览器不能在本机暂存（可能是无痕模式）：断网时关掉页面，没发出的修改会丢。",
      "This browser can't keep changes on the device (private mode?): closing the page while offline loses what was not sent.") }) : null,
    review.live && !review.me ? h("p", { class: "small pending-note", text: t("这个账号不在审核者名单里：操作会保存，但不计入审核结果。需要参与请联系制作负责人。",
      "This account is not on the reviewer list: what is done here is saved but does not count. Please contact the production lead to be added.") }) : null,
    status.refused.length ? h("p", { class: "small pending-note", text: t(`有 ${status.refused.length} 条修改没有被接受，请刷新页面。`, `${count(status.refused.length, "change")} not accepted. Please refresh the page.`) }) : null,
    lines.length ? h("ul", { class: "people" }, lines) : h("p", { class: "small muted", text: t("还没有人动过这张表。", "Nobody has worked on this transcript yet.") }),
    review.live && review.me ? h("button", { type: "button", class: "small", id: "done-toggle", "aria-pressed": String(Boolean(me && me.done)), disabled: !open(),
      text: me && me.done ? t("我审完了 ✓（再操作会自动取消）", "I'm done ✓ (acting again undoes this)") : t("我审完了", "I'm done reviewing") }) : null].filter(Boolean));
}

// The step ended or moved on while this page was open: stop taking input and say what happened.
async function followGate() {
  const status = review.status;
  if (closed || !review.live) return;
  if (status.outdated) {
    closed = true;
    notice(t("页面版本旧", "This page is out of date"), t("制作系统已经更新。已做的审核都已保存，请刷新页面再继续。", "The production system was updated. Everything reviewed so far is saved; please refresh to continue."));
  } else if (status.revision !== gate.revision) {
    closed = true;
    notice(t("有新版本", "A new version is ready"), t(`这张表已更新到第 ${status.revision} 版。已做的审核都保留着，会跟到新版本里。`,
      `The transcript is now at version ${status.revision}. Everything reviewed so far is kept and carries over to it.`));
  } else if (status.state !== "open" && gate.state === "open") {
    closed = true;
    try { await refreshGate(gate); } catch { gate.state = status.state; }
    const last = gate.lastDecision;
    notice(t("这一步已经提交", "This step has been submitted"), last
      ? t(`${last.reviewer || "另一位审核者"} 在 ${fmtWhen(last.submittedAt)} 提交了决定。之后的操作仍会保存，并标为「批准之后到达」。`,
        `${last.reviewer || "Another reviewer"} submitted a decision at ${fmtWhen(last.submittedAt)}. Anything done after that is still saved, marked as arriving after the decision.`)
      : t("另一位审核者已经提交了决定。", "Another reviewer has submitted a decision."));
  } else return;
  renderRows();
  renderPeople();
  decision.refresh();
}
function notice(title, text) {
  const strip = $("label-strip");
  strip.dataset.state = "stale";
  strip.classList.remove("needs-review");
  strip.replaceChildren(h("strong", { text: title }), h("span", { text }),
    h("button", { type: "button", class: "small", id: "reload", text: t("刷新页面", "Refresh the page"), onclick: () => location.reload() }));
}

function update() {
  refreshShared();
  renderRows();
  renderPeople();
  if (decision) decision.refresh();
  followGate();
}

function onRowAction(event) {
  const button = event.target.closest("button[data-act]");
  if (!button || !open()) return;
  const id = button.closest(".row").dataset.id, row = rows.find(r => r.id === id), key = keyOf(row), folded = byId.get(id);
  const action = button.dataset.act, tableRow = review.table.rows[rows.indexOf(row)];
  const myCut = mine(folded.cut.stances).find(stance => !stance.implicit);
  view.marked.delete(id);
  if (action === "edit") view.editing = id;
  else if (action === "cancel") view.editing = null;
  else if (action === "save") {
    const typed = button.closest(".row").querySelector("textarea").value.replace(/\s+/g, " ").trim();
    view.editing = null;
    if (typed && typed !== textShown(row)) review.propose(tableRow, typed);
  } else if (action === "use-second") review.propose(tableRow, row.secondPass);
  else if (action === "confirm") review.act("text", key, "accept", { target: "base", seen: { rowId: id } });
  else if (action === "agree") review.act("text", key, "accept", { target: button.closest(".candidate").dataset.target, seen: { rowId: id } });
  else if (action === "settle") {
    const target = button.closest(".candidate").dataset.target;
    review.act("text", key, "resolve", { dimension: "text", result: { target }, covers: folded.text.stances.map(stance => stance.eventId), seen: { rowId: id } });
  } else if (action === "merge") myCut && myCut.result === "join" ? review.retract("text", key, "cut") : review.act("text", key, "join", { seen: { rowId: id } });
  else if (action === "drop") myCut && myCut.result === "remove" ? review.retract("text", key, "cut") : review.act("text", key, "remove", { seen: { rowId: id } });
  else if (action === "keep") myCut && myCut.result === "keep" ? review.retract("text", key, "cut") : review.act("text", key, "keep", { seen: { rowId: id } });
  else if (action === "flag") mine(folded.text.stances).some(stance => stance.act === "flag") ? review.retract("text", key, "text") : review.act("text", key, "flag", { seen: { rowId: id } });
  else if (action === "reset") { review.retract("text", key, "text"); review.retract("text", key, "cut"); }
  else if (action.startsWith("scripture-") || action.startsWith("settle-")) {
    const span = spans.find(item => item.spanId === button.closest(".scripture-span").dataset.span), answer = spanById.get(span.spanId).answer;
    const value = action.slice(action.indexOf("-") + 1);
    if (action.startsWith("settle-")) review.act("span", spanKey(span), "resolve", { dimension: "answer", result: { value }, covers: answer.stances.map(stance => stance.eventId) });
    else {
      const my = mine(answer.stances)[0];
      my && JSON.parse(my.result) === value ? review.retract("span", spanKey(span), "answer") : review.act("span", spanKey(span), "answer", { value });
    }
  }
  update();
  if (action === "edit") $(`row-${id}`).querySelector("textarea").focus();
}

// The changes of other reviewers that an approval would put into effect, for the confirmation dialog.
function othersChanges() {
  const lines = [], perPerson = new Map();
  const add = (actor, kind) => { const entry = perPerson.get(actor) || { text: 0, cut: 0 }; entry[kind] += 1; perPerson.set(actor, entry); };
  for (const row of rows) {
    const folded = byId.get(row.id);
    const replaced = (folded.text.status === "agreed" || folded.text.status === "resolved") && folded.text.result !== folded.key;
    // only what the person submitting did not put their own name to
    if (replaced && !folded.text.endorsers.includes(myActor())) for (const actor of folded.text.endorsers) add(actor, "text");
    const cut = folded.cut.status !== "pending" ? folded.cut.result : null;
    if ((cut === "remove" || cut === "join") && others(folded.cut.by).length && !folded.cut.by.includes(myActor())) {
      for (const actor of others(folded.cut.by)) add(actor, "cut");
      lines.push(t(`${names(folded.cut.by)} ${cut === "remove" ? "删除" : "并入上一句"} ${row.id}：${row.english}`,
        `${names(folded.cut.by)} ${cut === "remove" ? "deleted" : "merged into the previous sentence"} ${row.id}: ${row.english}`));
    }
  }
  const total = [...perPerson.values()].reduce((sum, entry) => sum + entry.text + entry.cut, 0);
  const summary = [...perPerson.entries()].map(([actor, entry]) => t(`${nameOf(actor)}：改字 ${entry.text} 句，删除或合并 ${entry.cut} 句`,
    `${nameOf(actor)}: ${entry.text} reworded, ${entry.cut} deleted or merged`));
  return { total, summary, lines };
}

function collect(verdict, { acknowledged = false } = {}) {
  const edits = shared.edits, counts = shared.counts;
  const replaced = Object.keys(edits.replace), merges = edits.mergeWithPrevious, drops = edits.drop;
  const kept = rows.length - drops.length - merges.length;
  const flagged = rows.filter(r => r.flags.length);
  const unheard = flagged.filter(r => !heard.has(r.id)).length;
  const unfinished = review.live ? shared.participants.filter(person => !person.done && person.actor !== myActor()) : [];
  const waiting = review.waiting();
  let blocked = null;
  if (closed) blocked = t("这一版现在不能提交，请刷新页面", "This version can no longer be submitted. Please refresh the page");
  else if (view.editing) blocked = t(`${view.editing} 还在编辑，请先保存或取消`, `${view.editing} is still being edited. Please save or cancel first`);
  else if (waiting) blocked = t(`还有 ${waiting} 条修改没有保存到制作系统，请稍等`, `${count(waiting, "change")} not saved to the production system yet. Please wait a moment`);
  else if (review.live && !review.me) blocked = t("这个账号不在审核者名单里，不能提交决定", "This account is not on the reviewer list and can't submit a decision");
  else if (verdict === "approved" && shared.blockers.length) {
    const first = shared.blockers[0];
    blocked = `${BLOCKERS[first.code](first.rows.length || first.spans.length)}${first.rows.length ? t(`（${list(first.rows.slice(0, 4))}${first.rows.length > 4 ? " 等" : ""}）`, ` (${list(first.rows.slice(0, 4))}${first.rows.length > 4 ? ", …" : ""})`) : ""}`
      + (shared.blockers.length > 1 ? t(`，另有 ${shared.blockers.length - 1} 项`, `, and ${shared.blockers.length - 1} more`) : "");
  } else if (verdict === "approved" && unfinished.length && shared.policy.approveWhileOthersUnfinished === "block") blocked = BLOCKERS.others_unfinished();
  const answers = shared.scripture;
  const confirmed = spans.filter(span => answers[span.spanId] === "confirmed");
  const recut = confirmed.some(span => span.kind === "direct_quote" && span.recutNeeded) || (confirmed.length > 0 && merges.length + drops.length > 0);
  const window = gate.data.summary.window;
  const heardIds = rows.map(r => r.id).filter(id => heard.has(id));
  const looked = new Set([...heardIds, ...rows.filter(row => touchedBy(row, actor => actor === myActor())).map(row => row.id)]);
  const affirms = Array.from(document.querySelectorAll("#affirms [data-affirm]"), item => item.dataset.affirm);
  const fromOthers = othersChanges();
  // The decision carries the shared state back. On a step that saves events the Mac compares it with
  // its own; on a step that still takes one decision it is what gets applied, as before.
  const approval = review.live
    ? { mode: "events", foldVersion: review.foldVersion, unfinished: unfinished.map(person => person.actor), approvedWithUnfinished: Boolean(acknowledged && unfinished.length),
      counts, changesFromOthers: fromOthers.total, units: rows.length, heardUnits: heardIds.length, flaggedUnits: flagged.length, flaggedUnheard: unheard }
    : { mode: "default_approve_unreviewed", units: rows.length, heardUnits: heardIds.length, editedUnits: replaced.length + merges.length + drops.length,
      lookedAtUnits: looked.size, flaggedUnits: flagged.length, flaggedUnheard: unheard };
  const who = review.live && counts.reviewers ? t(`${counts.reviewers} 位审核者表过态；`, `${count(counts.reviewers, "reviewer")} took part; `) : "";
  return {
    blocked,
    hasIssues: replaced.length + merges.length + drops.length > 0,
    acknowledge: review.live && unfinished.length ? t("他们还没审完，我仍然要提交", "They have not finished; submit anyway") : null,
    checks: Object.fromEntries(affirms.map(name => [name, verdict === "approved"])),
    payload: { edits: { replace: { ...edits.replace }, mergeWithPrevious: [...merges], drop: [...drops] }, heardUnitIds: heardIds, approval,
      ...(gate.data.scripture ? { scripture: { scriptureJsonSha256: gate.data.scripture.scriptureJsonSha256, spans: { ...answers } } } : {}) },
    client: { heardUnits: heardIds.length, flaggedUnits: flagged.length, flaggedUnheard: unheard },
    summary: [
      verdict === "approved" ? t(`批准英文表：修改后共 ${kept} 句`, `Approve the English transcript: ${count(kept, "sentence")} after edits`)
        : t("不批准，退回修改", "Not approved — sent back for changes"),
      t(`会生效的修改：改字 ${replaced.length} 句，并入上一句 ${merges.length} 句，删除 ${drops.length} 句`,
        `Edits that take effect: ${replaced.length} reworded, ${merges.length} merged into the previous sentence, ${drops.length} deleted`),
      fromOthers.total ? t(`其中来自其他审核者：${fromOthers.summary.join("；")}`, `Of these, from other reviewers: ${fromOthers.summary.join("; ")}`) : null,
      ...fromOthers.lines,
      unfinished.length ? t(`还没审完：${unfinished.map(person => `${nameOf(person.actor)}（最近操作 ${fmtWhen(person.lastAt)}）`).join("、")}`,
        `Not finished yet: ${unfinished.map(person => `${nameOf(person.actor)} (last action ${fmtWhen(person.lastAt)})`).join(", ")}`) : null,
      verdict === "approved"
        ? t(`${who}没有人动过、按默认通过的有 ${counts.defaultPassed} 句`, `${who}${counts.defaultPassed} sentence(s) nobody acted on pass by default`)
        : t(`原声已听 ${heardIds.length} 句；有标记的 ${flagged.length} 句里还有 ${unheard} 句没听`,
          `Heard ${heardIds.length}; ${unheard} of the ${flagged.length} flagged sentences not heard yet`),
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

// The service refused the decision and said what differs: mark those sentences, keep everything else.
async function onRefused(reply) {
  await review.sync();
  const details = reply.details || {};
  view.marked.clear();
  for (const item of details.differences || []) if (byId.has(item.id)) view.marked.set(item.id, t("提交时这一句刚有变化，请再看一眼", "This changed just as you submitted; please look again"));
  for (const blocker of details.blockers || []) for (const id of blocker.rows || []) view.marked.set(id, (BLOCKERS[blocker.code] || BLOCKERS.pending_text)(1));
  if (view.marked.size) { view.filter = "pending"; for (const other of $("filters").querySelectorAll("button")) other.setAttribute("aria-pressed", String(other.dataset.filter === "pending")); }
  update();
}

async function main() {
  gate = await loadGate("english");
  rows = gate.data.rows;
  spans = (gate.data.scripture && gate.data.scripture.spans) || [];
  review = createReview(gate, { demo, onChange: () => { if (decision) update(); }, onSignIn: signIn });
  // A reading answered on the version before keeps its answer: in live mode by its key; here by what the Mac carried over.
  if (!review.live) for (const span of spans) if (span.carried && !review.standing(spanKey(span), "answer").length) review.act("span", spanKey(span), "answer", { value: span.carried });
  refreshShared();
  const summary = gate.data.summary, flaggedAs = name => rows.filter(r => r.flags.includes(name)).length;
  if (gate.data.video && $("source-video")) { $("source-video").src = mediaUrl(gate, gate.data.video); $("source-video").hidden = false; }
  $("facts").replaceChildren(
    h("dt", { text: t("来源文件", "Source file") }), h("dd", { text: summary.fileName || "—" }),
    h("dt", { text: t("时长", "Length") }), h("dd", { text: fmtDuration(summary.durationSeconds) }),
    h("dt", { text: t("句子", "Sentences") }), h("dd", { text: t(`共 ${rows.length} 句，覆盖 ${fmtClock(rows[0].start)}–${fmtClock(rows[rows.length - 1].end)}`,
      `${count(rows.length, "sentence")}, covering ${fmtClock(rows[0].start)}–${fmtClock(rows[rows.length - 1].end)}`) }),
    h("dt", { text: t("转写", "Transcription") }), h("dd", { text: sent(summary, "transcription") || "—" }),
    h("dt", { text: t("建议重点看", "Worth a close look") }), h("dd", { text: t(
      `机器改过 ${flaggedAs("edited")} 句 · 两遍不一致 ${flaggedAs("disagree")} 句 · 数字／经文 ${flaggedAs("number")} 句 · 超过 12 秒 ${flaggedAs("long")} 句`,
      `${flaggedAs("edited")} machine-edited · ${flaggedAs("disagree")} where passes disagree · ${flaggedAs("number")} with numbers or Scripture · ${flaggedAs("long")} over 12 s`) }),
    ...(spans.length ? [h("dt", { text: t("读经", "Scripture readings") }), h("dd", { text: spans.map(span => `${KINDS[span.kind] || span.kind} ${span.displayRef}`).join(t("；", "; ")) })] : []));
  $("window-text").textContent = t(`登记的范围是 ${fmtClock(summary.window.start)}–${fmtClock(summary.window.end)}；范围之外的开头和结尾不翻译、不配音。`,
    `The registered range is ${fmtClock(summary.window.start)}–${fmtClock(summary.window.end)}; anything before or after it is not translated or dubbed.`);

  decision = setupDecision(gate, { collect, onRefused, onSubmitted: () => { closed = true; review.clearLocal(); } });
  update();
  review.start();

  createClipPlayer(gate, $("clip"), { onPlayed(button) {
    const id = button.closest(".row").dataset.id, row = rows.find(r => r.id === id);
    if (!heard.has(id)) review.act("audio", audioKey(row), "listen", { listen: { from: 0, to: Math.max(0.1, row.seconds), rate: 1, basis: "clip" }, seen: { rowId: id } });
  } });
  $("rows").addEventListener("click", onRowAction);
  $("people").addEventListener("click", event => {
    if (!event.target.closest("#done-toggle") || !open()) return;
    review.standing("gate", "declare").length ? review.retract("gate", "gate", "declare") : review.act("gate", "gate", "declare", { declare: "done" });
  });
  $("filters").addEventListener("click", event => {
    const button = event.target.closest("button[data-filter]");
    if (!button) return;
    view.filter = button.dataset.filter;
    for (const other of $("filters").querySelectorAll("button")) other.setAttribute("aria-pressed", String(other === button));
    renderRows();
  });
  $("search").addEventListener("input", event => { view.query = event.target.value; renderRows(); });
  // Leaving with changes that have not reached the Mac: they stay on this device and go out next time it is opened.
  window.addEventListener("beforeunload", event => { if (review.waiting()) { review.sync(); event.preventDefault(); } });
}

main().catch(showFatal);

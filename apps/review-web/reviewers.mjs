// What every page that saves review events shows about the people on the step: who is here, whether
// what they did is saved, "I'm done", and what happens when the step ends or moves on while the page
// is open. The pages give the words that are about their own content.
import { $, h, t, count, fmtWhen, refreshGate } from "./gate.mjs";

export function createPeople({ gate, review, shared, open, close, isClosed, words, onClosed }) {
  const startedOpen = gate.state === "open";
  const myActor = () => (review.me ? review.me.actor : null);

  // A reviewer's name as the page shows it: the roster's name, else the name they signed in with.
  function nameOf(actor) {
    if (actor === myActor()) return t("我", "me");
    const roster = (gate.events && gate.events.names) || {};
    if (roster[actor]) return roster[actor];
    const person = shared().participants.find(p => p.actor === actor);
    return (person && person.name) || actor;
  }

  function render() {
    const box = $("people");
    if (!box) return;
    const status = review.status, waiting = review.waiting(), people = shared().participants;
    const me = people.find(person => person.actor === myActor());
    const lines = people.map(person => h("li", { dataset: { done: String(person.done) } },
      h("strong", { text: nameOf(person.actor) }),
      ` ${person.done ? t("已审完", "finished") : t("还在审", "still reviewing")} · ${t(`最近操作 ${fmtWhen(person.lastAt)}`, `last action ${fmtWhen(person.lastAt)}`)}`));
    const saved = !review.live ? words.keptHere
      : status.offline ? t(`连不上制作系统：${waiting} 条修改留在这台设备上，连上后自动保存。`, `Can't reach the production system: ${count(waiting, "change")} kept on this device and saved as soon as it is back.`)
        : waiting ? t(`正在保存 ${waiting} 条修改……`, `Saving ${count(waiting, "change")}…`)
          : words.allSaved;
    box.replaceChildren(...[
      h("p", { class: "small", id: "save-state", dataset: { waiting: String(waiting), offline: String(Boolean(status.offline)) }, text: saved }),
      review.live && !status.canStore ? h("p", { class: "small pending-note", text: t("这个浏览器不能在本机暂存（可能是无痕模式）：断网时关掉页面，没发出的修改会丢。",
        "This browser can't keep changes on the device (private mode?): closing the page while offline loses what was not sent.") }) : null,
      review.live && !review.me ? h("p", { class: "small pending-note", text: t("这个账号不在审核者名单里：操作会保存，但不计入审核结果。需要参与请联系制作负责人。",
        "This account is not on the reviewer list: what is done here is saved but does not count. Please contact the production lead to be added.") }) : null,
      status.refused.length ? h("p", { class: "small pending-note", text: t(`有 ${status.refused.length} 条修改没有被接受，请刷新页面。`, `${count(status.refused.length, "change")} not accepted. Please refresh the page.`) }) : null,
      lines.length ? h("ul", { class: "people" }, lines) : h("p", { class: "small muted", text: words.nobodyYet }),
      review.live && review.me ? h("button", { type: "button", class: "small", id: "done-toggle", "aria-pressed": String(Boolean(me && me.done)), disabled: !open(),
        text: me && me.done ? t("我审完了 ✓（再操作会自动取消）", "I'm done ✓ (acting again undoes this)") : t("我审完了", "I'm done reviewing") }) : null].filter(Boolean));
  }

  function notice(title, text) {
    const strip = $("label-strip");
    strip.dataset.state = "stale";
    strip.classList.remove("needs-review");
    strip.replaceChildren(h("strong", { text: title }), h("span", { text }),
      h("button", { type: "button", class: "small", id: "reload", text: t("刷新页面", "Refresh the page"), onclick: () => location.reload() }));
  }

  // The step ended or moved on while this page was open: stop taking input and say what happened.
  async function follow() {
    const status = review.status;
    if (isClosed() || !review.live) return;
    if (status.outdated) {
      close();
      notice(t("页面版本旧", "This page is out of date"), t("制作系统已经更新。已做的审核都已保存，请刷新页面再继续。", "The production system was updated. Everything reviewed so far is saved; please refresh to continue."));
    } else if (status.revision !== gate.revision) {
      close();
      notice(t("有新版本", "A new version is ready"), words.newVersion(status.revision));
    } else if (startedOpen && status.state !== "open" && (gate.state === "open" || gate.state === "submitted")) {
      // The status-only poll may learn about a peer submission before the event stream.
      // Own submissions have already closed this editor via onSubmitted.
      close();
      try { await refreshGate(gate); } catch { gate.state = status.state; }
      if (gate.state !== "submitted") { onClosed(); return; } // keep the newer applied/refused state
      const last = gate.lastDecision;
      notice(t("这一步已经提交", "This step has been submitted"), last
        ? t(`${last.reviewer || "另一位审核者"} 在 ${fmtWhen(last.submittedAt)} 提交了决定。之后的操作仍会保存，并标为「批准之后到达」。`,
          `${last.reviewer || "Another reviewer"} submitted a decision at ${fmtWhen(last.submittedAt)}. Anything done after that is still saved, marked as arriving after the decision.`)
        : t("另一位审核者已经提交了决定。", "Another reviewer has submitted a decision."));
    } else return;
    onClosed();
  }

  // "I'm done": said once, taken back by acting again or by pressing it again.
  function bind() {
    const box = $("people");
    if (!box) return;
    box.addEventListener("click", event => {
      if (!event.target.closest("#done-toggle") || !open()) return;
      if (review.standing("gate", "declare").length) review.retract("gate", "gate", "declare");
      else review.act("gate", "gate", "declare", { declare: "done" });
    });
  }

  return { myActor, nameOf, render, notice, follow, bind };
}

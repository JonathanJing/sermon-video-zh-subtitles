// Several reviewers on the steps made of a few answers, in a real browser against the real service.
// Run by tests/test_review_web_browser.py:
//   node tests/browser/answers_several_reviewers.mjs <base url> <production>
// The kickoff decisions: each choice is saved as it is made, a different choice has to be settled,
// and a decision whose default changed is the only one asked again. The check after publishing:
// two people each look at a language. The publish authorization: an opinion that arrived after an
// approval has to be ticked. Prints one JSON line with what was seen; exits non-zero on the first
// thing that is not as expected.
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const [base, production] = process.argv.slice(2);
const WAIT = { timeout: 20000 };                 // a page reads the other reviewer's events every 5 seconds
const url = (page, gate) => `${base}/${page}.html?production=${encodeURIComponent(production)}&gate=${encodeURIComponent(gate)}`;

const browser = await chromium.launch();
const problems = [];
async function reviewer(login, name, address, ready) {
  const context = await browser.newContext({ extraHTTPHeaders: { "Tailscale-User-Login": login, "Tailscale-User-Name": name }, viewport: { width: 420, height: 900 } });
  const page = await context.newPage();
  page.on("console", message => { if (message.type() === "error") problems.push(`${name}: ${message.text()}`); });
  page.on("pageerror", error => problems.push(`${name}: ${error.message}`));
  await page.goto(address);
  await page.locator(ready).first().waitFor(WAIT);
  return { context, page, saved: () => page.locator('#save-state[data-waiting="0"][data-offline="false"]').waitFor(WAIT) };
}

try {
  const seen = {};

  // ---- kickoff
  {
    const ann = await reviewer("ann@example.com", "Ann", url("decisions", "l0.decisions"), "#choices .row");
    const ben = await reviewer("ben@example.com", "Ben", url("decisions", "l0.decisions"), "#choices .row");
    const pressed = (who, key, value) => who.page.locator(`#choices button[data-key="${key}"][data-value="${value}"][aria-pressed="true"]`);

    // 0. The title's default changed since Cam chose a wording: only the title is asked again, with Cam's wording filled in.
    const asked = ann.page.locator("#note-title .other-mark");
    await asked.waitFor(WAIT);
    assert.match(await asked.innerText(), /中文讲题：这一项给出的默认值变了，需要重新确认。上次Cam选的是「主必再来」，已经填好；新的默认值是「演示讲题（修订）」/);
    assert.equal(await ann.page.locator("#note-title .other-mark").count(), 1, "the Korean and Spanish titles did not change");
    assert.equal(await ann.page.locator('#titles input[data-title-locale="zh-Hans"]').inputValue(), "主必再来");
    assert.equal(await ann.page.locator("#approve").isDisabled(), true);
    assert.match(await ann.page.locator("#hint").innerText(), /有 1 项的默认值变了，需要重新确认：中文讲题/);
    assert.equal(await ann.page.locator("#choices .other-mark").count(), 0, "nothing else is asked again");
    await ann.page.locator('button[data-confirm-field="title:zh-Hans"]').click();
    await ann.saved();
    await ann.page.locator("#approve:not([disabled])").waitFor(WAIT);
    await ben.page.locator("#note-title", { hasText: "Ann选的" }).waitFor(WAIT);
    seen.onlyTheChangedDefaultIsAskedAgain = true;

    // 1. Ann drops a language. It is saved at once and Ben's form follows.
    await ann.page.locator('#choices button[data-key="locales"][data-value="es"]').click();
    await ann.saved();
    await ben.page.locator('#choices button[data-key="locales"][data-value="es"][aria-pressed="false"]').waitFor(WAIT);
    await ben.page.locator("#choices", { hasText: "Ann选的" }).waitFor(WAIT);
    assert.equal(await ben.page.locator('#titles input').count(), 2, "the Spanish title is no longer asked for");
    seen.aChoiceIsSharedAtOnce = true;

    // 2. Ben types a Korean title; Ann sees it without reloading.
    await ben.page.locator('#titles input[data-title-locale="ko"]').fill("주께서 다시 오신다");
    await ben.page.locator('#titles input[data-title-locale="ko"]').blur();
    await ben.saved();
    await ann.page.waitForFunction(() => document.querySelector('#titles input[data-title-locale="ko"]').value === "주께서 다시 오신다", null, WAIT);
    assert.equal(await ann.page.locator('#titles input[data-title-locale="zh-Hans"]').inputValue(), "主必再来", "Ben's edit kept the wording Ann confirmed");
    seen.typedTextArrives = true;

    // 3. They choose differently on one decision: nobody can start production until it is settled.
    await ben.page.locator('#choices button[data-key="sync"][data-value="independent"]').click();
    await ben.saved();
    await pressed(ann, "sync", "independent").waitFor(WAIT);
    await ann.page.locator('#choices button[data-key="sync"][data-value="synced"]').click();
    await ann.saved();
    for (const who of [ann, ben]) {
      await who.page.locator("#choices .other-mark", { hasText: "选的不一样" }).waitFor(WAIT);
      await who.page.locator("#approve[disabled]").waitFor(WAIT);
    }
    assert.match(await ben.page.locator("#hint").innerText(), /有 1 项选的不一样，需要先定下来：同步/);
    assert.equal(await pressed(ben, "sync", "independent").count(), 1, "each form keeps its own choice while they differ");
    await ben.page.locator('#choices .other-mark button', { hasText: "我也选「跟视频同步」" }).click();
    await ben.saved();
    for (const who of [ann, ben]) await pressed(who, "sync", "synced").waitFor(WAIT);
    await ann.page.locator("#approve:not([disabled])").waitFor(WAIT);
    seen.aDifferentChoiceHasToBeSettled = true;

    // 4. Ann is done; Ben starts production with what the two of them chose.
    await ann.page.locator("#done-toggle").click();
    await ann.saved();
    await ben.page.locator('#people li[data-done="true"]', { hasText: "Ann" }).waitFor(WAIT);
    await ben.page.locator("#approve").click();
    const summary = await ben.page.locator("#confirm-summary").innerText();
    assert.match(summary, /整期 · 中文、韩语 · 跟视频同步 · 正式页/);
    assert.match(summary, /谁选的：.*语言：Ann/);
    // Cam, who chose a title on the earlier version, never said they were done: that takes one more press.
    assert.match(summary, /还没填完：Cam/);
    assert.equal(await ben.page.locator("#confirm-send").isDisabled(), true);
    await ben.page.locator("#confirm-acknowledge").click();
    await ben.page.locator("#confirm-send").click();
    await ben.page.locator("#result:not([hidden])").waitFor(WAIT);
    await ann.page.locator("#label-strip", { hasText: "这一步已经提交" }).waitFor(WAIT);
    seen.kickoffDecidedTogether = true;
    await ann.context.close();
    await ben.context.close();
  }

  // ---- the publish authorization: one decision, with the late opinion ticked
  {
    const owner = await reviewer("ann@example.com", "Ann", url("publish", "l4.publish.authorization"), "#late-opinions .row");
    assert.equal(await owner.page.locator("#approve").isDisabled(), true);
    assert.match(await owner.page.locator("#hint").innerText(), /有 1 项批准之后收到的意见还没有勾选/);
    await owner.page.locator('#late-opinions input[type="checkbox"]').check();
    await owner.page.locator("#approve").click();
    assert.match(await owner.page.locator("#confirm-summary").innerText(), /批准之后收到的 1 项意见已看过/);
    await owner.page.locator("#confirm-send").click();
    await owner.page.locator("#result:not([hidden])").waitFor(WAIT);
    seen.aLateOpinionIsTickedBeforePublishing = true;
    await owner.context.close();
  }

  // ---- the check after publishing
  {
    const ann = await reviewer("ann@example.com", "Ann", url("confirm", "l4.device-confirm"), ".confirm-item");
    const ben = await reviewer("ben@example.com", "Ben", url("confirm", "l4.device-confirm"), ".confirm-item");
    const item = (who, id) => who.page.locator(`#item-${id}`);

    // 1. Each takes a language. What one marked shows on the other's page, under their name.
    await item(ann, "zh-Hans-plays").locator('button[data-value="ok"]').click();
    await item(ann, "zh-Hans-captions").locator('button[data-value="ok"]').click();
    await item(ben, "ko-plays").locator('button[data-value="ok"]').click();
    await item(ben, "ko-captions").locator('button[data-value="problem"]').click();
    await item(ben, "ko-captions").locator("input").fill("字幕慢了两句");
    await item(ben, "ko-captions").locator("input").blur();
    await ben.saved();
    await ann.saved();
    await item(ann, "ko-captions").locator(".looked", { hasText: "Ben：有问题（字幕慢了两句）" }).waitFor(WAIT);
    await item(ben, "zh-Hans-plays").locator(".looked", { hasText: "Ann：正常" }).waitFor(WAIT);
    assert.equal(await ann.page.locator("#approve").isDisabled(), true);
    assert.match(await ann.page.locator("#hint").innerText(), /有 1 项标了「有问题」/);
    seen.eachTookALanguage = true;

    // 2. Ann opens the Korean page as well and the captions are fine for her: the two results differ.
    await item(ann, "ko-captions").locator('button[data-value="ok"]').click();
    await ann.saved();
    for (const who of [ann, ben]) await item(who, "ko-captions").locator(".other-mark", { hasText: "看到的结果不一致" }).waitFor(WAIT);
    assert.match(await ann.page.locator("#hint").innerText(), /有 1 项看到的结果不一致/);
    assert.equal(await item(ann, "ko-captions").locator("button[data-settle]").count(), 0, "a reviewer does not settle it alone");
    seen.differingResultsBlock = true;

    // 3. Ben looks again, it was his connection: he changes his mark, and Ann submits for both.
    await item(ben, "ko-captions").locator('button[data-value="ok"]').click();
    await ben.saved();
    await ann.page.locator("#approve:not([disabled])").waitFor(WAIT);
    assert.match(await ann.page.locator("#hint").innerText(), /已看过 4 项；没标的 8 项按正常记录/);
    await ann.page.locator("#approve").click();
    const summary = await ann.page.locator("#confirm-summary").innerText();
    assert.match(summary, /中文：我 看过/);
    assert.match(summary, /韩语：(我、Ben|Ben、我) 看过/);
    assert.match(summary, /西班牙语：没有人标过，全部按默认正常/);
    assert.equal(await ann.page.locator("#confirm-send").isDisabled(), true, "Ben has not said he is done");
    await ann.page.locator("#confirm-acknowledge").click();
    await ann.page.locator("#confirm-send").click();
    await ann.page.locator("#result:not([hidden])").waitFor(WAIT);
    await ben.page.locator("#label-strip", { hasText: "这一步已经提交" }).waitFor(WAIT);
    seen.confirmedForBoth = true;
  }

  assert.deepEqual(problems, []);
  console.log(JSON.stringify({ seen }));
} finally {
  await browser.close();
}

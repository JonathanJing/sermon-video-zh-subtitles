// Two reviewers on one track review at the same time, in a real browser against the real service,
// playing a real (short) audio file. Run by tests/test_review_web_browser.py:
//   node tests/browser/track_two_reviewers.mjs <base url> <production> <gate id>
// Each hears a part of the track; the page adds the two up, says so, and never shows either of them
// as having heard all of it. Prints one JSON line with what was seen; exits non-zero on the first
// thing that is not as expected.
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const [base, production, gateId] = process.argv.slice(2);
const url = `${base}/track.html?production=${encodeURIComponent(production)}&gate=${encodeURIComponent(gateId)}`;
const WAIT = { timeout: 20000 };                 // a page reads the other reviewer's events every 5 seconds

const browser = await chromium.launch({ args: ["--autoplay-policy=no-user-gesture-required"] });
const problems = [];
async function reviewer(login, name) {
  const context = await browser.newContext({ extraHTTPHeaders: { "Tailscale-User-Login": login, "Tailscale-User-Name": name }, viewport: { width: 420, height: 900 } });
  const page = await context.newPage();
  page.on("console", message => { if (message.type() === "error") problems.push(`${name}: ${message.text()}`); });
  page.on("pageerror", error => problems.push(`${name}: ${error.message}`));
  await page.goto(url);
  await page.locator("#rows .row").first().waitFor(WAIT);
  return { context, page, row: id => page.locator(`#row-${id}`), saved: () => page.locator('#save-state[data-waiting="0"][data-offline="false"]').waitFor(WAIT),
    position: () => page.evaluate(() => document.getElementById("track").currentTime),
    until: seconds => page.waitForFunction(at => document.getElementById("track").currentTime >= at, seconds, WAIT) };
}

try {
  const seen = {};

  // 0. A step without review events (here the page's own demo): marks stay on the device and the
  //    decision is the one such a step has always taken.
  {
    const page = await (await browser.newContext({ viewport: { width: 420, height: 900 } })).newPage();
    page.on("pageerror", error => problems.push(`demo: ${error.message}`));
    await page.goto(`${base}/track.html?demo=1`);
    await page.locator("#rows .row").first().waitFor(WAIT);
    assert.equal(await page.locator("#done-toggle").count(), 0, "nobody to tell");
    assert.match(await page.locator("#save-state").innerText(), /保存在这台设备上/);
    const row = page.locator("#rows .row").nth(1);
    await row.locator('button[data-act="issue"]').click();
    await row.locator('button[data-tag="translation"]').click();
    await row.locator(".issue-note").fill("漏了一个否定");
    await row.locator(".issue-note").blur();
    await page.locator("#request-changes").click();
    await page.locator("#confirm-send").click();
    const sent = JSON.parse(await page.locator("#result pre.json").innerText());
    const unit = sent.payload.issueIds[0];
    assert.deepEqual(sent.payload.rows[unit], { verdict: "issue", tags: ["translation"], note: "漏了一个否定" });
    assert.equal(sent.payload.approval.mode, "default_approve_unmarked");
    assert.deepEqual([sent.payload.listening.mode, sent.payload.listening.basis, sent.payload.listening.declaredWholeTrackElsewhere], ["partial", "measured", false]);
    assert.equal(sent.verdict, "changes_requested");
    await page.context().close();
    seen.aStepWithoutEventsSendsWhatItAlwaysSent = true;
  }

  const ann = await reviewer("ann@example.com", "Ann"), ben = await reviewer("ben@example.com", "Ben");

  // 1. Ann plays the first half and stops. What she heard is saved while she listens, and Ben sees it.
  assert.equal(await ann.page.locator("#approve").isDisabled(), true, "a flagged sentence nobody has heard");
  await ann.page.evaluate(() => document.getElementById("track").play());
  await ann.until(6.6);
  await ann.page.evaluate(() => document.getElementById("track").pause());
  await ann.saved();
  await ann.row("s0001").locator('.flag[data-heard]', { hasText: "我已听" }).waitFor(WAIT);
  await ben.row("s0002").locator('.flag[data-heard]', { hasText: "Ann 已听" }).waitFor(WAIT);
  assert.equal(await ben.row("s0004").locator(".flag[data-heard]").count(), 0);
  assert.match(await ann.page.locator("#coverage-text").innerText(), /听审方式：只听标记/);
  seen.benSawWhatAnnHeard = true;

  // 2. Ben does not have to ask where Ann stopped: one tap plays from the next part nobody has heard.
  await ben.page.locator("#next-gap").click();
  const startedAt = await ben.position();
  assert.ok(startedAt >= 5.5 && startedAt < 7, `started at the third sentence, not at ${startedAt}`);
  await ben.page.waitForFunction(() => document.getElementById("track").ended, null, WAIT);
  await ben.saved();
  for (const who of [ann, ben]) await who.page.locator("#coverage-text", { hasText: "2 位审核者合计，没有人单独听完" }).waitFor(WAIT);
  assert.match(await ben.page.locator("#coverage-short").innerText(), /所有审核者合计 1 倍速已听 100%/);
  assert.equal(await ben.page.locator("#mine-line").isVisible(), true);
  assert.match(await ben.page.locator("#coverage-mine-short").innerText(), /其中我听了 (4\d|5\d)%/);
  assert.equal(await ben.page.locator("#listeners li").count(), 2);
  seen.twoHalvesMakeAWholeAndThePageSaysSo = true;

  // 3. Ben marks a problem. It is saved at once; Ann sees whose it is and cannot approve past it.
  await ben.row("s0004").locator('button[data-act="issue"]').click();
  await ben.row("s0004").locator('button[data-tag="audio"]').click();
  await ben.row("s0004").locator(".issue-note").fill("结尾有杂音");
  await ben.row("s0004").locator(".issue-note").blur();
  await ben.saved();
  await ann.row("s0004").locator(".other-mark", { hasText: "Ben 标了问题：音质：结尾有杂音" }).waitFor(WAIT);
  assert.equal(await ann.page.locator("#approve").isDisabled(), true);
  assert.match(await ann.page.locator("#hint").innerText(), /有 1 句标了问题/);
  assert.equal(await ann.row("s0004").locator('button[data-act="dismiss"]').count(), 0, "a reviewer cannot set another reviewer's mark aside");
  seen.aMarkIsSharedAndBlocks = true;

  // 4. Ben takes the mark back; Ann says she is done; Ben approves a track neither of them heard alone.
  await ben.row("s0004").locator('button[data-act="issue"]').click();
  await ben.saved();
  await ann.page.locator("#approve:not([disabled])").waitFor(WAIT);
  await ann.page.locator("#done-toggle").click();
  await ann.saved();
  await ben.page.locator('#people li[data-done="true"]', { hasText: "Ann" }).waitFor(WAIT);
  await ben.page.locator("#approve").click();
  const summary = await ben.page.locator("#confirm-summary").innerText();
  assert.match(summary, /整轨（2 位审核者合计，没有人单独听完）/);
  assert.match(summary, /各人按 1 倍速听的：Ann 00:0\d、我 00:0\d/);
  assert.equal(await ben.page.locator("#confirm-acknowledge").isVisible(), false, "Ann is done, nothing to confirm");
  await ben.page.locator("#confirm-send").click();
  await ben.page.locator("#result:not([hidden])").waitFor(WAIT);
  await ann.page.locator("#label-strip", { hasText: "这一步已经提交" }).waitFor(WAIT);
  seen.approvedTogether = true;

  assert.deepEqual(problems, []);
  console.log(JSON.stringify({ seen }));
} finally {
  await browser.close();
}

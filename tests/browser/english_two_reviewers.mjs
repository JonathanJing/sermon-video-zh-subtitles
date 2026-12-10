// Two reviewers on the English table at the same time, in a real browser against the real service.
// Run by tests/test_review_web_browser.py, which starts the service on a table made for the test:
//   node tests/browser/english_two_reviewers.mjs <base url> <production> <gate id> [hosted]
// With `hosted` the base url is the hosted site's stand-in (tests/support/hosted_review_site.mjs): the two
// sign in with a Google session there instead of coming in over Tailscale, and the same steps must hold.
// Prints one JSON line with what was seen; exits non-zero on the first thing that is not as expected.
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const [base, production, gateId, entry] = process.argv.slice(2);
const url = `${base}/english.html?production=${encodeURIComponent(production)}&gate=${encodeURIComponent(gateId)}`;
const WAIT = { timeout: 15000 };                 // a page reads the other reviewer's events every 5 seconds

const browser = await chromium.launch();
const problems = [];
async function reviewer(login, name) {
  const hosted = entry === "hosted";
  const context = await browser.newContext({ extraHTTPHeaders: hosted ? {} : { "Tailscale-User-Login": login, "Tailscale-User-Name": name }, viewport: { width: 420, height: 900 } });
  if (hosted) {
    const reply = await (await fetch(`${base}/admin/session`, { method: "POST", body: JSON.stringify({ email: login, name }) })).json();
    await context.addCookies([{ name: "__session", value: reply.cookie.slice("__session=".length), url: base }]);
  }
  const page = await context.newPage();
  page.on("console", message => { if (message.type() === "error") problems.push(`${name}: ${message.text()}`); });
  page.on("pageerror", error => problems.push(`${name}: ${error.message}`));
  await page.goto(url);
  await page.locator("#rows .row").first().waitFor(WAIT);
  return { context, page, row: id => page.locator(`#row-${id}`), saved: () => page.locator('#save-state[data-waiting="0"][data-offline="false"]').waitFor(WAIT) };
}
async function reword(who, id, text) {
  await who.row(id).locator('button[data-act="edit"]').click();
  await who.row(id).locator("textarea").fill(text);
  await who.row(id).locator('button[data-act="save"]').click();
}

try {
  const ann = await reviewer("ann@example.com", "Ann"), ben = await reviewer("ben@example.com", "Ben");
  const seen = {};

  // 1. Ann rewords a sentence; it is saved at once and Ben sees it without reloading.
  await reword(ann, "u0002", "The city had 12 gates.");
  await ann.saved();
  await ann.row("u0002").locator(".flag.good", { hasText: "改字 · 我" }).waitFor(WAIT);
  await ben.row("u0002").locator(".flag.good", { hasText: "改字 · Ann" }).waitFor(WAIT);
  assert.equal(await ben.row("u0002").locator("p.text").innerText(), "The city had 12 gates.");
  seen.benSawAnnsEdit = true;

  // 2. Ben wants another wording: the sentence waits, both wordings are shown to both, and approving is not possible.
  await reword(ben, "u0002", "The city has twelve gates.");
  await ben.row("u0002").locator(".candidate").nth(2).waitFor(WAIT);
  await ann.row("u0002").locator(".candidate").nth(2).waitFor(WAIT);
  assert.equal(await ben.row("u0002").getAttribute("data-text"), "pending");
  assert.equal(await ben.page.locator("#approve").isDisabled(), true);
  assert.match(await ben.page.locator("#hint").innerText(), /还没有一致意见（u0002）/);
  seen.disagreementBlocks = true;

  // 3. Ann comes round to Ben's wording: one tap, and the sentence is settled for both.
  await ann.row("u0002").locator(".candidate", { hasText: "The city has twelve gates." }).locator('button[data-act="agree"]').click();
  await ann.page.locator('#row-u0002[data-text="agreed"]').waitFor(WAIT);
  await ben.page.locator('#row-u0002[data-text="agreed"]').waitFor(WAIT);
  assert.equal(await ben.row("u0002").locator("p.text").innerText(), "The city has twelve gates.");
  assert.equal(await ben.page.locator("#approve").isDisabled(), false);
  seen.agreementSettles = true;

  // 4. Ann loses the connection, keeps working, and nothing is lost when it comes back.
  await ann.context.setOffline(true);
  await reword(ann, "u0001", "Good morning, dear church.");
  await ann.page.locator('#save-state[data-offline="true"]').waitFor(WAIT);
  assert.match(await ann.page.locator("#save-state").innerText(), /留在这台设备上/);
  await ann.context.setOffline(false);
  await ann.saved();
  await ben.row("u0001").locator(".flag.good", { hasText: "改字 · Ann" }).waitFor(WAIT);
  seen.offlineEditArrived = true;

  // 5. Ann deletes a sentence. Ben has not finished looking; approving now needs Ben to say so in so many words,
  //    and the dialog lists Ann's changes, the deletion with its text.
  await ann.row("u0003").locator('button[data-act="drop"]').click();
  await ann.saved();
  await ben.row("u0003").locator(".flag.bad", { hasText: "删除 · Ann" }).waitFor(WAIT);
  await ben.page.locator("#approve").click();
  const summary = await ben.page.locator("#confirm-summary").innerText();
  assert.match(summary, /其中来自其他审核者：Ann：改字 1 句，删除或合并 1 句/);
  assert.match(summary, /Ann 删除 u0003：So hold on to that this week\./);
  assert.match(summary, /还没审完：Ann/);
  assert.equal(await ben.page.locator("#confirm-acknowledge").isVisible(), true);
  assert.equal(await ben.page.locator("#confirm-send").isDisabled(), true);
  await ben.page.locator("#confirm-cancel").click();
  seen.unfinishedNeedsConfirmation = true;

  // 6. Ann says she is done. Now Ben can approve in one step; the decision carries the shared state.
  await ann.page.locator("#done-toggle").click();
  await ann.saved();
  await ben.page.locator('ul.people li[data-done="true"]', { hasText: "Ann" }).waitFor(WAIT);
  await ben.page.locator("#approve").click();
  assert.equal(await ben.page.locator("#confirm-acknowledge").isVisible(), false);
  const [response] = await Promise.all([ben.page.waitForResponse(reply => reply.url().endsWith("/api/decisions")), ben.page.locator("#confirm-send").click()]);
  assert.equal(response.status(), 202);
  const sent = response.request().postDataJSON();
  assert.deepEqual(sent.payload.edits, { replace: { u0001: "Good morning, dear church.", u0002: "The city has twelve gates." }, mergeWithPrevious: [], drop: ["u0003"] });
  assert.equal(sent.payload.approval.mode, "events");
  assert.deepEqual(sent.payload.approval.unfinished, []);
  await ben.page.locator("#result").waitFor(WAIT);
  seen.approved = true;

  // 7. Ann's page learns the step was submitted and stops taking input.
  await ann.page.locator("#label-strip", { hasText: "这一步已经提交" }).waitFor(WAIT);
  assert.equal(await ann.row("u0001").locator('button[data-act="edit"]').isDisabled(), true);
  seen.otherPageStopped = true;

  // the one expected error is the request Ann's page made while it was offline in step 4
  assert.deepEqual(problems.filter(text => !text.includes("ERR_INTERNET_DISCONNECTED")), [], "no console error and no blocked script or style on either page");
  console.log(JSON.stringify({ ok: true, seen }));
} finally {
  await browser.close();
}

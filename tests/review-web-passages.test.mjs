// apps/review-web/passages.mjs: the kickoff page reads a declared passage the way the Mac does.
// The examples are the ones tests/test_scripture_spans.py checks l1_scripture.parse_passage against,
// and the book table is the one the kickoff demo carries (checked against the driver's in
// tests/test_review_web_pages.py), so the two readings cannot drift apart unnoticed.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { bookKey, parsePassage, readPassages, splitPassages } from "../apps/review-web/passages.mjs";

const load = path => JSON.parse(readFileSync(new URL(path, import.meta.url), "utf8"));
const table = load("./fixtures/scripture-passages.json");
const books = load("../apps/review-web/demo/decisions.json").data.passages.books;

test("every passage the Mac understands is read the same way on the page", () => {
  for (const row of table.understood) assert.deepEqual(parsePassage(row.text, books.aliases), row.chapters, row.text);
});

test("a passage the Mac refuses is refused on the page", () => {
  for (const text of table.unparsed) assert.equal(parsePassage(text, books.aliases), null, text);
});

test("several passages on one line are split the same way", () => {
  for (const row of table.split) assert.deepEqual(splitPassages(row.text), row.parts, row.text);
});

test("the page says which chapters a line of passages names, and which parts it cannot read", () => {
  assert.deepEqual(readPassages("启 19:11–21:8；传 3:11；the passage about the city", books), {
    understood: ["启 19:11–21:8", "传 3:11"], unparsed: ["the passage about the city"],
    chapters: ["启示录 19", "启示录 20", "启示录 21", "传道书 3"] });
  assert.deepEqual(readPassages("   ", books), { understood: [], unparsed: [], chapters: [] });
});

test("book names are keyed like scripts/cuv_scripture.py", () => {
  assert.equal(bookKey("First Corinthians"), "1corinthians");
  assert.equal(bookKey("II  Kings"), "2kings");
  assert.equal(bookKey("The Book of Psalms"), "psalms");
  assert.equal(bookKey("《启示录》"), "启示录");
  assert.equal(bookKey("Rev."), "rev");
});

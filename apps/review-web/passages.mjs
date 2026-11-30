// A declared scripture passage, read the way the Mac reads it (experiments/sentence-first-agent/
// l1_scripture.py: normalize_passage, split_passages, parse_passage). The kickoff page uses this to say
// what a typed passage means before it is submitted; the Mac reads the passage again and its reading
// is the one that counts. Both are tested against tests/fixtures/scripture-passages.json.
// No DOM here, so node can run the tests.

const MAX_CHAPTERS = 30;
const PASSAGE = /^(.+?)\s*([0-9]+)(?::([0-9]+))?(?:-([0-9]+)(?::([0-9]+))?)?$/;

// scripts/cuv_scripture.py _book_key
export function bookKey(value) {
  let key = value.trim().toLowerCase().replaceAll("《", "").replaceAll("》", "");
  key = key.replace(/^(?:the\s+)?(?:book\s+of\s+)/, "");
  for (const [ordinal, number] of [["first", "1"], ["second", "2"], ["third", "3"]]) key = key.replace(new RegExp(`^${ordinal}\\s+`), number);
  key = key.replace(/^iii\s+/, "3").replace(/^ii\s+/, "2").replace(/^i\s+/, "1");
  return key.replace(/[\s_.-]+/g, "");
}

export function normalizePassage(text) {
  return text.normalize("NFKC").trim()
    .replace(/第\s*(?=[0-9])/g, "")
    .replace(/(?<=[0-9])\s*[章篇]\s*(?=[0-9])/g, ":")
    .replace(/(?<=[0-9])\s*[章篇节節]/g, "")
    .replace(/(?<=[0-9])\s*[-‐-―−~至到]\s*(?=[0-9])/g, "-")
    .replace(/\s*:\s*/g, ":").trim();
}

export function splitPassages(text) {
  return text.normalize("NFKC").split(/[;\n、]+/).map(part => part.trim()).filter(Boolean);
}

// One entry per chapter: [book, chapter, verseStart, verseEnd]; null when the passage cannot be read.
export function parsePassage(text, aliases) {
  const match = PASSAGE.exec(normalizePassage(text));
  const book = match ? aliases[bookKey(match[1])] : null;
  if (!match || !book) return null;
  const number = value => (value === undefined ? null : Number(value));
  const chapter = Number(match[2]), start = number(match[3]), to = number(match[4]), toVerse = number(match[5]);
  let ranges;
  if (to === null) ranges = [[chapter, start, start]];
  else if (start !== null && toVerse === null) ranges = [[chapter, start, to]];
  else if (to === chapter) ranges = [[chapter, start !== null ? start : (toVerse ? 1 : null), toVerse]];
  else if (to > chapter) {
    ranges = [[chapter, start, null]];
    for (let between = chapter + 1; between < to; between += 1) ranges.push([between, null, null]);
    ranges.push([to, toVerse ? 1 : null, toVerse]);
  } else return null;
  if (chapter < 1 || ranges.length > MAX_CHAPTERS) return null;
  for (const [, first, last] of ranges) {
    if ((first !== null && first < 1) || (last !== null && last < 1) || (first !== null && last !== null && last < first)) return null;
  }
  return ranges.map(([n, first, last]) => [book, n, first, last]);
}

// What a line of typed passages means: the parts understood, the parts not, and the chapters they name.
export function readPassages(text, books) {
  const understood = [], unparsed = [], chapters = [];
  for (const part of splitPassages(text)) {
    const entries = parsePassage(part, books.aliases);
    if (!entries) { unparsed.push(part); continue; }
    understood.push(part);
    for (const [book, chapter] of entries) {
      const label = `${books.names[book] || book} ${chapter}`;
      if (!chapters.includes(label)) chapters.push(label);
    }
  }
  return { understood, unparsed, chapters };
}

export function reviewerIdentity(viewer) {
  if (typeof viewer?.login !== "string" || !viewer.login || typeof viewer.source !== "string" || !viewer.source) return null;
  const login = ["google", "tailscale"].includes(viewer.source) ? viewer.login.toLowerCase() : viewer.login;
  return { login, source: viewer.source };
}

export function bindingKey(bindings) {
  return JSON.stringify(Object.entries(bindings || {}).sort());
}

function readStorage(area, key) {
  try { return globalThis[area].getItem(key); } catch { return null; }
}

function writeStorage(area, key, value) {
  try { globalThis[area].setItem(key, value); return true; } catch { return false; }
}

function parse(value) {
  try { return JSON.parse(value); } catch { return null; }
}

export function newKey() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("");
}

function recoverDraft(prefix) {
  let latest = null;
  try {
    const storage = localStorage;
    for (let i = 0; i < storage.length; i += 1) {
      const key = storage.key(i);
      if (!key?.startsWith(prefix)) continue;
      const snapshot = parse(storage.getItem(key));
      if (snapshot && (!latest || snapshot.updatedAt > latest.updatedAt)) latest = snapshot;
    }
  } catch { /* storage is optional */ }
  return latest;
}

// A restored snapshot is read-only. The first change forks it to a key unique to this document,
// even when the browser duplicates sessionStorage as part of duplicating the original tab.
export function createDraft(gate) {
  const identity = reviewerIdentity(gate.viewer);
  const prefix = `sermon-review-draft-v2:${JSON.stringify([identity, gate.production, gate.gateId, gate.revision, bindingKey(gate.bindings)])}:`;
  const cursor = `${prefix}active`;
  const own = prefix + newKey();
  let lastValue = null, cleared = false;
  return {
    load() {
      if (!identity || cleared) return null;
      const selected = readStorage("sessionStorage", cursor);
      const saved = selected === null ? recoverDraft(prefix)
        : parse(selected.startsWith(prefix) ? readStorage("localStorage", selected) : selected);
      lastValue = saved?.value ? JSON.stringify(saved.value) : null;
      return saved?.value ?? null;
    },
    save(value) {
      if (!identity || cleared || gate.state !== "open") return;
      const serialized = JSON.stringify(value);
      if (serialized === lastValue) return;
      const snapshot = JSON.stringify({ updatedAt: Date.now(), value });
      if (writeStorage("localStorage", own, snapshot)) {
        writeStorage("sessionStorage", cursor, own);
        lastValue = serialized;
      } else if (writeStorage("sessionStorage", cursor, snapshot)) {
        lastValue = serialized;
      }
    },
    clear() {
      cleared = true;
      try { localStorage.removeItem(own); } catch { /* storage is optional */ }
      writeStorage("sessionStorage", cursor, "");
    },
    onPeerSave(notify) {
      if (!identity) return;
      globalThis.addEventListener("storage", event => {
        if (event.key?.startsWith(prefix) && event.key !== own && event.key !== cursor && event.newValue) notify();
      });
    },
  };
}

// Submission is tab-local and spans revisions, so a reload can still recover an ambiguous request
// or look up its original receipt after the production advances.
export function decisionJournal(gate) {
  const identity = reviewerIdentity(gate.viewer);
  const key = `sermon-review-submission-v1:${JSON.stringify([identity, gate.production, gate.gateId])}`;
  return {
    load: () => identity ? parse(readStorage("sessionStorage", key)) : null,
    save: state => Boolean(identity && writeStorage("sessionStorage", key, JSON.stringify(state))),
  };
}

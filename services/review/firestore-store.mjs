// Firestore and Cloud Storage behind the review API. Collections (named database only):
//   reviewProductions/{production}   written by the Mac's sync: indexJson, syncedAt, updatedAt
//   reviewGates/{production~gateId}   written by the Mac's sync: gateJson, lastDecisionJson, dataSha256, assets
//   reviewDecisions/{decisionId}      created here as `queued`; the Mac moves it to recorded or refused
//   reviewDecisions/{gateKey~localDecisionId}  read-only result mirrored from the production machine
// Objects live in one private bucket under objects/<sha256><ext>; the browser only ever sees
// short-lived signed URLs for the media a gate lists.
const MAX_DATA_CACHE = 16;

export function firestoreStore(db, bucket, { signedUrlMinutes = 360 } = {}) {
  const dataCache = new Map();
  const decision = (id) => db.doc(`reviewDecisions/${id}`);
  const decisions = (key) => db.collection('reviewDecisions').where('gateKey', '==', key);
  return {
    async latestProduction() {
      const snap = await db.collection('reviewProductions').orderBy('updatedAt', 'desc').limit(1).get();
      return snap.empty ? null : snap.docs[0].id;
    },
    async getProduction(name) {
      const snap = await db.doc(`reviewProductions/${name}`).get();
      return snap.exists ? snap.data() : null;
    },
    async getGate(key) {
      const snap = await db.doc(`reviewGates/${key}`).get();
      return snap.exists ? snap.data() : null;
    },
    async getDecision(id) {
      const snap = await decision(id).get();
      return snap.exists ? snap.data() : null;
    },
    async getReceipt(key, id) {
      const snap = await decision(`${key}~${id}`).get();
      return snap.exists ? snap.data().receipt : null;
    },
    async listDecisions(key) {
      return (await decisions(key).get()).docs.map((doc) => doc.data());
    },
    async readData(sha256) {
      if (!/^[0-9a-f]{64}$/.test(sha256 || '')) throw new Error('gate has no data object');
      if (!dataCache.has(sha256)) {
        const [bytes] = await bucket.file(`objects/${sha256}.json`).download();
        if (dataCache.size >= MAX_DATA_CACHE) dataCache.delete(dataCache.keys().next().value);
        dataCache.set(sha256, JSON.parse(bytes.toString('utf8')));
      }
      return structuredClone(dataCache.get(sha256));
    },
    async signedUrl(object, contentType) {
      if (!/^objects\/[0-9a-f]{64}\.[a-z0-9]{2,5}$/.test(object)) throw new Error('bad object name');
      const [url] = await bucket.file(object).getSignedUrl({
        version: 'v4', action: 'read', expires: Date.now() + signedUrlMinutes * 60000, responseType: contentType,
      });
      return url;
    },
    transaction(callback) {
      return db.runTransaction(async (tx) => callback({
        async getDecision(id) {
          const snap = await tx.get(decision(id));
          return snap.exists ? snap.data() : null;
        },
        async getGate(key) {
          const snap = await tx.get(db.doc(`reviewGates/${key}`));
          return snap.exists ? snap.data() : null;
        },
        async listDecisions(key) {
          return (await tx.get(decisions(key))).docs.map((doc) => doc.data());
        },
        createDecision(id, value) { tx.create(decision(id), value); },
        claimGate(key, activeDecision) { tx.update(db.doc(`reviewGates/${key}`), { activeDecision }); },
      }));
    },
  };
}

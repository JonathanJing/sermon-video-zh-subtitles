import { readFileSync } from 'node:fs';
import { initializeApp } from 'firebase-admin/app';
import { getFirestore } from 'firebase-admin/firestore';
import { getStorage } from 'firebase-admin/storage';
import { OAuth2Client } from 'google-auth-library';
import { onRequest } from 'firebase-functions/v2/https';
import { defineSecret } from 'firebase-functions/params';
import { error as logError } from 'firebase-functions/logger';
import { ApiError, createService } from './core.mjs';
import { firestoreStore } from './firestore-store.mjs';

// server-config.json is generated at deploy time from server-config.example.json and is not in Git.
const config = JSON.parse(readFileSync(new URL('./server-config.json', import.meta.url), 'utf8'));
if (!config.databaseId || config.databaseId === '(default)' || !/^[a-z][a-z0-9-]{2,62}$/.test(config.databaseId)) throw new Error('Named review database required');
if (!/^[a-z0-9][a-z0-9._-]{2,62}$/.test(config.bucket || '')) throw new Error('Private review bucket required');
if (!/^[a-zA-Z0-9-]+@[a-zA-Z0-9-]+\.iam\.gserviceaccount\.com$/.test(config.serviceAccount || '')) throw new Error('Dedicated runtime identity required');
if (!/\.apps\.googleusercontent\.com$/.test(config.oauthClientId || '')) throw new Error('Google OAuth client ID required');

const SESSION_KEY = defineSecret('REVIEW_SESSION_KEY');
const OAUTH_SECRET = defineSecret('REVIEW_OAUTH_CLIENT_SECRET');
const app = initializeApp({ projectId: config.projectId });
const store = firestoreStore(getFirestore(app, config.databaseId), getStorage(app).bucket(config.bucket));

async function verifyGoogleCode(code, redirectUri) {
  const client = new OAuth2Client({ clientId: config.oauthClientId, clientSecret: OAUTH_SECRET.value(), redirectUri });
  const { tokens } = await client.getToken(code);
  const ticket = await client.verifyIdToken({ idToken: tokens.id_token, audience: config.oauthClientId });
  const claims = ticket.getPayload() || {};
  return { email: claims.email, emailVerified: claims.email_verified === true, name: claims.name, nonce: claims.nonce };
}

let service;
function getService() {
  service ||= createService({ store, config, verifyGoogleCode, secrets: { sessionKey: () => SESSION_KEY.value() } });
  return service;
}

export const sermonReview = onRequest({
  region: 'us-west1', memory: '256MiB', timeoutSeconds: 30, minInstances: 0, maxInstances: 2, concurrency: 20,
  serviceAccount: config.serviceAccount, invoker: 'public', cors: false, secrets: [SESSION_KEY, OAUTH_SECRET],
}, async (request, response) => {
  response.set('Cache-Control', 'private, no-store');
  response.set('X-Content-Type-Options', 'nosniff');
  response.set('Referrer-Policy', 'no-referrer');
  try {
    const result = await getService()({
      method: request.method, path: request.path, query: request.query, cookie: request.get('cookie'),
      origin: request.get('origin'), contentType: request.get('content-type'), body: request.body, rawBytes: request.rawBody?.length ?? 0,
    });
    if (result.cookie) response.set('Set-Cookie', result.cookie);
    if (result.redirect) return response.redirect(result.status, result.redirect);
    return response.status(result.status).json(result.json);
  } catch (error) {
    if (error instanceof ApiError) return response.status(error.status).json({ code: error.code, message: error.message });
    // Never serialize vendor errors: they can carry tokens or request bodies.
    logError('review_api_failure', { code: 'unavailable' });
    return response.status(503).json({ code: 'unavailable', message: '云端暂时不可用，请稍后再试' });
  }
});

// Google sign-in and sign-out through the Cognito Hosted UI using the authorization-code + PKCE
// flow. No client secret exists in the browser; the verifier lives in sessionStorage only for the
// duration of the redirect round-trip. The tokens live in localStorage, shared by every tab, and
// the refresh token renews the hour-long ID token until the refresh token itself expires.

import type { AppConfig } from "./config";

export interface Tokens {
  id_token: string;
  refresh_token: string;
  expires_at: number;
}

const TOKENS_KEY = "tokens";

const storedTokens = (): Tokens | null => JSON.parse(localStorage.getItem(TOKENS_KEY) ?? "null");
const storeTokens = (tokens: Tokens) => localStorage.setItem(TOKENS_KEY, JSON.stringify(tokens));

/** Sign-in did not complete — rejected by the Hosted UI, or a failed code exchange. User-facing. */
export class AuthError extends Error {}

const b64url = (buf: ArrayBuffer | Uint8Array) =>
  btoa(String.fromCharCode(...new Uint8Array(buf)))
    .replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

const navigateTo = (url: string) => { location.href = url; };

// Returns the app to its canonical address, dropping the Hosted UI's one-time code: left in the
// address bar, a reload would re-submit a code Cognito has already spent.
const dropAuthCode = (cfg: AppConfig) => history.replaceState(null, "", cfg.redirectUri);

/**
 * Whether a token is worth sending. The minute of margin absorbs clock skew against Cognito, so a
 * token the API is about to reject counts as expired here rather than being sent and bounced.
 */
const isUnexpired = (tokens: Tokens): boolean => tokens.expires_at > Date.now() + 60_000;

const tokenEndpoint = (cfg: AppConfig) => `${cfg.cognitoDomain}/oauth2/token`;

// The renewal this tab has in flight, if any, so requests that find the token expired together
// share one call to Cognito.
let refreshing: Promise<Tokens | null> | null = null;

/**
 * The stored tokens with an ID token still within its lifetime, renewed through the refresh token
 * when it is not; null when no session is stored or Cognito refuses the refresh token (expired,
 * or revoked by a sign-out), in which case the stored tokens are dropped.
 */
async function currentTokens(cfg: AppConfig): Promise<Tokens | null> {
  const stored = storedTokens();
  if (stored === null || isUnexpired(stored)) return stored;
  return (refreshing ??= refresh(cfg, stored).finally(() => { refreshing = null; }));
}

async function refresh(cfg: AppConfig, tokens: Tokens): Promise<Tokens | null> {
  const response = await fetch(tokenEndpoint(cfg), {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "refresh_token",
      client_id: cfg.clientId,
      refresh_token: tokens.refresh_token,
    }),
  });
  // Cognito answers a refresh token it no longer honours with 400 invalid_grant.
  if (response.status === 400) {
    localStorage.removeItem(TOKENS_KEY);
    return null;
  }
  if (!response.ok) throw new Error(`token refresh failed: ${response.status}`);
  const data = await response.json();
  // Cognito's answer carries only an ID token; the refresh token in hand stays valid until its
  // own expiry.
  const fresh: Tokens = { ...tokens, id_token: data.id_token, expires_at: Date.now() + data.expires_in * 1000 };
  storeTokens(fresh);
  return fresh;
}

/**
 * The ID token for an API request, renewed when due. A session that can no longer be renewed
 * ends: the page navigates to the landing page and the returned promise never settles, so the
 * request waiting on it shows no error alert during the redirect.
 */
export async function requestToken(cfg: AppConfig, navigate: (url: string) => void = navigateTo): Promise<string> {
  const tokens = await currentTokens(cfg);
  if (tokens === null) {
    endSession(cfg, navigate);
    return new Promise<string>(() => {});
  }
  return tokens.id_token;
}

export function claims(idToken: string): { email: string } {
  const payload = idToken.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
  return JSON.parse(atob(payload));
}

/**
 * Resolves the current session: stored or renewed tokens, a fresh code exchange when returning
 * from the Hosted UI, or null when no sign-in is underway — the caller then shows the landing page
 * and starts the flow via redirectToLogin only on an explicit user action.
 */
export async function ensureSignedIn(cfg: AppConfig): Promise<Tokens | null> {
  const current = await currentTokens(cfg);
  if (current !== null) return current;
  const params = new URLSearchParams(location.search);
  const code = params.get("code");
  if (code) return exchangeCode(cfg, code);
  // A rejected sign-in (e.g. PreSignUp allowlist) comes back as an OAuth error redirect; surface
  // it instead of treating it as signed-out, which would silently offer another doomed sign-in.
  const error = params.get("error");
  if (error) throw new AuthError(userFacingMessage(params.get("error_description") ?? error, cfg.rootEmail));
  return null;
}

export function logoutUrl(cfg: AppConfig): string {
  const params = new URLSearchParams({ client_id: cfg.clientId, logout_uri: cfg.redirectUri });
  return `${cfg.cognitoDomain}/logout?${params}`;
}

/**
 * Ends the session everywhere it could continue: the stored tokens go, Cognito revokes the refresh
 * token so a copy of it renews nothing, and /logout clears the Hosted UI session cookie, which
 * would otherwise sign the same Google account straight back in. The tokens are already gone when
 * another tab signed out first, leaving nothing to revoke.
 */
export function signOut(cfg: AppConfig, navigate: (url: string) => void = navigateTo): void {
  const tokens = storedTokens();
  localStorage.removeItem(TOKENS_KEY);
  if (tokens !== null) {
    // keepalive lets the revocation finish after the page has navigated away.
    void fetch(`${cfg.cognitoDomain}/oauth2/revoke`, {
      method: "POST",
      keepalive: true,
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ token: tokens.refresh_token, client_id: cfg.clientId }),
    });
  }
  navigate(logoutUrl(cfg));
}

// Matches the description Cognito builds around the PermissionError raised by
// src/handlers/presignup.py, capturing the rejected email. Must track that handler's message.
const ALLOWLIST_REJECTION = /^PreSignUp failed with error (\S+) is not on the diet-tracker allowlist/;

// The allowlist rejection is the one error a legitimate user can hit, so it gets a Hebrew message
// matching the app, pointing at the owner for access requests; anything else is unexpected and
// surfaces verbatim for diagnosis.
function userFacingMessage(description: string, rootEmail: string): string {
  const rejected = description.match(ALLOWLIST_REJECTION);
  return rejected
    ? `האימייל ${rejected[1]} אינו מורשה להשתמש במעקב התזונה.\nלקבלת הרשאה יש לפנות אל ${rootEmail}`
    : description;
}

// The sign-in redirect this page load has already started, if any. A second tap on the sign-in
// button before the navigation commits would mint a second verifier, leaving that one stored while
// the committed navigation carries the first tap's challenge, a PKCE mismatch that fails the
// exchange. One redirect per page load keeps the pair consistent.
let redirect: Promise<void> | null = null;

export function redirectToLogin(cfg: AppConfig, navigate: (url: string) => void = navigateTo): Promise<void> {
  return (redirect ??= startLogin(cfg, navigate));
}

// Returns to the landing page instead of starting the Hosted UI round-trip here: Google's account
// chooser goes stale minutes after it renders and rejects a late pick with a 400, so the round-trip
// must start on the user's tap, not on a tab waking in the background.
function endSession(cfg: AppConfig, navigate: (url: string) => void): void {
  localStorage.removeItem(TOKENS_KEY);
  navigate(cfg.redirectUri);
}

async function startLogin(cfg: AppConfig, navigate: (url: string) => void): Promise<void> {
  const verifier = b64url(crypto.getRandomValues(new Uint8Array(32)));
  sessionStorage.setItem("pkce_verifier", verifier);
  const challenge = b64url(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier)));
  const params = new URLSearchParams({
    client_id: cfg.clientId,
    response_type: "code",
    scope: "openid email profile",
    redirect_uri: cfg.redirectUri,
    identity_provider: "Google",
    code_challenge_method: "S256",
    code_challenge: challenge,
  });
  navigate(`${cfg.cognitoDomain}/oauth2/authorize?${params}`);
}

async function exchangeCode(cfg: AppConfig, code: string): Promise<Tokens> {
  const response = await fetch(tokenEndpoint(cfg), {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "authorization_code",
      client_id: cfg.clientId,
      code,
      redirect_uri: cfg.redirectUri,
      code_verifier: sessionStorage.getItem("pkce_verifier")!,
    }),
  });
  // The code is spent either way, so the address bar is cleaned before the outcome is reported.
  // A rejected exchange surfaces as an AuthError so the app renders the reason and the reload it
  // asks for lands on the landing page, rather than crashing the entry point into a blank screen
  // that re-submits the same dead code on every refresh.
  dropAuthCode(cfg);
  if (!response.ok) {
    throw new AuthError(
      `ההתחברות לא הושלמה — יש לרענן את הדף ולהתחבר מחדש (token exchange failed: ${response.status})`,
    );
  }
  const data = await response.json();
  const tokens: Tokens = {
    id_token: data.id_token,
    refresh_token: data.refresh_token,
    expires_at: Date.now() + data.expires_in * 1000,
  };
  storeTokens(tokens);
  return tokens;
}

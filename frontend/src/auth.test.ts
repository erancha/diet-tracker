import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthError, ensureSignedIn, logoutUrl, redirectToLogin, requestToken, signOut } from "./auth";
import type { AppConfig } from "./config";

const cfg: AppConfig = {
  cognitoDomain: "https://auth.example.com",
  clientId: "client123",
  apiUrl: "https://api.example.com",
  redirectUri: "https://app.example.com/",
  rootEmail: "root@example.com",
  devEmail: "dev@example.com",
  chatAvailable: true,
  firstMealHour: 11,
  mealGapHours: 4,
};

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  history.replaceState(null, "", "/");
});

const HOUR = 3_600_000;
const live = { id_token: "live-id", refresh_token: "refresh", expires_at: Date.now() + HOUR };
const expired = { id_token: "old-id", refresh_token: "refresh", expires_at: Date.now() - 1_000 };
const store = (tokens: object) => localStorage.setItem("tokens", JSON.stringify(tokens));
const stored = () => JSON.parse(localStorage.getItem("tokens") ?? "null");
const renewed = () => new Response(JSON.stringify({ id_token: "new-id", expires_in: 3600 }));

describe("logoutUrl", () => {
  it("points at the Cognito logout endpoint with the client id and encoded return address", () => {
    expect(logoutUrl(cfg)).toBe(
      "https://auth.example.com/logout?client_id=client123&logout_uri=https%3A%2F%2Fapp.example.com%2F",
    );
  });
});

describe("ensureSignedIn", () => {
  async function rejectionFor(search: string): Promise<AuthError> {
    history.replaceState(null, "", search);

    const err = await ensureSignedIn(cfg).then(
      () => { throw new Error("resolved instead of rejecting"); },
      (e: unknown) => e,
    );
    expect(err).toBeInstanceOf(AuthError);
    return err as AuthError;
  }

  it("raises AuthError with a Hebrew message when the allowlist rejects the email", async () => {
    const err = await rejectionFor(
      "/?error=invalid_request&error_description=PreSignUp+failed+with+error+bob%40example.com+is+not+on+the+diet-tracker+allowlist.+",
    );

    expect(err.message).toBe(
      "האימייל bob@example.com אינו מורשה להשתמש במעקב התזונה.\nלקבלת הרשאה יש לפנות אל root@example.com",
    );
  });

  it("raises AuthError with the raw description for errors it does not recognize", async () => {
    const err = await rejectionFor("/?error=server_error&error_description=Something+went+wrong");

    expect(err.message).toBe("Something went wrong");
  });

  it("resolves to null when there is no session, no auth code, and no error redirect", async () => {
    await expect(ensureSignedIn(cfg)).resolves.toBeNull();
  });

  it("stores the refresh token the code exchange returns", async () => {
    sessionStorage.setItem("pkce_verifier", "verifier");
    history.replaceState(null, "", "/?code=abc123");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ id_token: "id", refresh_token: "refresh", expires_in: 3600 })),
    ));

    const tokens = await ensureSignedIn({ ...cfg, redirectUri: `${location.origin}/` });

    expect(tokens).toEqual(stored());
    expect(stored()).toMatchObject({ id_token: "id", refresh_token: "refresh" });
  });

  it("renews an expired ID token through the refresh token, keeping the refresh token", async () => {
    store(expired);
    const fetchMock = vi.fn().mockResolvedValue(renewed());
    vi.stubGlobal("fetch", fetchMock);

    const tokens = await ensureSignedIn(cfg);

    const body = new URLSearchParams(fetchMock.mock.calls[0][1].body);
    expect(body.get("grant_type")).toBe("refresh_token");
    expect(body.get("refresh_token")).toBe("refresh");
    expect(tokens).toMatchObject({ id_token: "new-id", refresh_token: "refresh" });
    expect(tokens!.expires_at).toBeGreaterThan(Date.now());
    expect(stored()).toEqual(tokens);
  });

  it("resolves to null and drops the session when Cognito refuses the refresh token", async () => {
    store(expired);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
      new Response('{"error":"invalid_grant"}', { status: 400 }),
    ));

    await expect(ensureSignedIn(cfg)).resolves.toBeNull();
    expect(stored()).toBeNull();
  });

  it("raises AuthError and drops the spent code from the address bar when the exchange fails", async () => {
    sessionStorage.setItem("pkce_verifier", "verifier");
    history.replaceState(null, "", "/?code=abc123");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("", { status: 400 })));

    const err = await ensureSignedIn({ ...cfg, redirectUri: `${location.origin}/` }).then(
      () => { throw new Error("resolved instead of rejecting"); },
      (e: unknown) => e,
    );

    expect(err).toBeInstanceOf(AuthError);
    expect((err as AuthError).message).toBe(
      "ההתחברות לא הושלמה — יש לרענן את הדף ולהתחבר מחדש (token exchange failed: 400)",
    );
    expect(location.search).toBe("");
  });
});

describe("redirectToLogin", () => {
  it("navigates once for concurrent expiries, with the challenge bound to the stored verifier", async () => {
    const navigate = vi.fn();

    await Promise.all([redirectToLogin(cfg, navigate), redirectToLogin(cfg, navigate)]);

    expect(navigate).toHaveBeenCalledOnce();
    const digest = await crypto.subtle.digest(
      "SHA-256", new TextEncoder().encode(sessionStorage.getItem("pkce_verifier")!),
    );
    const expected = btoa(String.fromCharCode(...new Uint8Array(digest)))
      .replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
    expect(new URL(navigate.mock.calls[0][0]).searchParams.get("code_challenge")).toBe(expected);
  });
});

describe("requestToken", () => {
  it("returns a stored token within its lifetime without calling Cognito", async () => {
    store(live);
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    await expect(requestToken(cfg)).resolves.toBe("live-id");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("renews once for requests that find the token expired together", async () => {
    store(expired);
    const fetchMock = vi.fn().mockImplementation(async () => renewed());
    vi.stubGlobal("fetch", fetchMock);

    const ids = await Promise.all([requestToken(cfg), requestToken(cfg)]);

    expect(ids).toEqual(["new-id", "new-id"]);
    expect(fetchMock).toHaveBeenCalledOnce();
  });

  it("sends the page to the landing page and never settles when the session cannot be renewed", async () => {
    store(expired);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("", { status: 400 })));
    const navigate = vi.fn();

    const outcome = await Promise.race([
      requestToken(cfg, navigate).then(() => "settled", () => "settled"),
      new Promise((resolve) => setTimeout(() => resolve("pending"), 10)),
    ]);

    expect(outcome).toBe("pending");
    expect(navigate).toHaveBeenCalledExactlyOnceWith(cfg.redirectUri);
  });

  it("ends the session when another tab signed out", async () => {
    const navigate = vi.fn();

    void requestToken(cfg, navigate);
    await Promise.resolve();

    expect(navigate).toHaveBeenCalledExactlyOnceWith(cfg.redirectUri);
  });
});

describe("signOut", () => {
  it("drops the tokens, revokes the refresh token and navigates to the Cognito logout endpoint", () => {
    store(live);
    const fetchMock = vi.fn().mockResolvedValue(new Response(""));
    vi.stubGlobal("fetch", fetchMock);
    const navigate = vi.fn();

    signOut(cfg, navigate);

    expect(stored()).toBeNull();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("https://auth.example.com/oauth2/revoke");
    expect(new URLSearchParams(init.body).get("token")).toBe("refresh");
    expect(navigate).toHaveBeenCalledWith(logoutUrl(cfg));
  });

  it("only navigates when another tab already signed out", () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const navigate = vi.fn();

    signOut(cfg, navigate);

    expect(fetchMock).not.toHaveBeenCalled();
    expect(navigate).toHaveBeenCalledWith(logoutUrl(cfg));
  });
});

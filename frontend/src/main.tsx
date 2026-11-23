// Entry point: resolves the session before mounting — a signed-in user gets the app, a signed-out
// visitor the landing page, and a sign-in the Cognito Hosted UI rejected an alert banner.

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createApi } from "./api";
import { AuthError, claims, ensureSignedIn, redirectToLogin, signOut, watchSession } from "./auth";
import { getConfig } from "./config";
import { App } from "./components/App";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { Landing } from "./components/Landing";
import "./style.css";
// After the app's own rules, so the signed-out page's shared look wins wherever the two meet.
import "./styles/landing.css";

const cfg = getConfig();
const root = createRoot(document.getElementById("root")!);

try {
  const tokens = await ensureSignedIn(cfg);

  if (tokens === null) {
    root.render(
      <StrictMode>
        <ErrorBoundary>
          <Landing onSignIn={() => redirectToLogin(cfg)} chatAvailable={cfg.chatAvailable} />
        </ErrorBoundary>
      </StrictMode>,
    );
  } else {
    const api = createApi(cfg, tokens);
    watchSession(cfg, tokens);
    const { email } = claims(tokens.id_token);

    root.render(
      <StrictMode>
        <ErrorBoundary>
          <QueryClientProvider client={new QueryClient()}>
            <App email={email} api={api}
                 firstMealHour={cfg.firstMealHour} mealGapHours={cfg.mealGapHours}
                 isAdmin={email.toLowerCase() === cfg.rootEmail.toLowerCase()}
                 isDev={cfg.devEmail !== "" && email.toLowerCase() === cfg.devEmail.toLowerCase()}
                 chatAvailable={cfg.chatAvailable}
                 onSignOut={() => signOut(cfg)} />
          </QueryClientProvider>
        </ErrorBoundary>
      </StrictMode>,
    );
  }
} catch (err) {
  if (!(err instanceof AuthError)) throw err;
  root.render(<div className="alert">{err.message}</div>);
}

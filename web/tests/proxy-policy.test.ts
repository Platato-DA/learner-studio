// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import test, { type TestContext } from "node:test";
import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import path from "node:path";
import { NextRequest } from "next/server";
import { unstable_doesMiddlewareMatch } from "next/experimental/testing/server";
import { config as proxyConfig, proxy } from "../proxy";

// Unit tests for the pure middleware routing policy (web/lib/proxy-policy.ts).
// The policy is deliberately decoupled from `next/server`, so it can be
// exercised here without booting the Next runtime. proxy.ts itself is a thin
// adapter that maps these decisions onto NextResponse.

import {
  CODEX_CALLBACK_API_PATH,
  CODEX_CALLBACK_PATH,
  HANDOFF_PATH,
  classifyToken,
  isAuthExempt,
  isBackendPath,
  isCodexCallbackPath,
  isRetiredPagePath,
  isWebSocketPath,
} from "../lib/proxy-policy";
import { prepareBackendForwardHeaders } from "../lib/backend-forward";

function makeToken(payload: Record<string, unknown>): string {
  const encode = (value: unknown) =>
    Buffer.from(JSON.stringify(value)).toString("base64url");
  return `${encode({ alg: "HS256" })}.${encode(payload)}.signature`;
}

test("isBackendPath matches /api and /ws paths only", () => {
  assert.equal(isBackendPath("/api/knowledge-bases"), true);
  assert.equal(isBackendPath("/ws/chat"), true);
  assert.equal(isBackendPath("/chat"), false);
  assert.equal(isBackendPath("/apidocs"), false); // no trailing slash → not backend
  assert.equal(isBackendPath("/logo.png"), false);
  assert.equal(isWebSocketPath("/ws"), true);
  assert.equal(isWebSocketPath("/ws/books"), true);
  assert.equal(isWebSocketPath("/ws-extra"), false);
});

test("large knowledge uploads bypass the buffering proxy", () => {
  const matches = (url: string) =>
    unstable_doesMiddlewareMatch({ config: proxyConfig, url });

  assert.equal(matches("http://localhost/api/knowledge-bases"), false);
  assert.equal(matches("http://localhost/api/knowledge-bases/list"), true);
  assert.equal(
    matches("http://localhost/api/knowledge-bases/my%20kb/upload"),
    false,
  );
  assert.equal(
    matches("http://localhost/api/knowledge-bases/my%20kb/files"),
    true,
  );
  assert.equal(matches("http://localhost/chat"), true);
});

test("backend proxy allows long-running agent requests", () => {
  const nextConfig = require(path.resolve(process.cwd(), "next.config.js")) as {
    experimental?: { proxyTimeout?: number };
  };
  assert.ok(
    (nextConfig.experimental?.proxyTimeout ?? 0) >= 30 * 60 * 1000,
    "proxyTimeout must accommodate long PageIndex and Co-Writer turns",
  );
});

test("isCodexCallbackPath matches only the exact public callback path", () => {
  assert.equal(CODEX_CALLBACK_PATH, "/auth/callback");
  assert.equal(CODEX_CALLBACK_API_PATH, "/api/auth/openai-codex/callback");
  assert.equal(isCodexCallbackPath("/auth/callback"), true);
  assert.equal(isCodexCallbackPath("/auth/callback/"), false);
  assert.equal(isCodexCallbackPath("/auth/callback/extra"), false);
  assert.equal(isCodexCallbackPath("/auth/callback-near"), false);
  assert.equal(isCodexCallbackPath("/Auth/callback"), false);
});

test("retired pages cannot fall through to colliding dynamic routes", () => {
  assert.equal(isRetiredPagePath("/partners/groups"), true);
  assert.equal(isRetiredPagePath("/partners/groups/new"), false);
  assert.equal(isRetiredPagePath("/partners/groups/group-1"), false);
  assert.equal(isRetiredPagePath("/partners/group-1"), false);
});

function setFrontendEnvironment(t: TestContext, authEnabled: boolean) {
  const previousAuth = process.env.DEEPTUTOR_AUTH_ENABLED;
  const previousPort = process.env.PORT;
  process.env.DEEPTUTOR_AUTH_ENABLED = String(authEnabled);
  process.env.PORT = "47382";
  t.after(() => {
    if (previousAuth === undefined) delete process.env.DEEPTUTOR_AUTH_ENABLED;
    else process.env.DEEPTUTOR_AUTH_ENABLED = previousAuth;
    if (previousPort === undefined) delete process.env.PORT;
    else process.env.PORT = previousPort;
  });
}

test("proxy permits authenticated remote deployments and the public callback", (t) => {
  setFrontendEnvironment(t, true);
  const remoteRequest = new NextRequest("https://studio.example/chat", {
    headers: { host: "studio.example" },
  });
  assert.equal(proxy(remoteRequest).status, 307);
  const callbackRequest = new NextRequest(
    "https://studio.example/auth/callback?code=sample",
    { headers: { host: "studio.example", "sec-fetch-site": "cross-site" } },
  );
  const rewrite = proxy(callbackRequest).headers.get("x-middleware-rewrite");
  assert.ok(rewrite);
  assert.equal(new URL(rewrite).pathname, CODEX_CALLBACK_API_PATH);
  assert.equal(new URL(rewrite).search, "?code=sample");
});

test("local proxy validates the original Host and Origin before HTTP and WS rewrites", (t) => {
  setFrontendEnvironment(t, false);
  for (const pathname of ["/api/courses", "/ws", "/ws/books"]) {
    const isUpgrade = pathname.startsWith("/ws");
    const request = (host: string, origin?: string) =>
      new NextRequest(`http://localhost:47382${pathname}`, {
        headers: {
          host,
          ...(origin !== undefined ? { origin } : {}),
          ...(isUpgrade ? { connection: "Upgrade", upgrade: "websocket" } : {}),
        },
      });
    const assertDenied = (response: ReturnType<typeof proxy>) => {
      const rewrite = response.headers.get("x-middleware-rewrite");
      if (isUpgrade) {
        assert.ok(rewrite);
        const target = new URL(rewrite);
        assert.equal(target.pathname, "/");
        assert.equal(target.search, "");
        assert.equal(response.headers.get("x-middleware-override-headers"), "connection");
        assert.equal(response.headers.get("x-middleware-request-connection"), "close");
      } else {
        assert.equal(response.status, 403);
        assert.equal(rewrite, null);
      }
    };

    for (const host of ["localhost:47382", "127.0.0.1:47382", "[::1]:47382"]) {
      assert.ok(
        proxy(request(host, `http://${host}`)).headers.has("x-middleware-rewrite"),
      );
    }
    assert.ok(
      proxy(request("localhost:47382")).headers.has("x-middleware-rewrite"),
    );
    for (const host of [
      "untrusted.example:47382",
      "localhost:47383",
      "127.1:47382",
      "localhost.:47382",
      "localhost:47382, untrusted.example:47382",
    ]) {
      assertDenied(proxy(request(host)));
    }
    for (const origin of [
      "null",
      "",
      "http://untrusted.example:47382",
      "http://localhost:47383",
      "http://127.0.0.1:47382",
      "http://localhost:47382/",
      "http://localhost:47382@untrusted.example:47382",
    ]) {
      assertDenied(proxy(request("localhost:47382", origin)));
    }
  }
});

test("local proxy trusts browser-attested same-origin through forwarding proxies", (t) => {
  setFrontendEnvironment(t, false);
  // A page served by this frontend but reached through a port-forwarding
  // proxy (preview tunnels, devin preview, SSH forwards) sends an Origin on
  // the proxy's port. `Sec-Fetch-Site: same-origin` is browser metadata the
  // page cannot forge — a hostile page on a neighbouring loopback port can
  // only produce `same-site`, so it must stay on the strict Origin check.
  for (const pathname of ["/api/courses", "/ws"]) {
    const request = (origin: string, fetchSite?: string) =>
      new NextRequest(`http://localhost:47382${pathname}`, {
        method: pathname.startsWith("/api") ? "PATCH" : "GET",
        headers: {
          host: "localhost:47382",
          origin,
          ...(fetchSite !== undefined ? { "sec-fetch-site": fetchSite } : {}),
        },
      });
    for (const origin of [
      "http://localhost:51234",
      "http://127.0.0.1:51234",
      "https://preview-tunnel.example",
    ]) {
      assert.ok(
        proxy(request(origin, "same-origin")).headers.has("x-middleware-rewrite"),
        `${pathname} origin=${origin}`,
      );
    }
    for (const fetchSite of ["same-site", "cross-site"]) {
      assert.equal(
        proxy(request("http://localhost:51234", fetchSite)).status,
        403,
        `${pathname} sec-fetch-site=${fetchSite}`,
      );
    }
    // Browsers without Fetch Metadata keep the strict Origin check.
    assert.equal(proxy(request("http://localhost:51234")).status, 403);
  }
});

test("local protected routes reject cross-origin browser metadata even without Origin", (t) => {
  setFrontendEnvironment(t, false);
  for (const fetchSite of ["same-site", "cross-site"]) {
    const headers = { host: "localhost:47382", "sec-fetch-site": fetchSite };
    for (const path of ["/api/courses", "/ws", "/files/source.pdf"]) {
      const request = new NextRequest(`http://localhost:47382${path}`, {
        headers,
      });
      assert.equal(proxy(request).status, 403);
    }
    const page = new NextRequest("http://localhost:47382/studio", { headers });
    assert.equal(proxy(page).status, 200);
  }
});

test("local provider callback exceptions require navigation, a local Host and no foreign Origin", (t) => {
  setFrontendEnvironment(t, false);
  const headers = {
    host: "localhost:47382",
    "sec-fetch-site": "cross-site",
    "sec-fetch-mode": "navigate",
  };
  for (const path of [
    "/auth/callback",
    CODEX_CALLBACK_API_PATH,
    "/api/space/mcp/oauth/callback",
    "/api/video-learning/invidious/account/callback",
  ]) {
    const request = new NextRequest(`http://localhost:47382${path}`, { headers });
    assert.ok(proxy(request).headers.has("x-middleware-rewrite"));
    const subresourceRequest = new NextRequest(request.url, {
      headers: { ...headers, "sec-fetch-mode": "no-cors" },
    });
    assert.equal(proxy(subresourceRequest).status, 403);
    const foreignOriginRequest = new NextRequest(request.url, {
      headers: { ...headers, origin: "https://untrusted.example" },
    });
    assert.equal(proxy(foreignOriginRequest).status, 403);
  }
});

test("isAuthExempt allows public static assets through the auth gate (issue #599)", () => {
  // The Next image optimizer re-fetches these over a cookie-less loopback; if
  // the gate blocked them the product icons would render broken.
  const productIcon = "/learner-studio-32.png";
  assert.ok(existsSync(path.join(process.cwd(), "public", productIcon.slice(1))));
  assert.equal(isAuthExempt("/logo.png"), true);
  assert.equal(isAuthExempt(productIcon), true);
  assert.equal(isAuthExempt("/logo_black.png"), true);
  assert.equal(isAuthExempt("/apple-touch-icon.png"), true);
  assert.equal(isAuthExempt("/provider-icons/openai.svg"), true);
  assert.equal(isAuthExempt("/pdfjs/wasm/openjpeg.wasm"), true);
});

test("isAuthExempt allows auth pages and Next internals", () => {
  assert.equal(isAuthExempt("/login"), true);
  assert.equal(isAuthExempt("/register"), true);
  assert.equal(isAuthExempt("/_next/data/build/chat.json"), true);
  assert.equal(isAuthExempt("/favicon-32x32.png"), true);
});

test("public handoff page is exempt without exposing protected route prefixes", () => {
  assert.equal(isAuthExempt(HANDOFF_PATH), true);
  assert.equal(isAuthExempt("/handoff/extra"), false);
  assert.equal(isAuthExempt("/handoff-lookalike"), false);
});

test("backend forwarding replaces client identity headers with frontend host", () => {
  const headers = prepareBackendForwardHeaders(
    new Headers({
      connection: "keep-alive, x-remove-me",
      cookie: "dt_token=session",
      forwarded: "for=1.2.3.4;host=attacker.example",
      host: "app.example",
      "x-forwarded-for": "1.2.3.4",
      "x-forwarded-host": "attacker.example",
      "x-forwarded-proto": "https",
      "x-real-ip": "1.2.3.4",
      "x-deeptutor-frontend-host": "attacker.example",
      "x-remove-me": "hop-by-hop",
    }),
  );

  assert.equal(headers.get("x-deeptutor-frontend-host"), "app.example");
  assert.equal(headers.get("cookie"), "dt_token=session");
  for (const name of [
    "connection",
    "forwarded",
    "x-forwarded-for",
    "x-forwarded-host",
    "x-forwarded-proto",
    "x-real-ip",
    "x-remove-me",
  ]) {
    assert.equal(headers.has(name), false, name);
  }
});

test("backend forwarding normalizes Origin to the vetted frontend host", () => {
  // Through a forwarding proxy the browser's Origin carries the proxy's
  // authority; the middleware already proved the page is ours, so the
  // backend receives the frontend's own authority and its local allow-list
  // still matches.
  const headers = prepareBackendForwardHeaders(
    new Headers({
      host: "127.0.0.1:47382",
      origin: "http://127.0.0.1:51234",
      "sec-fetch-site": "same-origin",
    }),
  );
  assert.equal(headers.get("origin"), "http://127.0.0.1:47382");
  const https = prepareBackendForwardHeaders(
    new Headers({
      host: "localhost:47382",
      origin: "https://preview-tunnel.example",
      "sec-fetch-site": "same-origin",
    }),
  );
  assert.equal(https.get("origin"), "https://localhost:47382");
  // Unparseable and absent origins are left untouched.
  const opaque = prepareBackendForwardHeaders(
    new Headers({ host: "localhost:47382", origin: "null" }),
  );
  assert.equal(opaque.get("origin"), "null");
});

test("backend forwarding does not invent a frontend host from the Next URL", () => {
  const headers = prepareBackendForwardHeaders(new Headers({
    "x-forwarded-host": "app.example",
    "x-deeptutor-frontend-host": "app.example",
  }));
  assert.equal(headers.has("x-deeptutor-frontend-host"), false);
});

test("backend forwarding preserves only a valid WebSocket upgrade on /ws", () => {
  const source = new Headers({
    connection: "keep-alive, Upgrade, x-remove-me",
    upgrade: "websocket",
    host: "app.example",
    "sec-websocket-key": "test-key",
    "x-forwarded-for": "1.2.3.4",
    "x-remove-me": "hop-by-hop",
  });
  const websocket = prepareBackendForwardHeaders(source, {
    allowWebSocketUpgrade: true,
  });
  assert.equal(websocket.get("connection"), "Upgrade");
  assert.equal(websocket.get("upgrade"), "websocket");
  assert.equal(websocket.get("sec-websocket-key"), "test-key");
  assert.equal(websocket.get("x-deeptutor-frontend-host"), "app.example");
  assert.equal(websocket.has("x-forwarded-for"), false);
  assert.equal(websocket.has("x-remove-me"), false);

  const http = prepareBackendForwardHeaders(source);
  assert.equal(http.has("connection"), false);
  assert.equal(http.has("upgrade"), false);

  const invalid = prepareBackendForwardHeaders(
    new Headers({ connection: "Upgrade", upgrade: "h2c" }),
    { allowWebSocketUpgrade: true },
  );
  assert.equal(invalid.has("connection"), false);
  assert.equal(invalid.has("upgrade"), false);
});

test("isAuthExempt does NOT exempt protected app routes", () => {
  assert.equal(isAuthExempt("/chat"), false);
  assert.equal(isAuthExempt("/dashboard"), false);
  assert.equal(isAuthExempt("/space/agents"), false);
  assert.equal(isAuthExempt("/knowledge-bases"), false);
});

test("classifyToken reports missing for absent or empty cookie", () => {
  const now = 1_000_000_000_000;
  assert.equal(classifyToken(undefined, now), "missing");
  assert.equal(classifyToken("", now), "missing");
});

test("classifyToken reports malformed for non-JWT shapes", () => {
  const now = 1_000_000_000_000;
  assert.equal(classifyToken("a.b", now), "malformed"); // 2 segments
  assert.equal(classifyToken("a.b.c.d", now), "malformed"); // 4 segments
  // Valid 3-segment shape but the payload is not JSON → malformed.
  const notJson = `h.${Buffer.from("not-json").toString("base64url")}.s`;
  assert.equal(classifyToken(notJson, now), "malformed");
});

test("classifyToken honors expiry and accepts unexpired / expiry-less tokens", () => {
  const now = 1_000_000_000_000; // ms
  const nowSec = now / 1000;
  assert.equal(classifyToken(makeToken({ exp: nowSec + 3600 }), now), "valid");
  assert.equal(classifyToken(makeToken({ exp: nowSec - 1 }), now), "expired");
  assert.equal(classifyToken(makeToken({}), now), "valid"); // no exp claim
});

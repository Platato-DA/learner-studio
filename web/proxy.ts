// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { NextRequest, NextResponse } from "next/server";
import { resolveBackendApiBase } from "./lib/backend-runtime-config";
import { studyDeskCourseRedirect } from "./lib/study-desk-routes";
import { prepareBackendForwardHeaders } from "./lib/backend-forward";
import {
  allowsLocalFrontendRequest,
  isServerAuthEnabled,
} from "./lib/local-frontend-access";
import {
  CODEX_CALLBACK_API_PATH,
  COOKIE_NAME,
  LOGIN_PATH,
  classifyToken,
  isAuthExempt,
  isBackendPath,
  isCodexCallbackPath,
  isProviderCallbackNavigation,
  isRetiredPagePath,
  isWebSocketPath,
} from "./lib/proxy-policy";

// Backend base URL for `/api/*` and `/ws/*` rewrites. The container entrypoint
// exports `DEEPTUTOR_API_BASE_URL` from `data/user/settings/system.json`
// (preferring `next_public_api_base`, then `next_public_api_base_external`,
// then `http://127.0.0.1:${BACKEND_PORT}`). This last-resort default applies
// only when nothing exported the variable at all.
//
// The loopback is spelled as the IPv4 literal, not `localhost`: on a dual-stack
// host that name can resolve to ::1 first, while the bundled backend listens
// on IPv4, so rewrites could fail to connect.
const API_BASE_URL = resolveBackendApiBase();

// Redirect to the login page, preserving the intended destination in `next`.
// A present-but-invalid cookie is cleared so the browser stops resending it;
// when no cookie was sent there is nothing to clear.
function redirectToLogin(
  req: NextRequest,
  { clearCookie }: { clearCookie: boolean },
): NextResponse {
  const loginUrl = req.nextUrl.clone();
  loginUrl.pathname = LOGIN_PATH;
  loginUrl.search = "";
  loginUrl.searchParams.set(
    "next",
    `${req.nextUrl.pathname}${req.nextUrl.search}`,
  );
  const response = NextResponse.redirect(loginUrl);
  if (clearCookie) response.cookies.delete(COOKIE_NAME);
  return response;
}

export function proxy(req: NextRequest): NextResponse {
  const { pathname, search } = req.nextUrl;
  const authEnabled = isServerAuthEnabled();

  // App Router can prefetch a query-independent page shell. Redirecting that
  // request caches /studio for later, qualified practice and notebook links.
  if (pathname === "/learning/today" && (req.method === "GET" || req.method === "HEAD") &&
      !req.nextUrl.searchParams.get("view") && !req.headers.has("rsc") &&
      !req.nextUrl.searchParams.has("_rsc")) {
    const target = req.nextUrl.clone();
    target.pathname = "/studio";
    return NextResponse.redirect(target, {
      status: 307, headers: { "cache-control": "private, no-store" },
    });
  }

  // Retired study-desk course containers are real HTTP redirects, not page
  // components that throw after the shell has started streaming.
  if (pathname === "/study-desk") {
    const target = req.nextUrl.clone();
    target.pathname = "/courses";
    return NextResponse.redirect(target, 307);
  }
  if (pathname.startsWith("/study-desk/") && (req.method === "GET" || req.method === "HEAD") &&
      !req.headers.has("rsc") && !req.nextUrl.searchParams.has("_rsc")) {
    let libraryId = pathname.slice("/study-desk/".length);
    try { libraryId = decodeURIComponent(libraryId); } catch { /* The library page handles malformed identifiers. */ }
    const legacy = studyDeskCourseRedirect(libraryId, req.nextUrl.searchParams.toString());
    if (legacy) {
      return NextResponse.redirect(new URL(legacy, req.url), {
        status: 307, headers: { "cache-control": "private, no-store" },
      });
    }
  }

  // Next's router uses this rewrite for normal HTTP and /ws upgrades. The
  // rewrite changes Host to the API server, so check the original here.
  const backendPath = isBackendPath(pathname);
  const codexCallback = isCodexCallbackPath(pathname);
  const protectedRoute =
    (backendPath ||
      codexCallback ||
      (req.method !== "GET" && req.method !== "HEAD")) &&
    !isProviderCallbackNavigation(pathname, req.method, req.headers);
  if (
    !authEnabled &&
    !allowsLocalFrontendRequest(req.headers, { protectedRoute })
  ) {
    if (
      req.headers.get("upgrade")?.toLowerCase() === "websocket" &&
      req.headers
        .get("connection")
        ?.split(",")
        .some((token) => token.trim().toLowerCase() === "upgrade")
    ) {
      // Next ignores middleware status responses during an upgrade. Without
      // the Upgrade header its proxy closes the socket before dialing upstream.
      // Discard every client header and the request path and query.
      return NextResponse.rewrite(new URL("/", API_BASE_URL), {
        request: { headers: new Headers({ connection: "close" }) },
      });
    }
    return new NextResponse(null, { status: 403 });
  }

  if (codexCallback) {
    return NextResponse.rewrite(
      new URL(CODEX_CALLBACK_API_PATH + search, API_BASE_URL),
    );
  }

  if (isRetiredPagePath(pathname)) {
    return new NextResponse(null, { status: 404 });
  }

  // 1. Bridge the origin gap: forward backend-relative paths to the API server.
  //    This keeps the URL knowledge in one place (the entrypoint + system.json)
  //    rather than baked into the frontend bundle.
  if (backendPath) {
    return NextResponse.rewrite(new URL(pathname + search, API_BASE_URL), {
      request: {
        headers: prepareBackendForwardHeaders(req.headers, {
          allowWebSocketUpgrade:
            req.method === "GET" && isWebSocketPath(pathname),
        }),
      },
    });
  }

  // 2. Auth gate — multi-user mode only. Disabled by default, and never blocks
  //    auth pages, Next.js internals, or public static assets (see
  //    isAuthExempt: that exemption is what keeps the logo/banner images
  //    loading once login is enabled — issue #599).
  if (!authEnabled || isAuthExempt(pathname)) {
    return NextResponse.next();
  }

  const token = req.cookies.get(COOKIE_NAME)?.value;
  if (classifyToken(token, Date.now()) !== "valid") {
    return redirectToLogin(req, { clearCookie: Boolean(token) });
  }

  return NextResponse.next();
}

export const config = {
  // Run on every request except Next.js internals and the favicon. The /api/*
  // and /ws/* paths are explicitly handled above (rewritten to the backend);
  // Knowledge-base creation and upload requests that carry multipart bodies
  // are handled by dedicated App Router endpoints that stream directly to
  // FastAPI. The browser's list call uses /api/knowledge-bases/list so it can
  // pass through the normal backend rewrite below. Excluding multipart routes
  // here is crucial:
  // merely entering Proxy makes Next clone and cap the multipart body.
  // the browser's /_next/image optimizer requests are excluded here, while the
  // optimizer's loopback fetch for the source image (e.g. /logo.png) is let
  // through the auth gate by isAuthExempt.
  matcher: [
    "/((?!_next/static|_next/image|favicon.ico|api/knowledge-bases(?:$|/[^/]+/upload(?:/|$))).*)",
  ],
};

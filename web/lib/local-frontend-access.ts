import { parseAuthEnabled } from "../shared/api/client";

const LOOPBACK_AUTHORITY =
  /^(localhost|127\.0\.0\.1|\[::1\])(?::([1-9][0-9]{0,4}))?$/i;

export function isServerAuthEnabled(): boolean {
  return parseAuthEnabled(
    process.env.DEEPTUTOR_AUTH_ENABLED ?? process.env.NEXT_PUBLIC_AUTH_ENABLED,
  );
}

export function allowsLocalFrontendRequest(
  headers: Headers,
  { protectedRoute }: { protectedRoute: boolean },
): boolean {
  // Next sets PORT to the actual bound port, including when it selected an
  // available port or was invoked with --port. Never infer it from a header.
  const port = process.env.PORT || process.env.FRONTEND_PORT || "3000";
  const host = LOOPBACK_AUTHORITY.exec(headers.get("host") ?? "");
  const implicitPort = port === "80" || port === "443" ? port : undefined;
  if (!host || (host[2] ?? implicitPort) !== port || Number(port) > 65535) {
    return false;
  }

  const fetchSite = headers.get("sec-fetch-site");
  const origin = headers.get("origin");
  if (origin !== null) {
    // The browser attests the initiator was served by this frontend's own
    // origin; through a forwarding proxy (a preview tunnel, a port forward)
    // that origin's port differs from PORT even though the page is ours.
    // `Sec-Fetch-Site` is browser-controlled and cannot be forged by a page
    // on another origin — a hostile page on a neighbouring port reports
    // `same-site`/`cross-site` and stays on the strict Origin check below.
    if (fetchSite === "same-origin") return true;
    const originParts = /^(https?):\/\/(.+)$/i.exec(origin);
    const originHost = originParts && LOOPBACK_AUTHORITY.exec(originParts[2]);
    const defaultOriginPort =
      originParts?.[1].toLowerCase() === "https" ? "443" : "80";
    return Boolean(
      originHost &&
        originHost[1].toLowerCase() === host[1].toLowerCase() &&
        (originHost[2] ?? defaultOriginPort) === port,
    );
  }

  // Image, script, and top-level requests can omit Origin. Fetch Metadata
  // still distinguishes cross-origin browsers from same-origin and native
  // clients. Apply this check to data routes, where a navigation can read data.
  return (
    !protectedRoute ||
    fetchSite === null ||
    fetchSite === "same-origin" ||
    fetchSite === "none"
  );
}

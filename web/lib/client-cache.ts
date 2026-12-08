// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { activeWorkspaceId } from "./workspace-scope";
import {
  recoveryIdentityResolved,
  recoveryIdentitySettledEpoch,
  recoveryPrincipal,
  recoveryPrincipalEpoch,
} from "./recovery-principal";

type CacheEntry<T> = {
  data?: T;
  promise?: Promise<T>;
  expiresAt: number;
};

const clientCache = new Map<string, CacheEntry<unknown>>();
let cacheEpoch = -1;

/**
 * Whether a captured identity/workspace still describes the caller.
 *
 * An unresolved identity (`principal === null`) is not "another account": it is
 * a session the server has not named yet, and the browser already sent this
 * session's cookies with the request. So the *first* answer that names it is
 * the same owner and must not be mistaken for a switch — otherwise every cold
 * load aborts its own requests when `/api/auth/status` lands a tick late.
 * Later identity changes are real switches and do abort.
 */
export function boundaryStillHolds(captured: {
  principal: string | null;
  epoch: number;
}): boolean {
  if (captured.principal === null) {
    // Compare the *current* epoch with the one the first answer produced: that
    // answer is this request's owner, and anything after it is a switch.
    return !recoveryIdentityResolved() ||
      recoveryPrincipalEpoch() === recoveryIdentitySettledEpoch();
  }
  return captured.principal === recoveryPrincipal() &&
    captured.epoch === recoveryPrincipalEpoch();
}

export function captureClientBoundary() {
  const principal = recoveryPrincipal();
  const epoch = recoveryPrincipalEpoch();
  const workspace = activeWorkspaceId();
  // Requests made before identity resolves are never cached (see below), so
  // tolerating that first answer here cannot let one account read another's
  // entries back out of the cache.
  const isCurrent = () => boundaryStillHolds({ principal, epoch }) &&
    workspace === activeWorkspaceId();
  return {
    principal, epoch, workspace, isCurrent,
    assertCurrent() {
      if (!isCurrent()) throw new DOMException("The account or workspace changed.", "AbortError");
    },
  };
}

interface CacheOptions {
  ttlMs?: number;
  force?: boolean;
}

export async function withClientCache<T>(
  key: string,
  loader: () => Promise<T>,
  options: CacheOptions = {},
): Promise<T> {
  const { ttlMs = 30_000, force = false } = options;

  if (typeof window === "undefined") {
    return loader();
  }

  const boundary = captureClientBoundary();
  if (cacheEpoch !== boundary.epoch) {
    clientCache.clear();
    cacheEpoch = boundary.epoch;
  }
  if (!boundary.principal) {
    const value = await loader();
    // Only a workspace switch is a boundary here: identity resolving while the
    // request was in flight is the answer to this very request's question.
    if (boundary.workspace !== activeWorkspaceId()) boundary.assertCurrent();
    return value;
  }

  const now = Date.now();
  key = `${key}:workspace=${encodeURIComponent(boundary.workspace)}:account=${encodeURIComponent(boundary.principal)}:epoch=${boundary.epoch}`;
  const cached = clientCache.get(key) as CacheEntry<T> | undefined;
  if (!force && cached) {
    if (cached.data !== undefined && cached.expiresAt > now) {
      return cached.data;
    }
    if (cached.promise) {
      return cached.promise;
    }
  }

  const promise = loader()
    .then((value) => {
      boundary.assertCurrent();
      // Invalidated or superseded requests must not repopulate stale data.
      if (clientCache.get(key)?.promise === promise) {
        clientCache.set(key, {
          data: value,
          expiresAt: Date.now() + ttlMs,
        });
      }
      return value;
    })
    .catch((error) => {
      if (clientCache.get(key)?.promise === promise) clientCache.delete(key);
      throw error;
    });

  clientCache.set(key, {
    promise,
    expiresAt: now + ttlMs,
  });

  return promise;
}

export function invalidateClientCache(prefix: string): void {
  for (const key of clientCache.keys()) {
    if (key.startsWith(prefix)) {
      clientCache.delete(key);
    }
  }
}

// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import { fetchAuthStatus } from "@/lib/auth";
import {
  recoveryPrincipalEpoch,
  RECOVERY_PRINCIPAL_CHANGED,
} from "@/lib/recovery-principal";

export interface LearningPolicyState {
  /** Surfaces this account may open. Everything else is hidden, not a 403. */
  allowedSurfaces: string[];
}

export interface AuthStatusState {
  /** Whether auth is enabled on the backend. */
  enabled: boolean;
  /** Whether the current session is authenticated. */
  authenticated: boolean;
  /** Whether the authenticated user is an admin. */
  isAdmin: boolean;
  /** Stable account id for account-scoped browser state. */
  userId: string | null;
  /** False when the runtime status endpoint could not be reached. */
  statusAvailable: boolean;
  /** True until the first status fetch resolves. */
  loading: boolean;
  /**
   * Effective learning policy from ``GET /api/auth/status``. Null for accounts
   * without one. The shell reads ``allowedSurfaces`` so denied features are
   * absent instead of offered and then rejected (#1222).
   */
  learningPolicy: LearningPolicyState | null;
}

const INITIAL: AuthStatusState = {
  enabled: false,
  authenticated: false,
  isAdmin: false,
  userId: null,
  statusAvailable: false,
  loading: true,
  learningPolicy: null,
};

function learningPolicyFromStatus(
  status: Awaited<ReturnType<typeof fetchAuthStatus>>,
): LearningPolicyState | null {
  const policy = status?.learning_policy;
  if (!policy) return null;
  const surfaces = (policy.allowed_surfaces ?? ["chat", "reading"]).filter(
    (surface) => surface.trim().length > 0,
  );
  return { allowedSurfaces: surfaces.length ? surfaces : ["chat", "reading"] };
}

/**
 * Resolve auth state at runtime from the backend (`/api/auth/status`).
 *
 * The frontend bundle is URL- and auth-agnostic (see web/lib/api.ts): the auth
 * toggle is a runtime setting read from `data/user/settings/auth.json`, never
 * baked into the build. Components that need to know whether auth is on — to
 * show the Sign-out / Admin affordances — use this hook instead of a build-time
 * constant, so it works identically on Docker (read-only rootfs), the PyPI
 * `deeptutor start` launcher, and source dev.
 */
function loadAuthStatus(): Promise<AuthStatusState> {
  return fetchAuthStatus().then((status) => ({
    enabled: Boolean(status?.enabled),
    authenticated: Boolean(status?.authenticated),
    isAdmin: status?.role === "admin",
    userId:
      typeof status?.user_id === "string" && status.user_id.trim()
        ? status.user_id
        : null,
    statusAvailable: status !== null,
    loading: false,
    learningPolicy: learningPolicyFromStatus(status),
  }));
}

export function useAuthStatus(): AuthStatusState {
  const epoch = useSyncExternalStore(subscribeIdentity, recoveryPrincipalEpoch, serverEpoch);
  const [resolved, setResolved] = useState<{ epoch: number; value: AuthStatusState } | null>(null);

  useEffect(() => {
    let alive = true;
    loadAuthStatus().then((next) => {
      // Resolving authentication can itself establish a new principal. Its
      // event starts a fresh read (normally satisfied by the auth cache), so
      // this response must not revive an earlier account or policy.
      if (alive && recoveryPrincipalEpoch() === epoch) {
        setResolved({ epoch, value: next });
      }
    });
    return () => {
      alive = false;
    };
  }, [epoch]);

  // Hide permissions immediately on a boundary, before the next effect runs.
  return resolved?.epoch === epoch ? resolved.value : INITIAL;
}

function subscribeIdentity(listener: () => void): () => void {
  window.addEventListener(RECOVERY_PRINCIPAL_CHANGED, listener);
  return () => window.removeEventListener(RECOVERY_PRINCIPAL_CHANGED, listener);
}

function serverEpoch(): number { return 0; }

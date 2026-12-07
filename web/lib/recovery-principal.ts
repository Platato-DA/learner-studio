// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
/** Recovery ownership comes only from a resolved server authentication status. */
export const RECOVERY_PRINCIPAL_CHANGED = "deeptutor:recovery-principal-changed";
let principal: string | null = null;
let epoch = 0;
/**
 * Whether the server has answered "who is this session?" at least once.
 *
 * Until then `principal === null` means *unknown*, not *nobody*: the browser
 * still sent this session's cookies. Data requested in that window belongs to
 * whoever the first answer names, which is why requests may wait for it instead
 * of being discarded as a change of account.
 */
let identityResolved = false;
/** The epoch produced by that first answer; later bumps are real switches. */
let settledEpoch = 0;

/** Changes even when a user signs out and back in as the same account. */
export function recoveryPrincipalEpoch(): number { return epoch; }

export function recoveryPrincipal(): string | null {
  return principal;
}

export function recoveryIdentityResolved(): boolean { return identityResolved; }

/** Epoch at which identity was first established; only later bumps are switches. */
export function recoveryIdentitySettledEpoch(): number { return settledEpoch; }

/** Forget that identity was resolved, so the next status answer settles again. */
export function resetRecoveryIdentity(): void {
  identityResolved = false;
  settledEpoch = epoch;
}

function markIdentityResolved(): void {
  if (identityResolved) return;
  identityResolved = true;
  settledEpoch = epoch;
}

export function updateRecoveryPrincipal(status: {
  enabled: boolean; authenticated: boolean; user_id?: string;
} | null): void {
  const next = status?.enabled === false ? "single-user"
    : status?.enabled === true && status.authenticated === true &&
      typeof status.user_id === "string" && status.user_id.trim()
      ? "user:" + status.user_id : null;
  if (next === principal) {
    // The server answered — that answer is what settles identity, even when it
    // is the anonymous `null` this module already held.
    markIdentityResolved();
    return;
  }
  principal = next;
  epoch += 1;
  markIdentityResolved();
  if (typeof window !== "undefined") window.dispatchEvent(new Event(RECOVERY_PRINCIPAL_CHANGED));
}

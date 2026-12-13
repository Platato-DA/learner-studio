import { buildResumeTurn } from "@/contracts/parse/turn-command";

interface IdleTurnRecoveryInput {
  isStreaming: boolean;
  hasPendingUserInput: boolean;
  activeTurnId: string | null;
  lastSeq: number;
  /** Last activity used by the ordinary quiet-stream resubscribe backoff. */
  updatedAt: number;
  /** Last frame proving turn progress. Falls back to ``updatedAt`` for old callers. */
  streamProgressAt?: number;
  now: number;
  idleTimeoutMs: number;
  /** Current socket state; omitted by older callers and treated as connected. */
  transportConnected?: boolean;
  /** Browser connectivity; omitted by older callers and treated as online. */
  browserOnline?: boolean;
}

/** Grace period for proving an interrupted stream is not merely reconnecting.
 *  At the watchdog's 10s cadence this settles within 30s even in the worst
 *  phase, while a healthy-but-quiet connected stream never reaches this path. */
export const NETWORK_FAILURE_IDLE_TIMEOUT_MS = 15_000;

export type IdleTurnRecoveryDecision =
  | { kind: "none" }
  | { kind: "resubscribe"; message: ReturnType<typeof buildResumeTurn> }
  | { kind: "reconcile" }
  | { kind: "fail"; errorCode: "network_offline" };

/**
 * Decide what the client-side idle watchdog should do.
 *
 * A quiet WebSocket is not proof that a server turn failed. Long research
 * tool calls can legitimately emit nothing for several minutes, and the
 * backend keeps the turn alive when a browser briefly disconnects. The
 * converse is not true: once the browser is offline or the transport is
 * interrupted, leaving the answer spinner running forever is dishonest. That
 * case becomes a retryable network failure after a short no-progress grace
 * period. Only then does the ordinary quiet-stream path re-subscribe from the
 * last received sequence so buffered events (including a missed terminal
 * event) are replayed.
 */
export function decideIdleTurnRecovery(
  input: IdleTurnRecoveryInput,
): IdleTurnRecoveryDecision {
  if (!input.isStreaming || input.hasPendingUserInput) return { kind: "none" };
  const transportInterrupted =
    input.browserOnline === false || input.transportConnected === false;
  const streamProgressAt = input.streamProgressAt ?? input.updatedAt;
  if (transportInterrupted) {
    if (!input.activeTurnId) {
      // Without a server turn id there is no proof the backend admitted the
      // submission. Keep the existing unsent-submission/reconciliation path;
      // calling this an assistant network failure would be a false durable fact.
      if (input.now - input.updatedAt <= input.idleTimeoutMs) {
        return { kind: "none" };
      }
      return { kind: "reconcile" };
    }
    if (input.now - streamProgressAt >= NETWORK_FAILURE_IDLE_TIMEOUT_MS) {
      return { kind: "fail", errorCode: "network_offline" };
    }
    return { kind: "none" };
  }
  if (input.now - input.updatedAt <= input.idleTimeoutMs) {
    return { kind: "none" };
  }
  if (!input.activeTurnId) return { kind: "reconcile" };
  return {
    kind: "resubscribe",
    message: buildResumeTurn({
      turnId: input.activeTurnId,
      afterSeq: input.lastSeq,
    }),
  };
}

/**
 * Whether a stored `running` status still describes a live turn.
 *
 * The backend sets a session's status to `running` when a turn starts and
 * clears it when the turn reaches a terminal state. A process that dies
 * mid-turn — a crash, a restart, a killed dev server — never gets to clear
 * it, so the row keeps saying `running` forever. Opening such a session used
 * to put the whole surface into "answering": the composer showed Stop instead
 * of Send, so the learner could not say anything, and nothing was streaming
 * for them to stop. The idle watchdog could not rescue it either, because
 * loading a session stamps `updatedAt` with the load time, which makes a
 * four-day-old turn look freshly active on every tick.
 *
 * Recency is what separates the two cases. A turn that really is running was
 * touched moments ago — the same signal the idle watchdog already trusts, so
 * this reuses its window (Settings › Network) rather than inventing a second
 * notion of "too quiet". Past that window, the status is stale bookkeeping
 * rather than a live turn, and the honest local answer is `idle`: we do not
 * know whether it finished or failed, only that it is not happening now.
 */
export function resolveLoadedRunStatus<T extends string>(
  status: T,
  lastActivityAt: number,
  now: number,
  idleTimeoutMs: number,
): T | "idle" {
  if (status !== "running") return status;
  // No usable timestamp: trust the server rather than guessing.
  if (!Number.isFinite(lastActivityAt) || lastActivityAt <= 0) return status;
  if (now - lastActivityAt <= idleTimeoutMs) return status;
  return "idle";
}

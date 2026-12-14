// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { NETWORK_FAILURE_IDLE_TIMEOUT_MS } from "@/lib/chat-idle-recovery";

const BASE_DELAY_MS = 250;
const MAX_DELAY_MS = 8_000;
const IDLE_ATTEMPT_LIMIT = 5;

export function reconnectDelay(
  attempt: number,
  random: () => number = Math.random,
): number {
  const exponential = Math.min(
    MAX_DELAY_MS,
    BASE_DELAY_MS * 2 ** Math.max(0, attempt),
  );
  const jitter = 0.8 + Math.min(1, Math.max(0, random())) * 0.4;
  return Math.round(exponential * jitter);
}

export function shouldReconnect(input: {
  attempt: number;
  activeTurnId: string | null;
  admissionPending?: boolean;
  admissionInterruptedMs?: number;
  pageVisible: boolean;
}): boolean {
  if (input.activeTurnId) return true;
  if (input.admissionPending) {
    return (input.admissionInterruptedMs ?? 0) < NETWORK_FAILURE_IDLE_TIMEOUT_MS;
  }
  return input.pageVisible && input.attempt < IDLE_ATTEMPT_LIMIT;
}

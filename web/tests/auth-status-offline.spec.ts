import { afterEach, describe, expect, it, vi } from "vitest";

import { fetchAuthStatus, invalidateAuthStatusCache } from "@/lib/auth";
import {
  RECOVERY_PRINCIPAL_CHANGED,
  recoveryPrincipal,
  recoveryPrincipalEpoch,
} from "@/lib/recovery-principal";

const singleUser = { enabled: false, authenticated: false };

function okResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

describe("fetchAuthStatus offline behavior", () => {
  afterEach(() => {
    invalidateAuthStatusCache();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("never moves a resolved principal when the status request fails", async () => {
    // C-OFFLINE root cause: a draft save while offline re-checked auth status,
    // the network error was handed to updateRecoveryPrincipal as if it were the
    // anonymous answer, and the principal flip wiped every open conversation.
    const fetchMock = vi.fn(async () => okResponse(singleUser));
    vi.stubGlobal("fetch", fetchMock);

    await fetchAuthStatus();
    expect(recoveryPrincipal()).toBe("single-user");
    const settledEpoch = recoveryPrincipalEpoch();
    const events: string[] = [];
    const listener = () => events.push("changed");
    window.addEventListener(RECOVERY_PRINCIPAL_CHANGED, listener);

    // Expire the five-second cache so the next read hits the network, then
    // take the network away: the failure must not be treated as an answer.
    const now = vi.spyOn(Date, "now");
    now.mockReturnValue(Date.now() + 10_000);
    fetchMock.mockRejectedValue(new TypeError("network offline"));

    const status = await fetchAuthStatus();

    expect(status).toBeNull();
    expect(recoveryPrincipal()).toBe("single-user");
    expect(recoveryPrincipalEpoch()).toBe(settledEpoch);
    expect(events).toEqual([]);
    window.removeEventListener(RECOVERY_PRINCIPAL_CHANGED, listener);
  });

  it("still moves the principal on a real answer", async () => {
    const fetchMock = vi.fn(async () => okResponse(singleUser));
    vi.stubGlobal("fetch", fetchMock);

    await fetchAuthStatus();
    expect(recoveryPrincipal()).toBe("single-user");

    const now = vi.spyOn(Date, "now");
    now.mockReturnValue(Date.now() + 10_000);
    fetchMock.mockResolvedValue(
      okResponse({ enabled: true, authenticated: true, user_id: "learner-1" }),
    );

    await fetchAuthStatus();
    expect(recoveryPrincipal()).toBe("user:learner-1");
  });
});

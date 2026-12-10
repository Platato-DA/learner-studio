import { afterEach, describe, expect, it, vi } from "vitest";

import {
  readWorkspaceDraft,
  saveWorkspaceDraft,
  type WorkspaceDraft,
} from "@/lib/workspace-drafts";
import { updateRecoveryPrincipal } from "@/lib/recovery-principal";

// jsdom has no IndexedDB — the same in-memory transaction stub the draft
// property tests use.
function installDraftStore() {
  const records = new Map<string, WorkspaceDraft>();
  function transaction() {
    const pending: (() => void)[] = [];
    const store = {
      get(key: string) {
        const request = { result: undefined as WorkspaceDraft | undefined, onsuccess() {} };
        pending.push(() => {
          request.result = structuredClone(records.get(key));
          request.onsuccess();
        });
        return request;
      },
      put(draft: WorkspaceDraft, key: string) { pending.push(() => records.set(key, structuredClone(draft))); },
      delete(key: string) { pending.push(() => records.delete(key)); },
    };
    const tx = { objectStore: () => store, oncomplete() {} };
    queueMicrotask(() => {
      for (const request of pending) request();
      tx.oncomplete();
    });
    return tx;
  }
  vi.stubGlobal("indexedDB", {
    open() {
      const request = { result: { transaction, close() {} }, onsuccess() {} };
      queueMicrotask(() => request.onsuccess());
      return request;
    },
  });
}

describe("workspace drafts offline", () => {
  afterEach(() => {
    updateRecoveryPrincipal(null);
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("keeps saving and reading drafts while the network is down", async () => {
    // C-OFFLINE evidence: the typed draft never reached IndexedDB because the
    // draft key asked the network for identity first, and offline that answer
    // never came — a reload then showed an empty composer.
    updateRecoveryPrincipal({ enabled: false, authenticated: false });
    installDraftStore();
    // Every network attempt fails: key derivation must not need one.
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));

    await saveWorkspaceDraft({ text: "断网时打的草稿", attachments: [] }, "study", "/chat");
    const draft = await readWorkspaceDraft("study", "/chat");

    expect(draft?.text).toBe("断网时打的草稿");
  });

  it("keys drafts to the signed-in account while offline", async () => {
    updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: "learner-1" });
    installDraftStore();
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));

    await saveWorkspaceDraft({ text: "draft", attachments: [] }, "study", "/chat");
    expect(await readWorkspaceDraft("study", "/chat")).toEqual({ text: "draft", attachments: [] });

    // A different account must not see it — ownership is unchanged offline.
    updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: "learner-2" });
    expect(await readWorkspaceDraft("study", "/chat")).toBeUndefined();
  });
});

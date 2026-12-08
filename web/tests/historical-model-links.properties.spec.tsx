import { act, render, within } from "@testing-library/react";
import fc from "fast-check";
import type { ComponentProps } from "react";
import { expect, it, vi } from "vitest";

import { StudioToolDirectory } from "@/features/chat/components/StudioToolDirectory";
import { LibraryConversation } from "@/features/study-desk/LibraryConversation";

const inputs = vi.hoisted(() => ({
  language: "en", query: new URLSearchParams(), hasModel: false, speechReady: false,
  loadSession: vi.fn(async () => []), showCachedSession: vi.fn(() => false), setActive: vi.fn(),
}));
vi.mock("next/link", () => ({ default: (props: ComponentProps<"a">) => <a {...props} /> }));
vi.mock("next/navigation", () => ({ useSearchParams: () => inputs.query }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ i18n: { language: inputs.language }, t: (key: string) => key }) }));
vi.mock("@/hooks/useOnlineStatus", () => ({ useOnlineStatus: () => true }));
vi.mock("@/context/AppShellContext", () => ({ useAppShell: () => ({ setActiveSessionId: inputs.setActive }) }));
vi.mock("@/components/access/CapabilityAccessContext", () => ({ useCapabilityAccess: () => ({ has: () => inputs.hasModel }) }));
vi.mock("@/features/chat/ChatStateAdapter", () => ({
  useChatStateAdapter: () => ({ state: { sessionId: null, messages: [] }, loadSession: inputs.loadSession, showCachedSession: inputs.showCachedSession }),
}));
vi.mock("@/lib/workspace-drafts", () => ({ readWorkspaceDraft: async () => null, saveWorkspaceDraft: async () => undefined }));
vi.mock("@/lib/api", async original => ({
  ...await original<typeof import("@/lib/api")>(),
  apiFetch: async () => ({ ok: true, json: async () => ({ tools: [] }) }),
}));
vi.mock("@/lib/settings-readiness", async original => ({
  ...await original<typeof import("@/lib/settings-readiness")>(),
  fetchSettingsReadiness: async () => ({ rows: [{ id: "catalog.tts", state: inputs.speechReady ? "enabled_verified" : "not_selected" }] }),
}));

const noop = () => {};
const token = fc.stringMatching(/^[a-zA-Z0-9_-]{1,12}$/);
it("P0-04 sends the real library, tool setup and unavailable speech actions to their live, workspace-scoped destinations", async () => {
  await fc.assert(fc.asyncProperty(token, token, fc.boolean(), fc.boolean(), async (workspace, course, hasModel, speechReady) => {
    inputs.hasModel = hasModel;
    inputs.speechReady = speechReady;
    inputs.query = new URLSearchParams({ course, dt_workspace: workspace });
    for (const language of ["en", "zh"]) {
      inputs.language = language;
      const surface = render(<>
        <LibraryConversation library={"course:" + course} session={"s-" + course} workspace={workspace} deviceKey={workspace}
          selected={[]} refreshing={false} openCitation={noop} onSave={noop} />
        <StudioToolDirectory workspace={workspace} scope={"course:" + course} courses={[]} modes={["audio_overview"]} modelMissing={!hasModel}
          disabled={false} onNavigate={noop} onMode={noop} onSearch={noop} onSearchRecovered={noop} />
      </>);
      try {
        await act(async () => { await Promise.resolve(); });
        const ui = within(surface.container);
        const links = [
          [language === "en" ? "Model settings" : "模型设置", "/settings/llm", !hasModel],
          [language === "en" ? "Connect a model for generation tools" : "连接模型以使用生成工具", "/studio/setup", !hasModel],
          [language === "en" ? "Audio overview · Configure speech synthesis" : "音频概览 · 配置语音合成", "/settings/voice", !speechReady],
        ] as const;
        for (const [name, pathname, visible] of links) {
          const node = ui.queryByRole("link", { name }) as HTMLAnchorElement | null;
          if (visible) {
            expect(node).toBeVisible();
            const href = new URL(node!.href);
            expect([href.pathname, href.searchParams.get("dt_workspace")]).toEqual([pathname, workspace]);
          } else {
            expect(node).toBeNull();
          }
        }
        if (speechReady) expect(ui.getByRole("button", { name: language === "en" ? "Audio overview" : "音频概览" })).toBeInTheDocument();
      } finally { surface.unmount(); }
    }
  }), { numRuns: 16 });
});

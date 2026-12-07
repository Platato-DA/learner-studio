// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import TaskBoardRuntime from "@/components/tasks/TaskBoardRuntime";
import WorkspaceSidebar, { WorkspaceUnreadTracker } from "@/components/sidebar/WorkspaceSidebar";
import AppShell from "@/components/layout/AppShell";
import { CapabilityAccessProvider } from "@/components/access/CapabilityAccessContext";
import CapabilityGate from "@/components/access/CapabilityGate";
import LlmGuidanceBar from "@/components/access/LlmGuidanceBar";
import { ChatRuntimeProvider } from "@/features/chat";
import { ReadingProvider } from "@/context/ReadingContext";
import { Suspense } from "react";
import { WorkspaceRuntimeBoundary } from "@/components/workspaces/WorkspaceRuntimeBoundary";

export default function WorkspaceLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <TaskBoardRuntime>
      <CapabilityAccessProvider>
        <Suspense>
          <WorkspaceRuntimeBoundary>
            <ChatRuntimeProvider>
              <WorkspaceUnreadTracker />
              {/* Above the page on purpose: sending the first message navigates
            /chat → /chat/<id>, which remounts the page. The open document
            must not die with it. */}
              <ReadingProvider>
                <AppShell sidebar={<WorkspaceSidebar />} notice={<LlmGuidanceBar />}>
                  <CapabilityGate>{children}</CapabilityGate>
                </AppShell>
              </ReadingProvider>
            </ChatRuntimeProvider>
          </WorkspaceRuntimeBoundary>
        </Suspense>
      </CapabilityAccessProvider>
    </TaskBoardRuntime>
  );
}

import { useRef, useState } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { MessageSquare } from "lucide-react";

import ChatComposer from "@/components/chat/home/ChatComposer";
import type { CapabilityDef } from "@/features/capabilities/presentation";
import type { StudyCourse } from "@/lib/courses-api";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock("@/lib/workspace-drafts", () => ({
  readWorkspaceDraft: vi.fn().mockResolvedValue(null),
  saveWorkspaceDraft: vi.fn().mockResolvedValue(undefined),
}));

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const activeCap: CapabilityDef = {
  value: "",
  label: "Chat",
  description: "Flexible conversation with any tool",
  icon: MessageSquare,
  allowedTools: [],
};

function makeCourse(id: string, name: string): StudyCourse {
  return {
    id,
    name,
    description: "",
    color: "#C65D2E",
    created_at: 1,
    updated_at: 1,
    instructions: "",
    agent_notes: "",
    default_capability: "",
    default_persona: "",
    resources: [],
    syllabus: [],
    status: "active",
    archived_at: 0,
  };
}

function Harness({
  courseId = "",
  onSelectCourse = () => {},
}: {
  courseId?: string;
  onSelectCourse?: (courseId: string) => void;
}) {
  const [spaceOpen, setSpaceOpen] = useState(false);
  const composerRef = useRef<HTMLDivElement>(null);
  const capMenuRef = useRef<HTMLDivElement>(null);
  const capBtnRef = useRef<HTMLButtonElement>(null);
  const spaceMenuRef = useRef<HTMLDivElement>(null);
  const spaceBtnRef = useRef<HTMLButtonElement>(null);
  const dragCounter = useRef(0);

  return (
    <ChatComposer
      composerRef={composerRef}
      capMenuRef={capMenuRef}
      capBtnRef={capBtnRef}
      spaceMenuRef={spaceMenuRef}
      spaceBtnRef={spaceBtnRef}
      dragCounter={dragCounter}
      dragging={false}
      capMenuOpen={false}
      spaceMenuOpen={spaceOpen}
      hasMessages={false}
      attachments={[]}
      attachmentError={null}
      activeCap={activeCap}
      courses={[makeCourse("course-1", "Linear Algebra")]}
      courseId={courseId}
      onSelectCourse={onSelectCourse}
      knowledgeBases={[]}
      llmOptions={[]}
      activeLLMDefault={null}
      llmSelection={null}
      llmOptionsLoading={false}
      llmOptionsError={false}
      selectedNotebookRecords={[]}
      selectedBookReferences={[]}
      selectedHistorySessions={[]}
      selectedAgentSessions={[]}
      selectedQuestionEntries={[]}
      notebookReferenceGroups={[]}
      selectedPersona={null}
      selectedMemoryFiles={[]}
      selectedKnowledgeBases={[]}
      isStreaming={false}
      isVisualizeMode={false}
      capabilityNeedsConfig={false}
      capabilityConfigConfirmed={false}
      onRequestConfigConfirm={() => {}}
      capabilities={[activeCap]}
      onSetCapMenuOpen={() => {}}
      onSetSpaceMenuOpen={setSpaceOpen}
      onToggleKB={() => {}}
      onSelectLLM={() => {}}
      onSelectNotebookPicker={() => {}}
      onSelectBookPicker={() => {}}
      onSelectHistoryPicker={() => {}}
      onSelectAgentsPicker={() => {}}
      onSelectQuestionBankPicker={() => {}}
      onSelectPersonaPicker={() => {}}
      onSelectMemoryPicker={() => {}}
      onClearPersona={() => {}}
      onToggleMemoryFile={() => {}}
      onSend={() => {}}
      onRemoveAttachment={() => {}}
      onRemoveHistory={() => {}}
      onRemoveAgent={() => {}}
      onRemoveBookReference={() => {}}
      onRemoveNotebook={() => {}}
      onRemoveQuestion={() => {}}
      onDragEnter={() => {}}
      onDragLeave={() => {}}
      onDragOver={() => {}}
      onDrop={() => {}}
      onPaste={() => {}}
      onAddFiles={() => {}}
      onSelectCapability={() => {}}
      onCancelStreaming={() => {}}
    />
  );
}

it("shows 'Pick a course' while the chat is unbound", () => {
  render(<Harness courseId="" />);
  expect(
    screen.getByRole("button", { name: /Pick a course/ }),
  ).toBeInTheDocument();
});

it("binding a course through the pill calls the course selection", () => {
  const onSelectCourse = vi.fn();
  render(<Harness courseId="" onSelectCourse={onSelectCourse} />);

  fireEvent.click(screen.getByRole("button", { name: /Pick a course/ }));
  fireEvent.click(
    screen.getByRole("menuitemradio", { name: /Linear Algebra/ }),
  );

  expect(onSelectCourse).toHaveBeenCalledWith("course-1");
});

it("names the bound course and clears the binding", () => {
  const onSelectCourse = vi.fn();
  render(<Harness courseId="course-1" onSelectCourse={onSelectCourse} />);

  expect(
    screen.getByRole("button", { name: /Linear Algebra/ }),
  ).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: /Pick a course/ }),
  ).toBeNull();

  fireEvent.click(screen.getByRole("button", { name: "Clear course" }));
  expect(onSelectCourse).toHaveBeenCalledWith("");
});

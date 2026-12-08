import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CourseWorkDraft } from "@/features/learner-studio/CourseWorkDraft";
import { readCourseWorkDraft, writeCourseWorkDraft } from "@/features/learner-studio/drafts";
import { CourseWorkError, type CourseWorkHistory, type CourseWorkState } from "@/lib/course-work-api";
import type { LearnerTask } from "@/lib/learner-studio";
import { updateRecoveryPrincipal } from "@/lib/recovery-principal";

const fixture = vi.hoisted(() => {
  const copy: Record<string, string> = {
    "learner.courseWork.title": "课程作业草稿",
    "learner.courseWork.changed": "你修改了 {{count}} 段",
    "learner.courseWork.gate.no_baseline": "先开始起草。",
    "learner.courseWork.gate.empty_draft": "草稿是空的。",
    "learner.courseWork.gate.no_change": "还没有哪一段和基准稿不同。",
    "learner.courseWork.gate.changed": "你的草稿和基准稿有差异。",
    "learner.courseWork.saveFirst": "先保存改动再提交。",
    "learner.courseWork.confirmMissing": "确认上方范围后才能提交。",
    "learner.courseWork.confirm": "我已核对这份草稿，并作为我的提交交上去。",
    "learner.courseWork.submit": "提交 v{{version}}",
    "learner.courseWork.submitRange": "将提交 v{{version}}：{{count}} 段有改动，{{characters}} 个字符有改动。",
    "learner.courseWork.changedSections": "{{count}} 段有改动",
    "learner.courseWork.changedCharacters": "{{count}} 个字符有改动",
    "learner.courseWork.submitted": "已于 {{when}} 提交 v{{version}}。",
    "learner.courseWork.save": "保存",
    "learner.courseWork.start": "开始起草",
    "learner.courseWork.working": "你的草稿",
    "learner.courseWork.baseline": "基准稿",
    "learner.courseWork.baselineSource": "版本 {{version}}，由课件生成，你的草稿从它开始。",
    "learner.courseWork.expand": "展开",
    "learner.courseWork.collapse": "收起",
    "learner.courseWork.history": "版本记录",
    "learner.courseWork.historyItem": "#{{version}} · {{when}} · {{summary}}",
    "learner.courseWork.historyDelta": "{{count}} 段 · {{characters}} 个字符",
    "learner.courseWork.summary.baseline": "课件基准稿",
    "learner.courseWork.summary.working_copy": "建立工作副本",
    "learner.courseWork.summary.edited": "有实质修改",
    "learner.courseWork.summary.formatting_only": "仅格式变化",
    "learner.courseWork.summary.legacy": "较早版本",
    "learner.courseWork.export": "导出",
    "learner.courseWork.exportRange": "导出 {{count}} 个版本与当前草稿。",
    "learner.courseWork.conflict": "这个任务已变更，请重新载入后再保存。",
    "learner.courseWork.failure": "草稿没有载入，请重试。",
    "learner.courseWork.staleEvidence": "源文件已变更，这段引用已隐藏。",
    "learner.courseWork.evidenceCount": "{{count}} 条引用",
    "learner.courseWork.notes.no_requirements": "这个任务没有备注，要求一节为空。",
    "learner.courseWork.page": "第 {{page}} 页",
    "learner.courseWork.outlineLead": "分段来自本课程的课件与考纲。",
    "learner.courseWork.recovered": "已恢复这个浏览器标签页中的未保存修改。请保存，让内容保留在草稿中。",
    "learner.courseWork.reload": "丢弃恢复的修改并载入已保存版本",
    "learner.courseWork.draftStorageFailure": "当前浏览器无法保存恢复副本，请在离开页面前保存修改。",
    "writingEntry.openWorkbench": "打开 6 阶段写作工作台",
  };
  const t = (key: string, values?: Record<string, unknown>) =>
    Object.entries(values ?? {}).reduce(
      (text, [name, value]) => text.replaceAll(`{{${name}}}`, String(value)),
      copy[key] ?? key,
    );
  return {
    copy,
    t,
    getCourseWork: vi.fn(),
    startCourseWorkDraft: vi.fn(),
    saveCourseWorkDraft: vi.fn(),
    checkCourseWorkSubmit: vi.fn(),
    submitCourseWork: vi.fn(),
    getCourseWorkHistory: vi.fn(),
    exportCourseWork: vi.fn(),
    refreshTaskBoard: vi.fn(),
    createObjectURL: vi.fn(() => "blob:course-work"),
    revokeObjectURL: vi.fn(),
  };
});

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: fixture.t,
    i18n: { language: "zh", resolvedLanguage: "zh" },
  }),
}));
vi.mock("@/lib/course-work-api", async (original) => ({
  ...(await original<typeof import("@/lib/course-work-api")>()),
  getCourseWork: fixture.getCourseWork,
  startCourseWorkDraft: fixture.startCourseWorkDraft,
  saveCourseWorkDraft: fixture.saveCourseWorkDraft,
  checkCourseWorkSubmit: fixture.checkCourseWorkSubmit,
  submitCourseWork: fixture.submitCourseWork,
  getCourseWorkHistory: fixture.getCourseWorkHistory,
  exportCourseWork: fixture.exportCourseWork,
}));
vi.mock("@/lib/task-board-store", () => ({ refreshTaskBoard: fixture.refreshTaskBoard }));

const TASK = { id: "task-1", course_id: "course-1", kind: "coursework" } as LearnerTask;
const UPDATED_AT = "2026-11-08T10:00:00+00:00";
const BASELINE_TEXT = "# 二分查找\n\n## 边界\n\n区间按中点收缩。\n";
const WORKING_TEXT = "# 二分查找\n\n## 边界\n\n区间按中点收缩，每次减半。\n";

function gate(overrides: Partial<CourseWorkState["gate"]> = {}): CourseWorkState["gate"] {
  return {
    reason: "no_change",
    requires_confirmation: false,
    changed_sections: [],
    unchanged_sections: ["s1", "s2"],
    changed_characters: 0,
    ...overrides,
  };
}

function state(overrides: Partial<CourseWorkState> = {}): CourseWorkState {
  return {
    course_id: "course-1",
    course_name: "算法",
    task_id: "task-1",
    task_title: "二分查找作业",
    task_updated_at: UPDATED_AT,
    language: "zh",
    baseline: {
      version: 1,
      artifact: BASELINE_TEXT,
      created_at: "2026-11-08T09:00:00+00:00",
      origin: "agent_baseline",
    },
    draft: {
      version: 2,
      artifact: BASELINE_TEXT,
      created_at: "2026-11-08T09:00:00+00:00",
      origin: "learner",
    },
    versions: [
      { version: 2, created_at: "2026-11-08T09:00:00+00:00", origin: "learner" },
      { version: 1, created_at: "2026-11-08T09:00:00+00:00", origin: "agent_baseline" },
    ],
    sections: [
      { id: "s1", title: "要求", body: "" },
      { id: "s2", title: "边界", body: "区间按中点收缩。" },
    ],
    gate: gate(),
    submission: null,
    outline: null,
    ...overrides,
  };
}

function history(overrides: Partial<CourseWorkHistory> = {}): CourseWorkHistory {
  return {
    course_id: "course-1",
    task_id: "task-1",
    baseline_version: 1,
    working_version: 3,
    items: [
      {
        version: 3,
        origin: "learner",
        created_at: "2026-11-08T11:00:00+00:00",
        summary: "edited",
        sections_changed: ["s2"],
        changed_characters: 12,
      },
      {
        version: 2,
        origin: "learner",
        created_at: "2026-11-08T10:00:00+00:00",
        summary: "working_copy",
        sections_changed: [],
        changed_characters: 0,
      },
      {
        version: 1,
        origin: "agent_baseline",
        created_at: "2026-11-08T09:00:00+00:00",
        summary: "baseline",
        sections_changed: [],
        changed_characters: 0,
      },
    ],
    ...overrides,
  };
}

function outline(): NonNullable<CourseWorkState["outline"]> {
  return {
    course_id: "course-1",
    course_name: "算法",
    task_id: "task-1",
    task_title: "二分查找作业",
    language: "zh",
    sections: [
      {
        id: "s1",
        title: "要求",
        intent: "写下作业要求。",
        body: "> 三页以内\n",
        point_ids: [],
        evidence: [],
      },
      {
        id: "s2",
        title: "边界",
        intent: "说明区间的边界。",
        body: "## 边界\n\n",
        point_ids: ["kp_a"],
        evidence: [
          {
            point_id: "kp_a",
            title: "区间按中点收缩",
            filename: "slides.pdf",
            page: 3,
            page_kind: "slide",
            quote: "",
            stale: true,
            reason: "stale_evidence",
          },
        ],
      },
    ],
    notes: [{ code: "no_requirements", count: null }],
  };
}

function emptyDraftState(overrides: Partial<CourseWorkState> = {}): CourseWorkState {
  return state({
    baseline: null,
    draft: {
      version: 0,
      artifact: "",
      created_at: UPDATED_AT,
      origin: null,
    },
    versions: [],
    outline: outline(),
    gate: gate({ reason: "no_baseline", unchanged_sections: [] }),
    ...overrides,
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: "learner" });
  window.sessionStorage.clear();
  fixture.getCourseWork.mockResolvedValue(state());
  fixture.getCourseWorkHistory.mockResolvedValue(history());
  URL.createObjectURL = fixture.createObjectURL as unknown as typeof URL.createObjectURL;
  URL.revokeObjectURL = fixture.revokeObjectURL as unknown as typeof URL.revokeObjectURL;
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
});

describe("coursework draft", () => {
  it("links to the workspace-scoped six-phase workbench while keeping the legacy draft", async () => {
    render(<CourseWorkDraft task={{ ...TASK, workspace_id: "study" }} locked={false} />);

    const link = screen.getByRole("link", { name: "打开 6 阶段写作工作台" });
    expect(link).toHaveAttribute("href", "/tasks/task-1/write?dt_workspace=study");
    expect(await screen.findByLabelText("你的草稿")).toBeVisible();
    expect(screen.getByRole("button", { name: "导出" })).toBeVisible();
  });

  it("states how many sections the server found changed", async () => {
    fixture.getCourseWork.mockResolvedValue(
      state({ gate: gate({ reason: "changed", requires_confirmation: true, changed_sections: ["s1", "s2"], changed_characters: 24 }) }),
    );
    render(<CourseWorkDraft task={TASK} locked={false} />);
    await waitFor(() => expect(screen.getByText("你修改了 2 段")).toBeTruthy());
  });

  it("refuses submit while no section differs from the baseline", async () => {
    render(<CourseWorkDraft task={TASK} locked={false} />);
    const submit = (await screen.findByRole("button", { name: "提交 v2" })) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    expect(screen.getByText("还没有哪一段和基准稿不同。")).toBeTruthy();
    expect(screen.queryByText(/你修改了/)).toBeNull();
  });

  it("names the changed sections at the moment of confirmation", async () => {
    fixture.getCourseWork.mockResolvedValue(
      state({ gate: gate({ reason: "changed", requires_confirmation: true, changed_sections: ["s2"], changed_characters: 12 }) }),
    );
    render(<CourseWorkDraft task={TASK} locked={false} />);

    const changed = await screen.findByTestId("course-work-changed");
    expect(within(changed).getByText("1 段有改动")).toBeTruthy();
    expect(within(changed).getByText("边界")).toBeTruthy();
    expect(within(changed).getByText("12 个字符有改动")).toBeTruthy();
  });

  it("requires the confirmation checkbox before handing the draft in", async () => {
    fixture.getCourseWork.mockResolvedValue(
      state({ gate: gate({ reason: "changed", requires_confirmation: true, changed_sections: ["s2"], changed_characters: 12 }) }),
    );
    fixture.submitCourseWork.mockResolvedValue({
      gate: gate({ reason: "changed", requires_confirmation: true, changed_sections: ["s2"], changed_characters: 12 }),
      replayed: false,
      submission: {
        version: 3,
        submitted_at: "2026-11-08T11:00:00+00:00",
        changed_sections: ["s2"],
        changed_characters: 12,
      },
    });
    const user = userEvent.setup();
    render(<CourseWorkDraft task={TASK} locked={false} />);

    const submit = (await screen.findByRole("button", { name: "提交 v2" })) as HTMLButtonElement;
    expect(screen.getByText("你修改了 1 段")).toBeTruthy();
    expect(screen.getByText("将提交 v2：1 段有改动，12 个字符有改动。")).toBeTruthy();
    expect(submit.disabled).toBe(true);
    expect(screen.getByText("确认上方范围后才能提交。")).toBeTruthy();

    await user.click(screen.getByRole("checkbox", { name: /我已核对/ }));
    expect(submit.disabled).toBe(false);
    await user.click(submit);

    await waitFor(() => expect(fixture.submitCourseWork).toHaveBeenCalledWith("course-1", "task-1", UPDATED_AT));
    expect(await screen.findByText(/已于 .* 提交 v3。/)).toBeTruthy();
  });

  it("shows a friendly empty state for a card with no draft versions and explains unselected sections inline", async () => {
    fixture.getCourseWork.mockResolvedValue(emptyDraftState());
    fixture.getCourseWorkHistory.mockResolvedValue(history({ working_version: 0, items: [] }));
    const user = userEvent.setup();
    render(<CourseWorkDraft task={TASK} locked={false} />);

    const empty = await screen.findByTestId("course-work-empty-draft");
    expect(empty.textContent).toContain("还没有草稿，开始写第一版");
    expect(screen.getByRole("button", { name: "开始起草" })).toBeTruthy();

    await user.click(screen.getByRole("checkbox", { name: "要求" }));
    await user.click(screen.getByRole("checkbox", { name: "边界" }));
    expect(await screen.findByText("至少保留一个分段，才能开始第一版。")).toBeTruthy();
    expect((screen.getByRole("button", { name: "开始起草" }) as HTMLButtonElement).disabled).toBe(true);
    expect(fixture.startCourseWorkDraft).not.toHaveBeenCalled();
  });

  it("starts the draft from the sections the student kept", async () => {
    fixture.getCourseWork.mockResolvedValue(emptyDraftState());
    fixture.startCourseWorkDraft.mockResolvedValue(
      state({ baseline_version: 1, working_version: 2, replayed: false }),
    );
    const user = userEvent.setup();
    render(<CourseWorkDraft task={TASK} locked={false} />);

    await waitFor(() => expect(screen.getByText("源文件已变更，这段引用已隐藏。")).toBeTruthy());
    await user.click(screen.getByRole("checkbox", { name: "边界" }));
    await user.click(screen.getByRole("button", { name: "开始起草" }));

    await waitFor(() =>
      expect(fixture.startCourseWorkDraft).toHaveBeenCalledWith("course-1", "task-1", ["s1"], UPDATED_AT),
    );
    expect(await screen.findByText("基准稿")).toBeTruthy();
  });

  it("saves an edit against the version it read", async () => {
    fixture.saveCourseWorkDraft.mockResolvedValue(
      state({
        draft: { version: 3, artifact: WORKING_TEXT, created_at: "2026-11-08T11:00:00+00:00", origin: "learner" },
        gate: gate({ reason: "changed", requires_confirmation: true, changed_sections: ["s2"], changed_characters: 12 }),
      }),
    );
    const user = userEvent.setup();
    render(<CourseWorkDraft task={TASK} locked={false} />);

    const editor = (await screen.findByLabelText("你的草稿")) as HTMLTextAreaElement;
    await user.clear(editor);
    await user.type(editor, "新的正文");
    await user.click(screen.getByRole("button", { name: "保存" }));

    await waitFor(() =>
      expect(fixture.saveCourseWorkDraft).toHaveBeenCalledWith("course-1", "task-1", "新的正文", UPDATED_AT),
    );
    await waitFor(() => expect(fixture.refreshTaskBoard).toHaveBeenCalled());
    expect(await screen.findByText("你修改了 1 段")).toBeTruthy();
  });

  it("reports a stale write instead of pretending it saved", async () => {
    fixture.saveCourseWorkDraft.mockRejectedValue(new CourseWorkError(409, "This task changed."));
    const user = userEvent.setup();
    render(<CourseWorkDraft task={TASK} locked={false} />);

    const editor = (await screen.findByLabelText("你的草稿")) as HTMLTextAreaElement;
    await user.clear(editor);
    await user.type(editor, "新的正文");
    await user.click(screen.getByRole("button", { name: "保存" }));

    expect(await screen.findByRole("alert")).toHaveProperty("textContent", "这个任务已变更，请重新载入后再保存。");
  });

  it("shows the lineage newest first with the stored timestamps", async () => {
    render(<CourseWorkDraft task={TASK} locked={false} />);
    await waitFor(() => expect(screen.getByText(/#3 · .*有实质修改/)).toBeTruthy());
    expect(screen.getByText(/#1 · .*课件基准稿/)).toBeTruthy();
    const rows = screen.getAllByRole("listitem").filter((row) => /^#\d/.test(row.textContent ?? ""));
    expect(rows.map((row) => (row.textContent ?? "").slice(0, 2))).toEqual(["#3", "#2", "#1"]);
    expect(screen.getByText("1 段 · 12 个字符 · 边界")).toBeTruthy();
  });

  it("states what the export covers before downloading", async () => {
    fixture.exportCourseWork.mockResolvedValue({ filename: "二分查找作业.md", markdown: "# 二分查找\n" });
    const user = userEvent.setup();
    render(<CourseWorkDraft task={TASK} locked={false} />);

    expect(await screen.findByText("导出 3 个版本与当前草稿。")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "导出" }));

    await waitFor(() => expect(fixture.exportCourseWork).toHaveBeenCalledWith("course-1", "task-1"));
    expect(fixture.createObjectURL).toHaveBeenCalledTimes(1);
    expect(fixture.revokeObjectURL).toHaveBeenCalledWith("blob:course-work");
  });

  it("keeps an unsaved edit in this tab's session storage under the account", async () => {
    const user = userEvent.setup();
    render(<CourseWorkDraft task={TASK} locked={false} />);

    const editor = (await screen.findByLabelText("你的草稿")) as HTMLTextAreaElement;
    await user.clear(editor);
    await user.type(editor, "还没保存的新内容");

    await waitFor(() =>
      expect(readCourseWorkDraft("user:learner", "task-1", "")).toMatchObject({
        account: "user:learner",
        task_id: "task-1",
        workspace_id: "",
        task_updated_at: UPDATED_AT,
        text: "还没保存的新内容",
      }),
    );
    expect(readCourseWorkDraft("user:another", "task-1", "")).toBeNull();
  });

  it("restores the unsaved text this tab kept and shows the recovered banner", async () => {
    writeCourseWorkDraft({
      version: 1,
      account: "user:learner",
      task_id: "task-1",
      workspace_id: "",
      task_updated_at: UPDATED_AT,
      text: "离线改好的内容",
    });
    render(<CourseWorkDraft task={TASK} locked={false} />);

    const editor = (await screen.findByLabelText("你的草稿")) as HTMLTextAreaElement;
    await waitFor(() => expect(editor.value).toBe("离线改好的内容"));
    expect(screen.getByText(/已恢复这个浏览器标签页中的未保存修改/)).toBeTruthy();
  });

  it("does not restore a draft written by another account", async () => {
    writeCourseWorkDraft({
      version: 1,
      account: "user:another",
      task_id: "task-1",
      workspace_id: "",
      task_updated_at: UPDATED_AT,
      text: "别人的草稿",
    });
    render(<CourseWorkDraft task={TASK} locked={false} />);

    const editor = (await screen.findByLabelText("你的草稿")) as HTMLTextAreaElement;
    await waitFor(() => expect(editor.value).toBe(BASELINE_TEXT));
    expect(screen.queryByText(/已恢复/)).toBeNull();
  });

  it("clears the recovery copy once the text is saved", async () => {
    fixture.saveCourseWorkDraft.mockResolvedValue(
      state({
        draft: { version: 3, artifact: "还没保存的新内容", created_at: "2026-11-08T11:00:00+00:00", origin: "learner" },
        gate: gate({ reason: "changed", requires_confirmation: true, changed_sections: ["s2"], changed_characters: 12 }),
      }),
    );
    const user = userEvent.setup();
    render(<CourseWorkDraft task={TASK} locked={false} />);

    const editor = (await screen.findByLabelText("你的草稿")) as HTMLTextAreaElement;
    await user.clear(editor);
    await user.type(editor, "还没保存的新内容");
    await waitFor(() => expect(readCourseWorkDraft("user:learner", "task-1", "")).not.toBeNull());
    await user.click(screen.getByRole("button", { name: "保存" }));

    await waitFor(() => expect(readCourseWorkDraft("user:learner", "task-1", "")).toBeNull());
  });

  it("flags a recovered draft whose saved copy moved on, and discards it on reload", async () => {
    writeCourseWorkDraft({
      version: 1,
      account: "user:learner",
      task_id: "task-1",
      workspace_id: "",
      task_updated_at: "2026-11-07T09:00:00+00:00",
      text: "旧版本上的修改",
    });
    const user = userEvent.setup();
    render(<CourseWorkDraft task={TASK} locked={false} />);

    const editor = (await screen.findByLabelText("你的草稿")) as HTMLTextAreaElement;
    await waitFor(() => expect(editor.value).toBe("旧版本上的修改"));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("这个任务已变更，请重新载入后再保存。");

    await user.click(screen.getByRole("button", { name: "丢弃恢复的修改并载入已保存版本" }));
    await waitFor(() => expect(editor.value).toBe(BASELINE_TEXT));
    expect(readCourseWorkDraft("user:learner", "task-1", "")).toBeNull();
  });
});

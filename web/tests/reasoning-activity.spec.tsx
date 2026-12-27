import { readFileSync } from "node:fs";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ActivityRail } from "@/features/chat/components/ActivityRail";
import {
  projectLearnerActivity,
  type ActivityCopy,
  type ActivitySlice,
  type ActivityStatus,
} from "@/features/chat/trace/learner-activity";

const copy: ActivityCopy = {
  status: {
    submitting: "提交中", running: "正在处理", stopping: "正在请求停止…", cancelled: "已停止",
    completed: "已完成", failed: "未完成", unconfirmed: "待核实",
  },
  step: {
    source_verified: "已核对资料", witness_checked: "已核对条件", no_witness: "未找到变化",
    needs_binding: "请确认条件", await_prediction: "等你预测", failed: "核对失败",
  },
  local: {
    preparing: "本机准备中", revealing: "本机核对中", await_prediction: "本机 · 等你预测",
    await_acceptance: "本机 · 已核对", no_witness: "本机 · 未找到变化",
    needs_binding: "本机 · 请确认条件", source_only: "本机 · 查看原文", failed: "本机请求失败",
    aborted: "已退出等待",
  },
  tool: "正在使用工具", checking: "正在核对资料", toolFinished: "工具已返回",
  toolFailed: "工具未完成", responding: "正在回答",
  checked: count => "已核对 " + count + " 种条件",
  location: (page, kind) => "第 " + page + " " + ({ page: "页", slide: "张", block: "段" })[kind],
};
const controls = { stop: "停止", expand: "展开" };
const scope = { principalEpoch: 7, workspaceId: "w1", sessionId: "s1", branchKey: "b1" };
const input = { ...scope, activeTurnId: "t1", runtime: "running" as const, copy };
type Event = ActivitySlice["events"][number];
const frame = (seq: number, type: Event["type"], metadata: Record<string, unknown> = {}) =>
  ({ seq, type, metadata, session_id: "s1", turn_id: "t1" });
const ref = { origin: { kind: "pack", id: "ride.home", rev: 1 }, change: "home", rule: null };
const decision = { id: "d1", kind: "predict", actions: ["predict", "reveal", "dismiss"] };
const checked = {
  v: 1, run_id: "r1", rev: 1, step: "witness_checked", sensitivity: "teaching",
  summary: { checked: 2, comparable: 2 },
};
const action = { ...checked, step: "await_prediction", ref, decision };
const result = frame(4, "result", { learner_action: action });
const done = frame(5, "done", { status: "completed" });
const tool = { call_id: "a", tool_name: "course_lookup" };
const start = frame(1, "tool_call", tool);
const project = (events: Event[], runtime: ActivityStatus = "running", persisted: Event[] = []) =>
  projectLearnerActivity({ ...input, runtime, stream: { ...scope, events }, persisted: { ...scope, events: persisted } });

describe("current visible turn", () => {
  it("deduplicates the same sequence before coalescing calls and retains terminal tool states", () => {
    const end = frame(2, "progress", { ...tool, call_state: "error" });
    const late = frame(3, "tool_result", tool);
    const model = project([late, start, end, frame(4, "tool_call", tool)], "running", [
      start, end, late, frame(4, "tool_call", { call_id: "b" }),
    ]);
    expect(model).toMatchObject({ expandedCount: 2, canExpand: true, label: copy.tool });
    expect(project([late, end, start, start])).toMatchObject({ expandedCount: 1, label: copy.toolFailed });
    expect(project([start, late, frame(4, "tool_call", tool)])).toMatchObject({
      expandedCount: 1, label: copy.toolFinished,
    });
  });

  it("rejects stale owners, workspaces, sessions, branches, turns and invalid sequences", () => {
    for (const stale of [{ principalEpoch: 6 }, { workspaceId: "w0" }, { sessionId: "s0" }, { branchKey: "b0" }]) {
      const model = projectLearnerActivity({
        ...input, stream: { ...scope, ...stale, events: [result, done] },
      });
      expect(model).toEqual(project([]));
    }
    for (const bad of [{ session_id: "s0" }, { turn_id: "t2" }, { seq: -1 }, { seq: 1.5 }, { seq: undefined }]) {
      expect(project([{ ...result, ...bad }, done])).not.toHaveProperty("activeLabRef");
    }
  });

  it("reads only verified progress, keeps revisions monotonic, and never manufactures a page", () => {
    const verified = { ...checked, rev: 2, step: "source_verified", summary: { page: 3, page_kind: "slide" } };
    const progress = frame(1, "progress", { learner_action: verified });
    expect(project([progress, frame(2, "progress", { learner_action: checked })])).toMatchObject({
      label: copy.step.source_verified, sourceTag: { location: "第 3 张" },
    });
    expect(project([progress, result, done])).not.toHaveProperty("activeLabRef");
    const model = project([frame(2, "progress", { learner_action: checked })]);
    expect(model).toMatchObject({ label: copy.step.witness_checked, detail: copy.checked(2) });
    expect(model).not.toHaveProperty("sourceTag");
    expect(model).not.toHaveProperty("decision");
    expect(project([progress, { ...frame(2, "stage_start"), stage: "writing" }])).toMatchObject({
      label: copy.responding,
    });
  });

  it("does not round, coerce, or guess missing citation coordinates", () => {
    const valid = { point_id: "p1", page: 3, page_kind: "slide" };
    for (const bad of [{ page: null }, { page: true }, { page: 3.8 }, { page_kind: "unknown" }]) {
      const metadata = { course_citations: { citations: [{ ...valid, ...bad }] } };
      expect(project([frame(1, "result", { metadata }), done])).not.toHaveProperty("sourceTag");
    }
    const metadata = { course_citations: { citations: [valid] } };
    expect(project([frame(1, "result", { metadata }), done]).sourceTag?.location).toBe("第 3 张");
    expect(project([frame(1, "result", { metadata, learner_action: action }), done]))
      .not.toHaveProperty("sourceTag");
  });

  it("requires the final top-level result before completed done, including on split replay", () => {
    expect(project([done], "unconfirmed", [result])).toMatchObject({
      status: "completed", label: "等你预测", activeLabRef: ref, decision,
    });
    for (const model of [
      project([result], "completed"), project([done]), project([frame(1, "progress", { learner_action: action }), done]),
      project([frame(1, "result", { metadata: { learner_action: action } }), done]),
      project([frame(1, "tool_result", { ...tool, tool_metadata: { learner_action: action } }), done]),
      project([result, frame(5, "result"), frame(6, "done", { status: "completed" })]),
      project([done, { ...result, seq: 6 }]), project([result, frame(5, "error", { status: "completed" })]),
    ]) {
      expect(model).not.toHaveProperty("activeLabRef");
      expect(model).not.toHaveProperty("decision");
    }
  });

  it("seals cancellation, completion or failure at the first actual terminal, never at ACK", () => {
    expect(projectLearnerActivity({ ...input, runtime: "submitting", activeTurnId: null }))
      .toMatchObject({ canStop: true, isStopping: false });
    const cancel = frame(5, "done", { status: "cancelled" });
    expect(project([result], "stopping")).toMatchObject({
      status: "stopping", label: "正在请求停止…", canStop: false, isStopping: true,
    });
    expect(project([result], "unconfirmed")).toMatchObject({ status: "unconfirmed", canStop: false });
    expect(project([result, done, { ...cancel, seq: 6 }], "stopping")).toMatchObject({
      status: "completed", isStopping: false, activeLabRef: ref,
    });
    const stopped = project([result, cancel, { ...done, seq: 6 }], "stopping");
    expect(stopped).toMatchObject({ status: "cancelled", label: "已停止", canStop: false });
    expect(stopped).not.toHaveProperty("activeLabRef");
    const failed = project([result, frame(5, "error", { status: "failed" })], "stopping");
    expect(failed.status).toBe("failed");
    expect(failed).not.toHaveProperty("decision");
  });

  it("fails closed on malformed public fields and never projects raw trace or hidden values", () => {
    const secret = ["HIDDEN", 15, 20].join("_");
    const raw = { content: secret, args: { page: 99, secret }, thinking: secret, progress_fraction: 0.87 };
    for (const invalid of [
      { v: "1" }, { rev: 0 }, { run_id: "" }, { step: "reveal" }, { sensitivity: "private" },
      { summary: { checked: 1, comparable: 2 } }, { summary: { page: 2.5 } },
      { summary: { page_kind: "answer" } }, { summary: { answer: secret } }, { comparison: secret },
      { decision: { ...decision, actions: ["send"] } }, { decision: { ...decision, answer: secret } },
      { ref: { ...ref, rule: "reverse" } }, { ref: { ...ref, origin: { kind: "page", quote: secret } } },
    ]) {
      const model = project([
        { ...frame(1, "thinking", raw), ...raw }, frame(2, "tool_call", { ...tool, ...raw }),
        frame(3, "result", { ...raw, learner_action: { ...action, ...invalid } }), done,
      ]);
      expect(model).toEqual(project([start, done]));
      expect(JSON.stringify(model)).not.toMatch(/HIDDEN|99|87%/);
    }
  });

  it("keeps local HTTP states independent of chat, including aborted waits", () => {
    const local = { ...scope, state: "await_prediction" as const, source: { page: 4, pageKind: "block" as const } };
    const base = { ...input, activeTurnId: null, runtime: "idle" as const };
    expect(projectLearnerActivity({ ...base, local })).toMatchObject({
      label: copy.local.await_prediction, canStop: false, sourceTag: { location: "第 4 段" },
    });
    expect(projectLearnerActivity({ ...base, local: { ...local, state: "aborted" } })).toMatchObject({
      status: "idle", label: "已退出等待", canStop: false,
    });
    expect(projectLearnerActivity({ ...base, local: { ...local, principalEpoch: 6 } }).label).toBe("");
    expect(projectLearnerActivity({ ...input, local })).toEqual(project([]));
  });
});

describe("ActivityRail", () => {
  const css = readFileSync("features/chat/components/activity.module.css", "utf8");
  const themes = readFileSync("app/globals.css", "utf8");
  it.each([":root", ".theme-snow", ".dark", ".theme-glass"])(
    "meets text and control contrast on %s using the application palette",
    selector => {
      const palette = themes.split(selector + " {")[1].split("}")[0];
      function luminance(token: string) {
        const hex = palette.split("--" + token + ": #")[1].slice(0, 6);
        const [r, g, b] = [0, 2, 4].map(offset => {
          const channel = parseInt(hex.slice(offset, offset + 2), 16) / 255;
          return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
        });
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
      }
      function contrast(token: string, surface = "background") {
        const a = luminance(token);
        const b = luminance(surface);
        return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
      }
      expect(css).toContain("color: var(--foreground)");
      expect(css).toContain("background: var(--background)");
      expect(css).toContain("border: 1px solid var(--muted-foreground)");
      expect(css).toContain("outline: 2px solid var(--ring)");
      expect(contrast("foreground")).toBeGreaterThanOrEqual(4.5);
      expect(contrast("muted-foreground")).toBeGreaterThanOrEqual(3);
      expect(contrast("ring")).toBeGreaterThanOrEqual(3);
    },
  );

  it("adapts to the editor width and disables motion on request", () => {
    expect(css).toMatch(/\.row\s*\{\s*height: 32px/);
    expect(css).toMatch(/@container \(max-width: 480px\)\s*\{\s*\.row\s*\{\s*height: 36px/);
    expect(css).toMatch(/prefers-reduced-motion: reduce[\s\S]*transition: none/);
  });

  it("keeps one polite status node, preserves focus, delegates trace and disables stop on ACK", () => {
    const onStop = vi.fn();
    const onExpand = vi.fn();
    const rail = (model: ReturnType<typeof project>) => (
      <ActivityRail model={model} copy={controls} onStop={onStop} onExpand={onExpand} />
    );
    const view = render(rail(project([start])));
    const live = screen.getByRole("status");
    expect(live).toHaveAttribute("aria-live", "polite");
    expect(live).toHaveTextContent(copy.checking);
    const expand = screen.getByRole("button", { name: "展开" });
    expand.focus();
    fireEvent.click(expand);
    expect(onExpand).toHaveBeenCalledOnce();
    view.rerender(rail(project([start, frame(2, "content", { text: "hidden" })])));
    expect(screen.getByRole("status")).toBe(live);
    expect(expand).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "停止" }));
    view.rerender(rail(project([start], "stopping")));
    const stopping = screen.getByRole("button", { name: "正在请求停止…" });
    expect(stopping).toBeDisabled();
    fireEvent.click(stopping);
    expect(onStop).toHaveBeenCalledOnce();
    view.rerender(rail(project([start, done])));
    expect(live).toHaveTextContent("已完成");
    expect(screen.queryByRole("button", { name: /停止/ })).toBeNull();
  });

  it("preserves the settled page and action separately from a middle-clipped file name", () => {
    const filename = "Lecture-" + "一".repeat(80) + "-end.pdf";
    const citation = { point_id: "p1", filename, page: 32, page_kind: "page", quote: "hidden answer" };
    const model = project([
      frame(1, "sources", { sources: [{ ...citation, page: 2 }] }),
      frame(2, "result", { course_citations: { citations: [citation] } }), done,
    ]);
    const onSource = vi.fn();
    render(<ActivityRail model={model} copy={controls} onSource={onSource} />);
    expect(screen.getByRole("status")).toHaveTextContent("已完成");
    const source = screen.getByRole("button", { name: filename + " · 第 32 页" });
    expect(source).toHaveTextContent(/Lecture-一+…end\.pdf/);
    expect(screen.getByText("第 32 页")).toBeVisible();
    expect(source).not.toHaveTextContent(/hidden|第 2 页/);
    fireEvent.click(source);
    expect(onSource).toHaveBeenCalledWith({ pointId: "p1", filename, location: "第 32 页" });
  });
});

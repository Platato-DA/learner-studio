// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { StreamEvent } from "@/features/chat/model/protocol";
import { AssistantActivity } from "@/features/chat/trace";
import SessionLoadingView from "@/components/chat/home/SessionLoadingView";
import { initI18n } from "@/i18n/init";

initI18n("en");

/**
 * A finished turn keeps only a compact preview in memory, and that preview
 * drops ``thinking``. For a round that called no tools, thinking *is* the
 * whole trace — so the preview holds nothing renderable.
 *
 * That created a circle: no rows meant the header rendered as not expandable,
 * not expandable meant the click that fetches the full trace could never fire,
 * and so the rows could never arrive. A reasoning model's thinking was visible
 * while it streamed and gone the moment the turn finished, with the "已完成"
 * header refusing to open.
 */
const SETTLED_PREVIEW = [
  {
    type: "result",
    stage: "responding",
    content: "",
    metadata: {},
    timestamp: 1_000,
  },
] as unknown as StreamEvent[];

const FETCHED_TRACE = [
  {
    type: "thinking",
    stage: "responding",
    content: "weighing the two reducers",
    metadata: { call_id: "round-1", call_kind: "agent_loop_round" },
    timestamp: 1_000,
  },
] as unknown as StreamEvent[];

describe("opening a settled trace the preview dropped", () => {
  it("stays expandable when the server still holds the rows", async () => {
    const onTraceToggle = vi.fn();
    render(
      <AssistantActivity
        events={SETTLED_PREVIEW}
        content="The answer."
        hasStoredTrace
        onTraceToggle={onTraceToggle}
      />,
    );

    await userEvent.click(screen.getByRole("button"));

    expect(onTraceToggle).toHaveBeenCalledWith(true);
  });

  it("shows loading only while the fetch is pending, then offers a new attempt after a failure", async () => {
    let reject: (reason: Error) => void = () => {};
    const read = vi.fn().mockImplementationOnce(() => new Promise<void>((_, fail) => { reject = fail; }))
      .mockResolvedValueOnce(undefined);
    render(<AssistantActivity events={SETTLED_PREVIEW} content="The answer." hasStoredTrace onTraceToggle={read} />);
    await userEvent.click(screen.getByRole("button"));
    expect(screen.getByText(/Loading the full trace/)).toBeInTheDocument();
    await act(async () => reject(new Error("connection lost")));
    expect(screen.queryByText(/Loading the full trace/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Retry loading details/ }));
    expect(screen.getByText("No additional details")).toBeInTheDocument();
    expect(read).toHaveBeenCalledTimes(2);
  });

  it("makes a slow session load retryable at five seconds", () => {
    vi.useFakeTimers();
    try {
      const retry = vi.fn();
      render(<SessionLoadingView onRetry={retry} />);
      act(() => vi.advanceTimersByTime(4999));
      expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
      act(() => vi.advanceTimersByTime(1));
      fireEvent.click(screen.getByRole("button", { name: "Retry" }));
      expect(retry).toHaveBeenCalledOnce();
      expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
      act(() => vi.advanceTimersByTime(5000));
      expect(screen.getByRole("button", { name: "Retry" })).toBeVisible();
    } finally {
      vi.useRealTimers();
    }
  });

  it("renders the reasoning once the fetch replaces the preview", () => {
    const { rerender } = render(
      <AssistantActivity
        events={SETTLED_PREVIEW}
        content="The answer."
        hasStoredTrace
        onTraceToggle={() => {}}
      />,
    );

    rerender(
      <AssistantActivity
        events={FETCHED_TRACE}
        content="The answer."
        hasStoredTrace={false}
        onTraceToggle={() => {}}
      />,
    );

    expect(screen.queryByText(/Loading the full trace/)).not.toBeInTheDocument();
  });

  it("is not expandable when the server has nothing more either", () => {
    const onTraceToggle = vi.fn();
    render(
      <AssistantActivity
        events={SETTLED_PREVIEW}
        content="The answer."
        hasStoredTrace={false}
        onTraceToggle={onTraceToggle}
      />,
    );

    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByRole("status")).not.toBeNull();
    expect(onTraceToggle).not.toHaveBeenCalled();
    expect(screen.queryByText(/Loading the full trace/)).not.toBeInTheDocument();
  });
});

// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  ChatStateAdapterProvider,
  useChatStateAdapter,
} from "@/features/chat/ChatStateAdapter";
import * as sessionApi from "@/lib/session-api";
import { useDeskSession } from "@/features/study-desk/LibraryConversation";
import { updateRecoveryPrincipal } from "@/lib/recovery-principal";
import { StreamingStatus } from "@/features/chat/trace";
import { initI18n } from "@/i18n/init";

initI18n("en");
const transport = vi.hoisted(() => ({
  close: undefined as undefined | (() => void),
  emit: undefined as
    undefined | ((event: Record<string, unknown>) => void),
  connected: true,
  send: vi.fn(), ack: vi.fn(async () => true), disconnect: vi.fn(), activate: vi.fn(),
}));
vi.mock("@/context/AppShellContext", () => ({ useAppShell: () => ({ setActiveSessionId: transport.activate }) }));
vi.mock("@/features/chat/transport/UnifiedTurnClient", () => ({
  UnifiedTurnClient: class {
    constructor(emit: typeof transport.emit, close: () => void) {
      transport.emit = emit;
      transport.close = close;
    }
    get connected() {
      return transport.connected;
    }
    connect() {}
    disconnect = transport.disconnect;
    send = transport.send;
    sendAwaitingAck = transport.ack;
    setResumeState() {}
  },
}));
function Harness() {
  const { state, sendMessage, regenerateLastMessage, cancelStreamingTurn } =
    useChatStateAdapter();
  const message = state.messages.at(-1);
  return (
    <>
      <button onClick={() => sendMessage("Hello")}>Send</button>
      <button onClick={() => regenerateLastMessage()}>Retry</button>
      <button onClick={cancelStreamingTurn}>Stop</button>
      <div data-testid="stop">{state.stopState ?? (state.isStreaming ? "running" : "ended")}</div>
      <div data-testid="events">{JSON.stringify(message?.events ?? [])}</div>
      <div data-testid="last-turn-failed">{String(state.lastTurnFailed)}</div>
      <div data-testid="last-message">{JSON.stringify({
        role: message?.role, content: message?.content,
        failedSubmission: message?.failedSubmission,
      })}</div>
      {message?.role === "assistant" && (
        <StreamingStatus
          events={message.events ?? []}
          traceBounds={message.trace}
          content={message.content}
          isStreaming={state.isStreaming}
        />
      )}
    </>
  );
}
beforeEach(() => {
  transport.connected = true;
  vi.clearAllMocks();
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  history.replaceState(null, "", "/");
});
it("counts submission latency before the first frame, preserves it on completion, and resets on retry", async () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-09-15T00:00:00Z"));
  render(
    <ChatStateAdapterProvider>
      <Harness />
    </ChatStateAdapterProvider>,
  );
  fireEvent.click(screen.getByText("Send"));
  expect(screen.getByRole("status")).toHaveTextContent("0s");
  await act(async () => {
    await vi.advanceTimersByTimeAsync(120_000);
  });
  expect(screen.getByRole("status")).toHaveTextContent("2m");
  await act(async () =>
    transport.emit?.({
      type: "session",
      session_id: "session-clock",
      turn_id: "turn-clock",
      metadata: {},
    }),
  );
  await act(async () =>
    transport.emit?.({
      type: "content",
      source: "chat",
      stage: "responding",
      content: "Hello",
      turn_id: "turn-clock",
      seq: 1,
      timestamp: Date.now() / 1000,
      metadata: {},
    }),
  );
  expect(screen.getByRole("status")).toHaveTextContent("2m");
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1000);
    transport.emit?.({
      type: "done",
      source: "chat",
      stage: "responding",
      content: "",
      turn_id: "turn-clock",
      seq: 2,
      timestamp: Date.now() / 1000,
      metadata: {
        status: "completed",
        user_message_id: 1,
        assistant_message_id: 2,
      },
    });
  });
  expect(screen.getByRole("status")).toHaveTextContent("2m 1s");
  fireEvent.click(screen.getByText("Retry"));
  expect(screen.getByRole("status")).toHaveTextContent("0s");
});

it("keeps an unsent retryable message when stopped before server admission", () => {
  render(<ChatStateAdapterProvider><Harness /></ChatStateAdapterProvider>);
  fireEvent.click(screen.getByText("Send"));
  fireEvent.click(screen.getByText("Stop"));
  expect(screen.getByTestId("last-turn-failed")).toHaveTextContent("true");
  expect(screen.getByTestId("last-message")).toHaveTextContent(
    '"role":"user","content":"Hello","failedSubmission":true',
  );
});

it("retains the connection error in the reply when an admitted turn loses transport", () => {
  render(<ChatStateAdapterProvider><Harness /></ChatStateAdapterProvider>);
  fireEvent.click(screen.getByText("Send"));
  act(() => transport.emit?.({
    type: "session",
    turn_id: "turn-disconnected",
    metadata: { session_id: "session-disconnected", turn_id: "turn-disconnected" },
  }));
  act(() => transport.close?.());
  expect(screen.getByTestId("events")).toHaveTextContent("Connection lost while generating. Please retry your message.");
});

it("turns disconnected no-progress streaming into a retryable network failure within 30 seconds", async () => {
  vi.useFakeTimers();
  render(<ChatStateAdapterProvider><Harness /></ChatStateAdapterProvider>);
  await act(async () => {
    fireEvent.click(screen.getByText("Send"));
    await Promise.resolve();
  });
  await act(async () =>
    transport.emit?.({
      type: "session",
      turn_id: "turn-offline",
      metadata: { session_id: "session-offline", turn_id: "turn-offline" },
    }),
  );

  transport.connected = false;
  await act(async () => {
    await vi.advanceTimersByTimeAsync(10_000);
  });
  expect(screen.getByTestId("last-turn-failed")).toHaveTextContent("false");

  await act(async () => {
    await vi.advanceTimersByTimeAsync(10_000);
  });
  expect(screen.getByTestId("last-turn-failed")).toHaveTextContent("true");
  expect(screen.getByTestId("events")).toHaveTextContent('"error_code":"network_offline"');
  expect(screen.getByTestId("events")).toHaveTextContent('"retryable":true');
});

it("turns browser-offline no-progress streaming into the same network failure within 30 seconds", async () => {
  vi.useFakeTimers();
  const online = vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
  try {
    render(<ChatStateAdapterProvider><Harness /></ChatStateAdapterProvider>);
    await act(async () => {
      fireEvent.click(screen.getByText("Send"));
      await Promise.resolve();
    });
    await act(async () =>
      transport.emit?.({
        type: "session",
        turn_id: "turn-browser-offline",
        metadata: { session_id: "session-browser-offline", turn_id: "turn-browser-offline" },
      }),
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(20_000);
    });
    expect(screen.getByTestId("last-turn-failed")).toHaveTextContent("true");
    expect(screen.getByTestId("events")).toHaveTextContent('"error_code":"network_offline"');
  } finally {
    online.mockRestore();
  }
});

function admit() {
  render(<ChatStateAdapterProvider><Harness /></ChatStateAdapterProvider>);
  fireEvent.click(screen.getByText("Send"));
  act(() => transport.emit?.({ type: "session", session_id: "S", turn_id: "T" }));
}

function done(status: string, turn_id = "T") {
  transport.emit?.({ type: "done", turn_id, session_id: "S", seq: 3,
    metadata: { status, user_message_id: 1, assistant_message_id: 2 } });
}

it.each(["completed", "cancelled", "failed"])("keeps the subscription after ACK until matching DONE %s", async status => {
  admit();
  await act(async () => { fireEvent.click(screen.getByText("Stop")); });
  expect(transport.ack).toHaveBeenCalledExactlyOnceWith({ type: "cancel_turn", turn_id: "T" });
  expect(transport.disconnect).not.toHaveBeenCalled();
  act(() => transport.emit?.({ type: "error", session_id: "S", turn_id: "T", seq: 2,
    metadata: { turn_terminal: true, status: "cancelled" } }));
  expect(screen.getByTestId("events")).not.toHaveTextContent("cancelled");
  act(() => done("completed", "another"));
  expect(screen.getByTestId("stop")).toHaveTextContent("stopping");
  expect(screen.getByTestId("events")).not.toHaveTextContent("another");
  act(() => done(status));
  expect(screen.getByTestId("stop")).toHaveTextContent("ended");
  expect(screen.getByTestId("events")).toHaveTextContent(`"status":"${status}"`);
  expect(screen.getByTestId("last-turn-failed")).toHaveTextContent(String(status === "failed"));
});

it("does not overwrite completion that reached the runner before its cancel ACK", async () => {
  admit();
  let confirm!: (accepted: boolean) => void;
  transport.ack.mockReturnValueOnce(new Promise(resolve => { confirm = resolve; }));
  fireEvent.click(screen.getByText("Stop"));
  act(() => done("completed"));
  await act(async () => confirm(true));
  expect(screen.getByTestId("stop")).toHaveTextContent("ended");
  expect(screen.getByTestId("events")).toHaveTextContent("completed");
});

it("keeps the failed verdict and its error after an accepted stop", async () => {
  admit();
  await act(async () => { fireEvent.click(screen.getByText("Stop")); });
  act(() => transport.emit?.({ type: "error", session_id: "S", turn_id: "T", seq: 2, content: "Cannot finish",
    metadata: { turn_terminal: true, status: "failed" } }));
  expect(screen.getByTestId("stop")).toHaveTextContent("stopping");
  act(() => done("failed"));
  expect(screen.getByTestId("events")).toHaveTextContent("Cannot finish");
});

it.each(["socket", "watchdog"])("marks loss during cancellation unconfirmed without resend (%s)", async mode => {
  vi.useFakeTimers();
  admit();
  await act(async () => { fireEvent.click(screen.getByText("Stop")); });
  if (mode === "socket") act(() => transport.close?.());
  else transport.connected = false;
  await act(async () => vi.advanceTimersByTimeAsync(60000));
  expect(screen.getByTestId("stop")).toHaveTextContent("unconfirmed");
  expect(screen.getByTestId("events")).not.toHaveTextContent("cancelled");
  expect(transport.send).toHaveBeenCalledOnce();
});

function DeskTarget({ session, library = false }: { session: string; library?: boolean }) {
  const { active, ready, loadError, retryLoad } = useDeskSession("course:C", "W", session, library ? "study_library" : "course");
  const { state, sendMessage, selectedSessionId } = useChatStateAdapter();
  return <>
    <div data-testid="selected">{selectedSessionId}</div>
    {loadError ? <button onClick={retryLoad}>Retry exact</button> : active && ready &&
      <button onClick={() => void sendMessage("question")}>{state.messages.at(-1)?.content}</button>}
  </>;
}

function desk(session: string, library = false) {
  history.replaceState(null, "", "/study-desk/course%3AC?view=desk&dt_workspace=W&conversation=" + session);
  return <ChatStateAdapterProvider><DeskTarget key={session} session={session} library={library} /></ChatStateAdapterProvider>;
}

function detail(session: string, library = false, content = "Only " + session): sessionApi.SessionDetail {
  return {
    id: session, session_id: session, title: session, created_at: 0, updated_at: 1,
    preferences: library ? { study_library_id: "course:C" } : { course_id: "C" },
    messages: [{ id: 5, session_id: session, role: "assistant", content, created_at: 1, events: [], attachments: [] }],
  };
}

it.each([[false, false], [true, false], [false, true]])(
  "ignores a late foreground read with the real provider (library=%s, return=%s)", async (library, back) => {
    let finish!: (value: sessionApi.SessionDetail) => void;
    const get = vi.spyOn(sessionApi, "getSession")
      .mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }))
      .mockResolvedValueOnce(detail("S2", library))
      .mockResolvedValueOnce(detail("S1"));
    const page = render(desk("S1"));
    expect(get).toHaveBeenCalledOnce();
    await act(async () => page.rerender(desk("S2", library)));
    expect(screen.getByText("Only S2")).toBeVisible();
    expect(get.mock.calls[0][1]?.aborted).toBe(true);
    if (back) await act(async () => page.rerender(desk("S1")));
    const target = back ? "S1" : "S2";
    await act(async () => finish({ ...detail("S1", false, "Stale"), status: "running",
      updated_at: Date.now() / 1000, active_turns: [{ turn_id: "old" } as sessionApi.ActiveTurnSummary] }));
    expect(screen.queryByText("Stale")).toBeNull();
    expect(screen.getByTestId("selected")).toHaveTextContent(target);
    expect(new URL(location.href).searchParams.get("conversation")).toBe(target);
    expect(transport.send).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Only " + target));
    expect(transport.send).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ session_id: target }));
    expect(get).toHaveBeenCalledTimes(back ? 3 : 2);
  },
);

it("does not paint cached text while rechecking the same SID, and retries after a hung detail", async () => {
  vi.useFakeTimers();
  const get = vi.spyOn(sessionApi, "getSession")
    .mockResolvedValueOnce(detail("S1")).mockResolvedValueOnce(detail("S2"))
    .mockImplementationOnce(() => new Promise(() => {}))
    .mockResolvedValueOnce(detail("S1", true)).mockResolvedValueOnce(detail("S1", false, "Fresh"));
  const page = render(desk("S1"));
  await act(async () => {});
  expect(screen.getByText("Only S1")).toBeVisible();
  await act(async () => page.rerender(desk("S2")));
  await act(async () => page.rerender(desk("S1")));
  expect(screen.queryByRole("button")).toBeNull();
  await act(async () => vi.advanceTimersByTimeAsync(15001));
  expect(get.mock.calls[2][1]?.aborted).toBe(true);
  await act(async () => { fireEvent.click(screen.getByText("Retry exact")); });
  expect(screen.queryByText("Only S1")).toBeNull();
  expect(screen.getByTestId("selected")).toHaveTextContent("S2");
  await act(async () => { fireEvent.click(screen.getByText("Retry exact")); });
  expect(screen.getByText("Fresh")).toBeVisible();
  expect(get.mock.calls.map(call => call[0])).toEqual(["S1", "S2", "S1", "S1", "S1"]);
  expect(transport.send).not.toHaveBeenCalled();
});

it("retires the pending selection when the account changes", async () => {
  updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: "one" });
  let resolve!: (value: sessionApi.SessionDetail) => void;
  vi.spyOn(sessionApi, "getSession").mockImplementation(() => new Promise(done => { resolve = done; }));
  render(desk("S1"));
  await act(async () => {
    updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id: "two" });
    resolve(detail("S1"));
  });
  expect(screen.queryByText("Only S1")).toBeNull();
  expect(screen.getByTestId("selected")).toBeEmptyDOMElement();
  expect(transport.activate).not.toHaveBeenCalled();
});

// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import HistorySessionPicker from "@/components/chat/HistorySessionPicker";
import { recoveryPrincipal, updateRecoveryPrincipal } from "@/lib/recovery-principal";
import { getSession, listSessions, type SessionDetail } from "@/lib/session-api";

const fixture = vi.hoisted(() => ({
  calls: [] as Array<{ query: string; signal?: AbortSignal }>,
}));

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));
vi.mock("@/lib/auth", () => ({
  fetchAuthStatus: vi.fn(async () => {
    const principal = recoveryPrincipal();
    return principal
      ? { enabled: true, authenticated: true, user_id: principal.slice(5) }
      : null;
  }),
}));
vi.mock("@/components/common/PickerShell", () => ({
  default: ({
    open,
    children,
  }: {
    open: boolean;
    children: React.ReactNode;
  }) => (open ? <div>{children}</div> : null),
}));
vi.mock("@/components/common/PickerHeader", () => ({
  default: ({ title }: { title: string }) => <h2>{title}</h2>,
}));
vi.mock("@/lib/session-api", () => ({
  listSessions: vi.fn(async () => [
    {
      id: "recent",
      session_id: "recent",
      title: "Recent chat",
      created_at: 1,
      updated_at: 1,
      message_count: 1,
      last_message: "latest only",
    },
  ]),
  getSession: vi.fn(async (id: string) => ({
    id,
    session_id: id,
    title: id,
    created_at: 1,
    updated_at: 1,
    messages: [
      {
        id: 7,
        session_id: id,
        role: "user",
        content: `Matched body in ${id}`,
        events: [],
        attachments: [],
        created_at: 1,
      },
    ],
  })),
  searchSessions: vi.fn(
    async (
      query: string,
      _limit: number,
      _offset: number,
      signal?: AbortSignal,
    ) => {
      fixture.calls.push({ query, signal });
      return {
        sessions: [
          {
            id: `match-${query}`,
            session_id: `match-${query}`,
            title: "Older conversation",
            created_at: 1,
            updated_at: 1,
            message_count: 4,
            last_message: "unrelated ending",
            match_excerpt: `Earlier transcript contains ${query}`,
            match_role: "user",
            match_message_id: 7,
            match_created_at: 1,
          },
        ],
        total: 1,
        limit: 50,
        offset: 0,
      };
    },
  ),
}));

function setAccount(user_id: string) {
  updateRecoveryPrincipal({ enabled: true, authenticated: true, user_id });
}

beforeEach(() => setAccount("account-a"));

afterEach(() => {
  cleanup();
  updateRecoveryPrincipal(null);
  vi.useRealTimers();
  fixture.calls.length = 0;
});

it("debounces full-history search and aborts stale requests", async () => {
  vi.useFakeTimers();
  render(<HistorySessionPicker open onClose={vi.fn()} onApply={vi.fn()} />);
  await act(async () => undefined);
  expect(screen.getAllByText("Recent chat").length).toBeGreaterThan(0);

  const input = screen.getByPlaceholderText("Search full conversation history");
  fireEvent.change(input, { target: { value: "Bayes" } });
  await act(async () => {
    vi.advanceTimersByTime(300);
  });
  expect(fixture.calls.map((call) => call.query)).toEqual(["Bayes"]);

  fireEvent.change(input, { target: { value: "posterior" } });
  expect(fixture.calls[0].signal?.aborted).toBe(true);
  await act(async () => {
    vi.advanceTimersByTime(300);
  });

  expect(fixture.calls.map((call) => call.query)).toEqual([
    "Bayes",
    "posterior",
  ]);
  expect(
    screen.getByText("Earlier transcript contains posterior"),
  ).toBeInTheDocument();
  await act(async () => {
    await Promise.resolve();
  });
  const focusedMessage = screen.getByText("Matched body in match-posterior");
  expect(focusedMessage.parentElement).toHaveClass("ring-1");
});

it("clears the old selection and excerpts and aborts the previous account's preview", async () => {
  vi.useFakeTimers();
  const onApply = vi.fn();
  render(<HistorySessionPicker open onClose={vi.fn()} onApply={onApply} />);
  await act(async () => undefined);
  expect(screen.getByText("Matched body in recent")).toBeInTheDocument();

  let finishOldDetail!: (detail: SessionDetail) => void;
  let oldDetailSignal: AbortSignal | undefined;
  vi.mocked(getSession).mockImplementationOnce((_id, signal) => {
    oldDetailSignal = signal;
    return new Promise(resolve => { finishOldDetail = resolve; });
  });
  const search = screen.getByPlaceholderText("Search full conversation history");
  fireEvent.change(search, { target: { value: "account-a" } });
  await act(async () => { vi.advanceTimersByTime(300); });
  const oldResult = screen.getByRole("button", { name: /Older conversation/ });
  expect(oldResult).toHaveTextContent("Earlier transcript contains account-a");
  fireEvent.click(oldResult);
  expect(screen.getByText("1 session selected")).toBeInTheDocument();

  await act(async () => updateRecoveryPrincipal(null));
  expect(screen.queryByText("Earlier transcript contains account-a")).toBeNull();
  expect(screen.queryByText("1 session selected")).toBeNull();
  expect(oldDetailSignal?.aborted).toBe(true);

  vi.mocked(listSessions).mockResolvedValueOnce([{
    id: "b", session_id: "b", title: "Account B chat", created_at: 1,
    updated_at: 1, message_count: 1, last_message: "",
  }]);
  await act(async () => setAccount("account-b"));
  expect(screen.getByRole("button", { name: /Account B chat/ })).toBeInTheDocument();
  expect(screen.getByText("Matched body in b")).toBeInTheDocument();
  expect(screen.getByPlaceholderText("Search full conversation history")).toHaveValue("");
  expect(screen.getByRole("button", { name: /Use Selected Sessions/ })).toBeDisabled();

  await act(async () => {
    finishOldDetail({
      id: "match-account-a", session_id: "match-account-a", title: "Old account",
      created_at: 1, updated_at: 1,
      messages: [{
        id: 7, session_id: "match-account-a", role: "user", content: "Late private preview",
        created_at: 1, events: [], attachments: [],
      }],
    });
  });
  expect(screen.queryByText("Late private preview")).toBeNull();
  expect(screen.getByText("Matched body in b")).toBeInTheDocument();
  expect(onApply).not.toHaveBeenCalled();
});

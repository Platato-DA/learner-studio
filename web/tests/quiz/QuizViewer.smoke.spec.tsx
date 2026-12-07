// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { StrictMode } from "react";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ensureLanguage, initI18n } from "@/i18n/init";
import QuizViewer from "@/components/quiz/QuizViewer";
import type { QuizQuestion } from "@/lib/quiz-types";

const i18n = initI18n("en");

const mocks = vi.hoisted(() => ({
  lookupNotebookEntry: vi.fn(),
  updateNotebookEntry: vi.fn(),
  upsertNotebookEntry: vi.fn(),
  listCategories: vi.fn(),
  addEntryToCategory: vi.fn(),
  createCategory: vi.fn(),
  recordQuizResults: vi.fn(),
  openFollowupTab: vi.fn(),
}));

vi.mock("@/lib/notebook-api", () => ({
  lookupNotebookEntry: mocks.lookupNotebookEntry,
  updateNotebookEntry: mocks.updateNotebookEntry,
  upsertNotebookEntry: mocks.upsertNotebookEntry,
  listCategories: mocks.listCategories,
  addEntryToCategory: mocks.addEntryToCategory,
  createCategory: mocks.createCategory,
}));

vi.mock("@/lib/session-api", () => ({
  recordQuizResults: mocks.recordQuizResults,
}));

vi.mock("@/context/QuizFollowupContext", () => ({
  useQuizFollowupController: () => ({
    openFollowupTab: mocks.openFollowupTab,
  }),
  useAllFollowupThreads: () => ({}),
}));

// Keep the passthrough text so assertions can target question/option/
// judgment strings without pulling react-markdown + KaTeX into jsdom.
vi.mock("@/components/common/MarkdownRenderer", () => ({
  default: ({ content }: { content: string }) => <>{content}</>,
}));

const choiceQuestion: QuizQuestion = {
  question_id: "q_1",
  question: "What is the capital of France?",
  question_type: "choice",
  options: { A: "Berlin", B: "Paris", C: "Madrid" },
  correct_answer: "B",
  explanation: "Paris is the capital of France.",
  difficulty: "easy",
};

const conceptQuestion: QuizQuestion = {
  question_id: "q_2",
  question: "The Earth is perfectly flat.",
  question_type: "concept",
  correct_answer: "false",
  explanation: "The Earth is an oblate spheroid.",
  difficulty: "easy",
};

const shortAnswerQuestion: QuizQuestion = {
  question_id: "q_3",
  question: "Explain photosynthesis briefly.",
  question_type: "short_answer",
  correct_answer: "Plants convert light into chemical energy.",
  explanation: "Chloroplasts capture light energy.",
  difficulty: "medium",
};

function renderViewer(questions: QuizQuestion[], props: {
  sessionId?: string | null;
  turnId?: string | null;
} = {}) {
  return render(
    <StrictMode>
      <QuizViewer
        questions={questions}
        sessionId={props.sessionId ?? null}
        turnId={props.turnId ?? null}
        language="en"
      />
    </StrictMode>,
  );
}

beforeEach(() => {
  mocks.lookupNotebookEntry.mockResolvedValue(null);
  mocks.updateNotebookEntry.mockResolvedValue({});
  mocks.upsertNotebookEntry.mockResolvedValue({
    id: 11,
    bookmarked: false,
    user_answer_images: [],
  });
  mocks.listCategories.mockResolvedValue([]);
  mocks.addEntryToCategory.mockResolvedValue(undefined);
  mocks.createCategory.mockResolvedValue({
    id: 1,
    name: "new",
    created_at: 0,
    entry_count: 0,
  });
  mocks.recordQuizResults.mockResolvedValue(undefined);
});

describe("QuizViewer smoke", () => {
  it("names question states and keeps keyboard focus while changing questions", async () => {
    const user = userEvent.setup();
    renderViewer([choiceQuestion, conceptQuestion, shortAnswerQuestion]);
    const questions = within(screen.getByRole("group", { name: "Questions" }));
    const first = questions.getByRole("button", { name: "Question 1, Unanswered" });
    expect(first).toHaveAttribute("aria-current", "step");
    await user.click(screen.getByRole("button", { name: /Paris/ }));
    await user.click(screen.getByRole("button", { name: /Check Answer/ }));
    expect(questions.getByRole("button", { name: "Question 1, Correct" }).querySelector(".lucide-check")).toBeInTheDocument();

    const next = screen.getByRole("button", { name: "Next" });
    act(() => next.focus());
    await user.keyboard("{Enter}");
    expect(next).toHaveFocus();
    expect(screen.getByRole("status")).toHaveTextContent("Question 2 of 3");
    await user.click(screen.getByRole("button", { name: "True" }));
    await user.click(screen.getByRole("button", { name: /Check Answer/ }));
    expect(questions.getByRole("button", { name: "Question 2, Incorrect" }).querySelector(".lucide-x")).toBeInTheDocument();

    act(() => next.focus());
    await user.keyboard("{Enter}{Enter}");
    expect(next).toHaveFocus();
    expect(next).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByRole("status")).toHaveTextContent("Question 3 of 3");
    await user.type(screen.getByRole("textbox"), "Plants use light.");
    await user.click(screen.getByRole("button", { name: "Reveal answer" }));
    expect(questions.getByRole("button", { name: "Question 3, Submitted" })).toHaveAttribute("aria-current", "step");
    await user.click(screen.getByRole("button", { name: "Got it right" }));
    expect(questions.getByRole("button", { name: "Question 3, Review complete" })).toBeVisible();
    await user.click(questions.getByRole("button", { name: "Question 1, Correct" }));
    expect(screen.getByRole("status")).toHaveTextContent("Question 1 of 3");
    expect(screen.getByText("Correct")).toBeInTheDocument();
  });

  it("renders nothing for an empty question list", () => {
    const { container } = renderViewer([]);
    expect(container.firstChild).toBeNull();
  });

  it("renders the quiz card with question, options and progress (render smoke)", () => {
    renderViewer([choiceQuestion, conceptQuestion]);
    expect(screen.getByText("What is the capital of France?")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Berlin/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Paris/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Madrid/ })).toBeInTheDocument();
    expect(screen.getByText("0/2")).toBeInTheDocument();
    // First question: no previous page, and nothing selected yet.
    expect(screen.getByRole("button", { name: "Previous" })).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByRole("button", { name: /Check Answer/ })).toBeDisabled();
  });

  it("grades a correct choice answer and shows the explanation (answer → submit → feedback)", async () => {
    const user = userEvent.setup();
    renderViewer([choiceQuestion]);
    await user.click(screen.getByRole("button", { name: /Paris/ }));
    const submit = screen.getByRole("button", { name: /Check Answer/ });
    expect(submit).toBeEnabled();
    await user.click(submit);

    expect(screen.getByText("Correct")).toBeInTheDocument();
    expect(screen.getByText("Explanation")).toBeInTheDocument();
    expect(screen.getByText("Paris is the capital of France.")).toBeInTheDocument();
    // Options lock after submission; the learner can retry.
    expect(screen.getByRole("button", { name: /Paris/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Retry/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /AI Judge/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Check Answer/ })).toBeNull();
  });

  it("marks a wrong choice selection as incorrect and highlights both options", async () => {
    const user = userEvent.setup();
    renderViewer([choiceQuestion]);
    await user.click(screen.getByRole("button", { name: /Berlin/ }));
    await user.click(screen.getByRole("button", { name: /Check Answer/ }));

    expect(screen.getByText("Incorrect")).toBeInTheDocument();
    // Correct option turns green, the wrong pick turns red.
    expect(screen.getByRole("button", { name: /Paris/ }).className).toContain(
      "border-green-500",
    );
    expect(screen.getByRole("button", { name: /Berlin/ }).className).toContain(
      "border-red-400",
    );
  });

  it("retry (redo) path clears selection and feedback, then regrades a new answer", async () => {
    const user = userEvent.setup();
    renderViewer([choiceQuestion]);
    await user.click(screen.getByRole("button", { name: /Paris/ }));
    await user.click(screen.getByRole("button", { name: /Check Answer/ }));
    expect(screen.getByText("Correct")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Retry/ }));
    expect(screen.queryByText("Correct")).toBeNull();
    expect(screen.queryByText("Explanation")).toBeNull();
    // Options are interactive again and no selection is carried over.
    const paris = screen.getByRole("button", { name: /Paris/ });
    expect(paris).toBeEnabled();
    expect(paris.className).not.toContain("border-green-500");
    expect(screen.getByRole("button", { name: /Check Answer/ })).toBeDisabled();

    // Redo with a wrong answer and get regraded accordingly.
    await user.click(screen.getByRole("button", { name: /Berlin/ }));
    await user.click(screen.getByRole("button", { name: /Check Answer/ }));
    expect(screen.getByText("Incorrect")).toBeInTheDocument();
  });

  it("grades concept (true/false) questions via the canonical answer", async () => {
    const user = userEvent.setup();
    renderViewer([conceptQuestion]);
    await user.click(screen.getByRole("button", { name: "False" }));
    await user.click(screen.getByRole("button", { name: /Check Answer/ }));
    expect(screen.getByText("Correct")).toBeInTheDocument();
  });

  it("tracks progress and colors completed chips while navigating", async () => {
    const user = userEvent.setup();
    renderViewer([choiceQuestion, conceptQuestion]);

    await user.click(screen.getByRole("button", { name: /Paris/ }));
    await user.click(screen.getByRole("button", { name: /Check Answer/ }));
    expect(screen.getByText("1/2")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(screen.getByText("The Earth is perfectly flat.")).toBeInTheDocument();
    // Chip 1 is no longer current and was graded correct → green tint.
    expect(screen.getByRole("button", { name: "Question 1, Correct" }).className).toContain(
      "bg-green-100",
    );
    expect(screen.getByRole("button", { name: "Previous" })).toHaveAttribute("aria-disabled", "false");

    // Chips are also a navigation surface.
    await user.click(screen.getByRole("button", { name: "Question 1, Correct" }));
    expect(screen.getByText("What is the capital of France?")).toBeInTheDocument();
  });

  it("persists each submit and records results once every question is answered (mock API)", async () => {
    const user = userEvent.setup();
    renderViewer([choiceQuestion, conceptQuestion], {
      sessionId: "session-1",
      turnId: "turn-1",
    });

    // Turn-scoped notebook lookups hydrate prior answers (#487/#677).
    await waitFor(() => {
      expect(mocks.lookupNotebookEntry).toHaveBeenCalledWith(
        "session-1",
        "q_1",
        "turn-1",
      );
    });

    await user.click(screen.getByRole("button", { name: /Paris/ }));
    await user.click(screen.getByRole("button", { name: /Check Answer/ }));
    await waitFor(() => {
      expect(mocks.upsertNotebookEntry).toHaveBeenCalledWith(
        expect.objectContaining({
          session_id: "session-1",
          turn_id: "turn-1",
          question_id: "q_1",
          user_answer: "B",
          is_correct: true,
        }),
      );
    });

    await user.click(screen.getByRole("button", { name: "Next" }));
    await user.click(screen.getByRole("button", { name: "False" }));
    await user.click(screen.getByRole("button", { name: /Check Answer/ }));

    await waitFor(() => {
      expect(mocks.recordQuizResults).toHaveBeenCalledTimes(1);
    });
    const [sessionId, results, turnId] = mocks.recordQuizResults.mock.calls[0];
    expect(sessionId).toBe("session-1");
    expect(turnId).toBe("turn-1");
    expect(results).toEqual([
      expect.objectContaining({
        question_id: "q_1",
        question_type: "choice",
        user_answer: "B",
        correct_answer: "B",
        is_correct: true,
      }),
      expect.objectContaining({
        question_id: "q_2",
        question_type: "concept",
        user_answer: "false",
        is_correct: true,
      }),
    ]);
  });

  it("stays local-only without a turn id: no notebook or result-report calls", async () => {
    const user = userEvent.setup();
    renderViewer([choiceQuestion], { sessionId: "session-1" });

    await user.click(screen.getByRole("button", { name: /Paris/ }));
    await user.click(screen.getByRole("button", { name: /Check Answer/ }));

    // Let microtasks settle; none of the API writes may fire.
    await waitFor(() => {
      expect(screen.getByText("Correct")).toBeInTheDocument();
    });
    expect(mocks.lookupNotebookEntry).not.toHaveBeenCalled();
    expect(mocks.upsertNotebookEntry).not.toHaveBeenCalled();
    expect(mocks.recordQuizResults).not.toHaveBeenCalled();
  });

  it("lets students compare and self-assess a written answer without opening a grading socket", async () => {
    const user = userEvent.setup();
    const socket = vi.fn();
    vi.stubGlobal("WebSocket", socket);
    try {
      renderViewer([shortAnswerQuestion], { sessionId: "session-1", turnId: "turn-1" });
      await user.type(screen.getByRole("textbox"), "Light becomes sugar.");
      await user.click(screen.getByRole("button", { name: "Reveal answer" }));
      expect(screen.getByText(shortAnswerQuestion.correct_answer)).toBeVisible();
      expect(screen.getByText(shortAnswerQuestion.explanation!)).toBeVisible();
      expect(screen.queryByRole("button", { name: /AI Judge|Re-judge|Stop judging/i })).not.toBeInTheDocument();
      const right = screen.getByRole("button", { name: "Got it right" });
      const missed = screen.getByRole("button", { name: "Missed it" });
      expect(right).toHaveAttribute("aria-pressed", "false");
      expect(missed).toHaveAttribute("aria-pressed", "false");
      await waitFor(() => expect(mocks.upsertNotebookEntry).toHaveBeenLastCalledWith(
        expect.objectContaining({ user_answer: "Light becomes sugar.", assessment_type: "qualitative", result: "ungraded" }),
      ));
      await user.click(missed);
      expect(missed).toHaveAttribute("aria-pressed", "true");
      await user.click(right);
      expect(right).toHaveAttribute("aria-pressed", "true");
      expect(missed).toHaveAttribute("aria-pressed", "false");
      await waitFor(() => expect(mocks.upsertNotebookEntry).toHaveBeenLastCalledWith(
        expect.objectContaining({ assessment_type: "qualitative", result: "correct", is_correct: true }),
      ));
      expect(mocks.recordQuizResults).not.toHaveBeenCalled();
      expect(socket).not.toHaveBeenCalled();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("restores legacy handwritten answers, attached photos and saved feedback without writing a new result", async () => {
    const user = userEvent.setup();
    mocks.lookupNotebookEntry.mockResolvedValue({
      id: 7, bookmarked: false, user_answer: "", is_correct: false,
      user_answer_images: [{ id: "a1", url: "/api/attachments/a1", filename: "formula.png" }],
      ai_judgment: "Earlier feedback about the units.",
    });
    renderViewer([{ ...shortAnswerQuestion, question_type: "fill_in_blank" }], { sessionId: "s", turnId: "t" });
    expect(await screen.findByRole("img", { name: "formula.png" })).toBeVisible();
    expect(screen.getByText(shortAnswerQuestion.correct_answer)).toBeVisible();
    expect(screen.getByRole("button", { name: "Missed it" })).toHaveAttribute("aria-pressed", "false");
    await user.click(screen.getByText("AI Judgment (History)"));
    expect(screen.getByText("Earlier feedback about the units.")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Follow-up" }));
    expect(mocks.openFollowupTab).toHaveBeenCalledWith(expect.objectContaining({
      aiJudgment: "Earlier feedback about the units.", isCorrect: null,
    }));
    expect(mocks.recordQuizResults).not.toHaveBeenCalled();
    expect(mocks.upsertNotebookEntry).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Retry" }));
    await user.click(screen.getByRole("button", { name: "Reveal answer" }));
    expect(screen.getByRole("button", { name: "Question 1, Submitted" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Follow-up" }));
    expect(mocks.openFollowupTab).toHaveBeenLastCalledWith(expect.objectContaining({ aiJudgment: "" }));
  });

  it("keeps a new handwritten photo and orders fast self-assessments behind its pending upload", async () => {
    const user = userEvent.setup();
    vi.stubGlobal("URL", class extends URL {
      static createObjectURL() { return "blob:handwriting"; }
    });
    let finishUpload!: (value: unknown) => void;
    mocks.upsertNotebookEntry.mockImplementationOnce(() => new Promise(resolve => { finishUpload = resolve; }));
    try {
      const { container } = renderViewer([{ ...shortAnswerQuestion, question_type: "fill_in_blank" }], { sessionId: "s", turnId: "t" });
      await user.upload(container.querySelector<HTMLInputElement>('input[type="file"]')!, new File(
        [Uint8Array.from([1, 2, 3])], "my-formula.png", { type: "image/png" },
      ));
      expect(await screen.findByRole("img", { name: "my-formula.png" })).toBeVisible();
      await user.click(screen.getByRole("button", { name: "Reveal answer" }));
      const [image] = mocks.upsertNotebookEntry.mock.calls[0][0].user_answer_images;
      expect(image).toEqual(expect.objectContaining({ base64: "AQID", filename: "my-formula.png", mime_type: "image/png" }));
      await user.click(screen.getByRole("button", { name: "Missed it" }));
      await user.click(screen.getByRole("button", { name: "Got it right" }));
      expect(mocks.upsertNotebookEntry).toHaveBeenCalledTimes(1);
      await act(async () => finishUpload({ id: 11, bookmarked: false, user_answer_images: [{ ...image, url: "/files/handwriting" }] }));
      expect(mocks.upsertNotebookEntry.mock.calls.map(([payload]) => payload.result)).toEqual(["ungraded", "incorrect", "correct"]);
      expect(mocks.upsertNotebookEntry.mock.calls.slice(1).every(([payload]) => payload.user_answer_images === undefined)).toBe(true);
      expect(mocks.recordQuizResults).not.toHaveBeenCalled();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("keeps the self-assessment visible after a save failure and retries the current answer", async () => {
    const user = userEvent.setup();
    renderViewer([shortAnswerQuestion], { sessionId: "s", turnId: "t" });
    await user.type(screen.getByRole("textbox"), "A written explanation.");
    await user.click(screen.getByRole("button", { name: "Reveal answer" }));
    mocks.upsertNotebookEntry.mockRejectedValueOnce(new Error("offline"));
    const correct = screen.getByRole("button", { name: "Got it right" });
    await user.click(correct);
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not save.");
    expect(correct).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(mocks.upsertNotebookEntry).toHaveBeenLastCalledWith(expect.objectContaining({
      user_answer: "A written explanation.", assessment_type: "qualitative", result: "correct",
    }));
  });

  it("reports objective scores in a mixed quiz and keeps self-assessments in the notebook", async () => {
    const user = userEvent.setup();
    renderViewer([choiceQuestion, shortAnswerQuestion], { sessionId: "s", turnId: "t" });
    await user.click(screen.getByRole("button", { name: /Paris/ }));
    await user.click(screen.getByRole("button", { name: "Check Answer" }));
    await user.click(screen.getByRole("button", { name: "Next" }));
    await user.type(screen.getByRole("textbox"), "A different wording.");
    await user.click(screen.getByRole("button", { name: "Reveal answer" }));
    await user.click(screen.getByRole("button", { name: "Got it right" }));
    expect(mocks.recordQuizResults).toHaveBeenCalledTimes(1);
    expect(mocks.recordQuizResults).toHaveBeenCalledWith("s", [expect.objectContaining({ question_id: choiceQuestion.question_id, is_correct: true })], "t");
  });

  it("restores a student's prior self-assessment from the turn-scoped notebook", async () => {
    mocks.lookupNotebookEntry.mockResolvedValue({
      id: 7, bookmarked: false, user_answer: "Light becomes sugar.",
      assessment_type: "qualitative", result: "incorrect", is_correct: false,
    });
    renderViewer([shortAnswerQuestion], { sessionId: "s", turnId: "t" });
    expect(await screen.findByRole("button", { name: "Missed it" })).toHaveAttribute("aria-pressed", "true");
    expect(mocks.recordQuizResults).not.toHaveBeenCalled();
    expect(mocks.upsertNotebookEntry).not.toHaveBeenCalled();
  });

  it("shows reference, explanation and self-assessment controls in Chinese", async () => {
    const user = userEvent.setup();
    await ensureLanguage("zh");
    await i18n.changeLanguage("zh");
    const view = renderViewer([{ ...shortAnswerQuestion, correct_answer: "参考解法", explanation: "分步说明" }]);
    try {
      await user.type(screen.getByRole("textbox"), "我的解法");
      await user.click(screen.getByRole("button", { name: "显示答案" }));
      expect(screen.getByText("参考答案")).toBeVisible();
      expect(screen.getByText("解析")).toBeVisible();
      const review = within(screen.getByRole("group", { name: "对照参考答案，检查自己的作答" }));
      await user.click(review.getByRole("button", { name: "答对了" }));
      expect(review.getByRole("button", { name: "答对了" })).toHaveAttribute("aria-pressed", "true");
      expect(review.getByRole("button", { name: "答错了" })).toHaveAttribute("aria-pressed", "false");
    } finally {
      view.unmount();
      await i18n.changeLanguage("en");
    }
  });
});

import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { CoursePractice } from "@/features/learner-studio/CoursePractice";
import type { PracticeAttemptResult, PracticeSet } from "@/lib/course-practice-api";
import { mockMaterialPdf } from "./setup/material-pdf";

const fixture = vi.hoisted(() => ({
  getPracticeSet: vi.fn(),
  submitPracticeAnswer: vi.fn(),
  revealPracticeItem: vi.fn(),
  reviewPracticeAttempt: vi.fn(),
  readPointEvidence: vi.fn(),
  getMaterialPage: vi.fn(),
}));

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, values?: Record<string, unknown>) =>
      Object.entries(values ?? {}).reduce(
        (text, [name, value]) => text.replaceAll(`{{${name}}}`, String(value)),
        key,
      ),
    i18n: { language: "en", resolvedLanguage: "en" },
  }),
}));

// The staleness rule lives in the module under test, so the payload helpers stay
// real and only the two network calls are replaced.
vi.mock("@/lib/course-practice-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/course-practice-api")>();
  return {
    ...actual,
    getPracticeSet: fixture.getPracticeSet,
    submitPracticeAnswer: fixture.submitPracticeAnswer,
    revealPracticeItem: fixture.revealPracticeItem,
    reviewPracticeAttempt: fixture.reviewPracticeAttempt,
  };
});
vi.mock("@/lib/course-materials-api", async (importOriginal) => ({
  ...await importOriginal<typeof import("@/lib/course-materials-api")>(),
  readPointEvidence: fixture.readPointEvidence,
  getMaterialPage: fixture.getMaterialPage,
}));

const CLOZE_PROMPT =
  'Fill in the missing term from the original passage: "Binary search needs a ____ array."';

function practiceSet(overrides: Partial<PracticeSet> = {}): PracticeSet {
  return {
    point_id: "kp_a",
    material_id: "cm_1",
    title: "Binary search depends on sorted input",
    page: 3,
    page_kind: "page",
    // The issued set names the version but withholds the answer and the
    // passage: a cloze card's quote contains the term it hides.
    source: { filename: "algorithms-notes.pdf", version: "v1" },
    items: [
      {
        item_id: "it_1",
        kind: "cloze",
        prompt: CLOZE_PROMPT,
        citation: { material_id: "cm_1", version: "v1", page: 3 },
        grading: "exact",
      },
    ],
    status: "ready",
    ...overrides,
  };
}

function attempt(overrides: Partial<PracticeAttemptResult> = {}): PracticeAttemptResult {
  return {
    point_id: "kp_a",
    item_id: "it_1",
    verdict: "correct",
    matched_answer: "sorted",
    expected: "sorted",
    attempt_at: "2026-11-08T10:00:00+08:00",
    mastery_evidence: true,
    independent: true,
    assisted: false,
    assistance: null,
    material_id: "cm_1",
    version: "v1",
    citation: { material_id: "cm_1", version: "v1", page: 3, quote: "Binary search needs a sorted array." },
    replayed: false,
    ...overrides,
  };
}

function renderPractice() {
  return render(
    <CoursePractice
      courseId="course-1"
      pointId="kp_a"
      materialId="cm_1"
      onClose={() => undefined}
    />,
  );
}

beforeEach(() => {
  fixture.getPracticeSet.mockReset();
  fixture.submitPracticeAnswer.mockReset();
  fixture.revealPracticeItem.mockReset();
  fixture.reviewPracticeAttempt.mockReset();
  fixture.readPointEvidence.mockReset();
  fixture.getMaterialPage.mockReset();
});

it("returns from the result source and assigns a new receipt only to an explicit redo", async () => {
  const user = userEvent.setup();
  mockMaterialPdf();
  fixture.getPracticeSet.mockResolvedValue(practiceSet({
    title: "Example average",
    items: [{ ...practiceSet().items[0], kind: "numeric", grading: "numeric" }],
  }));
  fixture.submitPracticeAnswer
    .mockResolvedValueOnce(attempt({ verdict: "incorrect", expected: "16.0" }))
    .mockRejectedValueOnce(new Error("Lost response"))
    .mockResolvedValueOnce(attempt({ expected: "16.0", replayed: true }));
  fixture.readPointEvidence.mockResolvedValue({
    filename: "algorithms-notes.pdf", material_id: "cm_1", version: "v1",
    page: 3, reason: "ok", stale: false, quote: "The average is 16.0.",
  });
  fixture.getMaterialPage.mockResolvedValue({
    version: "v1", page: { status: "available", text: "The original values produce 16.0." },
  });
  renderPractice();
  const answer = await screen.findByRole("textbox", { name: "Your answer" });
  expect(screen.queryByRole("button", { name: "View source" })).toBeNull();
  await user.type(answer, "0");
  await user.click(screen.getByRole("button", { name: "Submit answer" }));
  const source = await screen.findByRole("button", { name: "View source" });
  await user.click(source);
  const original = within(screen.getByRole("dialog", { name: "Original page" }));
  expect(await original.findByRole("img", { name: "Original PDF page 3" })).toBeVisible();
  await user.click(original.getByRole("button", { name: "Extracted text" }));
  expect(await original.findByText("The original values produce 16.0.")).toBeVisible();
  await user.keyboard("{Escape}");
  await waitFor(() => expect(source).toHaveFocus());
  expect(screen.getByText("Not this one.")).toBeVisible();
  expect(answer).toHaveValue("0");
  expect(fixture.submitPracticeAnswer).toHaveBeenCalledTimes(1);

  await user.click(screen.getByRole("button", { name: "Try this question again" }));
  expect(answer).toHaveFocus();
  expect(answer).toHaveValue("");
  expect(answer).not.toHaveAttribute("readonly");
  expect(fixture.submitPracticeAnswer).toHaveBeenCalledTimes(1);
  await user.type(answer, "16");
  await user.click(screen.getByRole("button", { name: "Submit answer" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Your answer is still here");
  expect(answer).toHaveValue("16");
  expect(answer).toHaveAttribute("readonly");
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("Correct.")).toBeVisible();
  const [first, redo, retry] = fixture.submitPracticeAnswer.mock.calls.map(call => call[2]);
  expect(redo.attemptId).not.toBe(first.attemptId);
  expect(redo.retryOf).toBe(first.attemptId);
  expect(retry).toEqual(redo);
});

it("labels a numeric calculation only after the server verifies the answer", async () => {
  const user = userEvent.setup();
  fixture.getPracticeSet.mockResolvedValue(practiceSet({
    title: "Distance",
    items: [{
      item_id: "it_1", kind: "numeric", grading: "numeric", requires_unit: true, tolerance: "0.05 m",
      prompt: "Distance from the original passage", citation: { material_id: "cm_1", version: "v1", page: 3 },
    }],
  }));
  fixture.submitPracticeAnswer.mockResolvedValue(attempt({
    expected: "3.5 m", verification: { status: "verified", equivalent: true },
  }));
  renderPractice();
  expect(await screen.findByText(/Fill in the number .*Distance/)).toHaveTextContent("Include a compatible unit.");
  expect(screen.getByText(/Fill in the number .*Distance/)).toHaveTextContent("Accepted tolerance: ±0.05 m.");
  expect(screen.queryByText("3.5 m")).toBeNull();
  expect(screen.queryByText("Calculation verified")).toBeNull();
  await user.type(screen.getByRole("textbox", { name: "Your answer" }), "350 cm");
  await user.click(screen.getByRole("button", { name: "Submit answer" }));
  expect(await screen.findByText("Calculation verified")).toBeInTheDocument();
  expect(within(screen.getByRole("status")).getByText("3.5 m")).toBeInTheDocument();
});

it("states the gap instead of cards when the evidence is stale", async () => {
  fixture.getPracticeSet.mockResolvedValue(
    // Exactly what the backend sends when the passage moved: no status field,
    // an empty card list and the machine reason.
    practiceSet({ items: [], reason: "stale_evidence" }),
  );

  renderPractice();

  expect(
    await screen.findByText(/The passage changed after this point was read/),
  ).toBeTruthy();
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.queryByRole("button", { name: "Submit answer" })).toBeNull();
  expect(screen.queryByText(CLOZE_PROMPT)).toBeNull();
});

it("keeps the answer closed until the student submits, then reports the verdict", async () => {
  const user = userEvent.setup();
  fixture.getPracticeSet.mockResolvedValue(practiceSet());
  fixture.submitPracticeAnswer.mockResolvedValue(attempt());

  renderPractice();

  expect(await screen.findByText(CLOZE_PROMPT)).toBeTruthy();
  // The stored answer must not be readable before an attempt exists.
  expect(screen.queryByText("sorted")).toBeNull();
  expect(screen.queryByText("Correct.")).toBeNull();

  const field = screen.getByRole("textbox", { name: "Your answer" });
  const submit = screen.getByRole("button", { name: "Submit answer" });
  expect(submit).toBeDisabled();

  await user.type(field, "sorted");
  await user.click(submit);

  expect(await screen.findByText("Correct.")).toBeTruthy();
  // The field keeps what was typed; the verdict block is what shows the answer.
  expect(within(screen.getByRole("status")).getByText("sorted")).toBeTruthy();
  expect(fixture.submitPracticeAnswer).toHaveBeenCalledWith(
    "course-1",
    "kp_a",
    expect.objectContaining({
      itemId: "it_1",
      answer: "sorted",
      // The card is graded against the version it was issued from, and the
      // retry key is a client-generated id.
      materialId: "cm_1",
      version: "v1",
      attemptId: expect.any(String),
    }),
  );
});

it("shows a wrong answer as wrong without hiding what was expected", async () => {
  const user = userEvent.setup();
  fixture.getPracticeSet.mockResolvedValue(practiceSet());
  fixture.submitPracticeAnswer.mockResolvedValue(
    attempt({ verdict: "incorrect", matched_answer: "sorted input", mastery_evidence: false }),
  );

  renderPractice();

  await screen.findByText(CLOZE_PROMPT);
  await user.type(screen.getByRole("textbox", { name: "Your answer" }), "sorted input");
  await user.click(screen.getByRole("button", { name: "Submit answer" }));

  expect(await screen.findByText("Not this one.")).toBeTruthy();
  expect(within(screen.getByRole("status")).getByText("sorted")).toBeTruthy();
  expect(screen.queryByText("Correct.")).toBeNull();
});

it("reports needs_review as neither a mistake nor mastery", async () => {
  const user = userEvent.setup();
  fixture.getPracticeSet.mockResolvedValue(
    practiceSet({
      items: [
        {
          item_id: "it_2",
          kind: "recall",
          prompt:
            'Explain the idea behind "Binary search depends on sorted input" from memory. Reference: algorithms-notes.pdf, Page 3.',
          citation: { material_id: "cm_1", version: "v1", page: 3 },
          grading: "needs_review",
        },
      ],
    }),
  );
  fixture.submitPracticeAnswer.mockResolvedValue(
    attempt({
      item_id: "it_2",
      verdict: "needs_review",
      matched_answer: null,
      expected: "Binary search needs a sorted array.",
      mastery_evidence: false,
    }),
  );

  renderPractice();

  await screen.findByText(/Explain the idea behind/);
  await user.type(screen.getByRole("textbox", { name: "Your answer" }), "It needs the array in order.");
  await user.click(screen.getByRole("button", { name: "Submit answer" }));

  expect(await screen.findByText("A person or a model has to look at this.")).toBeTruthy();
  expect(screen.getByText("Not marked wrong, and not counted as mastery yet.")).toBeTruthy();
  expect(screen.queryByText("Not this one.")).toBeNull();
  expect(screen.queryByText("Correct.")).toBeNull();
  // A recall card hands back the passage, not a grade.
  expect(screen.getByText("Passage")).toBeTruthy();
  expect(screen.getByText("Binary search needs a sorted array.")).toBeTruthy();
});

it("announces the verdict in a live region and cites the card's page", async () => {
  const user = userEvent.setup();
  fixture.getPracticeSet.mockResolvedValue(practiceSet());
  fixture.submitPracticeAnswer.mockResolvedValue(attempt());

  renderPractice();

  await screen.findByText(CLOZE_PROMPT);
  expect(screen.getByText("algorithms-notes.pdf")).toBeTruthy();
  expect(screen.getByText("Page 3")).toBeTruthy();

  const status = screen.getByRole("status");
  expect(status.getAttribute("aria-live")).toBe("polite");

  await user.type(screen.getByRole("textbox", { name: "Your answer" }), "sorted");
  await user.click(screen.getByRole("button", { name: "Submit answer" }));

  expect(await screen.findByText("Correct.")).toBeTruthy();
  expect(screen.getByRole("status").textContent).toContain("Correct.");
});

it("moves to the next card and keeps each answer with its own card", async () => {
  const user = userEvent.setup();
  fixture.getPracticeSet.mockResolvedValue(
    practiceSet({
      items: [
        practiceSet().items[0],
        {
          item_id: "it_2",
          kind: "cloze",
          prompt: 'Fill in the missing term from the original passage: "Ordered input keeps ____ fast."',
          citation: { material_id: "cm_1", version: "v1", page: 4 },
          grading: "exact",
        },
      ],
    }),
  );
  fixture.submitPracticeAnswer.mockResolvedValue(attempt());

  renderPractice();

  await screen.findByText(CLOZE_PROMPT);
  expect(screen.getByText("1 / 2")).toBeTruthy();

  await user.type(screen.getByRole("textbox", { name: "Your answer" }), "sorted");
  await user.click(screen.getByRole("button", { name: "Next card" }));

  expect(await screen.findByText(/Ordered input keeps/)).toBeTruthy();
  expect(screen.getByText("2 / 2")).toBeTruthy();
  expect(screen.getByText("Page 4")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Next card" })).toBeNull();
  // The first card's draft stays with the first card, not this one.
  expect((screen.getByRole("textbox", { name: "Your answer" }) as HTMLTextAreaElement).value).toBe("");
  await user.click(screen.getByRole("button", { name: "Previous card" }));
  expect(await screen.findByText(CLOZE_PROMPT)).toHaveFocus();
  expect(screen.getByRole("textbox", { name: "Your answer" })).toHaveValue("sorted");
});

it("keeps grading exclusive and presents the original submitted answer with its result", async () => {
  const user = userEvent.setup();
  const firstCard = practiceSet().items[0];
  fixture.getPracticeSet.mockResolvedValue(practiceSet({
    items: [firstCard, { ...firstCard, item_id: "it_2", prompt: "Next question" }],
  }));
  let complete!: (outcome: PracticeAttemptResult) => void;
  fixture.submitPracticeAnswer.mockReturnValue(new Promise(resolve => { complete = resolve; }));
  renderPractice();
  const field = await screen.findByRole("textbox", { name: "Your answer" });
  await user.type(field, "sorted");
  await user.click(screen.getByRole("button", { name: "Submit answer" }));

  expect(screen.getByRole("button", { name: "Checking…" })).toHaveAttribute("aria-busy", "true");
  expect(screen.getByRole("button", { name: "Show the answer" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Next card" })).toBeDisabled();
  await user.click(field);
  await user.keyboard("{Control>}{Enter}{/Control}");
  expect(fixture.submitPracticeAnswer).toHaveBeenCalledTimes(1);
  expect(fixture.revealPracticeItem).not.toHaveBeenCalled();

  await act(async () => complete(attempt()));
  expect(await screen.findByText("Correct.")).toBeVisible();
  expect(field).toHaveValue("sorted");
  expect(field).toHaveAttribute("readonly");
  expect(screen.queryByRole("button", { name: "Submit answer" })).toBeNull();
  expect(screen.getByRole("button", { name: "Next card" })).toBeEnabled();
});

it("reveals the answer only on request and records that the card was seen", async () => {
  const user = userEvent.setup();
  fixture.getPracticeSet.mockResolvedValue(practiceSet());
  fixture.revealPracticeItem.mockResolvedValue({
    point_id: "kp_a",
    item_id: "it_1",
    material_id: "cm_1",
    version: "v1",
    mode: "answer",
    revealed_at: "2026-11-08T10:00:00+08:00",
    citation: { material_id: "cm_1", version: "v1", page: 3, quote: "Binary search needs a sorted array." },
    answer: "sorted",
  });

  renderPractice();

  await screen.findByText(CLOZE_PROMPT);
  expect(screen.queryByText("sorted")).toBeNull();

  await user.click(screen.getByRole("button", { name: "Show the answer" }));

  expect(await screen.findByText("sorted")).toBeTruthy();
  expect(
    screen.getByText(/The answer is now on record. A later attempt on this card/),
  ).toBeTruthy();
  expect(fixture.revealPracticeItem).toHaveBeenCalledWith("course-1", "kp_a", {
    itemId: "it_1",
    materialId: "cm_1",
    version: "v1",
  });
  // The card is still answerable; only the button is gone.
  expect(screen.queryByRole("button", { name: "Show the answer" })).toBeNull();
  expect(screen.getByRole("textbox", { name: "Your answer" })).toBeTruthy();
});

it("marks an answer given after a reveal as assisted, not independent", async () => {
  const user = userEvent.setup();
  fixture.getPracticeSet.mockResolvedValue(practiceSet());
  fixture.submitPracticeAnswer.mockResolvedValue(
    attempt({ assisted: true, assistance: "answer", independent: false, mastery_evidence: false }),
  );

  renderPractice();

  await screen.findByText(CLOZE_PROMPT);
  await user.type(screen.getByRole("textbox", { name: "Your answer" }), "sorted");
  await user.click(screen.getByRole("button", { name: "Submit answer" }));

  expect(
    await screen.findByText(/Answered after the answer was shown/),
  ).toBeTruthy();
});

it("reads the current cards after a version conflict, keeping the previous answer as a draft", async () => {
  const user = userEvent.setup();
  const previous = practiceSet();
  const current = practiceSet({
    source: { ...previous.source, version: "v2" },
    items: previous.items.map(item => ({
      ...item, prompt: "Question from the current file", citation: { ...item.citation, version: "v2" },
    })),
  });
  fixture.getPracticeSet.mockResolvedValueOnce(previous).mockResolvedValueOnce(current);
  const { ApiError } = await import("@/shared/api/errors");
  fixture.submitPracticeAnswer.mockRejectedValueOnce(
    new ApiError({ code: "stale_item", message: "stale_item", retryable: false, scope: "network", status: 409 }),
  ).mockResolvedValueOnce(attempt({ version: "v2" }));

  renderPractice();

  await screen.findByText(CLOZE_PROMPT);
  await user.type(screen.getByRole("textbox", { name: "Your answer" }), "sorted");
  await user.click(screen.getByRole("button", { name: "Submit answer" }));

  expect(
    await screen.findByText(/This card was cut from an older version of the file/),
  ).toBeTruthy();
  await user.click(screen.getByRole("button", { name: "Read current cards" }));
  await screen.findByText("Question from the current file");
  expect(fixture.getPracticeSet).toHaveBeenCalledTimes(2);
  expect(fixture.submitPracticeAnswer).toHaveBeenCalledTimes(1);
  await user.click(screen.getByText("Previous question · Unsaved draft"));
  expect(screen.getByText("sorted")).toBeVisible();
  const answer = screen.getByRole("textbox", { name: "Your answer" });
  expect(answer).toHaveValue("");
  await user.type(answer, "sorted");
  await user.click(screen.getByRole("button", { name: "Submit answer" }));
  await screen.findByText("Correct.");
  const [oldAnswer, newAnswer] = fixture.submitPracticeAnswer.mock.calls.map(call => call[2]);
  expect(newAnswer.version).toBe("v2");
  expect(newAnswer.attemptId).not.toBe(oldAnswer.attemptId);
});

it("lets the student grade a queued answer, then shows their mark", async () => {
  const user = userEvent.setup();
  fixture.getPracticeSet.mockResolvedValue(
    practiceSet({
      items: [
        {
          item_id: "it_2",
          kind: "recall",
          prompt:
            'Explain the idea behind "Binary search depends on sorted input" from memory. Reference: algorithms-notes.pdf, Page 3.',
          citation: { material_id: "cm_1", version: "v1", page: 3 },
          grading: "needs_review",
        },
      ],
    }),
  );
  fixture.submitPracticeAnswer.mockResolvedValue(
    attempt({
      item_id: "it_2",
      verdict: "needs_review",
      matched_answer: null,
      expected: "Binary search needs a sorted array.",
      mastery_evidence: false,
    }),
  );
  fixture.reviewPracticeAttempt.mockResolvedValue(
    attempt({
      item_id: "it_2",
      verdict: "correct",
      matched_answer: null,
      expected: "Binary search needs a sorted array.",
      review: true,
      review_id: "review-1",
      supersedes: { item_id: "it_2", attempt_at: "2026-11-08T10:00:00+08:00" },
    }),
  );

  renderPractice();

  await screen.findByText(/Explain the idea behind/);
  await user.type(screen.getByRole("textbox", { name: "Your answer" }), "It halves the range each step.");
  await user.click(screen.getByRole("button", { name: "Submit answer" }));
  await screen.findByText("A person or a model has to look at this.");

  // Neither correctness nor a mistake is claimed until the student calls it.
  await user.click(screen.getByRole("button", { name: "I had it right" }));

  expect(fixture.reviewPracticeAttempt).toHaveBeenCalledWith(
    "course-1",
    "kp_a",
    "it_2",
    expect.objectContaining({ verdict: "correct", reviewId: expect.any(String) }),
  );
  expect(await screen.findByText("Correct.")).toBeTruthy();
  expect(screen.getByText("Marked by you.")).toBeTruthy();
  // The settled card offers no further grading.
  expect(screen.queryByRole("button", { name: "I had it right" })).toBeNull();
  expect(screen.queryByRole("button", { name: "I got it wrong" })).toBeNull();
});

it("does not offer self-grading on a card the server already graded", async () => {
  const user = userEvent.setup();
  fixture.getPracticeSet.mockResolvedValue(practiceSet());
  fixture.submitPracticeAnswer.mockResolvedValue(attempt());

  renderPractice();

  await screen.findByText(CLOZE_PROMPT);
  await user.type(screen.getByRole("textbox", { name: "Your answer" }), "sorted");
  await user.click(screen.getByRole("button", { name: "Submit answer" }));

  await screen.findByText("Correct.");
  expect(screen.queryByRole("button", { name: "I had it right" })).toBeNull();
  expect(fixture.reviewPracticeAttempt).not.toHaveBeenCalled();
});

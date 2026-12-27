import { render, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import AssistantResponse from "@/components/common/AssistantResponse";
import MarkdownRenderer from "@/components/common/MarkdownRenderer";
import { initI18n } from "@/i18n/init";
import { hasMarkdownMath } from "@/lib/latex";
import { normalizeMathMarkup } from "@/lib/latex-normalize";
import { appendWithEmphasisRepair, repairChineseEmphasis } from "@/lib/markdown-display";

vi.mock("@/context/ReadingContext", () => ({ useReading: () => ({ material: null }) }));
initI18n("en");

it.each(["$50 to $100", "$10 - $20", "$50 and $100", "$1,000.50–$2,000"])(
  "keeps %s literal both alone and alongside inline formulas",
  async (range) => {
    expect(hasMarkdownMath(range)).toBe(false);
    const source = `$x + y$ costs ${range}, $a_1 + b_1$ and $50x$.`;
    const normalized = normalizeMathMarkup(source);
    expect(normalizeMathMarkup(normalized)).toBe(normalized);
    const { container } = render(<MarkdownRenderer content={source} />);
    await waitFor(() => {
      const formulas = Array.from(container.querySelectorAll(".katex annotation"), (node) => node.textContent);
      expect(formulas).toEqual(["x + y", "a_1 + b_1", "50x"]);
    });
    expect(container).toHaveTextContent(range);
  },
);

it("recognizes an actual formula immediately after a price and connector", async () => {
  const source = "Compare $50 and $50x$.";
  expect(hasMarkdownMath(source)).toBe(true);
  const { container } = render(<MarkdownRenderer content={source} />);
  await waitFor(() => expect(container.querySelector(".katex annotation")).toHaveTextContent("50x"));
  expect(container).toHaveTextContent("Compare $50 and");
});

it("preserves punctuation after a range and the following line's math", async () => {
  const { container } = render(<MarkdownRenderer content={"Tickets $50 to $100.\n$50x$"} />);
  await waitFor(() => expect(container.querySelector(".katex annotation")).toHaveTextContent("50x"));
  expect(container).toHaveTextContent("Tickets $50 to $100.");
});

it("renders Chinese emphasis in course Markdown and English chat without rewriting code or math", async () => {
  const source = "**注意：**不能漏。";
  const lesson = render(<MarkdownRenderer content={source} allowHtml={false} />);
  expect(lesson.container).toHaveTextContent("注意：");
  expect(lesson.container).not.toHaveTextContent("**");
  const answer = render(<AssistantResponse content={`请**记住，**这是条件。 $x$`} language="en" />);
  await waitFor(() => {
    expect(lesson.container.querySelector("strong")).toHaveTextContent("注意：");
    expect(answer.container.querySelector("strong")).toHaveTextContent("记住，");
  });
  expect(lesson.container).not.toHaveTextContent("**");
  expect(answer.container).not.toHaveTextContent("**");
  const protectedText = [
    `\`${source}\``, `$\\text{${source}}$`, "    " + source, `<code>${source}</code>`,
    "```md", source, "```", "~~~md", source, "~~~", "```md", source,
  ].join("\n");
  expect(repairChineseEmphasis(protectedText, "en")).toBe(protectedText);
});

it("settles Chinese lines during an English stream and leaves the partial tail alone", async () => {
  const line = "**注意：**不能漏。";
  const prefix = appendWithEmphasisRepair(line, "\n", line + "\n", "en");
  expect(prefix).toBe("**注意：** 不能漏。\n");
  const tail = "请**记住，**这";
  const raw = line + "\n" + tail;
  expect(appendWithEmphasisRepair(prefix, tail, raw, "en")).toBe(prefix + tail);
  expect(appendWithEmphasisRepair(line, "\n" + tail, raw, "en")).toBe(prefix + tail);
  const view = render(<AssistantResponse content={raw} isStreaming language="en" />);
  await waitFor(() => expect(view.container.querySelectorAll("strong")).toHaveLength(1));
  expect(view.container.querySelector("strong")).toHaveTextContent("注意：");
  view.rerender(<AssistantResponse content={raw + "一点。"} language="en" />);
  await waitFor(() => expect(view.container.querySelectorAll("strong")).toHaveLength(2));
});

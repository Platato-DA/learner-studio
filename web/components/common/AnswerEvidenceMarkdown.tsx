"use client";

import MarkdownRenderer from "./MarkdownRenderer";
import type { MarkdownRendererProps } from "./markdown-renderer-types";
import {
  answerEvidenceLayout,
  type AnswerSegment,
  type EvidenceLabels,
} from "@/lib/course-citations";

type AnswerEvidenceMarkdownProps = Pick<
  MarkdownRendererProps,
  | "className"
  | "variant"
  | "enableMath"
  | "enableCode"
  | "enableMermaid"
  | "enableImages"
  | "allowHtml"
  | "isStreaming"
  | "language"
> & {
  content: string;
  segments: AnswerSegment[];
  labels: EvidenceLabels;
  /** Display-only repair/normalization the caller already applies to Markdown. */
  transformContent?: (content: string) => string;
};

/**
 * Evidence labels are interface structure, not part of the answer's Markdown.
 * Keeping them out of the rendered source means a partial stream or a lazy
 * renderer placeholder can never show their export-only ``**`` delimiters.
 */
export default function AnswerEvidenceMarkdown({
  content,
  segments,
  labels,
  className,
  variant,
  enableMath,
  enableCode,
  enableMermaid,
  enableImages,
  allowHtml,
  isStreaming,
  language,
  transformContent,
}: AnswerEvidenceMarkdownProps) {
  const layout = answerEvidenceLayout(content, segments, labels);
  const rendererProps = {
    className,
    variant,
    enableMath,
    enableCode,
    enableMermaid,
    enableImages,
    allowHtml,
    isStreaming,
    language,
  };
  const markdown = (text: string) =>
    transformContent ? transformContent(text) : text;
  const evidenceTextClass = variant === "trace"
    ? "font-sans text-[11px] text-[var(--muted-foreground)]"
    : "font-serif text-[16px] text-[var(--foreground)]";
  const evidenceParagraphLeading = variant === "trace"
    ? "leading-[1.55]"
    : "leading-[1.75]";

  if (layout.kind === "summary") {
    // A structured block (list, table, quote, code or reference document) is
    // rendered once as Markdown. Repeating its segments below in <code> only
    // duplicated already-rendered prose and exposed raw Markdown delimiters.
    return content.trim() ? (
      <MarkdownRenderer content={markdown(layout.text)} {...rendererProps} />
    ) : null;
  }

  return (
    <>
      {layout.parts.map((part, index) => {
        if (part.kind === "label") {
          return (
            <p
              key={`label-${index}`}
              className={`mb-4 ${evidenceParagraphLeading} ${evidenceTextClass}`}
            >
              <strong className="font-semibold">{part.label}</strong>
            </p>
          );
        }
        if (!part.text.trim()) return null;
        return (
          <MarkdownRenderer
            key={`markdown-${index}`}
            content={markdown(part.text)}
            {...rendererProps}
          />
        );
      })}
    </>
  );
}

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
    return (
      <>
        {content.trim() ? (
          <MarkdownRenderer content={markdown(layout.text)} {...rendererProps} />
        ) : null}
        {layout.evidence.length > 0 && (
          <ul className={`mb-4 ml-6 list-disc list-outside ${evidenceTextClass}`}>
            {layout.evidence.map(({ phrase, label }, index) => (
              <li key={`${label}-${index}`} className="mb-1">
                <strong className="font-semibold">{label}</strong>
                {" · "}
                <code className="rounded bg-[var(--muted)] px-1.5 py-0.5 font-mono text-sm text-[var(--foreground)]">
                  {phrase.replace(/\s+/g, " ")}
                </code>
              </li>
            ))}
          </ul>
        )}
      </>
    );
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

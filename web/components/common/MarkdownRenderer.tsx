// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import dynamic from "next/dynamic";
import { lazy, Suspense } from "react";
import { hasMarkdownMath } from "@/lib/latex";
import type { MarkdownRendererProps } from "./markdown-renderer-types";

export type { MarkdownRendererProps } from "./markdown-renderer-types";

const SimpleMarkdownRenderer = lazy(() => import("./SimpleMarkdownRenderer"));
const RichMarkdownRenderer = dynamic(() => import("./RichMarkdownRenderer"), {
  ssr: false,
});

function detectCodeContent(content: string): boolean {
  // Match any opening triple-backtick, even before the language identifier
  // arrives. Otherwise streaming flips Simple→Rich the moment the language
  // tag lands a few tokens after the fence.
  return /```/.test(content);
}

function detectMermaidContent(content: string): boolean {
  // editor.md style ```flow / ```seq / ```sequence fences are converted to
  // mermaid by processMarkdownContent, so they need to enable the mermaid path
  // as well. Otherwise the converted blocks fall through to the code renderer.
  return /```(?:mermaid|flow|seq|sequence)\b/i.test(content);
}

function detectHtmlContent(content: string): boolean {
  return /<\/?[A-Za-z][\w:-]*(\s|>)/.test(content);
}

function markdownFallbackText(content: string): string {
  // The lazy-renderer placeholder is a fast first paint, not a source view.
  // Generated evidence labels always occupy their own line; remove only that
  // narrow form of delimiter so ordinary inline emphasis is not misparsed by
  // a regex while the Markdown bundle is loading.
  return content.replace(
    /(^|\r?\n)[ \t]*\*\*([^*\r\n]+)\*\*[ \t]*(?=\r?\n|$)/g,
    (_match, boundary: string, label: string) => boundary + label,
  );
}

export default function MarkdownRenderer({
  content,
  className = "",
  variant = "default",
  enableMath,
  enableCode,
  enableMermaid,
  enableImages,
  allowHtml,
  trackSourceLines,
}: MarkdownRendererProps) {
  const resolvedEnableMath = enableMath ?? hasMarkdownMath(content);
  const resolvedEnableCode = enableCode ?? detectCodeContent(content);
  const resolvedEnableMermaid = enableMermaid ?? detectMermaidContent(content);
  const resolvedAllowHtml = allowHtml ?? detectHtmlContent(content);
  // Detection above is intentionally monotonic — once any of the rich
  // triggers fire, more tokens never un-fire them. Combined with the
  // append-only nature of streaming content this gives us a stable
  // Simple→Rich one-way transition (the Rich subtree mounts once and
  // stays). No additional lock state is needed.
  //
  // `trace` is not excluded. It used to be, which pinned every trace bubble to
  // the Simple renderer and left `RichMarkdownRenderer`'s whole `trace` branch
  // unreachable — so a tutoring round that reasoned in formulas printed raw
  // `$y'' + 2y' + 5y = 0$` at the reader. The trigger is the content, not the
  // surface: a trace bubble with no math still takes the cheap path.
  const shouldUseRich =
    trackSourceLines ||
    resolvedEnableMath ||
    resolvedEnableCode ||
    resolvedEnableMermaid ||
    resolvedAllowHtml;

  if (!shouldUseRich) {
    return (
      <Suspense
        fallback={
          <div aria-busy="true" className={`whitespace-pre-wrap break-words ${className}`}>
            {markdownFallbackText(content)}
          </div>
        }
      >
        <SimpleMarkdownRenderer
          content={content}
          className={className}
          variant={variant}
          enableImages={enableImages}
        />
      </Suspense>
    );
  }

  return (
    <RichMarkdownRenderer
      content={content}
      className={className}
      variant={variant}
      enableMath={resolvedEnableMath}
      enableCode={resolvedEnableCode}
      enableMermaid={resolvedEnableMermaid}
      enableImages={enableImages}
      allowHtml={resolvedAllowHtml}
      trackSourceLines={trackSourceLines}
    />
  );
}

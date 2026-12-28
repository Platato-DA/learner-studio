export interface MarkdownRendererProps {
  content: string;
  className?: string;
  variant?: "default" | "compact" | "prose" | "trace";
  enableMath?: boolean;
  enableCode?: boolean;
  enableMermaid?: boolean;
  enableImages?: boolean;
  allowHtml?: boolean;
  /** During a stream, settle emphasis only on completed lines. */
  isStreaming?: boolean;
  language?: string;
  /** Add source-line markers used by synchronized editor previews. */
  trackSourceLines?: boolean;
}

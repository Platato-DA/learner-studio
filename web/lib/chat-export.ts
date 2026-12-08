// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { courseAnswerSegments, englishEvidenceLabels, labelAnswerSegments, notebookCourseCitations, type EvidenceLabels, type ChatEventLike } from "./course-citations";

/**
 * Minimal message/attachment shape the markdown exporter needs. Product chat's
 * `MessageItem` satisfies it structurally, and partner conversations map into
 * it too — so both surfaces share one serializer.
 */
export interface ExportableAttachment {
  type?: string;
  filename?: string;
  mime_type?: string;
}

export interface ExportableMessage {
  role: string;
  content: string;
  /** Optional human-readable author for multi-speaker conversations. */
  speaker?: string;
  capability?: string;
  attachments?: ExportableAttachment[];
  events?: ChatEventLike[];
}

function roleHeading(role: string): string {
  if (role === "user") return "User";
  if (role === "assistant") return "Assistant";
  return "System";
}

function messageHeading(message: ExportableMessage): string {
  // Keep an untrusted display name on one Markdown heading line. Markdown
  // punctuation is harmless here, but line breaks could forge extra blocks.
  const speaker = message.speaker?.trim().replace(/\s+/g, " ");
  return speaker || roleHeading(message.role);
}

function formatAttachments(attachments?: ExportableAttachment[]): string {
  if (!attachments?.length) return "";
  const items = attachments
    .map((a) => {
      const name = a.filename || a.type || "attachment";
      return a.mime_type ? `\`${name}\` (${a.mime_type})` : `\`${name}\``;
    })
    .join(", ");
  return `_Attachments:_ ${items}\n\n`;
}

export interface BuildChatMarkdownOptions {
  title?: string;
  exportedAt?: Date;
  evidenceLabels?: EvidenceLabels;
}

export function answerMarkdown(content: string, events: ChatEventLike[] = [], labels: EvidenceLabels = englishEvidenceLabels): string {
  const labelled = labelAnswerSegments(content, courseAnswerSegments(events), labels);
  const refs = notebookCourseCitations(events);
  if (!refs.length) return labelled;
  return [labelled, ...refs.map(ref =>
    [[ref.title, ref.page ? `p. ${ref.page}` : "", ref.course_id, ref.material_id, ref.version, ref.point_id].filter(Boolean).join(" · "), ref.quote].filter(Boolean).join("\n\n"),
  )].join("\n\n");
}

export function buildChatMarkdown(
  messages: ExportableMessage[],
  options: BuildChatMarkdownOptions = {},
): string {
  const title = options.title?.trim() || "Chat Session";
  const exportedAt = (options.exportedAt ?? new Date()).toISOString();
  const header = `# ${title}\n\n_Exported: ${exportedAt}_\n\n---\n\n`;
  const body = messages
    .map((msg) => {
      const role = messageHeading(msg);
      const cap = msg.capability ? ` _(${msg.capability})_` : "";
      const attachments = formatAttachments(msg.attachments);
      const content = msg.role === "assistant" ? answerMarkdown(msg.content, msg.events, options.evidenceLabels) : msg.content;
      return `## ${role}${cap}\n\n${attachments}${content}`.trimEnd();
    })
    .join("\n\n---\n\n");
  return header + body + "\n";
}

function sanitizeFilename(input: string): string {
  const cleaned = input
    .replace(/[\\/:*?"<>|\n\r\t]/g, "")
    .replace(/\s+/g, "-")
    .slice(0, 60);
  return cleaned || "chat";
}

export function downloadChatMarkdown(
  messages: ExportableMessage[],
  options: BuildChatMarkdownOptions = {},
): void {
  if (!messages.length) return;
  const markdown = buildChatMarkdown(messages, options);
  downloadMarkdown(markdown, options.title || "chat");
}

/** The readable body can contain arbitrary Markdown. A terminal JSON comment
 * preserves the original fields and citation records for a lossless round trip.
 * Escaping its delimiters also keeps learner-authored HTML inside the comment. */
export function studyExportMarkdown(markdown: string, record: object): string {
  const json = JSON.stringify(record)
    .replaceAll("<", "\\u003c")
    .replaceAll(">", "\\u003e")
    .replaceAll("--", "\\u002d\\u002d");
  return `${markdown}\n\n<!-- learner-studio-export-v1 ${json} -->\n`;
}

export function downloadMarkdown(markdown: string, title: string, record?: object): void {
  const blob = new Blob([record ? studyExportMarkdown(markdown, record) : markdown], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  const date = new Date().toISOString().slice(0, 10);
  anchor.download = `${sanitizeFilename(title)}-${date}.md`;
  anchor.click();
  URL.revokeObjectURL(url);
}

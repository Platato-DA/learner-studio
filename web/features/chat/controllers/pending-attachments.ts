import type { AttachmentLimits } from "@/lib/attachment-limits";
import { classifyFile, isSvgFilename } from "@/lib/doc-attachments";
import {
  extractBase64FromDataUrl,
  readFileAsDataUrl,
} from "@/lib/file-attachments";
import type { CoursePageSnapshot, WorkspaceDraftAttachment } from "@/lib/workspace-drafts";

export interface PendingAttachment extends WorkspaceDraftAttachment {
  type: string;
  previewUrl?: string;
  size?: number;
}

// Only File objects created from a saved page inherit a source. A picker
// upload with the same filename, bytes and MIME type is still a user file.
const pageSources = new WeakMap<File, CoursePageSnapshot>();

export function draftAttachmentFile(item: WorkspaceDraftAttachment): File {
  const bytes = Uint8Array.from(atob(item.base64 ?? ""), char => char.charCodeAt(0));
  const file = new File([bytes], item.filename, {
    type: item.mimeType || "application/octet-stream",
  });
  if (item.source?.kind === "course_page_snapshot") pageSources.set(file, item.source);
  return file;
}

export type AttachmentRejectionReason =
  | "unsupported"
  | "too_large"
  | "quota";

export interface AttachmentRejection {
  name: string;
  reason: AttachmentRejectionReason;
}

export function selectAttachmentFiles(
  files: File[],
  existingBytes: number,
  limits: AttachmentLimits,
): { accepted: File[]; rejected: AttachmentRejection[] } {
  let runningTotal = existingBytes;
  const accepted: File[] = [];
  const rejected: AttachmentRejection[] = [];

  for (const file of files) {
    if (!classifyFile(file)) {
      rejected.push({ name: file.name, reason: "unsupported" });
      continue;
    }
    if (file.size > limits.maxFileBytes) {
      rejected.push({ name: file.name, reason: "too_large" });
      continue;
    }
    if (runningTotal + file.size > limits.maxTotalBytes) {
      rejected.push({ name: file.name, reason: "quota" });
      break;
    }
    runningTotal += file.size;
    accepted.push(file);
  }

  return { accepted, rejected };
}

export async function fileToPendingAttachment(
  file: File,
): Promise<PendingAttachment> {
  const source = pageSources.get(file);
  const raw = await readFileAsDataUrl(file);
  const svg = isSvgFilename(file.name) || file.type === "image/svg+xml";
  const isImage = !svg && file.type.startsWith("image/");
  return {
    type: isImage ? "image" : "file",
    filename: file.name,
    base64: extractBase64FromDataUrl(raw),
    previewUrl: isImage || svg ? raw : undefined,
    size: file.size,
    mimeType: file.type || undefined,
    ...(source && { source }),
  };
}

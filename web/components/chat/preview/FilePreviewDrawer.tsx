// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { useCloseOnNavigation } from "@/hooks/useCloseOnNavigation";
import { notify } from "@/lib/notifications";
import { copyText } from '@/lib/clipboard'
import { readingCollectionRoute } from "@/lib/learning-routes";

import { memo, useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import { BookOpenText, Check, Copy, Download, Loader2, X } from "lucide-react";
import { useTranslation } from "react-i18next";
import { docIconFor, formatBytes } from "@/lib/doc-attachments";
import { apiUrl } from "@/lib/api";
import { apiFetch } from "@/lib/api";
import { uploadMaterial } from "@/lib/reading-api";
import { createReadingWorkspace } from "@/lib/reading-workspace-api";
import { captureClientBoundary } from "@/lib/client-cache";
import { recoveryPrincipal, recoveryPrincipalEpoch, RECOVERY_PRINCIPAL_CHANGED } from "@/lib/recovery-principal";
import Tooltip from "@/shared/ui/Tooltip";
import {
  type FilePreviewSource,
  previewKindFor,
  resolveSourceUrl,
} from "./previewerFor";

// Heavy renderers are lazy so opening the drawer with a small image doesn't
// pay the cost of loading the markdown / code-highlight chunks.
const PdfPreview = dynamic(() => import("./previewers/PdfPreview"));
const ImagePreview = dynamic(() => import("./previewers/ImagePreview"));
const VideoPreview = dynamic(() => import("./previewers/VideoPreview"));
const SvgPreview = dynamic(() => import("./previewers/SvgPreview"));
const MarkdownPreview = dynamic(() => import("./previewers/MarkdownPreview"));
const TextPreview = dynamic(() => import("./previewers/TextPreview"));
const DocxPreview = dynamic(() => import("./previewers/DocxPreview"));
const XlsxPreview = dynamic(() => import("./previewers/XlsxPreview"));
const OfficePdfPreview = dynamic(() => import("./previewers/OfficePdfPreview"));
const OfficeTextPreview = dynamic(
  () => import("./previewers/OfficeTextPreview"),
);
const FallbackPreview = dynamic(() => import("./previewers/FallbackPreview"));

function previewDelay(): number {
  return window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ? 0 : 220;
}

interface FilePreviewDrawerProps {
  open: boolean;
  source: FilePreviewSource | null;
  onClose: () => void;
}

function subscribeIdentity(listener: () => void) {
  window.addEventListener(RECOVERY_PRINCIPAL_CHANGED, listener);
  return () => window.removeEventListener(RECOVERY_PRINCIPAL_CHANGED, listener);
}

export default function FilePreviewDrawer(props: FilePreviewDrawerProps) {
  const epoch = useSyncExternalStore(subscribeIdentity, recoveryPrincipalEpoch, () => 0);
  const [ownership, setOwnership] = useState<{ epoch: number; blockedSource: FilePreviewSource | null }>({
    epoch, blockedSource: null,
  });
  if (ownership.epoch !== epoch) {
    // A retained drawer prop still belongs to the preceding login lifetime.
    setOwnership({ epoch, blockedSource: props.source });
    return null;
  }
  const allowed = Boolean(recoveryPrincipal() && props.source !== ownership.blockedSource);
  return <FilePreviewDrawerBody key={epoch} {...props} open={props.open && allowed} source={allowed ? props.source : null} />;
}

/**
 * Right-side slide-in drawer that previews a chat attachment.
 *
 * Design notes
 * ────────────
 * • No backdrop. The drawer sits alongside the chat so the user can still
 *   read messages or send replies — closer to Claude desktop's "side panel"
 *   than a modal dialog.
 * • CSS handles the reveal. Keep the displayed source through the exit so
 *   the contents leave with the panel.
 * • Renderers are lazy so opening a small image doesn't drag in markdown /
 *   syntax-highlight chunks.
 */
function FilePreviewDrawerBody({
  open,
  source,
  onClose,
}: FilePreviewDrawerProps) {
  useCloseOnNavigation(Boolean(source), onClose);
  const { t } = useTranslation();
  const router = useRouter();

  // Latch the most recently shown source so the body keeps rendering during
  // the slide-out transition.
  const [renderedSource, setRenderedSource] =
    useState<FilePreviewSource | null>(null);
  // Defer expensive markdown and syntax highlighting until after entry.
  const [bodyMounted, setBodyMounted] = useState(false);
  const closeBtnRef = useRef<HTMLButtonElement>(null);

  // Show the source's title immediately and defer its renderer on a swap.
  if (open && source && source !== renderedSource) {
    setRenderedSource(source);
    setBodyMounted(false);
  }

  // After close, defer the body unmount until the slide-out animation has
  // had time to play. The cleanup cancels the pending unmount if the user
  // re-opens before it fires.
  useEffect(() => {
    if (!open && renderedSource) {
      const timer = setTimeout(() => setRenderedSource(null), previewDelay());
      return () => clearTimeout(timer);
    }
  }, [open, renderedSource]);

  // After the slide-in completes, mount the heavy body. Done in an effect
  // so the timer is scoped to the open lifecycle (cleanup cancels it if
  // the user closes before it fires).
  useEffect(() => {
    if (open && renderedSource && !bodyMounted) {
      const timer = setTimeout(() => setBodyMounted(true), previewDelay());
      return () => clearTimeout(timer);
    }
  }, [open, renderedSource, bodyMounted]);

  const visible = open;

  useEffect(() => {
    if (!visible) return;
    const invoker = document.activeElement;
    const closeButton = closeBtnRef.current;
    closeButton?.focus({ preventScroll: true });
    return () => {
      if (invoker instanceof HTMLElement && invoker.isConnected &&
          (document.activeElement === closeButton || document.activeElement === document.body)) {
        invoker.focus({ preventScroll: true });
      }
    };
  }, [visible]);

  // ESC closes (only while visible — listening on document is fine since the
  // drawer is global).
  useEffect(() => {
    if (!visible) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented) {
        e.preventDefault();
        e.stopPropagation();
        onClose();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [visible, onClose]);

  const previewUrl = renderedSource
    ? resolveSourceUrl(renderedSource, apiUrl)
    : null;
  const downloadUrl = previewUrl;
  const previewKind = renderedSource ? previewKindFor(renderedSource) : null;

  const [copied, setCopied] = useState(false);
  const [openingInReader, setOpeningInReader] = useState(false);
  const [readerError, setReaderError] = useState("");
  const readerRequest = useRef<AbortController | null>(null);
  useEffect(() => () => readerRequest.current?.abort(), []);
  const handleCopy = useCallback(async () => {
    if (!downloadUrl) return;
    try {
      await copyText(downloadUrl);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      notify(t("The clipboard is not available in this browser."), { tone: "error" });
    }
  }, [downloadUrl, t]);

  const canOpenInReading = renderedSource
    ? /\.(pdf|epub|ppt|pptx|doc|docx|txt|md|markdown|html?|mp3|wav|m4a|aac|ogg|mp4|mov|m4v|webm|mkv)$/i.test(
        renderedSource.filename,
      )
    : false;

  const handleOpenInReading = useCallback(async () => {
    if (!renderedSource || !previewUrl || readerRequest.current) return;
    const boundary = captureClientBoundary();
    const expectedUserId = boundary.principal === "single-user" ? "local-admin"
      : boundary.principal?.startsWith("user:") ? boundary.principal.slice("user:".length) : "";
    if (!expectedUserId) return;
    const controller = new AbortController();
    readerRequest.current = controller;
    const cancel = () => controller.abort();
    const isCurrent = () => !controller.signal.aborted && boundary.isCurrent();
    window.addEventListener(RECOVERY_PRINCIPAL_CHANGED, cancel);
    setOpeningInReader(true);
    setReaderError("");
    try {
      const response =
        previewUrl.startsWith("data:") || previewUrl.startsWith("blob:")
          ? await fetch(previewUrl, { signal: controller.signal })
          : await apiFetch(previewUrl, { cache: "no-store", signal: controller.signal });
      if (!isCurrent()) return;
      if (!response.ok)
        throw new Error(t("The attachment could not be downloaded."));
      const blob = await response.blob();
      if (!isCurrent()) return;
      const file = new File([blob], renderedSource.filename, {
        type: renderedSource.mimeType || blob.type,
      });
      const material = await uploadMaterial(file, { expectedUserId });
      if (!isCurrent()) return;
      const workspace = await createReadingWorkspace({
        title:
          material.title || renderedSource.filename.replace(/\.[^.]+$/, ""),
        material_ids: [material.material_id],
      }, boundary.workspace, { expectedUserId });
      if (!isCurrent()) return;
      onClose();
      router.push(readingCollectionRoute(workspace.workspace_id, boundary.workspace));
    } catch (caught) {
      if (!isCurrent()) return;
      setReaderError(
        caught instanceof Error
          ? caught.message
          : t("The attachment could not be opened in Immersive Reading."),
      );
    } finally {
      window.removeEventListener(RECOVERY_PRINCIPAL_CHANGED, cancel);
      if (readerRequest.current === controller) readerRequest.current = null;
      if (!controller.signal.aborted) setOpeningInReader(false);
    }
  }, [onClose, previewUrl, renderedSource, router, t]);

  const filename = renderedSource?.filename || t("Attachment");
  const spec = docIconFor(filename);
  const HeaderIcon = spec.Icon;
  const sizeLabel = renderedSource?.size
    ? formatBytes(renderedSource.size)
    : "";

  return (
    <div
      role="dialog"
      data-open={visible}
      aria-hidden={!visible || undefined}
      inert={!visible}
      aria-label={t("File preview: {{name}}", { name: filename })}
      className="dt-attachment-preview fixed right-0 top-0 z-[30] flex h-dvh w-full flex-col border-l border-[var(--border)] bg-[var(--card)] shadow-2xl md:w-[min(560px,92vw)]"
    >
      {renderedSource && (
        <>
          {/* Header */}
          <div className="flex items-center gap-2 border-b border-[var(--border)] bg-[var(--card)] px-4 py-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md bg-[var(--muted)]/60">
              <HeaderIcon size={18} strokeWidth={1.5} className={spec.tint} />
            </div>
            <div className="min-w-0 flex-1">
              <div className="truncate text-[13px] font-medium text-[var(--foreground)]">
                {filename}
              </div>
              <div className="truncate text-[10px] uppercase tracking-wide text-[var(--muted-foreground)]">
                {sizeLabel ? `${spec.label} · ${sizeLabel}` : spec.label}
              </div>
            </div>

            {canOpenInReading && downloadUrl && (
              <Tooltip label={t("Open in Immersive Reading")} side="bottom">
                <button
                  type="button"
                  onClick={() => void handleOpenInReading()}
                  disabled={openingInReader}
                  aria-label={t("Open in Immersive Reading")}
                  className="mr-1 inline-flex h-8 items-center gap-1.5 rounded-lg bg-[var(--primary)]/10 px-2.5 text-[10px] font-semibold text-[var(--primary)] transition hover:bg-[var(--primary)]/15 disabled:opacity-50"
                >
                  {openingInReader ? (
                    <Loader2 size={12} className="animate-spin" />
                  ) : (
                    <BookOpenText size={12} />
                  )}
                  <span className="hidden sm:inline">{t("Open in Reading")}</span>
                </button>
              </Tooltip>
            )}

            {downloadUrl && (
              <Tooltip label={t("Download")} side="bottom">
                <a
                  href={downloadUrl}
                  download={filename}
                  aria-label={t("Download")}
                  className="flex h-8 w-8 items-center justify-center rounded-lg text-[var(--muted-foreground)] transition-colors hover:bg-[var(--muted)] hover:text-[var(--foreground)]"
                >
                  <Download size={14} strokeWidth={1.7} />
                </a>
              </Tooltip>
            )}
            {downloadUrl && (
              <Tooltip label={t("Copy link")} side="bottom">
                <button
                  type="button"
                  onClick={handleCopy}
                  aria-label={t("Copy link")}
                  className="flex h-8 w-8 items-center justify-center rounded-lg text-[var(--muted-foreground)] transition-colors hover:bg-[var(--muted)] hover:text-[var(--foreground)]"
                >
                  {copied ? (
                    <Check
                      size={14}
                      strokeWidth={1.7}
                      className="text-emerald-500"
                    />
                  ) : (
                    <Copy size={14} strokeWidth={1.7} />
                  )}
                </button>
              </Tooltip>
            )}
            <Tooltip label={t("Close")} side="bottom">
              <button
                ref={closeBtnRef}
                type="button"
                onClick={onClose}
                aria-label={t("Close")}
                className="flex h-8 w-8 items-center justify-center rounded-lg text-[var(--muted-foreground)] transition-colors hover:bg-[var(--muted)] hover:text-[var(--foreground)]"
              >
                <X size={15} strokeWidth={1.8} />
              </button>
            </Tooltip>
          </div>

          {readerError && (
            <div className="border-b border-[var(--destructive)]/20 bg-[var(--destructive)]/[0.06] px-4 py-2 text-[10.5px] text-[var(--destructive)]">
              {readerError}
            </div>
          )}

          {/* Body — mounted only after the slide-in animation is done so its
              (potentially expensive) markdown / syntax-highlight render can't
              steal main-thread frames from the chat squeeze. */}
          <div className="relative flex-1 overflow-hidden">
            {bodyMounted && (
              <PreviewBody
                source={renderedSource}
                previewUrl={previewUrl}
                kind={previewKind}
              />
            )}
          </div>
        </>
      )}
    </div>
  );
}

// Memoised so the close-time re-render of the outer drawer does NOT reconcile
// the heavy markdown / syntax-highlight tree underneath (which can take
// 10–50 ms with math + code blocks and was the visible "stutter" before the
// slide-out started). With stable source/previewUrl/kind props, memo bails
// the entire body subtree.
const PreviewBody = memo(function PreviewBody({
  source,
  previewUrl,
  kind,
}: {
  source: FilePreviewSource;
  previewUrl: string | null;
  kind: ReturnType<typeof previewKindFor> | null;
}) {
  const filename = source.filename;
  const rawExtractedTextUrl = source.extractedTextUrl;
  let extractedTextUrl: string | null = null;
  if (rawExtractedTextUrl) {
    extractedTextUrl =
      rawExtractedTextUrl.startsWith("http") ||
      rawExtractedTextUrl.startsWith("blob:")
        ? rawExtractedTextUrl
        : apiUrl(rawExtractedTextUrl);
  }

  // Office docs lean on extracted_text and degrade gracefully via the
  // OfficeTextPreview, even when previewUrl is missing (legacy messages).
  if (kind === "office-text") {
    const fallback = (
      <OfficeTextPreview
        filename={filename}
        extractedText={source.extractedText}
        extractedTextUrl={extractedTextUrl}
        url={previewUrl}
      />
    );
    if (previewUrl) {
      return <OfficePdfPreview url={previewUrl} filename={filename} fallback={fallback} />;
    }
    return fallback;
  }

  // Everything else needs a fetchable URL. Without one we fall back.
  if (!previewUrl) {
    return <FallbackPreview filename={filename} url={null} reason="legacy" />;
  }

  switch (kind) {
    case "pdf":
      return <PdfPreview url={previewUrl} filename={filename} />;
    case "docx":
      return (
        <OfficePdfPreview
          url={previewUrl}
          filename={filename}
          fallback={<DocxPreview url={previewUrl} />}
        />
      );
    case "xlsx":
      return (
        <OfficePdfPreview
          url={previewUrl}
          filename={filename}
          fallback={<XlsxPreview url={previewUrl} />}
        />
      );
    case "image":
      return <ImagePreview url={previewUrl} filename={filename} />;
    case "video":
      return <VideoPreview url={previewUrl} filename={filename} />;
    case "svg":
      return <SvgPreview url={previewUrl} filename={filename} />;
    case "markdown":
      return (
        <div className="h-full overflow-y-auto">
          <MarkdownPreview url={previewUrl} />
        </div>
      );
    case "code":
    case "text":
      return (
        <div className="h-full overflow-y-auto">
          <TextPreview url={previewUrl} filename={filename} />
        </div>
      );
    case "fallback":
    default:
      return <FallbackPreview filename={filename} url={previewUrl} />;
  }
});

PreviewBody.displayName = "PreviewBody";

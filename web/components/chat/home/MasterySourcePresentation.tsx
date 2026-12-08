// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { useTranslation } from "react-i18next";
import { useEffect, useRef, useState } from "react";
import type { StreamEvent } from "@/features/chat/model/protocol";
import { apiFetch, apiUrl } from "@/lib/api";
import { locateSelectedQuote, selectedSourceReference, type SelectedSourceReference } from "@/lib/selected-source-reference";
import ImagePreview from "@/components/chat/preview/previewers/ImagePreview";
import { useBinarySource } from "@/components/chat/preview/previewers/useBinarySource";

type Page = { title: string; preview_url: string };

function presentedPages(events: StreamEvent[]): Page[] {
  const pages = new Map<string, Page>();
  for (const event of events) {
    if (event.type !== "sources" || !["chat", "mastery_path"].includes(event.source)) continue;
    const sources = event.metadata.sources;
    if (!Array.isArray(sources)) continue;
    for (const source of sources) {
      if (!source || typeof source !== "object") continue;
      if (source.presentation !== "teaching" && source.presentation !== "reveal") continue;
      const { title, preview_url } = source;
      // Authenticated requests must stay on the exact native source-page route.
      if (typeof title !== "string" || typeof preview_url !== "string" ||
          !/^\/api\/knowledge-bases\/[A-Za-z0-9_%.-]+\/source-page\?/.test(preview_url)) continue;
      const parsed = new URL(preview_url, "https://source.invalid");
      if (parsed.pathname !== preview_url.split("?")[0]) continue;
      pages.set(preview_url, { title, preview_url });
    }
  }
  return [...pages.values()].slice(0, 12);
}

function SourcePage({ page }: { page: Page }) {
  const { t } = useTranslation();
  const state = useBinarySource(apiUrl(page.preview_url), "image/png");
  const url = state.kind === "ready" ? state.objectUrl : null;
  return <figure className="my-3 rounded-lg border border-[var(--border)] p-2">
    <figcaption className="mb-2 break-words text-xs text-[var(--muted-foreground)]">{page.title}</figcaption>
    {url ? <div className="h-96 w-full"><ImagePreview url={url} filename={page.title} /></div>
      : <p role="status" className="text-sm">{state.kind === "error" ? t("Failed to load image.") : t("Loading...")}</p>}
  </figure>;
}

function selectedReceipts(events: StreamEvent[]) {
  const receipts = new Map<string, SelectedSourceReference>();
  for (const event of events) {
    if (event.type !== "sources" || !["chat", "mastery_path"].includes(event.source)) continue;
    if (!Array.isArray(event.metadata.sources)) continue;
    for (const value of event.metadata.sources) {
      const source = selectedSourceReference(value);
      if (source) receipts.set(source.key, source);
    }
  }
  return [...receipts.values()].slice(0, 12);
}

function SelectedOriginal({ source }: { source: SelectedSourceReference }) {
  const { t } = useTranslation();
  const [state, setState] = useState<"idle" | "loading" | "ready" | "changed" | "error" | "mismatch">("idle");
  const [text, setText] = useState("");
  const [pdfUrl, setPdfUrl] = useState("");
  const request = useRef<AbortController | null>(null);
  const objectUrl = useRef("");
  const quoteRef = useRef<HTMLElement>(null);
  useEffect(() => () => {
    request.current?.abort();
    if (objectUrl.current) URL.revokeObjectURL(objectUrl.current);
  }, []);
  useEffect(() => {
    if (state === "ready" && source.page === null) quoteRef.current?.scrollIntoView?.({ block: "nearest" });
  }, [state, source.page]);
  const readOriginal = async () => {
    if (state === "loading") return;
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setState("loading");
    try {
      const response = await apiFetch(source.url, { signal: controller.signal });
      if (controller.signal.aborted) return;
      if (!response.ok) {
        setState(response.status === 409 ? "changed" : "error");
        return;
      }
      const bytes = await response.arrayBuffer();
      if (controller.signal.aborted) return;
      if (source.page !== null) {
        if (objectUrl.current) URL.revokeObjectURL(objectUrl.current);
        objectUrl.current = URL.createObjectURL(new Blob([bytes], { type: "application/pdf" }));
        setPdfUrl(`${objectUrl.current}#page=${source.page}`);
      } else {
        const original = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes);
        if (!locateSelectedQuote(original, source)) {
          setState("mismatch");
          return;
        }
        setText(original);
      }
      setState("ready");
    } catch {
      if (!controller.signal.aborted) setState("error");
    }
  };
  const passage = state === "ready" && source.page === null ? locateSelectedQuote(text, source) : null;
  const location = source.page !== null ? `${t("Page")} ${source.page}`
    : t("Source lines {{start}}–{{end}}", { start: source.lineStart, end: source.lineEnd });
  const error = state === "changed" ? t("This source has changed. Prepare the lesson again.")
    : state === "mismatch" ? t("The saved quotation no longer matches this text.")
      : state === "error" ? t("Original source is unavailable.") : "";
  return <figure className="my-3 min-w-0 rounded-xl border border-[var(--border)] bg-[var(--card)] p-3 sm:p-4">
    <figcaption className="flex flex-wrap items-baseline justify-between gap-2 text-[13px]">
      <span className="min-w-0 break-all font-medium">{source.filename}</span>
      <span className="text-[var(--muted-foreground)]">{location}</span>
    </figcaption>
    <blockquote className="mt-3 whitespace-pre-wrap break-words border-l-2 border-[var(--primary)] pl-3 text-[13px] leading-6">{source.quote}</blockquote>
    <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2 text-xs text-[var(--muted-foreground)]">
      <span>{t("Characters {{start}}–{{end}}", { start: source.charStart, end: source.charEnd })}</span>
      <span title={source.digest}>{t("Original version")} <code>{source.digest.slice(0, 12)}</code></span>
      <button type="button" onClick={() => { void readOriginal(); }} disabled={state === "loading"}
        className="ml-auto inline-flex min-h-11 items-center rounded-lg px-3 text-[var(--primary)] hover:bg-[var(--muted)] disabled:opacity-50">
        {state === "loading" ? t("Loading...") : t("Read cited original")}
      </button>
    </div>
    {error && <p role="status" className="mt-2 text-[13px] text-[var(--destructive)]">{error}</p>}
    {state === "ready" && source.page !== null && <a href={pdfUrl} target="_blank" rel="noreferrer"
      className="mt-2 inline-flex min-h-11 items-center text-[13px] text-[var(--primary)] underline">{t("Open original PDF")} · {location}</a>}
    {passage && <pre aria-label={t("Original source evidence")} className="mt-3 max-h-80 overflow-auto overscroll-contain whitespace-pre-wrap break-words rounded-lg bg-[var(--secondary)] p-3 text-[13px] leading-6">
      {passage.before}<mark ref={quoteRef} className="bg-[var(--accent)] text-[var(--foreground)] ring-1 ring-[var(--primary)]">{passage.exact}</mark>{passage.after}
    </pre>}
  </figure>;
}

/** Render publication receipts; publication does not prove that a learner viewed a page. */
export function MasterySourcePresentation({ events, blocked = false }: { events: StreamEvent[]; blocked?: boolean }) {
  const { t } = useTranslation();
  // Unmount readers so a pending question aborts requests and revokes PDF
  // blobs, rather than hiding links whose old content remains accessible.
  if (blocked) return <p role="status" className="my-3 rounded-lg bg-[var(--secondary)] px-3 py-2 text-[12px] leading-5 text-[var(--muted-foreground)]">{t("Please submit this answer or end the current practice before checking the original source.")}</p>;
  return <>{presentedPages(events).map(page => <SourcePage key={page.preview_url} page={page} />)}
    {selectedReceipts(events).map(source => <SelectedOriginal key={source.key} source={source} />)}</>;
}

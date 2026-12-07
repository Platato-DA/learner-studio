"use client";

import { useSyncExternalStore } from "react";
import { useTranslation } from "react-i18next";
import { contentMediaSource } from "@/lib/content-media";

const subscribe = () => () => {};
const browserOrigin = () => window.location.origin;
const unresolvedOrigin = () => undefined;

export function ContentImage({
  src,
  alt,
  className,
  sourceLine,
  openLocal,
  openLabel,
}: {
  src?: string;
  alt: string;
  className?: string;
  sourceLine?: number;
  openLocal?: () => void;
  openLabel?: string;
}) {
  const { t } = useTranslation();
  const origin = useSyncExternalStore(subscribe, browserOrigin, unresolvedOrigin);
  const source = contentMediaSource(src, origin);
  if (!source) return alt || null;
  if (source.kind === "remote") {
    return (
      <a
        href={source.url}
        target="_blank"
        rel="noopener noreferrer"
        data-source-line={sourceLine}
        className="inline-flex max-w-full flex-wrap items-baseline gap-x-2 rounded-md border border-[var(--border)] px-2 py-1 text-sm text-[var(--primary)] underline underline-offset-2 focus-visible:outline focus-visible:outline-2"
      >
        {t("Open external image")}
        {alt && <> <span className="break-all text-[var(--muted-foreground)]">{alt}</span></>}
      </a>
    );
  }
  const image = (
    // eslint-disable-next-line @next/next/no-img-element
    <img src={source.url} alt={alt} loading="lazy" className={className} data-source-line={sourceLine} />
  );
  if (!openLocal) return image;
  return (
    <button
      type="button"
      onClick={openLocal}
      className="inline-block max-w-full cursor-zoom-in text-left"
      aria-label={openLabel || alt}
    >
      {image}
    </button>
  );
}

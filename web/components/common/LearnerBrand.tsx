import { PRODUCT_NAME } from "@/lib/product-brand";

interface BrandMarkProps {
  className?: string;
  decorative?: boolean;
}

export function BrandMark({
  className = "h-8 w-8",
  decorative = false,
}: BrandMarkProps) {
  return (
    <svg
      viewBox="0 0 40 40"
      fill="none"
      className={className}
      role={decorative ? undefined : "img"}
      aria-label={decorative ? undefined : PRODUCT_NAME}
      aria-hidden={decorative ? true : undefined}
      focusable="false"
    >
      <rect x="2" y="2" width="36" height="36" rx="10" fill="currentColor" />
      <path d="M10 12h8v17l-8-3V12Zm12 0h8v14l-8 3V12Z" fill="var(--background, #fafaf8)" />
    </svg>
  );
}

interface BrandProps {
  className?: string;
  markClassName?: string;
  wordmarkClassName?: string;
  showMark?: boolean;
}

export function Brand({
  className = "",
  markClassName = "h-7 w-7 shrink-0",
  wordmarkClassName = "text-[17px] font-semibold tracking-[-0.035em]",
  showMark = true,
}: BrandProps) {
  return (
    <span className={`inline-flex items-center gap-2 whitespace-nowrap font-sans ${className}`}>
      {showMark ? <BrandMark className={markClassName} decorative /> : null}
      <span className={wordmarkClassName}>{PRODUCT_NAME}</span>
    </span>
  );
}

import type { ButtonHTMLAttributes, HTMLAttributes, ReactNode } from "react";

import { cn } from "@/shared/ui/styles";

type StudioHeadingProps = {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  className?: string;
};

export function StudioHero({
  kicker,
  title,
  description,
  actions,
  children,
  className,
}: StudioHeadingProps & { kicker?: ReactNode; children?: ReactNode }) {
  return (
    <header className={cn("studio-hero", className)}>
      <div className="studio-heading-row">
        <div className="min-w-0">
          {kicker ? <p className="studio-kicker">{kicker}</p> : null}
          <h1 className="studio-hero-title">{title}</h1>
          {description ? <div className="studio-hero-description">{description}</div> : null}
        </div>
        {actions ? <div className="studio-heading-actions">{actions}</div> : null}
      </div>
      {children ? <div className="studio-hero-body">{children}</div> : null}
    </header>
  );
}

export function StudioSectionHeading({
  title,
  description,
  actions,
  className,
}: StudioHeadingProps) {
  return (
    <header className={cn("studio-heading-row", className)}>
      <div className="min-w-0">
        <h2 className="studio-section-title">{title}</h2>
        {description ? <div className="studio-section-description">{description}</div> : null}
      </div>
      {actions ? <div className="studio-heading-actions">{actions}</div> : null}
    </header>
  );
}

export function StudioCard({
  as: Element = "section",
  className,
  ...props
}: HTMLAttributes<HTMLElement> & { as?: "section" | "article" | "div" }) {
  return <Element {...props} className={cn("studio-card", className)} />;
}

export function StudioPill({
  active = false,
  className,
  type = "button",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { active?: boolean }) {
  return (
    <button
      type={type}
      {...props}
      data-active={active ? "true" : undefined}
      className={cn("studio-pill", className)}
    />
  );
}

export type StudioEvidenceLevel =
  | "source"
  | "supplement"
  | "generated"
  | "unverified"
  | "seen"
  | "hinted"
  | "independent"
  | "durable"
  | "review";

/** The caller supplies the translated label that matches the actual evidence. */
export function StudioEvidenceBadge({
  level,
  children,
}: {
  level: StudioEvidenceLevel;
  children: ReactNode;
}) {
  return (
    <span className="studio-evidence" data-level={level}>
      {children}
    </span>
  );
}

export function StudioLearningCard({
  title,
  badge,
  actions,
  children,
  className,
}: {
  title: ReactNode;
  badge?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <StudioCard as="article" className={cn("studio-learning-card", className)}>
      <div className="studio-heading-row">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <h3 className="studio-learning-title">{title}</h3>
          {badge}
        </div>
        {actions ? <div className="studio-heading-actions">{actions}</div> : null}
      </div>
      <div className="studio-learning-body">{children}</div>
    </StudioCard>
  );
}

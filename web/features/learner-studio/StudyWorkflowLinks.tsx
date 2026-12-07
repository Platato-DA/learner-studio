"use client";

import Link from "next/link";
import { studioHref, STUDIO_WORKFLOW_LINKS } from "@/components/layout/studio-navigation";
import { activeWorkspaceId } from "@/lib/workspace-scope";
import { useSpaceCopy } from "./space-copy";

export function StudyWorkflowLinks({ active, workspace = activeWorkspaceId() }: {
  active: "plan" | "review" | "methods";
  workspace?: string;
}) {
  const { copy } = useSpaceCopy();
  const names = {
    plan: copy("计划", "Plan"),
    review: copy("复盘", "Review"),
    methods: copy("学法", "Study methods"),
  };

  return (
    <nav aria-label={copy("计划与复盘", "Plan and review")} className="flex flex-wrap gap-2">
      {STUDIO_WORKFLOW_LINKS.map(link => (
        <Link key={link.id} href={studioHref(link.href, workspace)} className="studio-pill" aria-current={active === link.id ? "page" : undefined}>
          {names[link.id]}
        </Link>
      ))}
    </nav>
  );
}

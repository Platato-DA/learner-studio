import { scopedUrl } from "@/lib/workspace-scope";

export const STUDIO_WORKFLOW_LINKS = [
  { id: "plan", href: "/studio/plan", label: "studio.nav.plan" },
  { id: "review", href: "/studio/review", label: "studio.nav.review" },
  { id: "methods", href: "/studio/methods", label: "studio.nav.methods" },
] as const;

export type StudioNavOwner = "today" | "courses" | "tasks" | "more";

export const STUDIO_NAV_LINKS = [
  { id: "today", href: "/studio", label: "Today’s learning" },
  { id: "courses", href: "/courses", label: "Courses" },
  { id: "tasks", href: "/tasks", label: "Tasks" },
] as const satisfies readonly { id: StudioNavOwner; href: string; label: string }[];

export interface StudioRouteOwnerRule {
  prefix: string;
  /** ``null`` is an explicit terminal decision: this section has no top tab. */
  owner: StudioNavOwner | null;
}

/**
 * Route-prefix ownership for the primary navigation.
 *
 * Every core route appears at most once. Matching uses the longest prefix, so
 * an unlisted child inherits the nearest listed parent; an explicit ``null``
 * parent means that section intentionally leaves all three top tabs inactive.
 * The only first-level owners are Today, Courses and Tasks.
 */
export const STUDIO_ROUTE_OWNER_TABLE: readonly StudioRouteOwnerRule[] = [
  { prefix: "/studio", owner: "today" },
  { prefix: "/studio/plan", owner: "more" },
  { prefix: "/studio/review", owner: "more" },
  { prefix: "/studio/methods", owner: "more" },
  { prefix: "/studio/setup", owner: "today" },
  { prefix: "/learning/today", owner: "today" },

  { prefix: "/courses", owner: "courses" },
  { prefix: "/study-desk", owner: "courses" },
  { prefix: "/studio/study", owner: "courses" },

  { prefix: "/tasks", owner: "tasks" },
  { prefix: "/kanban", owner: "tasks" },
  { prefix: "/learning/practice", owner: "tasks" },

  { prefix: "/learning", owner: "more" },
  { prefix: "/knowledge-bases", owner: "more" },
  { prefix: "/space", owner: "more" },
  { prefix: "/co-writer", owner: "more" },
  { prefix: "/chat", owner: "today" },
  { prefix: "/notebooks", owner: "more" },
  { prefix: "/memory", owner: "more" },
  { prefix: "/agents", owner: "more" },
  { prefix: "/partners", owner: "more" },
  { prefix: "/settings", owner: null },
];

const OWNER_RULES_BY_SPECIFICITY = [...STUDIO_ROUTE_OWNER_TABLE].sort(
  (left, right) => right.prefix.length - left.prefix.length,
);

export function inSection(path: string, section: string): boolean {
  return path === section || path.startsWith(section + "/");
}

function pathnameOnly(path: string): string {
  const pathname = path.split(/[?#]/, 1)[0] || "/";
  return pathname.length > 1 ? pathname.replace(/\/+$/, "") : pathname;
}

export function studioRouteOwner(path: string): StudioNavOwner | null {
  const pathname = pathnameOnly(path);
  return OWNER_RULES_BY_SPECIFICITY.find(({ prefix }) => inSection(pathname, prefix))?.owner ?? null;
}

export function studioActiveTab(path: string): StudioNavOwner | null {
  return studioRouteOwner(path);
}

export function isStudioTabActive(
  id: StudioNavOwner,
  current: ReturnType<typeof studioActiveTab>,
) {
  return current === id;
}

export function studioHref(path: string, workspace: string): string {
  return workspace ? scopedUrl(path, workspace) : path;
}

export function studioWorkspace(query: Pick<URLSearchParams, "get">): string {
  return query.get("dt_workspace") ?? query.get("workspace") ?? query.get("from_tasks") ?? "";
}

/**
 * N12 navigation acceptance contract.
 *
 * The route set follows the Wave 4 information architecture implemented by the
 * navigation lane: Today/Courses/Tasks own the primary shell tabs, while the
 * learning-library and utility surfaces are represented by the static studio
 * drawer. Retired compatibility routes (`/study-desk`, `/learning/journal`) are
 * deliberately absent here and are covered by redirect assertions instead.
 */
export const N12_CORE_ROUTES = [
  { path: "/studio", nav: "primary" },
  { path: "/studio/plan", nav: "primary" },
  { path: "/studio/review", nav: "primary" },
  { path: "/studio/methods", nav: "primary" },
  { path: "/studio/study", nav: "primary" },
  { path: "/learning/today", nav: "primary" },
  { path: "/tasks", nav: "primary" },
  { path: "/tasks/task_n12", nav: "primary" },
  { path: "/kanban", nav: "primary" },
  { path: "/learning/practice", nav: "primary" },
  { path: "/courses", nav: "primary" },
  { path: "/courses/course_n12", nav: "primary" },
  { path: "/learning", nav: "drawer" },
  { path: "/learning/reading", nav: "drawer" },
  { path: "/learning/reading/reading_n12", nav: "drawer" },
  { path: "/knowledge-bases", nav: "drawer" },
  { path: "/knowledge-bases/kb_n12", nav: "drawer" },
  { path: "/space", nav: "drawer" },
  { path: "/space/chat-history", nav: "drawer" },
  { path: "/settings", nav: "settings" },
] as const;

export const N12_DRAWER_STATIC_LINK_LIMIT = 40;

export const N12_DRAWER_STATIC_ENTRIES = [
  ["plan-review", "/studio/plan"],
  ["personalized-learning", "/learning"],
  ["knowledge-hub", "/knowledge-bases"],
  ["learning-records", "/space/chat-history"],
  ["extensions", "/space"],
  ["settings", "/settings"],
  ["help", "/settings/about"],
] as const;

export const N12_RETIRED_REDIRECTS = [
  {
    from: "/study-desk",
    pathPattern: /\/courses(?:\?|$)/,
  },
  {
    from: "/study-desk/course%3Acourse_n12?dt_workspace=study&x=1",
    pathPattern: /\/courses\/course_n12\?.*dt_workspace=study.*x=1|\/courses\/course_n12\?.*x=1.*dt_workspace=study/,
  },
  {
    from: "/learning/journal",
    pathPattern: /\/space\/journal(?:\?|$)/,
  },
  {
    from: "/learning/mastery",
    pathPattern: /\/studio\/plan(?:\?|$)/,
  },
  {
    from: "/learning/books",
    pathPattern: /\/courses(?:\?|$)/,
  },
  {
    from: "/co-writer",
    pathPattern: /\/chat(?:\?|$)/,
  },
  {
    from: "/co-writer/doc_n12",
    pathPattern: /\/chat(?:\?|$)/,
  },
] as const;

// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { LEARNING_HUB, PRACTICE_HOME } from '@/lib/learning-routes'
import {
  BookOpen,
  CalendarDays,
  CircleHelp,
  GraduationCap,
  History,
  MessageSquarePlus,
  Library,
  LayoutGrid,
  ListTodo,
  RotateCcw,
  Settings,
  type LucideIcon,
} from 'lucide-react'

import type { Capability } from '@/lib/capability-routes'

export interface NavEntry {
  href: string
  label: string
  icon: LucideIcon
  tooltipKey?: string
  defaultCollapsed?: boolean
  /** Model capability this feature needs; locked when the user lacks it. */
  requires?: Capability
  /**
   * Learning-account surfaces that may see this entry. Absent means the
   * entry is hidden whenever a learning policy is in effect (#1222).
   */
  surfaces?: readonly string[]
}

/**
 * The workspace features, in the order they ship in.
 *
 * This is the *default* arrangement, not the rendered one — a learner can
 * reorder these and fold the ones they don't use into "More"
 * (``lib/sidebar-layout.ts``). Adding an entry here places it for everyone,
 * including people who have already arranged their sidebar: it arrives next to
 * the neighbour it follows below rather than at the bottom of their list.
 */
export const PRIMARY_NAV: NavEntry[] = [
  { href: '/studio', label: 'Today’s learning', icon: CalendarDays },
  { href: '/courses', label: 'Courses', icon: BookOpen },
  { href: '/tasks', label: 'Tasks', icon: ListTodo },
  {
    href: '/chat',
    label: 'New chat',
    icon: MessageSquarePlus,
    tooltipKey: 'Home tooltip',
    requires: 'llm',
    surfaces: ['chat'],
    defaultCollapsed: true,
  },
  { href: '/knowledge-bases', label: 'Knowledge Bases', icon: Library, defaultCollapsed: true },
  {
    href: LEARNING_HUB,
    label: 'Personalized Learning',
    icon: GraduationCap,
    tooltipKey: 'One tutor, your own way to learn.',
    surfaces: ['reading', 'chat', 'books'],
    defaultCollapsed: true,
  },
  { href: '/notebooks', label: 'Notebooks', icon: BookOpen, defaultCollapsed: true },
  { href: PRACTICE_HOME, label: 'Practice', icon: RotateCcw, defaultCollapsed: true },
  { href: '/space/chat-history', label: 'Chat History', icon: History, surfaces: ['chat'], defaultCollapsed: true },
  { href: '/space', label: 'Extensions', icon: LayoutGrid, tooltipKey: 'Space tooltip', defaultCollapsed: true },
  {
    href: '/kanban',
    label: 'Task Board',
    icon: ListTodo,
    tooltipKey: 'kanban.intro',
    surfaces: ['chat'],
    defaultCollapsed: true,
  },
]

export const SECONDARY_NAV: NavEntry[] = [{ href: '/settings', label: 'Settings', icon: Settings }]

export interface StudioDrawerNavEntry {
  id: string
  href: string
  icon: LucideIcon
  label: { zh: string; en: string }
}

/**
 * The static destinations in the shell drawer. This is their only data
 * source: the drawer renders this list directly, while session rows remain a
 * separate dynamic list rather than navigation entries.
 */
export const STUDIO_DRAWER_NAV_ENTRIES: readonly StudioDrawerNavEntry[] = [
  { id: 'plan-review', href: '/studio/plan', icon: CalendarDays, label: { zh: '计划与复盘', en: 'Plan & review' } },
  { id: 'personalized-learning', href: '/learning', icon: GraduationCap, label: { zh: '个性化学习', en: 'Personalized learning' } },
  { id: 'knowledge-hub', href: '/knowledge-bases', icon: Library, label: { zh: '知识中心', en: 'Knowledge hub' } },
  { id: 'learning-records', href: '/space/chat-history', icon: History, label: { zh: '学习记录', en: 'Learning records' } },
  { id: 'extensions', href: '/space', icon: LayoutGrid, label: { zh: '扩展', en: 'Extensions' } },
  { id: 'settings', href: '/settings', icon: Settings, label: { zh: '设置', en: 'Settings' } },
  { id: 'help', href: '/settings/about', icon: CircleHelp, label: { zh: '帮助', en: 'Help' } },
]

const DRAWER_ENTRIES_BY_SPECIFICITY = [...STUDIO_DRAWER_NAV_ENTRIES].sort(
  (left, right) => right.href.length - left.href.length
)

/** Longest-prefix drawer highlighting keeps `/settings/about` on Help, not Settings. */
export function activeStudioDrawerEntry(pathname: string): string | null {
  const path = (pathname.split(/[?#]/, 1)[0] || '/').replace(/\/+$/, '') || '/'
  return DRAWER_ENTRIES_BY_SPECIFICITY.find(
    entry => path === entry.href || path.startsWith(`${entry.href}/`)
  )?.id ?? null
}

export const DEFAULT_COLLAPSED_NAV = PRIMARY_NAV.filter(entry => entry.defaultCollapsed).map(
  entry => entry.href
)

export const PRIMARY_NAV_HREFS = PRIMARY_NAV.map(entry => entry.href)

export const NAV_BY_HREF = new Map(
  [...PRIMARY_NAV, ...SECONDARY_NAV].map(entry => [entry.href, entry])
)

export function isNavActive(pathname: string, href: string) {
  const matches = pathname === href || pathname.startsWith(`${href}/`)
  if (!matches) return false
  // A dedicated destination (review/history) owns its route instead of
  // highlighting both it and its parent module at once.
  return !PRIMARY_NAV_HREFS.some(other => other !== href && other.startsWith(`${href}/`) &&
    (pathname === other || pathname.startsWith(`${other}/`)))
}

/**
 * A learning policy hides every feature the account cannot call. Settings
 * stays, because the redacted page (theme, language) is still theirs.
 * ``allowedSurfaces === null`` means no policy: the full sidebar.
 */
export function navVisibleUnderPolicy(
  href: string,
  allowedSurfaces: readonly string[] | null,
): boolean {
  if (allowedSurfaces === null) return true
  if (href === '/settings') return true
  const surfaces = NAV_BY_HREF.get(href)?.surfaces
  if (!surfaces?.length) return false
  return surfaces.some(surface => allowedSurfaces.includes(surface))
}

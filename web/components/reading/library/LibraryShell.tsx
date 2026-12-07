// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
'use client'

import { scopedUrl } from "@/lib/workspace-scope";
import { LearningShell } from '@/components/learning/LearningShell'

import { READING_HOME, READING_MATERIALS } from '@/lib/learning-routes'

import Link from 'next/link'
import { Plus } from 'lucide-react'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'

/**
 * Header shared by the two reading views. Immersive Reading has exactly two
 * places to be — the collections you read in, and the library of everything
 * you have uploaded — so they sit under one title as two tabs rather than
 * behind a second sidebar.
 */
export function LibraryShell({
  view,
  collectionCount,
  materialCount,
  actionLabel,
  onAction,
  scopeChip,
  children,
}: {
  view: 'collections' | 'materials'
  collectionCount?: number
  materialCount?: number
  actionLabel: string
  onAction: () => void
  /** Rendered beside the title when this visit belongs to one course. */
  scopeChip?: ReactNode
  children: ReactNode
}) {
  const { t } = useTranslation()

  return (
    <LearningShell
      className="reading-v2"
      title={t('Immersive Reading')}
      subtitle={t(
        'Put PDFs, web pages and lectures into one collection and read them with an AI companion that can always point back to the source.'
      )}
      scopeChip={scopeChip}
      action={
        <button
          type="button"
          onClick={onAction}
          className="motion-press inline-flex min-h-9 shrink-0 items-center gap-1.5 rounded-lg bg-[var(--primary)] px-3 text-[12px] font-semibold text-[var(--primary-foreground)] transition-opacity hover:opacity-90"
        >
          <Plus size={14} />
          {actionLabel}
        </button>
      }
      tabs={
        <nav className="mt-5 flex gap-1 border-b border-[var(--border)]">
          <ViewTab
            href={scopedUrl(READING_HOME)}
            label={t('Collections')}
            count={collectionCount}
            active={view === 'collections'}
          />
          <ViewTab
            href={scopedUrl(READING_MATERIALS)}
            label={t('Material library')}
            count={materialCount}
            active={view === 'materials'}
          />
        </nav>
      }
    >
      {children}
    </LearningShell>
  )
}

function ViewTab({
  href,
  label,
  count,
  active,
}: {
  href: string
  label: string
  count?: number
  active: boolean
}) {
  return (
    <Link
      href={href}
      aria-current={active ? 'page' : undefined}
      className={`-mb-px flex items-center gap-1.5 border-b-2 px-3 pb-2.5 pt-2 text-[12.5px] transition-colors ${
        active
          ? 'border-[var(--primary)] font-semibold text-[var(--foreground)]'
          : 'border-transparent text-[var(--muted-foreground)] hover:text-[var(--foreground)]'
      }`}
    >
      {label}
      {typeof count === 'number' && (
        <span className="text-[10.5px] tabular-nums text-[var(--muted-foreground)]">{count}</span>
      )}
    </Link>
  )
}

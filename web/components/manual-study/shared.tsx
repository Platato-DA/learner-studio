'use client'

import { scopedUrl } from '@/lib/workspace-scope'
import { useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { cloneElement, isValidElement, useId, useState } from 'react'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { acceptExternalStudyDraft, clearStudyDraft, type DraftSnapshot } from '@/lib/manual-study-drafts'
import { ManualStudyError } from '@/lib/manual-study-api'

export const buttonClass = 'inline-flex min-h-11 min-w-11 items-center justify-center gap-2 rounded-xl border border-[var(--border)] bg-[var(--background)] px-4 py-2 text-sm font-medium text-[var(--foreground)] transition-colors hover:bg-[var(--muted)]/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] focus-visible:ring-offset-1 disabled:cursor-not-allowed disabled:opacity-50'
export const primaryClass = buttonClass + ' border-transparent bg-[var(--primary)] text-[var(--primary-foreground)] hover:opacity-90'
export const compactClass = 'inline-flex min-h-9 min-w-9 shrink-0 items-center justify-center gap-1.5 rounded-lg px-2.5 text-xs font-medium text-[var(--muted-foreground)] transition-colors hover:bg-[var(--muted)]/60 hover:text-[var(--foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] disabled:pointer-events-none disabled:opacity-40'
export const compactActiveClass = compactClass + ' bg-[var(--muted)]/70 text-[var(--foreground)]'
export const inputClass = 'w-full min-w-0 rounded-xl border border-[var(--border)] bg-[var(--card)] px-3.5 py-3 text-base leading-7 text-[var(--foreground)] outline-none transition-colors placeholder:text-[var(--muted-foreground)]/70 focus:border-[var(--ring)]/60 focus-visible:ring-2 focus-visible:ring-[var(--ring)]/20 disabled:opacity-50'
export const panelClass = 'min-w-0 rounded-2xl border border-[var(--border)] bg-[var(--card)] p-5 sm:p-6'
export const eyebrowClass = 'text-[11px] font-medium uppercase tracking-[0.16em] text-[var(--muted-foreground)]'
export const sectionTitleClass = 'font-serif text-xl font-semibold leading-snug tracking-tight text-[var(--foreground)]'

export function StudyField({ label, children, hint }: { label: string; hint?: string; children: React.ReactNode }) {
  const generatedId = useId()
  const control = isValidElement<{ id?: string; 'aria-describedby'?: string }>(children) ? children : null
  const controlId = control?.props.id || generatedId
  const hintId = `${controlId}-hint`
  const descriptions = [...new Set([...(control?.props['aria-describedby']?.split(/\s+/).filter(Boolean) ?? []), ...(hint ? [hintId] : [])])].join(' ') || undefined
  return <div className="flex min-w-0 flex-col gap-2 text-sm font-medium">
    <label htmlFor={controlId}>{label}</label>
    {hint && <span id={hintId} className="font-normal text-[var(--muted-foreground)]">{hint}</span>}
    {control ? cloneElement(control, { id: controlId, 'aria-describedby': descriptions }) : children}
  </div>
}
export function DraftStatus({ snapshot, draftKey, onDiscard }: { snapshot: DraftSnapshot; draftKey: string; onDiscard?: () => void }) {
  const { t } = useTranslation()
  const [confirming, setConfirming] = useState(false)
  if (snapshot.issue === 'conflict') return <div role="alert" className="space-y-3 rounded-lg border border-amber-500/40 p-3 text-sm">
    <p>{t('Another tab changed this draft. Your text is still here. Copy it before loading the other draft.')}</p>
    <button className={buttonClass} type="button" onClick={() => acceptExternalStudyDraft(draftKey)}>{t('Load the other draft')}</button>
  </div>
  if (!snapshot.durable) return <p role="alert" className="text-sm leading-6 text-amber-700 dark:text-amber-300">{t('Browser storage is unavailable or this draft could not be read. New text is kept only in this page; copy it before leaving.')}</p>
  return <div className="space-y-2"><p role="status" className="text-xs text-[var(--muted-foreground)]">{snapshot.entry ? t('Draft saved in this browser') : t('Your draft will be saved in this browser as you type.')}{snapshot.entry && <span className="ml-2">{new Date(snapshot.entry.updatedAt).toLocaleTimeString()}</span>}</p>
    {snapshot.entry && onDiscard && <button type="button" className={buttonClass} onClick={() => setConfirming(true)}>{t('Discard this draft')}</button>}
    <ConfirmDialog open={confirming} title={t('Discard this draft?')} confirmLabel={t('Discard draft and return')} tone="danger" onCancel={() => setConfirming(false)} onConfirm={() => {
      if (snapshot.entry && clearStudyDraft(draftKey, snapshot.entry.requestId)) onDiscard?.()
      setConfirming(false)
    }}><p>{t('Copy any text you want to keep first. Reopening this item will load its latest saved version.')}</p></ConfirmDialog>
  </div>
}
export function StudyFailure({ error, revisionConflict = false }: { error: unknown; revisionConflict?: boolean }) {
  const { t } = useTranslation()
  if (!error) return null
  return <div role="alert" className="rounded-lg border border-[var(--destructive)]/40 p-3 text-sm leading-6">
    <p>{revisionConflict && error instanceof ManualStudyError && error.status === 409
      ? t('A newer version exists. Your draft is preserved. Copy your work and reopen the latest version before saving.')
      : t('Could not save or load this item. Your draft is preserved. Please retry.')}</p>
    {error instanceof Error && <p className="break-words text-xs text-[var(--muted-foreground)]">{error.message}</p>}
  </div>
}
export function dateLabel(timestamp: number, language: string) {
  return new Date(timestamp * 1000).toLocaleString(language, { dateStyle: 'medium', timeStyle: 'short' })
}
export function exportStudyMarkdown(title: string, markdown: string) {
  const url = URL.createObjectURL(new Blob([markdown], { type: 'text/markdown;charset=utf-8' }))
  const anchor = document.createElement('a')
  anchor.href = url; anchor.download = `${title.replace(/[\\/:*?"<>|]/g, '-').slice(0, 100) || 'note'}.md`
  anchor.click(); URL.revokeObjectURL(url)
}

export function useTodayRoute(workspace: string) {
  return useCallback((view = 'overview', values: Record<string, string> = {}) => {
    const query = new URLSearchParams(values)
    query.set('view', view || 'overview')
    const destination = scopedUrl(`/learning/today?${query}`, workspace)
    if (window.location.pathname === '/learning/today') {
      // All views use this same client page. Next observes native history and
      // updates useSearchParams without fetching a query-independent page shell.
      window.history.pushState(null, '', destination)
    } else {
      window.location.assign(destination)
    }
  }, [workspace])
}

'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { BookOpen, Check, Pencil, Plus, Trash2, X } from 'lucide-react'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import {
  getCourseGlossary,
  setGlossaryTranslation,
  type CourseGlossary as CourseGlossaryModel,
  type GlossaryEntry,
} from '@/lib/course-materials-api'
import { fieldClass, secondaryClass } from './shared'
import { useSpaceCopy } from './space-copy'

const VISIBLE = 8
const iconButton = 'motion-press inline-flex h-11 w-11 items-center justify-center rounded-lg text-[var(--muted-foreground)] transition-colors hover:bg-[var(--muted)]/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] disabled:opacity-50'
type Change = 'edit' | 'add' | 'remove'

/**
 * The terms the course materials keep using, in one place.
 *
 * A term arrives two ways: the reader saw it on a page (`derived`), or the
 * student typed it (`suggested`). Every translation the student writes is
 * theirs and survives re-reads of the file — the derived rows rebuild, the
 * student's words carry over by normalized term.
 */
export function CourseGlossary(props: { courseId: string; refreshKey?: string }) {
  return <CourseGlossaryView key={props.courseId} {...props} />
}

function CourseGlossaryView({ courseId, refreshKey }: { courseId: string; refreshKey?: string }) {
  const { t } = useTranslation()
  const { copy } = useSpaceCopy()
  const [glossary, setGlossary] = useState<CourseGlossaryModel | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const [editing, setEditing] = useState<GlossaryEntry | null>(null)
  const [editText, setEditText] = useState('')
  const [newTerm, setNewTerm] = useState('')
  const [newText, setNewText] = useState('')
  const [busy, setBusy] = useState<Change | null>(null)
  const [removing, setRemoving] = useState<GlossaryEntry | null>(null)
  const [notice, setNotice] = useState<'saved' | 'removed' | 'saveFailed' | ''>('')
  const requestRef = useRef(0)
  const editorRef = useRef<HTMLInputElement | null>(null)

  const load = useCallback(async (signal?: AbortSignal) => {
    const requestId = ++requestRef.current
    try {
      const payload = await getCourseGlossary(courseId)
      if (signal?.aborted || requestRef.current !== requestId) return
      setGlossary(payload)
      setLoadFailed(false)
    } catch {
      if (!signal?.aborted && requestRef.current === requestId) setLoadFailed(true)
    }
  }, [courseId])

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load, refreshKey])

  useEffect(() => {
    if (editing) editorRef.current?.focus({ preventScroll: true })
  }, [editing])

  const entries = useMemo(() => glossary?.entries ?? [], [glossary])
  const visible = useMemo(() => {
    const shown = expanded ? entries : entries.slice(0, VISIBLE)
    return editing && !shown.some(entry => entry.term === editing.term) ? [...shown, editing] : shown
  }, [entries, expanded, editing])

  function closeEditor() {
    const focusAnchor = editorRef.current?.closest('li')
    setEditing(null)
    requestAnimationFrame(() => {
      if (!focusAnchor?.isConnected) return
      const trigger = focusAnchor.querySelector<HTMLButtonElement>('[data-glossary-edit]')
      if (document.activeElement === document.body || focusAnchor.contains(document.activeElement)) {
        trigger?.focus({ preventScroll: true })
      }
    })
  }

  async function save(change: Change, term: string, translation: string) {
    if (busy || !term.trim() || (change !== 'remove' && !translation.trim())) return
    setBusy(change)
    setNotice('')
    try {
      const payload = await setGlossaryTranslation(courseId, term.trim(), translation.trim())
      requestRef.current++
      setGlossary(payload)
      setLoadFailed(false)
      setNotice(change === 'remove' ? 'removed' : 'saved')
      if (change === 'edit') closeEditor()
      if (change === 'remove') setRemoving(null)
      if (change === 'add') {
        setNewTerm('')
        setNewText('')
      }
    } catch {
      setNotice('saveFailed')
    } finally {
      setBusy(null)
    }
  }

  function sourceLabel(entry: GlossaryEntry): string {
    return entry.sources
      .slice(0, 2)
      .map(source => `${source.material_label || source.filename} · ${source.page}`)
      .join(', ')
  }

  return (
    <div className="rounded-xl border border-[var(--border)] p-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="flex items-center gap-1.5 text-xs font-medium text-[var(--muted-foreground)]">
          <BookOpen className="h-3.5 w-3.5" aria-hidden />
          {t('learner.courseGlossary.title')}
        </p>
        <span role="status" className="text-xs text-emerald-700 dark:text-emerald-400">
          {notice === 'saved' ? t('learner.courseGlossary.saved') : notice === 'removed' ? copy('已移除译注', 'Translation removed') : ''}
        </span>
      </div>
      <p className="mt-1 text-[10.5px] leading-relaxed text-[var(--muted-foreground)]">{t('learner.courseGlossary.subtitle')}</p>
      {notice === 'saveFailed' && !removing && <p role="alert" className="mt-2 text-sm text-[var(--destructive)]">{t('learner.courseGlossary.saveFailed')}</p>}

      {loadFailed && (
        <p className="mt-2 text-xs text-[var(--muted-foreground)]">
          {t('learner.courseGlossary.loadFailed')}{' '}
          <button type="button" onClick={() => void load()} className="underline underline-offset-4">{t('Try again')}</button>
        </p>
      )}

      {!loadFailed && glossary === null && <p className="mt-2 text-xs text-[var(--muted-foreground)]">{t('Loading')}</p>}

      {!loadFailed && glossary !== null && entries.length === 0 && !editing && (
        <p className="mt-2 text-xs leading-relaxed text-[var(--muted-foreground)]">{t('learner.courseGlossary.empty')}</p>
      )}

      {visible.length > 0 && (
        <ul className="mt-2 space-y-1.5">
          {visible.map(entry => {
            const sources = sourceLabel(entry)
            const isEditing = editing?.term === entry.term
            return (
              <li key={entry.term} className="rounded-lg border border-[var(--border)] px-2.5 py-2">
                <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                  <span className="min-w-0 text-sm font-medium text-[var(--foreground)] [overflow-wrap:anywhere]">{entry.term}</span>
                  <span className="rounded-full bg-[var(--muted)]/60 px-1.5 py-0.5 text-[9.5px] uppercase tracking-wide text-[var(--muted-foreground)]" title={t('learner.courseGlossary.language')}>
                    {entry.language}
                  </span>
                  {entry.origin === 'suggested' && (
                    <span className="rounded-full border border-[var(--border)] px-1.5 py-0.5 text-[9.5px] text-[var(--muted-foreground)]">
                      {t('learner.courseGlossary.suggested')}
                    </span>
                  )}
                  {!isEditing && (
                    <span className="ml-auto flex gap-1">
                      <button
                        type="button"
                        data-glossary-edit
                        disabled={Boolean(busy || editing)}
                        onClick={() => {
                          setEditing(entry)
                          setEditText(entry.translations.find(item => item.kind === 'suggested')?.text ?? '')
                          setNotice('')
                        }}
                        className={iconButton}
                        aria-label={`${t('learner.courseGlossary.edit')}: ${entry.term}`}
                      >
                        <Pencil className="h-4 w-4" aria-hidden />
                      </button>
                      {entry.translations.some(item => item.kind === 'suggested') && (
                        <button
                          type="button"
                          onClick={() => { setNotice(''); setRemoving(entry) }}
                          disabled={Boolean(busy || editing)}
                          className={`${iconButton} hover:text-[var(--destructive)]`}
                          aria-label={`${t('learner.courseGlossary.remove')}: ${entry.term}`}
                        >
                          <Trash2 className="h-4 w-4" aria-hidden />
                        </button>
                      )}
                    </span>
                  )}
                </div>
                {isEditing ? (
                  <form className="mt-1.5 flex flex-wrap items-center gap-1.5" aria-busy={busy === 'edit'}
                    onSubmit={event => { event.preventDefault(); void save('edit', entry.term, editText) }}>
                    <input
                      ref={editorRef}
                      value={editText}
                      readOnly={busy === 'edit'}
                      onChange={event => setEditText(event.target.value)}
                      placeholder={t('learner.courseGlossary.translationPlaceholder')}
                      aria-label={`${t('learner.courseGlossary.translationPlaceholder')}: ${entry.term}`}
                      className={`${fieldClass} min-h-11 basis-[min(12rem,100%)] grow`}
                      onKeyDown={event => {
                        if (!event.nativeEvent.isComposing && event.key === 'Escape' && !busy) closeEditor()
                      }}
                    />
                    <button type="submit" disabled={Boolean(busy || !editText.trim())} className={iconButton}
                      aria-label={busy === 'edit' ? copy('正在保存…', 'Saving…') : t('learner.courseGlossary.save')}>
                      <Check className="h-4 w-4" aria-hidden />
                    </button>
                    <button type="button" onClick={closeEditor} disabled={Boolean(busy)} className={iconButton} aria-label={t('Cancel')}>
                      <X className="h-4 w-4" aria-hidden />
                    </button>
                  </form>
                ) : (
                  entry.translations.length > 0 && (
                    <ul className="mt-1 space-y-0.5">
                      {entry.translations.map(translation => (
                        <li key={`${translation.kind}:${translation.text}`} className="flex items-baseline gap-1.5 text-[11.5px] text-[var(--muted-foreground)]">
                          <span className={`rounded-full px-1.5 py-0.5 text-[9px] ${translation.kind === 'suggested' ? 'bg-[var(--primary)]/10' : 'bg-[var(--muted)]/60'}`}>
                            {translation.kind === 'suggested' ? t('learner.courseGlossary.suggested') : t('learner.courseGlossary.original')}
                          </span>
                          <span className="min-w-0 text-[var(--foreground)]/85 [overflow-wrap:anywhere]">{translation.text}</span>
                        </li>
                      ))}
                    </ul>
                  )
                )}
                {sources && <p className="mt-1 truncate text-[10px] text-[var(--muted-foreground)]/80">{sources}</p>}
              </li>
            )
          })}
        </ul>
      )}

      {entries.length > VISIBLE && (
        <button
          type="button"
          onClick={() => setExpanded(current => !current)}
          aria-expanded={expanded}
          className="mt-1 inline-flex min-h-11 items-center rounded-lg px-1 text-xs text-[var(--muted-foreground)] underline underline-offset-4 hover:text-[var(--foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]"
        >
          {expanded ? t('learner.courseGlossary.showLess') : t('learner.courseGlossary.showMore', { count: entries.length - VISIBLE })}
        </button>
      )}

      <form aria-busy={busy === 'add'} onSubmit={event => { event.preventDefault(); void save('add', newTerm, newText) }}
        className="mt-2 flex flex-wrap items-center gap-2 border-t border-[var(--border)]/60 pt-3">
        <input
          value={newTerm}
          readOnly={busy === 'add'}
          onChange={event => setNewTerm(event.target.value)}
          placeholder={t('learner.courseGlossary.addPlaceholder')}
          aria-label={t('learner.courseGlossary.addPlaceholder')}
          className={`${fieldClass} min-h-11 basis-[min(10rem,100%)] grow`}
        />
        <input
          value={newText}
          readOnly={busy === 'add'}
          onChange={event => setNewText(event.target.value)}
          placeholder={t('learner.courseGlossary.translationPlaceholder')}
          aria-label={t('learner.courseGlossary.translationPlaceholder')}
          className={`${fieldClass} min-h-11 basis-[min(10rem,100%)] grow`}
        />
        <button type="submit" disabled={Boolean(busy || !newTerm.trim() || !newText.trim())}
          className={`${secondaryClass} ml-auto shrink-0`}>
          <Plus className="h-3.5 w-3.5" aria-hidden />
          {busy === 'add' ? copy('正在保存…', 'Saving…') : t('learner.courseGlossary.add')}
        </button>
      </form>
      <ConfirmDialog open={Boolean(removing)} title={copy('移除自己的译注', 'Remove your translation')} tone="danger"
        confirmLabel={t('learner.courseGlossary.remove')} busy={busy === 'remove'}
        busyLabel={copy('正在移除…', 'Removing…')}
        onConfirm={() => { if (removing) void save('remove', removing.term, '') }}
        onCancel={() => { if (!busy) { setRemoving(null); setNotice('') } }}>
        {removing && <div className="space-y-2">
          <p className="break-words text-sm font-medium text-[var(--foreground)]">{removing.term}</p>
          <p>{removing.translations.find(item => item.kind === 'suggested')?.text}</p>
          {notice === 'saveFailed' && <p role="alert" className="text-[var(--destructive)]">{t('learner.courseGlossary.saveFailed')}</p>}
        </div>}
      </ConfirmDialog>
    </div>
  )
}

export default CourseGlossary

'use client'

import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getManualExercise, saveManualAttempt, type ManualExercise, type SelfRating, type NoteLink } from '@/lib/manual-study-api'
import { beginStudyDraftSave, endStudyDraftSave, clearStudyDraft, manualDraftKey, readStudyDraft, rebaseStudyDraftAfterSave, useStudyDraft, writeStudyDraft, type DraftIdentity, type StudyDraftData } from '@/lib/manual-study-drafts'
import Link from 'next/link'
import { notify } from '@/lib/notifications'
import { scopedUrl } from '@/lib/workspace-scope'
import { StudyMarkdownEditor } from './StudyMarkdownEditor'
import { StudyTags, StudySources, storedStudyTag } from './StudyLinks'
import { buttonClass, primaryClass, inputClass, panelClass, StudyField, DraftStatus, StudyFailure, dateLabel, eyebrowClass } from './shared'
import { PRODUCT_NAME } from '@/lib/product-brand'

export const RATING_LABELS: Record<SelfRating, string> = { again: 'Again · 10 minutes', hard: 'Hard · 1 day', good: 'Good · 3 days', easy: 'Easy · 7 days' }
const EMPTY: StudyDraftData = { topic: '', question: '', answer: '', reflection: '', rating: 'good' }

interface PracticeEntryProps {
  identity: DraftIdentity
  relatedNote?: NoteLink
  question?: string
  mistake?: boolean
  onSaved?: () => void
  onDone: () => void
}

export function ManualPractice({ identity, exerciseId, relatedNote, question, mistake, onSaved, onDone }: PracticeEntryProps & { exerciseId?: string }) {
  const { t } = useTranslation()
  const [exercise, setExercise] = useState<ManualExercise>()
  const [error, setError] = useState<unknown>(null)
  const [loading, setLoading] = useState(Boolean(exerciseId))
  const [reload, setReload] = useState(0)
  useEffect(() => {
    if (!exerciseId) return
    let alive = true
    getManualExercise(exerciseId, identity.workspace).then(item => { if (alive) setExercise(item) })
      .catch(err => { if (alive) setError(err) }).finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [exerciseId, identity.workspace, reload])
  if (loading) return <p role="status">{t('Loading exercise…')}</p>
  if (error || (exerciseId && !exercise)) return <div className="space-y-4"><StudyFailure error={error || new Error('Exercise unavailable')} /><button className={buttonClass} onClick={() => { setLoading(true); setError(null); setReload(n => n + 1) }}>{t('Retry')}</button></div>
  return <PracticeEditor identity={{ ...identity, kind: 'attempt', entity: exerciseId || identity.entity || (relatedNote ? `note:${relatedNote.notebook_id}:${relatedNote.record_id}` : 'new') }} exercise={exercise} relatedNote={relatedNote} question={question} mistake={mistake} onSaved={onSaved} onDone={onDone} />
}

export function PracticeEditor({ identity, exercise, relatedNote, question, mistake = false, onSaved, onDone }: PracticeEntryProps & { exercise?: ManualExercise }) {
  const { t, i18n } = useTranslation()
  const key = manualDraftKey(identity)
  const snapshot = useStudyDraft(key)
  const initial: StudyDraftData = exercise ? {
    ...EMPTY, topic: exercise.topic, question: exercise.question, exerciseId: exercise.id,
    expectedRevision: exercise.revision, tags: exercise.tags || [], relatedNotes: exercise.related_notes || [],
    relatedAttempts: exercise.related_attempts || [], sources: exercise.sources || [],
  } : {
    ...EMPTY, question: question || '', relatedNotes: relatedNote ? [relatedNote] : [],
    ...(mistake ? { tags: [t('Mistakes')] } : {}),
  }
  const data = snapshot.entry?.data ?? initial
  const [localBusy, setBusy] = useState(false)
  const busy = localBusy || Boolean(snapshot.entry && snapshot.pending?.lineageId === snapshot.entry.lineageId)
  const [error, setError] = useState<unknown>(null)
  const [saved, setSaved] = useState<ManualExercise>()
  const alive = useRef(true)
  const submitting = useRef(false)
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])
  const change = (patch: Partial<StudyDraftData>) => {
    setSaved(undefined); setError(null)
    try { writeStudyDraft(key, { ...(readStudyDraft(key).entry?.data ?? initial), ...patch }) }
    catch (err) { setError(err) }
  }
  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    if (submitting.current || snapshot.issue === 'conflict') return
    let captured
    try { captured = writeStudyDraft(key, data) } catch (err) { setError(err); return }
    const form = captured.data
    if (!form.question?.trim() || !form.answer?.trim() || (['again', 'hard'].includes(form.rating || '') && !form.reflection?.trim())) return
    if (!beginStudyDraftSave(key, captured)) return
    submitting.current = true; setBusy(true); setError(null)
    try {
      const result = await saveManualAttempt({ request_id: captured.requestId, exercise_id: form.exerciseId,
        expected_revision: form.expectedRevision, topic: form.topic, question: form.question,
        answer: form.answer, reflection: form.reflection || '', rating: (form.rating || 'good') as SelfRating,
        ...(form.tags !== undefined ? { tags: form.tags.map(storedStudyTag) } : {}),
        ...(form.relatedNotes !== undefined ? { related_notes: form.relatedNotes } : {}), ...(form.relatedAttempts !== undefined ? { related_attempts: form.relatedAttempts } : {}), ...(form.sources !== undefined ? { sources: form.sources } : {}) }, identity.workspace)
      // Clearing only this revision also protects an editor opened in the meantime.
      const cleared = clearStudyDraft(key, captured.requestId)
      if (!cleared && alive.current) rebaseStudyDraftAfterSave(key, captured, { exerciseId: result.exercise.id, expectedRevision: result.exercise.revision })
      if (alive.current) {
        if (cleared && onSaved) {
          notify(t('Practice saved') + ' · ' + t('Next review') + ' ' + dateLabel(result.exercise.due_at, i18n.language), { tone: 'success' })
          onSaved()
        } else setSaved(result.exercise)
      }
    } catch (err) { if (alive.current) setError(err) }
    finally { endStudyDraftSave(key, captured.requestId); submitting.current = false; if (alive.current) setBusy(false) }
  }
  if (saved && !snapshot.entry) return <section className="mx-auto max-w-3xl" role="status">
    <p className={`flex items-center gap-2 ${eyebrowClass}`}>{PRODUCT_NAME} · {t('Practice')}</p>
    <h2 className="mt-3 font-serif text-2xl font-semibold tracking-[-0.01em] sm:text-3xl">{t('Practice saved')}</h2>
    <div className="mt-6 space-y-5 rounded-2xl border border-[var(--border)] bg-[var(--card)] p-5 sm:p-7">
      <p className="text-sm leading-7">{t('Submitted to this device at {{time}}', { time: dateLabel(saved.updated_at || Date.now() / 1000, i18n.language) })}</p>
      <div className="rounded-xl bg-[var(--muted)]/40 px-4 py-3"><p className="text-xs text-[var(--muted-foreground)]">{t('Next review')}</p><p className="mt-1 font-serif text-xl font-semibold tabular-nums">{dateLabel(saved.due_at, i18n.language)}</p></div>
      <p className="text-sm leading-6 text-[var(--muted-foreground)]">{t('This schedule comes from your self-assessment. It is not an AI mastery judgment.')}</p>
      <button className={primaryClass} onClick={onDone}>{t('Back to today')}</button>
    </div>
  </section>
  if (exercise?.status && exercise.status !== 'active') return <section className="mx-auto max-w-3xl">
    <p className={`flex items-center gap-2 ${eyebrowClass}`}>{PRODUCT_NAME} · {t('Practice')}</p>
    <h2 className="mt-3 font-serif text-2xl font-semibold tracking-[-0.01em]">{t('Review this exercise')}</h2>
    <div className="mt-6 space-y-5 rounded-2xl border border-[var(--border)] bg-[var(--card)] p-5 sm:p-7">
      <p role="alert" className="text-sm leading-7">{t('Paused or archived exercises cannot accept new answers. Resume them from the exercise library first.')}</p>
      <button className={buttonClass} onClick={onDone}>{t('Back to today')}</button>
    </div>
  </section>
  const compact = mistake && !exercise
  return <form onSubmit={event => void submit(event)} className="space-y-6">
    <header className="max-w-3xl">
      <h2 className="mt-3 font-serif text-2xl font-semibold tracking-[-0.01em] sm:text-3xl">{exercise ? t('Review this exercise') : compact ? t('Record a missed question') : t('Manual practice')}</h2>
      {exercise && <p className="mt-2 text-xs leading-6 text-[var(--muted-foreground)]">{t('Previous answers are hidden while you write. Changing the question creates a new version and keeps earlier answers.')}</p>}
    </header>
    <fieldset disabled={snapshot.issue === 'conflict'} className={compact ? 'grid min-w-0 gap-4' : 'grid min-w-0 gap-6 lg:grid-cols-[minmax(0,1fr)_19rem] lg:items-start'}>
      <div className={compact ? 'grid min-w-0 gap-4 md:grid-cols-2' : 'min-w-0 space-y-5'}>
        <StudyField label={t('Question')}><textarea required className={`${inputClass} min-h-28 resize-y`} rows={4} maxLength={12000} value={data.question || ''} onChange={event => change({ question: event.target.value })} /></StudyField>
        {compact ? <StudyField label={t('Correction or reasoning')}><textarea required className={inputClass} rows={4} maxLength={40000} value={data.answer || ''} onChange={event => change({ answer: event.target.value })} /></StudyField> :
          <StudyMarkdownEditor label={t('Your answer')} required rows={9} maxLength={40000} value={data.answer || ''} onChange={answer => change({ answer })} />}
        {(!compact || data.rating === 'again' || data.rating === 'hard') && <StudyField label={t('Reflection')} hint={t('What was difficult? What will you do differently? Required for Again or Hard.')}><textarea required={data.rating === 'again' || data.rating === 'hard'} className={`${inputClass} min-h-24 resize-y`} rows={4} maxLength={12000} value={data.reflection || ''} onChange={event => change({ reflection: event.target.value })} /></StudyField>}
      </div>
      <aside className="min-w-0 space-y-5 rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
        <details open={compact ? undefined : true}>
          <summary className="cursor-pointer text-sm font-medium">{t('Details')}</summary>
          <div className="mt-3 space-y-4">
        <StudyField label={t('Topic (optional)')}><input className={inputClass} maxLength={200} value={data.topic} onChange={event => change({ topic: event.target.value })} /></StudyField>
        <StudyTags tags={data.tags || []} text={data.tagText} onChange={(tags, tagText) => change({ tags, tagText })} />
        {data.relatedNotes?.map(note => <Link className={`${buttonClass} w-full min-h-9 justify-start px-3 py-1.5 text-xs`} key={`${note.notebook_id}:${note.record_id}`} href={scopedUrl(`/learning/today?view=note&notebook=${encodeURIComponent(note.notebook_id)}&record=${encodeURIComponent(note.record_id)}`, identity.workspace)}>{t('Open linked note')}</Link>)}
        <fieldset className="min-w-0 border-t border-[var(--border)] pt-4">
          <legend className="text-xs font-medium text-[var(--muted-foreground)]">{t('Self-assessment for scheduling')}</legend>
          <div className="mt-2 grid grid-cols-1 gap-1.5">{(Object.keys(RATING_LABELS) as SelfRating[]).map(rating => <label key={rating} className={`flex min-h-10 cursor-pointer items-center gap-2 rounded-lg border px-2.5 py-1.5 text-xs leading-5 transition-colors ${data.rating === rating ? 'border-[var(--primary)] bg-[var(--primary)]/5 text-[var(--foreground)]' : 'border-transparent text-[var(--muted-foreground)] hover:bg-[var(--muted)]/45'}`}><input type="radio" name="self-rating" value={rating} checked={data.rating === rating} onChange={() => change({ rating })} className="accent-[var(--primary)]" /><span>{t(RATING_LABELS[rating])}</span></label>)}</div>
        </fieldset>
        <div className="border-t border-[var(--border)] pt-4"><StudySources sources={data.sources || []} onChange={sources => change({ sources })} workspace={identity.workspace} /></div>
          </div>
        </details>
      </aside>
    </fieldset>
    <DraftStatus snapshot={snapshot} draftKey={key} onDiscard={onDone} />
    {saved && snapshot.entry && <p role="status" className="text-sm leading-6">{t('The submitted version is saved. The draft currently on screen has been kept.')}</p>}
    <StudyFailure error={error} revisionConflict />
    <div className="manual-practice-actions -mx-1 flex flex-wrap items-center gap-2 border-t border-[var(--border)] bg-[var(--background)]/95 px-1 py-3 backdrop-blur">
      <button type="submit" className={primaryClass} disabled={busy || snapshot.issue === 'conflict' || !data.question?.trim() || !data.answer?.trim() || (['again', 'hard'].includes(data.rating || '') && !data.reflection?.trim())}>{busy ? t('Saving…') : t('Save practice')}</button>
      <button type="button" className={buttonClass} onClick={onDone}>{t('Back to today')}</button>
    </div>
  </form>
}

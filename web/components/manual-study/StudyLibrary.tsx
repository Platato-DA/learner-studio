'use client'

import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getManualExercise, listManualExercises, searchManualStudy, updateManualExercise, type ExerciseFilter, type ManualExercise, type StudySearchItem } from '@/lib/manual-study-api'
import type { DraftIdentity } from '@/lib/manual-study-drafts'
import { buttonClass, inputClass, panelClass, StudyFailure, StudyField, dateLabel } from './shared'
import { StudyRelationsPanel } from './StudyLinks'
import MarkdownRenderer from '@/components/common/MarkdownRenderer'
import Link from 'next/link'
import { scopedUrl } from '@/lib/workspace-scope'

export type StudyNavigate = (view?: string, values?: Record<string, string>) => void

export function StudyLibrary({ identity, navigate, initialStatus = 'all', initialTag = '', search = false }: { identity: Pick<DraftIdentity, 'workspace'>; navigate: StudyNavigate; initialStatus?: string; initialTag?: string; search?: boolean }) {
  const { t, i18n } = useTranslation()
  const [q, setQ] = useState('')
  const [topic, setTopic] = useState('')
  const [tags, setTags] = useState(initialTag)
  const [status, setStatus] = useState(initialStatus)
  const [kind, setKind] = useState('all')
  const [filter, setFilter] = useState<ExerciseFilter & { kind?: string }>({ status: initialStatus, offset: 0, ...(initialTag ? { tags: [initialTag] } : {}) })
  const [items, setItems] = useState<ManualExercise[]>([])
  const [results, setResults] = useState<StudySearchItem[]>([])
  const [total, setTotal] = useState(0)
  const [complete, setComplete] = useState(true)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<unknown>(null)
  const [reload, setReload] = useState(0)
  const [busy, setBusy] = useState('')
  const alive = useRef(true)
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])
  useEffect(() => {
    let current = true
    const operation = search ? searchManualStudy(filter, identity.workspace).then(data => { if (current) { setResults(data.items); setTotal(data.total); setComplete(data.complete) } })
      : listManualExercises(filter, identity.workspace).then(data => { if (current) { setItems(data.items); setTotal(data.total) } })
    operation.catch(err => { if (current) setError(err) }).finally(() => { if (current) setLoading(false) })
    return () => { current = false }
  }, [identity.workspace, filter, reload, search])
  function refresh(next: typeof filter) { setLoading(true); setError(null); setFilter(next) }
  async function changeStatus(exercise: ManualExercise, status: string) {
    setBusy(exercise.id); setError(null)
    try { await updateManualExercise(exercise.id, { expected_revision: exercise.revision, status }, identity.workspace); if (alive.current) { setLoading(true); setFilter(current => ({ ...current, offset: 0 })); setReload(value => value + 1) } }
    catch (err) { if (alive.current) setError(err) } finally { if (alive.current) setBusy('') }
  }
  const offset = filter.offset || 0
  return <section className={`${panelClass} space-y-5`}>
    <div><h2 className="text-lg font-semibold">{search ? t('Find notes and exercises') : t('Manual exercise library')}</h2></div>
    {!search && <div className="flex flex-wrap gap-2" role="group" aria-label={t('Practice')}>{['all', 'due', 'paused'].map(value =>
      <button type="button" key={value} className={buttonClass} aria-pressed={filter.status === value} onClick={() => {
        setStatus(value); refresh({ ...filter, status: value, offset: 0 })
      }}>{t(`study.status.${value}`)}</button>
    )}</div>}
    <details open={search || undefined}><summary className="w-fit cursor-pointer text-sm">{t('Filter')}</summary>
    <form className="grid min-w-0 gap-3 sm:grid-cols-2" onSubmit={event => { event.preventDefault(); refresh({ q, topic, tags: tags.split(/[,，]/).map(tag => tag.trim()).filter(Boolean), status, kind, offset: 0 }) }}>
      <StudyField label={t('Keywords')}><input className={inputClass} maxLength={500} value={q} onChange={event => setQ(event.target.value)} /></StudyField>
      {search ? <StudyField label={t('Content type')}><select className={inputClass} value={kind} onChange={event => setKind(event.target.value)}><option value="all">{t('All content')}</option><option value="note">{t('Learning notes')}</option><option value="exercise">{t('Manual practice')}</option></select></StudyField> : <><StudyField label={t('Topic filter')}><input className={inputClass} maxLength={200} value={topic} onChange={event => setTopic(event.target.value)} /></StudyField><StudyField label={t('Review status')}><select className={inputClass} value={status} onChange={event => setStatus(event.target.value)}>{['active', 'due', 'paused', 'archived', 'all'].map(value => <option value={value} key={value}>{t(`study.status.${value}`)}</option>)}</select></StudyField></>}
      <StudyField label={t('Tags (comma separated)')}><input className={inputClass} maxLength={2000} value={tags} onChange={event => setTags(event.target.value)} /></StudyField>
      <button type="submit" className={buttonClass}>{t('Apply filters')}</button>
    </form>
    </details>
    {loading && <p role="status">{t('Loading…')}</p>}
    <StudyFailure error={error} revisionConflict />
    {Boolean(error) && <button className={buttonClass} onClick={() => { setError(null); setLoading(true); setReload(value => value + 1) }}>{t('Retry')}</button>}
    {!loading && !error && <><p className="text-sm" role="status">{t('{{count}} records', { count: total })}</p>{!complete && <p role="alert" className="text-sm">{t('Some notebooks could not be read. Results and counts are incomplete.')}</p>}
      {search ? <ul className="divide-y divide-[var(--border)]">{results.map(item => <li key={`${item.kind}:${item.notebook_id || ''}:${item.id}`} className="min-w-0 space-y-2 py-4"><p className="break-words font-medium">{item.title}</p><p className="break-words text-sm text-[var(--muted-foreground)]">{item.notebook_name || item.topic} · {(item.tags || []).join(', ')}</p><p className="whitespace-pre-wrap break-words text-sm">{item.excerpt}</p>{item.kind === 'note' && item.record_type !== 'manual' ? <Link className={buttonClass} href={scopedUrl(`/notebooks/${encodeURIComponent(item.notebook_id || '')}#record-${encodeURIComponent(item.id)}`, identity.workspace)}>{t('Open')}</Link> : <button className={buttonClass} onClick={() => navigate(item.kind === 'note' ? 'note' : 'exercise', item.kind === 'note' ? { notebook: item.notebook_id || '', record: item.id } : { exercise: item.id })}>{t('Open')}</button>}</li>)}</ul> : <ul className="divide-y divide-[var(--border)]">{items.map(exercise => <li key={exercise.id} className="min-w-0 space-y-3 py-4"><p className="whitespace-pre-wrap break-words text-sm leading-7">{exercise.question}</p><p className="break-words text-xs text-[var(--muted-foreground)]">{exercise.topic} · {(exercise.tags || []).map(tag => tag === '错题' ? t('Mistakes') : tag).join(', ')} · {t(`study.status.${exercise.status || 'active'}`)}</p><p className="text-xs">{t('Next review')}: {dateLabel(exercise.due_at, i18n.language)}</p><div className="flex flex-wrap gap-2"><button className={buttonClass} disabled={Boolean(exercise.status && exercise.status !== 'active')} onClick={() => navigate('practice', { exercise: exercise.id })}>{t('Answer again')}</button><button className={buttonClass} onClick={() => navigate('exercise', { exercise: exercise.id })}>{t('View details')}</button><button className={buttonClass} onClick={() => navigate('history', { exercise: exercise.id })}>{t('Answer history')}</button>{(exercise.status || 'active') === 'active' ? <button className={buttonClass} disabled={Boolean(busy)} onClick={() => void changeStatus(exercise, 'paused')}>{t('Pause reviews')}</button> : <button className={buttonClass} disabled={Boolean(busy)} onClick={() => void changeStatus(exercise, 'active')}>{t('Resume with saved due date')}</button>}{exercise.status !== 'archived' && <button className={buttonClass} disabled={Boolean(busy)} onClick={() => void changeStatus(exercise, 'archived')}>{t('Archive exercise')}</button>}</div></li>)}</ul>}
      {total === 0 && <p>{t('No matching records.')}</p>}<div className="flex flex-wrap items-center gap-3"><button className={buttonClass} disabled={offset === 0} onClick={() => refresh({ ...filter, offset: Math.max(0, offset - 20) })}>{t('Previous')}</button><span className="text-sm">{total ? `${offset + 1}–${Math.min(offset + 20, total)} / ${total}` : '0 / 0'}</span><button className={buttonClass} disabled={offset + 20 >= total} onClick={() => refresh({ ...filter, offset: offset + 20 })}>{t('Next')}</button></div>
    </>}
  </section>
}

export function ExerciseDetail({ id, identity, navigate }: { id: string; identity: DraftIdentity; navigate: StudyNavigate }) {
  const { t } = useTranslation()
  const [exercise, setExercise] = useState<ManualExercise>()
  const [error, setError] = useState<unknown>(null)
  useEffect(() => { let alive = true; getManualExercise(id, identity.workspace).then(data => { if (alive) setExercise(data) }).catch(err => { if (alive) setError(err) }); return () => { alive = false } }, [id, identity.workspace])
  return <div className="space-y-5"><StudyFailure error={error} />{exercise && <><section className={panelClass}><h2 className="mb-3 text-lg font-semibold">{t('Exercise details')}</h2><MarkdownRenderer enableMath enableMermaid={false} content={exercise.question} variant="prose" allowHtml={false} enableImages={false} /><p className="my-3 break-words text-sm">{exercise.topic} · {(exercise.tags || []).map(tag => tag === '错题' ? t('Mistakes') : tag).join(', ')} · {t(`study.status.${exercise.status || 'active'}`)}</p><div className="flex flex-wrap gap-2"><button className={buttonClass} disabled={Boolean(exercise.status && exercise.status !== 'active')} onClick={() => navigate('practice', { exercise: id })}>{t('Answer again')}</button><button className={buttonClass} onClick={() => navigate('history', { exercise: id })}>{t('Answer history')}</button></div></section><StudyRelationsPanel kind="exercise" id={id} workspace={identity.workspace} /></>}</div>
}

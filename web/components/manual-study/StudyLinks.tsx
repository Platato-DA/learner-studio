'use client'

import Link from 'next/link'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { scopedUrl } from '@/lib/workspace-scope'
import { checkStudySources, getStudyRelations, getStudySourceFiles, getStudySourceLibraries, resolveStudySource, type SourceRef, type SourceCheckItem, type StudyRelations } from '@/lib/manual-study-api'
import { buttonClass, compactClass, inputClass, StudyFailure, StudyField } from './shared'

const originalExtension = /\.(pdf|md|markdown|txt|docx|pptx)$/i
const pagedOriginalExtension = /\.(pdf|pptx)$/i
const presentationExtension = /\.pptx$/i

// The API matches tags exactly. Keep the original storage key so a translated
// filter still finds exercises saved before the language switch.
const mistakeKey = '错题'
export function storedStudyTag(tag: string) {
  return tag === 'Mistakes' ? mistakeKey : tag
}

export function studyTagText(text: string, mistakeLabel: string) {
  // Keep custom tags, separators, and unfinished input (including a trailing comma) intact.
  return text.replace(/[^,，]+/g, part => {
    const tag = part.trim()
    return storedStudyTag(tag) === mistakeKey ? part.replace(tag, mistakeLabel) : part
  })
}

export function StudyTagField({ text, onChange }: { text: string; onChange: (text: string) => void }) {
  const { t } = useTranslation()
  // A custom tag may start with the built-in label. Never translate mid-keystroke.
  const [editing, setEditing] = useState(false)
  return <StudyField label={t('Tags (comma separated)')}>
    <input className={inputClass} maxLength={2000} value={editing ? text : studyTagText(text, t('Mistakes'))}
      onChange={event => { setEditing(true); onChange(event.target.value) }} onBlur={() => setEditing(false)} />
  </StudyField>
}

export function StudyTags({ tags, text, onChange }: { tags: string[]; text?: string; onChange: (tags: string[], text: string) => void }) {
  return <StudyTagField text={text ?? tags.join(', ')} onChange={value => {
    const next = value.split(/[,，]/).map(tag => tag.trim()).filter(Boolean)
    onChange(next, value)
  }} />
}

export function StudySources({ sources, onChange, workspace, initialChecks }: { sources: SourceRef[]; onChange?: (sources: SourceRef[]) => void; workspace: string; initialChecks?: SourceCheckItem[] }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const [libraries, setLibraries] = useState<{ id?: string; name: string }[]>([])
  const [kb, setKb] = useState('')
  const [files, setFiles] = useState<string[]>([])
  const [file, setFile] = useState('')
  const [page, setPage] = useState('')
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const [checked, setChecked] = useState<Record<string, { url?: string; error?: string }>>({})
  const alive = useRef(true)
  const currentSources = useRef(sources)
  useEffect(() => { currentSources.current = sources }, [sources])
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])
  useEffect(() => {
    if (!open) return
    let alive = true
    getStudySourceLibraries(workspace).then(data => { if (alive) setLibraries(data.items.filter(item => item.available !== false && (!item.content_workspace_id || item.content_workspace_id === workspace))) }).catch(err => { if (alive) setError(err) })
    return () => { alive = false }
  }, [open, workspace])
  useEffect(() => {
    if (!kb) return
    let alive = true
    getStudySourceFiles(kb, workspace).then(data => { if (alive) setFiles(data.files.map(item => item.name).filter(name => originalExtension.test(name))) }).catch(err => { if (alive) setError(err) })
    return () => { alive = false }
  }, [kb, workspace])
  async function add() {
    setBusy(true); setError(null)
    try {
      const receipt = await resolveStudySource(kb, file, page && pagedOriginalExtension.test(file) ? Number(page) - 1 : undefined, workspace)
      if (!alive.current) return
      if (!currentSources.current.some(source => JSON.stringify(source) === JSON.stringify(receipt.source_ref))) onChange?.([...currentSources.current, receipt.source_ref])
      setOpen(false)
    } catch (err) { if (alive.current) setError(err) } finally { if (alive.current) setBusy(false) }
  }
  async function check(source: SourceRef) {
    const key = JSON.stringify(source)
    try {
      const data = await checkStudySources([source], workspace)
      const item = data.items[0]
      const url = item?.url ? new URL(item.url, window.location.origin) : null
      const sameReference = item?.source_ref?.origin_account === source.origin_account && item?.source_ref?.kb_ref === source.kb_ref && item?.source_ref?.document_key === source.document_key && item?.source_ref?.source_digest === source.source_digest && item?.source_ref?.page_index === source.page_index
      const safe = source.origin_account && sameReference && item?.available && url?.origin === window.location.origin && url.pathname.startsWith('/api/knowledge-bases/') && url.searchParams.get('source_digest') === source.source_digest
      setChecked(current => ({ ...current, [key]: safe ? { url: scopedUrl(url.pathname + url.search + url.hash, workspace) } : { error: t('Original changed or unavailable. The saved reference has been kept.') } }))
    } catch { setChecked(current => ({ ...current, [key]: { error: t('Original changed or unavailable. The saved reference has been kept.') } })) }
  }
  return <section className="min-w-0 space-y-3">
    <div className="flex items-center justify-between gap-2"><h3 className="text-sm font-semibold">{t('Linked originals')}</h3>{sources.length > 0 && <span className="rounded-full bg-[var(--muted)] px-2 py-0.5 text-[11px] tabular-nums text-[var(--muted-foreground)]">{sources.length}</span>}</div>
    <p className="text-xs leading-6 text-[var(--muted-foreground)]">{t('Links keep the saved file version. Changed or deleted files will not silently open a replacement.')}</p>
    {sources.map((source, index) => { const state = checked[JSON.stringify(source)] ?? (initialChecks?.some(item => JSON.stringify(item.source_ref) === JSON.stringify(source) && !item.available) ? { error: t('Original changed or unavailable. The saved reference has been kept.') } : undefined); return <div key={`${source.source_digest}:${index}`} className="min-w-0 space-y-2 rounded-xl border border-[var(--border)] bg-[var(--muted)]/20 p-3.5"><p className="break-all text-sm font-medium leading-6">{source.document_key}{source.page_index !== undefined && pagedOriginalExtension.test(source.document_key) ? ` · ${presentationExtension.test(source.document_key) ? t('Slide') : t('Page')} ${source.page_index + 1}` : ''}</p><p className="font-mono text-[11px] text-[var(--muted-foreground)]">{source.source_digest.slice(0, 12)}</p>{!source.origin_account && <p className="text-sm leading-6">{t('This older source link must be selected again before it can be opened.')}</p>}<div className="flex flex-wrap gap-1.5"><button type="button" className={compactClass} onClick={() => void check(source)}>{t('Check saved original')}</button>{state?.url && <a className={compactClass} href={state.url} target="_blank" rel="noreferrer">{t('Open verified original')}</a>}{onChange && <button type="button" className={compactClass} onClick={() => onChange(sources.filter((_, item) => item !== index))}>{t('Remove link')}</button>}</div>{state?.error && <p role="alert" className="text-sm leading-6">{state.error}</p>}</div> })}
    {onChange && <button type="button" className={`${buttonClass} min-h-9 px-3 py-1.5 text-xs`} onClick={() => { setError(null); setOpen(value => !value) }} aria-expanded={open}>{t('Link an original file')}</button>}
    {open && <div className="min-w-0 space-y-3 rounded-xl border border-[var(--border)] bg-[var(--muted)]/20 p-3.5"><StudyField label={t('Source library')}><select className={inputClass} value={kb} onChange={event => { setKb(event.target.value); setFile(''); setFiles([]); setPage('') }}><option value="">{t('Choose a library')}</option>{libraries.map(item => <option key={item.id || item.name} value={item.id || item.name}>{item.name}</option>)}</select></StudyField><StudyField label={t('Original file')}><select className={inputClass} value={file} onChange={event => { setFile(event.target.value); setPage('') }}><option value="">{t('Choose a file')}</option>{files.map(name => <option key={name}>{name}</option>)}</select></StudyField>{pagedOriginalExtension.test(file) && <StudyField label={presentationExtension.test(file) ? t('Slide') : t('Physical PDF page (optional)')}><input className={inputClass} type="number" min="1" step="1" value={page} onChange={event => setPage(event.target.value)} /></StudyField>}<button className={`${buttonClass} min-h-9 px-3 py-1.5 text-xs`} type="button" disabled={busy || !kb || !file || Boolean(page && (!Number.isSafeInteger(Number(page)) || Number(page) < 1))} onClick={() => void add()}>{busy ? t('Loading…') : t('Confirm source link')}</button></div>}
    <StudyFailure error={error} />
  </section>
}

export function StudyRelationsPanel({ kind, id, notebookId, workspace }: { kind: string; id: string; notebookId?: string; workspace: string }) {
  const { t } = useTranslation()
  const [data, setData] = useState<StudyRelations>()
  const [error, setError] = useState<unknown>(null)
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    let alive = true
    getStudyRelations(kind, id, notebookId, workspace).then(result => { if (alive) setData(result) }).catch(err => { if (alive) setError(err) })
    return () => { alive = false }
  }, [kind, id, notebookId, workspace, retry])
  const href = (view: string, values: Record<string, string>) => scopedUrl(`/learning/today?${new URLSearchParams({ view, ...values })}`, workspace)
  return <section className="min-w-0 space-y-3 rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5"><div className="flex items-center justify-between gap-2"><h3 className="text-sm font-semibold">{t('Related learning')}</h3>{data && <span className="rounded-full bg-[var(--muted)] px-2 py-0.5 text-[11px] tabular-nums text-[var(--muted-foreground)]">{data.notes.length + data.exercises.length + data.attempts.length}</span>}</div><StudyFailure error={error} />{Boolean(error) && <button className={compactClass} type="button" onClick={() => { setError(null); setRetry(value => value + 1) }}>{t('Retry')}</button>}{data && <>
    {(!data.complete || data.errors.length > 0) && <p role="alert" className="text-sm">{t('Some linked items are missing or unavailable. Existing links have been kept.')}</p>}
    <div className="flex min-w-0 flex-col gap-1.5">{data.notes.map(note => <Link className="flex min-h-11 min-w-0 flex-wrap items-center gap-x-1.5 gap-y-0.5 rounded-lg px-2.5 py-2 text-sm leading-6 transition-colors hover:bg-[var(--muted)]/45 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]" key={`${note.notebook_id}:${note.id}`} href={note.type === 'manual' ? href('note', { notebook: note.notebook_id, record: note.id }) : scopedUrl(`/notebooks/${encodeURIComponent(note.notebook_id)}#record-${encodeURIComponent(note.id)}`, workspace)}><span className="sr-only">{t('Note')}: {note.title}</span><span aria-hidden className="shrink-0 text-[11px] uppercase tracking-wide text-[var(--muted-foreground)]">{t('Note')}:{' '}</span><span aria-hidden className="min-w-0 break-words">{note.title}</span></Link>)}{data.exercises.map(exercise => <Link className="flex min-h-11 min-w-0 flex-wrap items-center gap-x-1.5 gap-y-0.5 rounded-lg px-2.5 py-2 text-sm leading-6 transition-colors hover:bg-[var(--muted)]/45 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]" key={exercise.id} href={href('practice', { exercise: exercise.id })}><span className="sr-only">{t('Practice')}: {exercise.question}</span><span aria-hidden className="shrink-0 text-[11px] uppercase tracking-wide text-[var(--muted-foreground)]">{t('Practice')}:{' '}</span><span aria-hidden className="min-w-0 break-words">{exercise.question}</span></Link>)}{data.attempts.map(attempt => <Link className="flex min-h-11 min-w-0 flex-wrap items-center gap-x-1.5 gap-y-0.5 rounded-lg px-2.5 py-2 text-sm leading-6 transition-colors hover:bg-[var(--muted)]/45 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]" key={attempt.id} href={href('attempt', { attempt: attempt.id })}><span className="sr-only">{t('Answer history')}: {attempt.question}</span><span aria-hidden className="shrink-0 text-[11px] uppercase tracking-wide text-[var(--muted-foreground)]">{t('Answer history')}:{' '}</span><span aria-hidden className="min-w-0 break-words">{attempt.question}</span></Link>)}</div>
    {!data.notes.length && !data.exercises.length && !data.attempts.length && data.complete && <p className="text-sm text-[var(--muted-foreground)]">{t('No related learning yet.')}</p>}
    {data.sources.length > 0 && <StudySources sources={data.sources.map(item => item.source_ref)} initialChecks={data.sources} workspace={workspace} />}
  </>}</section>
}

'use client'

import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Download } from 'lucide-react'
import { createNotebook, getNotebook, listNotebooks, type NotebookRecordItem, type NotebookSummary } from '@/lib/notebook-api'
import { saveManualNote, type SourceRef, type NoteLink } from '@/lib/manual-study-api'
import { beginStudyDraftSave, endStudyDraftSave, clearStudyDraft, manualDraftKey, readStudyDraft, rebaseStudyDraftAfterSave, useStudyDraft, writeStudyDraft, type DraftIdentity, type StudyDraftData } from '@/lib/manual-study-drafts'
import Link from 'next/link'
import { scopedUrl } from '@/lib/workspace-scope'
import { StudyMarkdownEditor } from './StudyMarkdownEditor'
import { StudyTags, StudySources, StudyRelationsPanel, storedStudyTag } from './StudyLinks'
import { buttonClass, primaryClass, inputClass, panelClass, StudyField, DraftStatus, StudyFailure, exportStudyMarkdown, eyebrowClass, compactClass, compactActiveClass } from './shared'
import { PRODUCT_NAME } from '@/lib/product-brand'

export function ManualNotes({ identity, notebookId, recordId, fromAttempt, onSelectNotebook, onDone }: {
  identity: DraftIdentity; notebookId?: string; recordId?: string; fromAttempt?: string
  onSelectNotebook: (id: string) => void; onDone: () => void
}) {
  const { t } = useTranslation()
  const [notebooks, setNotebooks] = useState<NotebookSummary[]>([])
  const [record, setRecord] = useState<NotebookRecordItem>()
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<unknown>(null)
  const [reload, setReload] = useState(0)
  const [creating, setCreating] = useState(false)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const alive = useRef(true)
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])
  useEffect(() => {
    let current = true
    Promise.all([listNotebooks(identity.workspace), notebookId ? getNotebook(notebookId, identity.workspace) : Promise.resolve(null)])
      .then(([items, notebook]) => {
        if (!current) return
        setNotebooks(items)
        if (recordId) {
          const found = notebook?.records.find(item => item.id === recordId)
          if (!found || found.type !== 'manual') throw new Error(t('This manual note could not be opened.'))
          setRecord(found)
        }
      }).catch(err => { if (current) setError(err) }).finally(() => { if (current) setLoading(false) })
    return () => { current = false }
  }, [identity.workspace, notebookId, recordId, reload, t])
  const create = async (event: React.FormEvent) => {
    event.preventDefault()
    if (!name.trim() || busy) return
    setBusy(true); setError(null)
    try {
      const item = await createNotebook({ name: name.trim() }, identity.workspace)
      if (alive.current) onSelectNotebook(item.id)
    } catch (err) { if (alive.current) setError(err) }
    finally { if (alive.current) setBusy(false) }
  }
  if (loading) return <p role="status">{t('Loading notebooks…')}</p>
  if (error) return <div className="space-y-4"><StudyFailure error={error} /><button className={buttonClass} onClick={() => { setLoading(true); setError(null); setReload(n => n + 1) }}>{t('Retry')}</button><button className={buttonClass} onClick={onDone}>{t('Back to today')}</button></div>
  const selected = notebooks.find(item => item.id === notebookId && !item.unreadable)
  if (notebookId && !selected) return <div className="space-y-4"><p role="alert">{t('This notebook is unavailable. Your draft has not been deleted.')}</p><button className={buttonClass} onClick={() => onSelectNotebook('')}>{t('Choose a notebook')}</button></div>
  if (selected) return <NoteEditor identity={{ ...identity, kind: 'note', notebook: selected.id, record: recordId || 'new', entity: fromAttempt ? `attempt:${fromAttempt}` : 'new' }} notebook={selected} record={record} onDone={onDone} onChangeNotebook={() => onSelectNotebook('')} />
  return <div className="mx-auto max-w-4xl space-y-8">
    <header className="max-w-3xl">
      <p className={`flex items-center gap-2 ${eyebrowClass}`}>{PRODUCT_NAME} · {t('Note')}</p>
      <h2 className="mt-3 font-serif text-2xl font-semibold tracking-[-0.01em] sm:text-3xl">{t('Choose a notebook')}</h2>
      <p className="mt-3 text-sm leading-7 text-[var(--muted-foreground)]">{t('Your notes are stored in the same notebooks as the rest of your learning. Choose one, or explicitly create a new one.')}</p>
    </header>
    <div className="grid min-w-0 gap-2 sm:grid-cols-2">{notebooks.filter(item => !item.unreadable).map(item => <button key={item.id} type="button" className="group flex min-h-14 min-w-0 items-center justify-between gap-3 rounded-xl border border-[var(--border)] bg-[var(--card)] px-4 py-3 text-left transition-colors hover:border-[var(--primary)]/40 hover:bg-[var(--muted)]/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]" onClick={() => onSelectNotebook(item.id)}><span className="min-w-0 break-words text-sm font-medium">{item.name}</span><span aria-hidden className="text-[var(--muted-foreground)] transition-transform group-hover:translate-x-0.5">→</span></button>)}</div>
    {!notebooks.length && <p className="rounded-xl border border-dashed border-[var(--border)] px-4 py-6 text-sm text-[var(--muted-foreground)]">{t('No notebooks yet.')}</p>}
    <div className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-5 sm:p-6">
      <button type="button" className={creating ? compactActiveClass : notebooks.length ? compactClass : primaryClass} onClick={() => setCreating(value => !value)} aria-expanded={creating}>{t('Create a notebook')}</button>
      {creating && <form className="mt-4 max-w-md space-y-3" onSubmit={event => void create(event)}><StudyField label={t('Notebook name')}><input required maxLength={200} className={inputClass} value={name} onChange={event => setName(event.target.value)} /></StudyField><button type="submit" disabled={busy || !name.trim()} className={primaryClass}>{busy ? t('Creating…') : t('Create and select notebook')}</button></form>}
    </div>
  </div>
}

export function NoteEditor({ identity, notebook, record, onDone, onChangeNotebook }: {
  identity: DraftIdentity; notebook: NotebookSummary; record?: NotebookRecordItem; onDone: () => void; onChangeNotebook: () => void
}) {
  const { t } = useTranslation()
  const key = manualDraftKey(identity)
  const snapshot = useStudyDraft(key)
  const initial: StudyDraftData = { topic: typeof record?.metadata?.topic === 'string' ? record.metadata.topic : '',
    title: record?.title || '', output: record?.output || '', containsAiContent: record?.metadata?.contains_ai_content === true,
    tags: Array.isArray(record?.metadata?.tags) ? record.metadata.tags as string[] : [], relatedExercises: Array.isArray(record?.metadata?.related_exercises) ? record.metadata.related_exercises as string[] : [], relatedAttempts: Array.isArray(record?.metadata?.related_attempts) ? record.metadata.related_attempts as string[] : [], relatedNotes: Array.isArray(record?.metadata?.related_notes) ? record.metadata.related_notes as NoteLink[] : [], sources: Array.isArray(record?.metadata?.sources) ? record.metadata.sources as SourceRef[] : [],
    notebookId: notebook.id, recordId: record?.id, expectedRevision: record?.revision ?? (record ? 1 : undefined) }
  const data = snapshot.entry?.data ?? initial
  const [error, setError] = useState<unknown>(null)
  const [localBusy, setBusy] = useState(false)
  const busy = localBusy || Boolean(snapshot.entry && snapshot.pending?.lineageId === snapshot.entry.lineageId)
  const [saved, setSaved] = useState(0)
  const [showRelations, setShowRelations] = useState(false)
  const alive = useRef(true)
  const submitting = useRef(false)
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])
  const change = (patch: Partial<StudyDraftData>) => {
    setSaved(0); setError(null)
    try { writeStudyDraft(key, { ...(readStudyDraft(key).entry?.data ?? initial), ...patch }) }
    catch (err) { setError(err) }
  }
  const save = async (event: React.FormEvent) => {
    event.preventDefault()
    if (submitting.current || snapshot.issue === 'conflict') return
    let captured
    try { captured = writeStudyDraft(key, data) } catch (err) { setError(err); return }
    if (!captured.data.title?.trim() || !captured.data.output?.trim()) return
    if (!beginStudyDraftSave(key, captured)) return
    submitting.current = true; setBusy(true); setError(null)
    try {
      const savedRecord = await saveManualNote({ requestId: captured.requestId, notebookId: notebook.id, recordId: captured.data.recordId,
        expectedRevision: captured.data.expectedRevision, title: captured.data.title, output: captured.data.output,
        topic: captured.data.topic, containsAiContent: captured.data.containsAiContent === true,
        tags: captured.data.tags?.map(storedStudyTag), relatedExercises: captured.data.relatedExercises, relatedAttempts: captured.data.relatedAttempts, relatedNotes: captured.data.relatedNotes, sources: captured.data.sources }, identity.workspace)
      const cleared = clearStudyDraft(key, captured.requestId)
      if (!cleared && alive.current) rebaseStudyDraftAfterSave(key, captured, { recordId: savedRecord.id, expectedRevision: savedRecord.revision ?? 1 })
      if (alive.current) setSaved(Date.now() / 1000)
    } catch (err) { if (alive.current) setError(err) }
    finally { endStudyDraftSave(key, captured.requestId); submitting.current = false; if (alive.current) setBusy(false) }
  }
  if (saved && !snapshot.entry) return <section className="mx-auto max-w-3xl" role="status">
    <p className={`flex items-center gap-2 ${eyebrowClass}`}>{PRODUCT_NAME} · {t('Note')}</p>
    <h2 className="mt-3 font-serif text-2xl font-semibold tracking-[-0.01em] sm:text-3xl">{t('Note saved')}</h2>
    <div className="mt-6 space-y-4 rounded-2xl border border-[var(--border)] bg-[var(--card)] p-5 sm:p-7">
      <p className="break-words font-medium">{notebook.name}</p>
      <p className="text-sm leading-7">{t('Submitted to this device at {{time}}', { time: new Date(saved * 1000).toLocaleString() })}</p>
      <p className="text-sm leading-6 text-[var(--muted-foreground)]">{t('You can also open this note from Notebooks.')}</p>
      <button className={primaryClass} onClick={onDone}>{t('Back to today')}</button>
    </div>
  </section>
  const templates = [
    { label: 'Concept note', body: t('template.concept') },
    { label: 'Reading note', body: t('template.reading') },
    { label: 'Question analysis', body: t('template.analysis') },
  ]
  return <form className="space-y-6" onSubmit={event => void save(event)}>
    <header className="flex flex-wrap items-start justify-between gap-4">
      <div className="max-w-3xl">
        <p className={`flex items-center gap-2 ${eyebrowClass}`}>{PRODUCT_NAME} · {t('Note')}</p>
        <h2 className="mt-3 font-serif text-2xl font-semibold tracking-[-0.01em] sm:text-3xl">{record ? t('Edit learning note') : t('Write a learning note')}</h2>
        <p className="mt-2 break-words text-sm text-[var(--muted-foreground)]">{notebook.name}</p>
      </div>
      {!record && <button type="button" className={`${compactClass} shrink-0`} onClick={onChangeNotebook}>{t('Change notebook')}</button>}
    </header>
    <fieldset disabled={snapshot.issue === 'conflict'} className="grid min-w-0 gap-6 lg:grid-cols-[minmax(0,1fr)_19rem] lg:items-start">
      <div className="min-w-0 space-y-5">
        <StudyField label={t('Note title')}><input className={`${inputClass} text-lg`} required maxLength={200} value={data.title || ''} onChange={event => change({ title: event.target.value })} /></StudyField>
        {!data.output && <div className="flex flex-wrap items-center gap-1.5">{templates.map(template => <button key={template.label} type="button" className={compactClass} onClick={() => change({ output: template.body })}>{t(template.label)}</button>)}</div>}
        <StudyMarkdownEditor label={t('Note content (Markdown)')} required rows={16} maxLength={80000} value={data.output || ''} onChange={output => change({ output })} />
      </div>
      <aside className="min-w-0 space-y-5 rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
        <p className={eyebrowClass}>{t('Details')}</p>
        <StudyField label={t('Topic (optional)')}><input className={inputClass} maxLength={200} value={data.topic} onChange={event => change({ topic: event.target.value })} /></StudyField>
        <StudyTags tags={data.tags || []} text={data.tagText} onChange={(tags, tagText) => change({ tags, tagText })} />
        <div className="border-t border-[var(--border)] pt-4"><StudySources sources={data.sources || []} onChange={sources => change({ sources })} workspace={identity.workspace} /></div>
        <label className="flex min-h-10 items-start gap-2 border-t border-[var(--border)] pt-4 text-xs leading-5 text-[var(--muted-foreground)]"><input type="checkbox" className="mt-0.5 accent-[var(--primary)]" checked={data.containsAiContent === true} onChange={event => change({ containsAiContent: event.target.checked })} />{t('This note includes AI-generated content')}</label>
      </aside>
    </fieldset>
    {(record?.id || data.recordId) && <div className="space-y-3"><div className="flex flex-wrap gap-2"><Link className={`${buttonClass} min-h-9 px-3 py-1.5 text-xs`} href={scopedUrl(`/learning/today?view=practice&from_notebook=${encodeURIComponent(notebook.id)}&from_note=${encodeURIComponent(record?.id || data.recordId || '')}`, identity.workspace)}>{t('Create a self-test question from this note')}</Link><button className={compactClass} type="button" onClick={() => setShowRelations(value => !value)} aria-expanded={showRelations}>{t('Related learning')}</button></div>{showRelations && <StudyRelationsPanel kind="note" id={record?.id || data.recordId || ''} notebookId={notebook.id} workspace={identity.workspace} />}</div>}
    <DraftStatus snapshot={snapshot} draftKey={key} onDiscard={onDone} />
    {Boolean(saved) && snapshot.entry && <p role="status" className="text-sm leading-6">{t('The submitted version is saved. The draft currently on screen has been kept.')}</p>}
    <StudyFailure error={error} revisionConflict />
    <div className="sticky bottom-0 z-10 -mx-1 flex flex-wrap items-center gap-2 border-t border-[var(--border)] bg-[var(--background)]/95 px-1 py-3 backdrop-blur"><button type="submit" className={primaryClass} disabled={busy || snapshot.issue === 'conflict' || !data.title?.trim() || !data.output?.trim()}>{busy ? t('Saving…') : t('Save learning note')}</button><button type="button" aria-label={t('Export as Markdown')} className={`${buttonClass} px-3 sm:px-4`} disabled={!data.output?.trim()} onClick={() => exportStudyMarkdown(data.title || '', `# ${data.title || ''}\n\n${data.output || ''}`)}><Download size={16} aria-hidden /><span className="hidden sm:inline">{t('Export as Markdown')}</span></button><button type="button" className={buttonClass} onClick={onDone}>{t('Back to today')}</button></div>
  </form>
}

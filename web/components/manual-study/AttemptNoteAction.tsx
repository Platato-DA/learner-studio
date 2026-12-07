'use client'

import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import MarkdownRenderer from '@/components/common/MarkdownRenderer'
import { listNotebooks, type NotebookSummary } from '@/lib/notebook-api'
import { type ManualAttempt } from '@/lib/manual-study-api'
import { manualDraftKey, readStudyDraft, writeStudyDraft, type DraftIdentity } from '@/lib/manual-study-drafts'
import type { StudyNavigate } from './StudyLibrary'
import { buttonClass, inputClass, StudyField, StudyFailure } from './shared'

export function AttemptNoteAction({ attempt, identity, navigate }: { attempt: ManualAttempt; identity: DraftIdentity; navigate: StudyNavigate }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const [notebooks, setNotebooks] = useState<NotebookSummary[]>([])
  const [notebook, setNotebook] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const markdown = `# ${attempt.question}\n\n## ${t('Your answer')}\n\n${attempt.answer}\n\n## ${t('Reflection')}\n\n${attempt.reflection || ''}`
  async function show() {
    setOpen(true)
    try { setNotebooks(await listNotebooks(identity.workspace)) } catch (err) { setError(err) }
  }
  function prepare() {
    const key = manualDraftKey({ ...identity, kind: 'note', entity: `attempt:${attempt.id}`, notebook })
    try {
      if (!readStudyDraft(key).entry) writeStudyDraft(key, { topic: attempt.topic, title: attempt.question.slice(0, 200), output: markdown,
        notebookId: notebook, relatedExercises: [attempt.exercise_id], relatedAttempts: [attempt.id], tags: attempt.tags || [], sources: attempt.sources || [], containsAiContent: false })
      navigate('note', { notebook, from_attempt: attempt.id })
    } catch (err) { setError(err) }
  }
  return <div className="mt-4 space-y-3"><button type="button" className={buttonClass} onClick={() => void show()}>{t('Make a note from my answer')}</button>{open && <section className="min-w-0 space-y-3 rounded-lg border border-[var(--border)] p-3"><p className="text-sm">{t('Review your own answer and reflection below. Confirm before opening a note draft; nothing has been submitted yet.')}</p><div className="max-h-80 min-w-0 overflow-auto [overflow-wrap:anywhere]"><MarkdownRenderer enableMath enableMermaid={false} content={markdown} variant="prose" allowHtml={false} enableImages={false} /></div><StudyField label={t('Choose a notebook')}><select className={inputClass} value={notebook} onChange={event => setNotebook(event.target.value)}><option value="">{t('Choose a notebook')}</option>{notebooks.filter(book => !book.unreadable).map(book => <option key={book.id} value={book.id}>{book.name}</option>)}</select></StudyField><label className="flex min-h-11 items-center gap-2 text-sm"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />{t('I have reviewed this text and want to prepare a note draft.')}</label><button className={buttonClass} type="button" disabled={!notebook || !confirmed} onClick={prepare}>{t('Confirm and open note draft')}</button><StudyFailure error={error} /></section>}</div>
}

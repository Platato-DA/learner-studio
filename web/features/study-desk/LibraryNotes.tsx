'use client'

import { useRef, useState } from 'react'
import Modal from '@/components/common/Modal'
import AnswerEvidenceMarkdown from '@/components/common/AnswerEvidenceMarkdown'
import { CourseCitationSources } from '@/features/chat/messages/CourseCitationCards'
import { CourseCitationDialog } from '@/features/learner-studio/CourseCitationDialog'
import { useSpaceCopy } from '@/features/learner-studio/space-copy'
import { useWorkbenchCopy } from '@/features/learner-studio/workbench-copy'
import { fieldClass, primaryClass, secondaryClass } from '@/features/learner-studio/shared'
import { readAnswerSegments, savedCourseCitationGroups, type CourseCitation } from '@/lib/course-citations'
import { updateNotebookRecord } from '@/lib/notebook-api'
import { randomUuid } from '@/lib/random-uuid'
import { studyLibraryApi, studyRequest, StudyRequestError, type LibraryCitation, type LibraryNote } from './api'
import { OutputActions } from './OutputActions'
import { noteMarkdown } from './output-markdown'
import { readDeskState, writeDeskState } from './state'

export type SavedAnswer = { id: number; session: string }
type NoteDraft = { title: string; requestId?: string }
type NoteReceipt = { library_id: string; notebook_id: string; record_id: string; session_id: string; message_id: number }

export function SaveLibraryNote({ library, workspace, deviceKey, answer, onClose, onSave }: {
  library: string; workspace: string; deviceKey: string; answer: SavedAnswer
  onClose: () => void; onSave: () => void
}) {
  const { copy } = useSpaceCopy()
  const storageKey = `${deviceKey}:note:${answer.session}:${answer.id}`
  const [draft, setDraft] = useState(() => readDeskState<NoteDraft>(storageKey, { title: '' }))
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [rejected, setRejected] = useState(false)
  const pending = useRef(false)

  function updateDraft(next: NoteDraft) {
    writeDeskState(storageKey, next)
    setDraft(next)
  }

  async function save() {
    if (pending.current) return
    pending.current = true
    setBusy(true)
    setError('')
    setRejected(false)
    const requestId = draft.requestId ?? randomUuid()
    updateDraft({ ...draft, requestId })
    try {
      const receipt = await studyRequest<NoteReceipt>(`${studyLibraryApi(library)}/notes`, workspace, {
        session_id: answer.session,
        message_id: answer.id,
        request_id: requestId,
        title: draft.title.trim(),
      })
      if (receipt.library_id !== library || receipt.session_id !== answer.session || receipt.message_id !== answer.id ||
        !receipt.notebook_id || !receipt.record_id) {
        throw new Error(copy('保存回执未确认这条回答。可重试。', 'The receipt did not confirm this answer. Try again.'))
      }
      updateDraft({ title: '' })
      onSave()
    } catch (reason) {
      setRejected(reason instanceof StudyRequestError && [400, 409, 422].includes(reason.status))
      setError(reason instanceof Error ? reason.message : String(reason))
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  return <Modal isOpen title={copy('存为本库笔记', 'Save to library notes')}
    onClose={() => { if (!pending.current) onClose() }} closeButtonDisabled={busy}>
    <form className="space-y-3 p-4" onSubmit={event => { event.preventDefault(); void save() }}>
      <label className="block text-sm">{copy('笔记标题', 'Note title')}
        <input data-autofocus className={`${fieldClass} mt-1`} value={draft.title} maxLength={200}
          readOnly={Boolean(draft.requestId)} placeholder={copy('留空时使用问题作标题', 'Use the question as the title')}
          onChange={event => updateDraft({ title: event.target.value })} />
      </label>
      {error && <p role="alert" className="break-words text-sm text-[var(--destructive)]">{error}</p>}
      <div className="flex flex-wrap gap-2">
        <button className={primaryClass} disabled={busy} aria-busy={busy}>
          {busy ? copy('正在保存…', 'Saving…') : draft.requestId ? copy('重试保存', 'Retry save') : copy('保存笔记', 'Save note')}
        </button>
        {rejected && <button type="button" className={secondaryClass} onClick={() => {
          updateDraft({ title: draft.title }); setError(''); setRejected(false)
        }}>{copy('编辑标题', 'Edit title')}</button>}
      </div>
    </form>
  </Modal>
}

export function LibraryNoteView({ note, workspace, notebook, onSaved, citing, onClose, openCitation }: {
  note: LibraryNote; workspace: string; notebook?: string | null; onSaved?: () => void; citing: boolean; onClose: () => void; openCitation: (citation: LibraryCitation) => void
}) {
  const { copy } = useSpaceCopy()
  const workbenchCopy = useWorkbenchCopy()
  const [courseSource, setCourseSource] = useState<{ course: string; citation: CourseCitation } | null>(null)
  const [edit, setEdit] = useState(false)
  const [title, setTitle] = useState(note.title)
  const [body, setBody] = useState(note.output || note.summary || '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const saving = useRef(false)
  async function saveEdit() {
    if (!notebook || !note.revision || saving.current) return
    saving.current = true; setBusy(true); setError('')
    try {
      await updateNotebookRecord(notebook, note.id, { title, output: body, expected_revision: note.revision }, workspace)
      onSaved?.()
    } catch {
      setError(copy('修改未保存。可以复制草稿，重新打开笔记以核对最新版本。', 'Changes were not saved. Copy your draft and reopen the latest version.'))
    } finally { saving.current = false; setBusy(false) }
  }
  const originalSources = savedCourseCitationGroups(note.metadata?.original_answer_course_citations)
  const courseChips = (groups: Map<string, CourseCitation[]>) => [...groups].map(([course, citations]) =>
    <CourseCitationSources key={course} course={course} citations={citations}
      onOpenCitation={citation => setCourseSource({ course, citation })} />)
  return <>
    <Modal isOpen suspended={citing || Boolean(courseSource)} title={note.title} onClose={onClose}>
      {edit ? <form className="space-y-3 p-4" onSubmit={event => { event.preventDefault(); void saveEdit() }}>
        <label className="block text-sm">{copy('标题', 'Title')}<input data-autofocus className={fieldClass} required maxLength={200} value={title} onChange={event => setTitle(event.target.value)} /></label>
        <label className="block text-sm">{copy('正文', 'Note text')}<textarea className={fieldClass} required rows={6} value={body} onChange={event => setBody(event.target.value)} /></label>
        {error && <p role="alert">{error}</p>}
        <button className={primaryClass} disabled={busy || !title.trim() || !body.trim()}>{copy('保存', 'Save')}</button>
        <button type="button" className={secondaryClass} disabled={busy} onClick={() => setEdit(false)}>{copy('取消', 'Cancel')}</button>
      </form> : <div className="space-y-3 p-4 text-sm">
        <LibraryNoteText note={note} />
        <OutputActions text={noteMarkdown(note, { source: copy('原文摘录', 'Source excerpt'), model: copy('模型讲解', 'Model explanation') })} title={note.title} record={{
          kind: 'note', title: note.title, body: note.output ?? note.summary ?? '', citations: note.citations,
          answer_segments: note.metadata?.answer_segments, course_citations: note.metadata?.course_citations, original_answer_course_citations: note.metadata?.original_answer_course_citations,
        }} />
        {notebook && note.revision && onSaved && <button type="button" className={secondaryClass} onClick={() => setEdit(true)}>{copy('编辑笔记', 'Edit note')}</button>}
        <div className="flex flex-wrap gap-2 empty:hidden">
          {note.citations.map((citation, index) => <button type="button" className={`${secondaryClass} max-w-full break-words text-left`}
            key={citation.id || index} aria-haspopup="dialog" onClick={() => openCitation(citation)}>
            {copy('出处', 'Source')} {citation.id?.replace(/^ev/, '') || index + 1} · {citation.title}
          </button>)}
        </div>
        {courseChips(savedCourseCitationGroups(note.metadata?.course_citations))}
        {note.metadata?.edited_answer === true && originalSources.size > 0 &&
          <section aria-label={workbenchCopy.originalAnswerSources} className="rounded-lg border border-[var(--border)] px-3 pb-3 pt-2">
            <h4 className="font-medium">{workbenchCopy.originalAnswerSources}</h4>
            {courseChips(originalSources)}
          </section>}
      </div>}
    </Modal>
    {courseSource && <CourseCitationDialog course={courseSource.course} citation={courseSource.citation}
      exactLocation workspace={workspace} onClose={() => setCourseSource(null)} />}
  </>
}

export function LibraryNoteText({ note }: { note: LibraryNote }) {
  const { copy } = useSpaceCopy()
  const labels = { source: copy('原文摘录', 'Source excerpt'), model: copy('模型讲解', 'Model explanation') }
  const content = (note.output || note.summary || '').replace(/\[\[ev:(\d+)\]\]/g, '[$1]')
  const segments = readAnswerSegments(note.metadata?.answer_segments).map(segment => ({
    ...segment,
    text: segment.text.replace(/\[\[ev:(\d+)\]\]/g, '[$1]'),
  }))
  return <AnswerEvidenceMarkdown content={content} segments={segments} labels={labels} />
}

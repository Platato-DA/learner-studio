'use client'

import { useRef, useState } from 'react'
import Link from 'next/link'
import Modal from '@/components/common/Modal'
import { fieldClass, primaryClass, secondaryClass } from '@/features/learner-studio/shared'
import { useSpaceCopy } from '@/features/learner-studio/space-copy'
import { randomUuid } from '@/lib/random-uuid'
import { scopedUrl } from '@/lib/workspace-scope'
import { studyLibraryApi, studyRequest, StudyRequestError, type LibrarySource } from './api'
import { studySelection } from './output-api'
import { outputFailure } from './output-feedback'

type Receipt = { status: string; record_id?: string; notebook_id?: string; reason_code?: string }

export function CreateLibraryNote({ library, workspace, selected, refreshing, onSaved }: {
  library: string; workspace: string; selected: LibrarySource[]; refreshing: boolean; onSaved: () => void
}) {
  const { copy, language } = useSpaceCopy()
  const [editing, setEditing] = useState(false)
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')
  const [feedback, setFeedback] = useState('')
  const [modelMissing, setModelMissing] = useState(false)
  const [busy, setBusy] = useState(false)
  const pending = useRef(false)
  const request = useRef<{ input: string; id: string } | null>(null)
  async function save(generate: boolean) {
    if (pending.current) return
    const data = generate ? { select: selected.map(studySelection), language } : { title: title.trim(), body }
    const input = JSON.stringify([library, workspace, generate, data])
    if (request.current?.input !== input) request.current = { input, id: randomUuid() }
    pending.current = true
    setBusy(true); setFeedback(''); setModelMissing(false)
    try {
      const receipt = await studyRequest<Receipt>(`${studyLibraryApi(library)}/outputs/notes${generate ? '/generate' : ''}`, workspace,
        { ...data, request_id: request.current.id })
      if (receipt.status !== 'ready' || !receipt.record_id || !receipt.notebook_id) {
        setFeedback(outputFailure(receipt.reason_code || receipt.status, copy))
        setModelMissing(receipt.reason_code === 'model_unavailable')
        request.current = null
        return
      }
      request.current = null
      if (!generate) { setEditing(false); setTitle(''); setBody('') }
      setFeedback(copy('笔记已保存。', 'Note saved.')); onSaved()
    } catch (error) {
      if (error instanceof StudyRequestError && error.code) {
        setFeedback(outputFailure(error.code, copy))
        setModelMissing(error.code === 'model_unavailable')
      } else {
        setFeedback(copy('未收到保存确认，请重试。', 'Saving was not confirmed. Try again.'))
      }
    } finally { pending.current = false; setBusy(false) }
  }
  const feedbackRow = feedback && <p role="status" className="text-sm">{feedback}
    {modelMissing && <Link href={scopedUrl('/settings/llm', workspace)} className="ml-2 underline">{copy('连接模型', 'Connect a model')}</Link>}
  </p>
  return <>
    <div className="flex flex-wrap gap-2">
      <button type="button" className={primaryClass} disabled={busy || refreshing || !selected.length} onClick={() => void save(true)}>
        {busy && !editing ? copy('正在生成…', 'Generating…') : copy('生成笔记', 'Generate notes')}
      </button>
      <button type="button" className={secondaryClass} disabled={busy} onClick={() => { setEditing(true); setFeedback('') }}>{copy('新建笔记', 'New note')}</button>
    </div>
    {!editing && feedbackRow}
    {editing && <Modal isOpen title={copy('新建笔记', 'New note')} onClose={() => { if (!busy) setEditing(false) }} closeButtonDisabled={busy}>
      <form className="space-y-3 p-4" onSubmit={event => { event.preventDefault(); void save(false) }}>
        <label className="block text-sm">{copy('标题', 'Title')}<input data-autofocus required maxLength={200} className={fieldClass} value={title} onChange={event => setTitle(event.target.value)} /></label>
        <label className="block text-sm">{copy('正文', 'Note text')}<textarea required maxLength={80000} rows={6} className={fieldClass} value={body} onChange={event => setBody(event.target.value)} /></label>
        {feedbackRow}
        <button className={primaryClass} disabled={busy || !title.trim() || !body.trim()}>{copy('保存笔记', 'Save note')}</button>
      </form>
    </Modal>}
  </>
}

'use client'

import { useEffect, useState } from 'react'
import Modal from '@/components/common/Modal'
import { apiFetch } from '@/lib/api'
import type { CourseMaterialPage } from '@/lib/course-materials-api'
import { knowledgeBaseRoute } from '@/lib/resource-routes'
import { scopedUrl } from '@/lib/workspace-scope'
import { useSpaceCopy } from '@/features/learner-studio/space-copy'
import { secondaryClass } from '@/features/learner-studio/shared'
import { libraryMaterialPath, locateLibraryCitation, studyLibraryApi, studyRequest, StudyRequestError, type LibraryCitation, type LibraryNote, type LibraryNotebook, type LibrarySource, type LibraryView, type LocatedCitation } from './api'
import { LibraryNoteText } from './LibraryNotes'
import { httpHref } from './LibrarySources'
import { CitedPdfPage } from './CitedPdfPage'

type Reading = {
  status: string; text?: string; quote?: string; href?: string; page?: number; kind?: string
  online?: boolean; pdf?: string; pdfBytes?: ArrayBuffer; download?: boolean; dismissOnOpen?: boolean; note?: LibraryNote
  reindexRef?: string
}

async function readKnowledgeDocument(source: LibrarySource, located: LocatedCitation, citation: LibraryCitation,
  workspace: string, signal: AbortSignal): Promise<Reading> {
  const { file = '', digest = '' } = located.locator ?? {}
  const segments = file.split('/')
  if (!/^[a-f0-9]{64}$/.test(digest) || file.includes('\\') || segments.some(part => !part || part === '.' || part === '..')) {
    return { status: 'missing' }
  }
  const base = `/api/knowledge-bases/${encodeURIComponent(source.ref.kb_ref || source.ref_id)}`
  const filename = segments.map(encodeURIComponent).join('/')
  const query = new URLSearchParams({ source_digest: digest })
  const original = scopedUrl(`${base}/files/${filename}?${query}`, workspace)
  const pdf = /\.pdf$/i.test(file)
  const slide = /\.pptx$/i.test(file)
  const position = Number(located.locator?.page)
  const page = (pdf || slide) && Number.isSafeInteger(position) && position > 0 ? position : undefined
  const reading: Reading = {
    status: 'ok', quote: located.citation?.quote || citation.quote,
    page, kind: slide ? 'slide' : undefined, download: !pdf, dismissOnOpen: pdf,
    href: pdf && page ? `${original}#page=${page}` : original,
  }
  if (slide && page) query.set('page', String(page))
  const load = (url: string) => apiFetch(url, { cache: 'no-store', signal })
  const verified = (response: Response) => {
    if (!response.ok) throw new StudyRequestError(`Request failed (${response.status})`, response.status)
    if (response.headers.get('X-Source-Digest') !== digest) throw new StudyRequestError('Source version changed', 409)
    return response
  }

  if (!pdf) {
    const preview = await load(scopedUrl(`${base}/file-preview-text/${filename}?${query}`, workspace))
    if (preview.status !== 422) return { ...reading, text: await verified(preview).text() }
    // Some originals have no extractable text. Verify the file before
    // showing the saved excerpt or offering the version-pinned download.
  }
  const response = verified(await load(original))
  if (pdf && page) return { ...reading, pdf: original, pdfBytes: await response.arrayBuffer() }
  await response.body?.cancel()
  return { ...reading, page: undefined }
}

export function LibraryReader({ view, citation, workspace, close }: {
  view: LibraryView; citation: LibraryCitation; workspace: string; close: () => void
}) {
  const { copy } = useSpaceCopy()
  const [reading, setReading] = useState<Reading | null>(null)
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    const request = new AbortController()
    const source = view.sources.find(row => row.key === citation.source_key)
    async function read(): Promise<Reading> {
      if (citation.scope === 'web') {
        return { status: 'ok', quote: citation.quote, href: httpHref(citation.url), online: true }
      }
      const located: LocatedCitation = citation.point_id || citation.file || citation.record_id || citation.locator?.kind === 'document'
        ? await locateLibraryCitation(view.library.id, citation, workspace, request.signal)
        : { status: source?.ref.material_id && source?.ref.version ? 'ok' : 'missing', locator: citation.locator, citation }
      if (located.status !== 'ok') {
        const reindexRef = located.reason === 'kb_index_needs_refresh' && source?.kind === 'knowledge_base'
          ? source.ref.kb_ref || source.ref_id : undefined
        return { status: located.status, reindexRef }
      }
      const quote = located.citation?.quote
      if (located.locator?.kind === 'web') {
        return { status: 'ok', quote, href: httpHref(located.locator.url), online: true }
      }
      if (located.locator?.kind === 'document') {
        return source?.kind === 'knowledge_base'
          ? readKnowledgeDocument(source, located, citation, workspace, request.signal)
          : { status: 'missing' }
      }
      if (located.locator?.kind === 'record' && source?.kind === 'notebook') {
        const notebookId = source.ref.notebook_id || source.ref_id
        const notebook = await studyRequest<LibraryNotebook>(
          `${studyLibraryApi(`notebook:${notebookId}`)}/notes`, workspace, undefined, request.signal,
        )
        const recordId = located.locator.record_id
        const note = notebook.notebook_id === notebookId && notebook.records.find(record => record.id === recordId)
        if (!note) return { status: 'missing' }
        const pinned = citation.version || citation.revision || located.citation?.version
        return pinned && pinned !== String(note.revision || 1) ? { status: 'stale' } : { status: 'ok', note }
      }
      const { material_id: material, version } = source?.ref ?? {}
      const page = located.locator?.page || 1
      if (source && material && version) {
        const expected = citation.version || version
        const result = await studyRequest<{ version: string; page: CourseMaterialPage }>(
          libraryMaterialPath(view.library.id, material, source.key, expected, `/pages/${page}`),
          workspace, undefined, request.signal,
        )
        if (result.version !== expected) return { status: 'stale' }
        const original = scopedUrl(libraryMaterialPath(view.library.id, material, source.key, expected, '/original'), workspace)
        const pdf = source?.label.toLowerCase().endsWith('.pdf') ? original : undefined
        return { status: 'ok', page, quote, href: original, pdf, kind: source?.detail?.page_kind, text: result.page.text }
      }
      return { status: 'ok', quote, page: located.locator?.page }
    }
    void read().then(value => { if (!request.signal.aborted) setReading(value) })
      .catch(reason => {
        if (request.signal.aborted) return
        if (reason instanceof StudyRequestError && [403, 404, 409].includes(reason.status)) {
          setReading({ status: reason.status === 409 ? 'stale' : 'missing' })
        } else setError(reason.message || String(reason))
      })
    return () => request.abort()
  }, [view, citation, workspace, retry])

  const where = reading?.page
    ? reading.kind === 'slide' ? copy(`幻灯片 ${reading.page}`, `Slide ${reading.page}`) : copy(`第 ${reading.page} 页`, `Page ${reading.page}`)
    : ''
  return <Modal isOpen onClose={close} title={copy('查看出处', 'View source')} width="xl">
    <div className="space-y-3 p-4">
      <h4 className="break-words text-sm font-semibold">{reading?.note?.title || citation.title}{where ? ` · ${where}` : ''}</h4>
      {error ? <div role="alert" className="space-y-2 text-sm"><p>{error}</p><button className={secondaryClass}
        onClick={() => { setError(''); setRetry(value => value + 1) }}>{copy('重试', 'Try again')}</button></div> :
        reading ? reading.status === 'ok' ? <>
          {reading.quote && <blockquote className="border-l-2 border-[var(--studio-accent)] pl-3 text-sm leading-7">{reading.quote}</blockquote>}
          {reading.pdf && reading.page && <CitedPdfPage key={reading.pdf + reading.page} original={reading.pdf} page={reading.page} bytes={reading.pdfBytes} />}
          {reading.text && <p className="whitespace-pre-wrap break-words rounded-lg bg-[var(--muted)] p-3 text-sm leading-7">{reading.text}</p>}
          {reading.note && <LibraryNoteText note={reading.note} />}
          {reading.href &&
            <a href={reading.href} download={reading.download || undefined} target="_blank" rel="noreferrer" className={secondaryClass}
              onClick={reading.dismissOnOpen ? () => window.setTimeout(close, 0) : undefined}>
              {reading.online ? copy('打开原网页', 'Open original web page') : copy('打开原件', 'Open original file')}
            </a>}
        </> : reading.reindexRef ? <>
          <p role="status" className="text-sm">{copy(
            '无法核对这条出处的原件版本或所在页。请在知识库重新索引后再问。',
            'The original file version or page for this citation could not be verified. Re-index the knowledge base and ask again.',
          )}</p>
          <a href={scopedUrl(knowledgeBaseRoute(reading.reindexRef), workspace)} target="_blank" rel="noreferrer"
            className={secondaryClass}>{copy('打开知识库', 'Open knowledge base')}</a>
        </> : <p role="status" className="text-sm">{reading.status === 'stale'
          ? copy('原件已更新，这条引用已失效。', 'The original has changed. This citation is out of date.')
          : copy('当前资料库无法读取这条引用。', 'This citation cannot be opened from the current library.')}</p> :
        <p role="status" className="text-sm">{copy('正在核对出处…', 'Checking source…')}</p>}
    </div>
  </Modal>
}

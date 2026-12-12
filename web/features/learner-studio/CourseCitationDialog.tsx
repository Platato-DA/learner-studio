'use client'

import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { AlertTriangle, ChevronLeft, ChevronRight, FileText } from 'lucide-react'
import Modal from '@/components/common/Modal'
import type { CourseCitation } from '@/lib/course-citations'
import {
  courseMaterialOriginalUrl, getCourseMaterial, getMaterialPage, readPointEvidence,
  type EvidenceReading, type MaterialEvidence, type PageKind,
} from '@/lib/course-materials-api'
import { useStudioCopy, type StudioCopy } from './copy'
import { useSpaceCopy } from './space-copy'
import { CitationOcrWarning } from './CitationOcrWarning'
import { MaterialOriginalPdfViewer } from './MaterialOriginalPdfViewer'
import { secondaryClass } from './shared'

type OpenCitation = {
  citation: CourseCitation
  filename: string
  label: string
  quote: string
  notice: string
  /** The quote no longer matches the stored file: hold the page back on request. */
  stale: boolean
  /** The version the server reports for the stored file right now. */
  currentVersion: string
  /** The student asked to see the current file after a stale reading. */
  freshPage: boolean
  materialId: string
  page: number | null
  evidence: MaterialEvidence[]
  pageText: string
  images?: number
  visualRead?: boolean
  pageReason: string
  pageFailure: string
  loading: boolean
}

type CoursewareCopy = StudioCopy['courseware']

function failureText(error: unknown, materials: CoursewareCopy): string {
  const message = error instanceof Error ? error.message.trim() : ''
  return message || materials.loadFailure
}

async function readCitationPage(course: string, panel: OpenCitation, copy: CoursewareCopy): Promise<OpenCitation> {
  const result = { ...panel, loading: false, pageFailure: '' }
  if (!panel.materialId || !panel.page) return { ...result, pageFailure: copy.loadFailure }
  try {
    const payload = await getMaterialPage(course, panel.materialId, panel.page)
    const expectedVersion = panel.currentVersion || panel.citation.version
    if (!panel.freshPage && expectedVersion && payload.version !== expectedVersion) {
      // The file changed between reading the quote and reading the page.
      return { ...result, quote: '', stale: true, notice: copy.staleQuote, currentVersion: payload.version }
    }
    return {
      ...result,
      currentVersion: payload.version,
      pageText: [payload.page.text, payload.page.visual_text].filter(Boolean).join('\n\n'),
      visualRead: payload.page.visual_read,
      images: payload.page.images,
      pageReason: payload.page.status === 'available' ? '' : payload.page.reason,
    }
  } catch (error) {
    return { ...result, pageFailure: failureText(error, copy) }
  }
}

function pageReasonText(materials: CoursewareCopy, reason: string): string {
  return materials.reasons[reason as keyof CoursewareCopy['reasons']] ?? reason
}

export function locationLabel(materials: CoursewareCopy, kind: PageKind, page: number | null): string {
  return page ? materials.pageRef(kind, page) : ''
}

export type QuoteContext = { before: string; hit: string; after: string; found: boolean }

const CONTEXT_RADIUS = 80

function contextExcerpt(text: string, start: number, end: number): QuoteContext {
  const beforeStart = Math.max(0, start - CONTEXT_RADIUS)
  const afterEnd = Math.min(text.length, end + CONTEXT_RADIUS)
  return {
    before: `${beforeStart > 0 ? '…' : ''}${text.slice(beforeStart, start)}`,
    hit: text.slice(start, end),
    after: `${text.slice(end, afterEnd)}${afterEnd < text.length ? '…' : ''}`,
    found: true,
  }
}

function collapseWhitespace(text: string): string {
  return text.replace(/\s+/g, ' ').trim()
}

/** Evidence offsets are written by Python in Unicode code points; JavaScript slices UTF-16 units. */
function utf16Offsets(text: string, start: number, end: number): { start: number; end: number } {
  const characters = Array.from(text)
  if (end <= characters.length) {
    const before = characters.slice(0, start).join('').length
    return { start: before, end: before + characters.slice(start, end).join('').length }
  }
  return { start, end }
}

/** Locate the cited words on the stored page and keep about 80 characters on either side. */
export function citationQuoteContext(
  pageText: string,
  quote: string,
  evidence: MaterialEvidence[] = [],
  page: number | null = null,
): QuoteContext {
  if (!pageText) return { before: '', hit: '', after: '', found: false }
  const exact = evidence.find(row => row.page === page && row.start >= 0 && row.end > row.start)
  if (exact) {
    const offsets = utf16Offsets(pageText, exact.start, exact.end)
    const sliced = offsets.end <= pageText.length ? pageText.slice(offsets.start, offsets.end) : ''
    const expected = exact.quote || quote
    if (sliced && (!expected || collapseWhitespace(sliced) === collapseWhitespace(expected))) {
      return contextExcerpt(pageText, offsets.start, offsets.end)
    }
  }
  const direct = quote ? pageText.indexOf(quote) : -1
  if (direct >= 0) return contextExcerpt(pageText, direct, direct + quote.length)

  const normalizedPage = collapseWhitespace(pageText)
  const normalizedQuote = collapseWhitespace(quote)
  const normalized = normalizedQuote ? normalizedPage.indexOf(normalizedQuote) : -1
  if (normalized >= 0) return contextExcerpt(normalizedPage, normalized, normalized + normalizedQuote.length)
  const preview = pageText.slice(0, CONTEXT_RADIUS * 3)
  return {
    before: '',
    hit: '',
    after: `${preview}${pageText.length > preview.length ? '…' : ''}`,
    found: false,
  }
}

function evidenceRows(value: unknown): MaterialEvidence[] {
  if (Array.isArray(value)) return value as MaterialEvidence[]
  return value && typeof value === 'object' ? [value as MaterialEvidence] : []
}

function pendingPage(citation: CourseCitation, materials: CoursewareCopy): OpenCitation {
  return {
    citation,
    filename: citation.title,
    label: locationLabel(materials, citation.pageKind, citation.page),
    quote: '',
    notice: '',
    stale: false,
    currentVersion: '',
    freshPage: false,
    materialId: citation.materialId,
    page: citation.page,
    evidence: [],
    pageText: '',
    pageReason: '',
    pageFailure: '',
    loading: true,
  }
}

function sameCitation(left: CourseCitation, right: CourseCitation): boolean {
  return left.pointId === right.pointId && left.materialId === right.materialId &&
    left.version === right.version && left.page === right.page
}

export function CourseCitationDialog({ course, citation, citations, exactLocation, workspace, suspended, onClose, onNavigate, onPractise }: {
  course: string
  citation: CourseCitation | null
  citations?: CourseCitation[]
  exactLocation?: boolean
  workspace?: string
  suspended?: boolean
  onClose: () => void
  onNavigate?: (citation: CourseCitation) => void
  onPractise?: (citation: CourseCitation, trigger: HTMLButtonElement) => void
}) {
  const { copy } = useStudioCopy()
  const { copy: localize } = useSpaceCopy()
  const [loaded, setPanel] = useState<OpenCitation | null>(null)
  const request = useRef(0)
  const panelBody = useRef<HTMLDivElement | null>(null)
  const panel = citation ? loaded?.citation === citation ? loaded : pendingPage(citation, copy.courseware) : null
  const group = citations?.length ? citations : citation ? [citation] : []
  const groupIndex = citation ? group.findIndex(row => sameCitation(row, citation)) : -1

  useEffect(() => {
    if (!citation) return
    const ticket = ++request.current
    const pending = pendingPage(citation, copy.courseware)
    void (async () => {
      let reading: EvidenceReading | null = null
      let notice = ''
      try {
        reading = await readPointEvidence(course, citation.pointId, {
          version: citation.version || undefined,
        })
        if (exactLocation && (reading.material_id !== citation.materialId ||
            !reading.stale && (reading.version !== citation.version || citation.page && reading.page !== citation.page))) {
          reading = null
          notice = copy.courseware.loadFailure
        }
        if (reading && (reading.stale || reading.reason !== 'ok')) notice = copy.courseware.staleQuote
      } catch (error) {
        notice = failureText(error, copy.courseware)
      }
      if (request.current !== ticket) return

      let stale = Boolean(reading && (reading.stale || reading.reason !== 'ok'))
      let currentVersion = reading?.version ?? ''
      let filename = reading?.filename.trim() || citation.title
      const page = exactLocation && citation.page ? citation.page
        : reading?.page && reading.page > 0 ? reading.page : citation.page
      const materialId = reading?.material_id || citation.materialId
      if (!reading && materialId && citation.version) {
        // Replacement removes the old knowledge point, so its 404 alone
        // cannot tell an old version from a temporary read failure.
        try {
          const { material } = await getCourseMaterial(course, materialId)
          currentVersion = material.version
          filename = material.filename || filename
          if (currentVersion !== citation.version) {
            stale = true
            notice = copy.courseware.staleQuote
          }
        } catch {
          // Keep the original read failure when the material is unavailable.
        }
      }
      if (request.current !== ticket) return
      const citationPage = {
        ...pending,
        filename,
        label: locationLabel(copy.courseware, citation.pageKind, page),
        quote: reading && !notice ? reading.quote : '',
        notice,
        stale,
        currentVersion,
        materialId,
        page,
        evidence: evidenceRows(reading?.evidence),
        loading: false,
      }
      const result = stale ? citationPage : await readCitationPage(course, citationPage, copy.courseware)
      if (request.current === ticket) setPanel(result)
    })()
    return () => { request.current += 1 }
  }, [citation, course, copy, exactLocation])

  async function reloadPage(freshPage: boolean) {
    if (!panel || panel.loading || !course || !panel.materialId || !panel.page) return
    const ticket = ++request.current
    const pending = { ...panel, freshPage, loading: true }
    // The activating button can disappear after the read. Keep focus in the panel.
    panelBody.current?.focus({ preventScroll: true })
    setPanel(pending)
    const result = await readCitationPage(course, pending, copy.courseware)
    if (request.current === ticket) setPanel(result)
  }

  const actionClass = 'inline-flex min-h-8 items-center gap-1.5 rounded-lg border border-[var(--border)] px-2.5 text-xs hover:bg-[var(--muted)]'
  const context = panel ? citationQuoteContext(panel.pageText, panel.quote, panel.evidence, panel.page) : null
  const original = panel?.loading ? loaded : panel
  const canView = panel && !panel.loading && !panel.pageFailure &&
    (panel.freshPage || (!panel.stale && !panel.notice))
  const navigateGroup = (next: CourseCitation) => {
    panelBody.current?.focus({ preventScroll: true })
    onNavigate?.(next)
  }
  return typeof document !== 'undefined' ? createPortal(
        <Modal isOpen={citation !== null} onClose={onClose} suspended={suspended} title={copy.courseware.originalPage} width='xl'>
          {panel && <div ref={panelBody} tabIndex={-1} className='space-y-3 p-4 outline-none'>
            {group.length > 1 && groupIndex >= 0 && onNavigate ? <div className='flex items-center justify-between gap-2'>
              <button type='button' className={actionClass} disabled={groupIndex === 0}
                aria-label={localize('上一处引用', 'Previous citation')}
                onClick={() => navigateGroup(group[groupIndex - 1])}>
                <ChevronLeft className='h-3.5 w-3.5' aria-hidden />{localize('上一处', 'Previous')}
              </button>
              <span className='text-xs tabular-nums text-[var(--muted-foreground)]'>{groupIndex + 1} / {group.length}</span>
              <button type='button' className={actionClass} disabled={groupIndex === group.length - 1}
                aria-label={localize('下一处引用', 'Next citation')}
                onClick={() => navigateGroup(group[groupIndex + 1])}>
                {localize('下一处', 'Next')}<ChevronRight className='h-3.5 w-3.5' aria-hidden />
              </button>
            </div> : null}
            <p className='break-words text-sm font-medium leading-6'>
              {panel.filename}{panel.label ? ` · ${panel.label}` : ''}
            </p>
            {panel.notice ? (
              <p className='flex items-start gap-2 rounded-xl border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-sm leading-6'>
                <AlertTriangle className='mt-0.5 h-4 w-4 shrink-0' aria-hidden />
                <span>{panel.notice}</span>
              </p>
            ) : panel.quote ? (
              <blockquote className='border-l-2 border-[var(--ring)] pl-3 text-sm leading-7'>
                {panel.quote}
              </blockquote>
            ) : null}

            {panel.loading && <p role='status' className='text-sm text-[var(--muted-foreground)]'>
              {copy.courseware.loading}
            </p>}
            {canView && panel.freshPage && panel.currentVersion && (
              <p className='text-[11px] font-medium uppercase tracking-wide text-[var(--muted-foreground)]'>
                {copy.courseware.currentVersion(panel.currentVersion)}
              </p>
            )}
            {canView && !panel.freshPage && panel.evidence.some(row => row.ocr) && <CitationOcrWarning
              text={panel.visualRead ? localize('视觉识别内容，请对照原页画面核对。', 'Check this visual transcription against the original page.') : copy.courseware.ocrCheckOriginal} />}
            <MaterialOriginalPdfViewer visualRead={panel.visualRead} courseId={course} workspace={workspace} materialId={original?.materialId ?? ''}
              version={original?.currentVersion ?? ''} filename={original?.filename} images={panel.images}
              page={canView ? panel.page : null}>
              {panel.pageFailure ? (
                <div className='space-y-2 rounded-xl border border-[var(--border)] px-3 py-2'>
                  <p role='alert' className='text-sm leading-6 text-[var(--muted-foreground)]'>{panel.pageFailure}</p>
                  {panel.materialId && panel.page && <button type='button' className={actionClass}
                    disabled={panel.loading} onClick={() => void reloadPage(panel.freshPage)}>{copy.courseware.loadRetry}</button>}
                </div>
              ) : panel.loading ? null : panel.freshPage || !panel.stale ? (
                <div className='rounded-xl bg-[var(--muted)]/30 p-3'>
                  <p className='whitespace-pre-wrap break-words text-sm leading-7' data-testid='citation-context'>
                    {panel.pageText && context ? <>
                      {context.before}
                      {context.hit ? <mark className='rounded bg-amber-300/60 px-0.5 text-inherit'>{context.hit}</mark> : null}
                      {context.after}
                    </> : pageReasonText(copy.courseware, panel.pageReason || 'empty_page')}
                  </p>
                </div>
              ) : panel.materialId && panel.page ? (
                <button
                  type='button'
                  onClick={() => void reloadPage(true)}
                  className='inline-flex min-h-9 items-center gap-1.5 self-start rounded-full border border-[var(--border)] bg-[var(--card)] px-3 py-1.5 text-[12px] leading-5 text-[var(--foreground)] transition-colors hover:border-[var(--ring)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]'
                >
                  <FileText className='h-3.5 w-3.5 shrink-0' aria-hidden />
                  {copy.courseware.viewCurrent(panel.currentVersion)}
                </button>
              ) : null}
            </MaterialOriginalPdfViewer>
            {onPractise && !panel.loading && !panel.stale && !panel.pageFailure && !panel.notice && (
              <button type="button" className={secondaryClass} onClick={event => {
                onPractise(panel.citation, event.currentTarget)
              }}>{localize('练一道', 'Practise one question')}</button>
            )}
            {!panel.loading && panel.materialId && panel.currentVersion && (panel.freshPage && !panel.pageFailure || !panel.stale && !panel.notice) ? (
                  <a href={courseMaterialOriginalUrl(course, panel.materialId, panel.currentVersion, workspace, panel.page)} target="_blank" rel="noreferrer" className="inline-flex min-h-9 items-center gap-1.5 rounded-full border border-[var(--border)] px-3 text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]">
                <FileText className="h-3.5 w-3.5 shrink-0" aria-hidden />
                {localize('下载原件', 'Download original file')}
              </a>
            ) : null}
          </div>}
        </Modal>, document.body
  ) : null
}

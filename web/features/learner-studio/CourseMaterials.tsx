'use client'

import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import dynamic from 'next/dynamic'
import { useTranslation } from 'react-i18next'
import { AlertTriangle, Check, FileText, PencilLine, RefreshCw, Trash2, Undo2 } from 'lucide-react'
import { courseRecoveryKey, readCourseValue, storeCourseValue } from '@/lib/course-recovery'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import Tooltip from '@/shared/ui/Tooltip'
import {
  confirmKnowledgePoint,
  courseMaterialConfirmationFromError,
  courseMaterialFileAccept,
  courseMaterialOriginalUrl,
  deleteCourseMaterial,
  getCourseMaterial,
  getMaterialPage,
  listCourseMaterials,
  listMaterialPages,
  materialPageAttachment,
  readMaterialPageWithVision,
  precheckCourseMaterialFile,
  readPointEvidence,
  replaceCourseMaterial,
  retryCourseMaterial,
  uploadCourseMaterial,
  type AlignmentStatus,
  type CourseMaterial,
  type KnowledgePoint,
  type MaterialCapability,
  type MaterialJob,
  type PageRow,
  type SameBytesConfirmationDetails,
} from '@/lib/course-materials-api'
import { importMaterialBatch, materialDropHandlers } from '@/lib/course-material-batch'
import { IMPORT_INTENT_KEY, readImportIntent, usePublishSource, type StudyTarget } from '@/lib/workbench-entry'
import { courseSourceHref } from '@/lib/workbench-routes'
import { browserStorage } from '@/shared/storage'
import { recoveryPrincipalEpoch } from '@/lib/recovery-principal'
import { railCopy } from './launch/rail-copy'
import { captureClientBoundary } from '@/lib/client-cache'
import { ImportPrivacy } from './ImportPrivacy'
import { CitationOcrWarning } from './CitationOcrWarning'
import { MaterialOriginalPdfViewer } from './MaterialOriginalPdfViewer'
import { RemovedCourseMaterials } from './RemovedCourseMaterials'
import { VisionReadDialog, awaitingVision, needsVision } from './VisionReadDialog'
import Modal from '@/components/common/Modal'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { useSpaceCopy } from './space-copy'
import { courseFileRejectionCopy, describeCourseFileError } from './upload-error-copy'
import { pickFirstCitation } from './first-citation'
import { ApiError } from '@/shared/api/errors'
import { fieldClass, primaryClass, useAccountEpoch, secondaryClass } from './shared'
import { useStudioCopy, type StudioCopy } from './copy'
import { CourseGlossary } from './CourseGlossary'

const WorkbenchEntry = dynamic(() => import('./reasoning/WorkbenchEntry').then(m => m.WorkbenchEntry), {
  ssr: false,
  loading: function LoadingWorkbench() { return <p role="status">{railCopy[useSpaceCopy().language].loading}</p> },
})
const SourceConversationAction = dynamic(() => import('./SourceConversationAction').then(m => m.SourceConversationAction))
const CourseHumanitiesAnalysis = dynamic(() => import('./CourseHumanitiesAnalysis').then(m => m.CourseHumanitiesAnalysis))
const StudyFromSource = dynamic(() => import('./CourseHumanitiesAnalysis').then(m => m.StudyFromSource))

type MaterialsCopy = StudioCopy['courseware']

// The graded practice dialog and a local source check are independent entry points.
const CoursePractice = dynamic(() => import('./CoursePractice').then(module => module.CoursePractice), {
  ssr: false,
  loading: function LoadingPractice() { return <p role="status">{useStudioCopy().copy.courseware.loading}</p> },
})

export type CourseMaterialsReadiness = {
  courseId: string
  ready: boolean
  busy: boolean
  reason: 'loading' | 'processing' | 'no-materials' | 'no-points' | 'error' | null
  knowledgePointCount: number
  materialCount?: number
  readableMaterial?: { id: string; filename: string }
  requiresSelection?: boolean
}

export type CourseMaterialAction = { kind: 'read' | 'practice' | 'select'; materialId?: string; page?: number; point?: string; version?: string }

const inFlight = (material: CourseMaterial) => material.status === 'queued' || material.status === 'parsing'

// A reread keeps pages from the same original until its replacement parse commits.
const hasReadablePages = (material: CourseMaterial) => material.page_count > 0
  && material.counts.available + material.counts.partial > 0
  && !awaitingVision(material.status, material.reason)
const waitingForFirstPages = (material: CourseMaterial) => inFlight(material) && !hasReadablePages(material)

// Keep a deep link pinned to its original file until the learner reselects.
// A citation without a file (the sample exit) must have a unique owner.
function initialMaterialLink(): CourseMaterialAction | null {
  if (typeof window === 'undefined') return null
  const params = new URLSearchParams(window.location.search)
  const fields = ['material', 'version', 'page', 'point', 'citation']
  if (!fields.some(key => params.has(key))) return null
  const materialId = params.get('material') ?? undefined
  const version = params.get('version') ?? undefined
  const point = params.get('point') ?? params.get('citation') ?? undefined
  const page = params.has('page') ? Number(params.get('page')) : undefined
  if (fields.some(key => params.getAll(key).length > 1 || params.get(key) === '') ||
    (params.has('point') && params.has('citation') && params.get('citation') !== point) ||
    (page !== undefined && (!Number.isSafeInteger(page) || page < 1))) return { kind: 'read' }
  return { kind: page || version || point ? 'read' : 'select', materialId, version, point, page }
}

function linkedOriginal(link: CourseMaterialAction, materials: CourseMaterial[]) {
  if (link.materialId) return materials.find(file => file.id === link.materialId)
  if (!link.point) return undefined
  const owners = materials.filter(file => file.knowledge_points.some(point => point.id === link.point))
  return owners.length === 1 ? owners[0] : undefined
}

function matchesLink(link: CourseMaterialAction, file: CourseMaterial) {
  if (link.version && file.version !== link.version) return false
  if (!hasReadablePages(file) || (link.page && link.page > file.page_count)) return false
  if (!link.point) return true
  return file.knowledge_points.some(point => point.id === link.point && point.status !== 'stale' &&
    point.page > 0 && point.page <= file.page_count && (!link.page || point.page === link.page) &&
    point.evidence.some(item => item.page === point.page && item.quote.trim()))
}

function materialNames(materials: CourseMaterial[], locale: string) {
  const copy = (zh: string, en: string) => locale.startsWith('zh') ? zh : en
  const groups = new Map<string, CourseMaterial[]>()
  for (const material of materials) {
    const group = groups.get(material.filename) ?? []
    group.push(material)
    groups.set(material.filename, group)
  }
  const times = new Intl.DateTimeFormat(locale, { dateStyle: 'short', timeStyle: 'medium' })
  const names = new Map<string, string>()
  const sizeLabel = ({ page_count: count, page_kind: kind }: CourseMaterial) => {
    if (!count) return copy('页数待定', 'Page count pending')
    if (kind === 'slide') return copy(`${count} 张`, `${count} ${count === 1 ? 'slide' : 'slides'}`)
    if (kind === 'block') return copy(`${count} 部分`, `${count} ${count === 1 ? 'part' : 'parts'}`)
    return copy(`${count} 页`, `${count} ${count === 1 ? 'page' : 'pages'}`)
  }
  for (const [filename, group] of groups) {
    if (group.length === 1) {
      names.set(group[0].id, filename)
      continue
    }
    const labeled = group.map(material => ({ material, size: sizeLabel(material) }))
    const detailed = labeled.map(({ material, size }) => {
      const time = labeled.some(item => item.material.id !== material.id && item.size === size) && material.created_at > 0
        ? times.format(material.created_at * 1000) : ''
      return { id: material.id, label: [filename, size, time].filter(Boolean).join(' · ') }
    })
    for (const { id, label } of detailed) {
      names.set(id, detailed.some(other => other.id !== id && other.label === label)
        ? `${label} · ${copy(`编号 ${id}`, `ID ${id}`)}` : label)
    }
  }
  return names
}

type ReplacementTarget = { material: CourseMaterial; label: string }
type Replacement = ReplacementTarget & { file: File }
type FileProblem = {
  text: string
  retry?: { kind: 'upload'; file: File } | { kind: 'readback'; materialId: string }
}

function MaterialsAlert({ text, retry, retryLabel, busy }: {
  text: string
  retry?: () => void
  retryLabel: string
  busy: boolean
}) {
  return <p role="alert" className="mb-3 flex items-start gap-2 rounded-xl border border-red-500/30 bg-red-500/5 px-3 py-2 text-sm leading-6 text-red-700 dark:text-red-300">
    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />{text}
    {retry && <button type="button" disabled={busy} onClick={retry} className="ml-auto shrink-0 underline underline-offset-4 disabled:opacity-60">{retryLabel}</button>}
  </p>
}

const alignmentLabel: Record<AlignmentStatus, keyof StudioCopy['courseware']> = {
  unmatched: 'unmatched',
  candidate: 'candidate',
  confirmed: 'aligned',
}

const pageTone: Record<string, string> = {
  available: 'border-transparent bg-[var(--primary)]/10 text-[var(--foreground)]',
  partial: 'border-transparent bg-amber-500/15 text-amber-800 dark:text-amber-300',
  unavailable: 'border-[var(--border)] text-[var(--muted-foreground)]',
}

const shortPageListLimit = 12

// Mirrors OCR_CONFIDENCE_MIN in the server reader. The page reason remains the
// authority; the number is only a fallback for older/incomplete page rows.
const OCR_CONFIDENCE_MIN = 0.6

type CitationOcrNotice = {
  kind: 'low-confidence' | 'check-original'
  confidence?: number
}

/**
 * Decide whether an OCR citation needs a visible caution. This never alters
 * evidence validation: staleness is still decided solely by readPointEvidence.
 */
function citationOcrNotice(row: PageRow | null | undefined, evidenceOcr: boolean): CitationOcrNotice | null {
  // The old score still applies to OCR quotes. Page actions use the new transcription.
  if (row?.reason === 'visual_read' && !evidenceOcr) return null
  const confidence = row?.ocr && typeof row.ocr_confidence === 'number' && row.ocr_confidence >= 0
    ? row.ocr_confidence
    : undefined
  if (row?.reason === 'ocr_low_confidence' || (confidence !== undefined && confidence < OCR_CONFIDENCE_MIN)) {
    return { kind: 'low-confidence', confidence }
  }
  if (!evidenceOcr) return null
  if (!row) return { kind: 'check-original' }
  if (!row.ocr) return null
  return confidence === undefined ? { kind: 'check-original' } : null
}

function citationOcrWarningText(
  notice: CitationOcrNotice,
  copy: MaterialsCopy,
  confidenceLabel: string | null,
): string {
  const text = notice.kind === 'low-confidence'
    ? copy.reasons.ocr_low_confidence
    : copy.ocrCheckOriginal
  return confidenceLabel ? `${text} · ${confidenceLabel}` : text
}

function PageJump({ page, total, copy, onOpen }: {
  page: number
  total: number
  copy: MaterialsCopy
  onOpen: (page: number) => void
}) {
  const inputId = useId()
  const [draft, setDraft] = useState<string | null>(null)
  const [invalid, setInvalid] = useState(false)
  const value = draft ?? String(page)
  return <form className="flex min-w-0 flex-wrap items-center gap-2" onSubmit={event => {
    event.preventDefault()
    const number = Number(value)
    if (!/^\d+$/.test(value.trim()) || number < 1 || number > total) {
      setInvalid(true)
      return
    }
    setInvalid(false)
    setDraft(null)
    onOpen(number)
  }}>
    <label htmlFor={inputId} className="text-sm">{copy.pageNumber}</label>
    <input id={inputId} inputMode="numeric" value={value} className={`${fieldClass} min-h-11 max-w-20 tabular-nums`}
      aria-invalid={invalid || undefined} aria-describedby={invalid ? `${inputId}-error` : undefined}
      onFocus={event => { if (draft === null) event.currentTarget.select() }}
      onChange={event => { setDraft(event.target.value); setInvalid(false) }} />
    <button type="submit" className={secondaryClass}>{copy.goToPage}</button>
    {invalid && <p id={`${inputId}-error`} role="alert" className="basis-full text-sm text-[var(--destructive)]">
      {copy.pageRange(total)}
    </p>}
  </form>
}

type SpaceCopy = (zh: string, en: string) => string

function pagePrompt(text: string, visualText: string | undefined, ux: SpaceCopy, full = false) {
  if (!visualText) return full ? text : text.slice(0, 1000)
  const label = ux('[本页画面识别]', '[Page image transcription]') + '\n'
  const visual = label + visualText
  if (!text) return full ? visual : visual.slice(0, 1000)
  if (full) return text + '\n\n' + visual
  // Keep both sources in the excerpt even on a text-heavy page.
  const original = text.slice(0, 998 - Math.min(visual.length, 500))
  return original + '\n\n' + visual.slice(0, 998 - original.length)
}

/**
 * Page-level study actions for a readable file that produced no knowledge
 * points. The first readable page is discovered from the server's page rows;
 * knowledge points are intentionally not part of this path.
 */
function MaterialPageActions({ courseId, material, workspace, copy, ux, denied }: {
  denied: (error: unknown) => boolean
  courseId: string
  material: CourseMaterial
  workspace: string
  copy: MaterialsCopy
  ux: SpaceCopy
}) {
  const [target, setTarget] = useState<{ page: number; text: string; visualText?: string } | null>(null)
  useEffect(() => {
    let current = true
    void listMaterialPages(courseId, material.id)
      .then(async payload => {
        if (payload.version !== material.version) return null
        const row = payload.pages.find(page => page.status !== 'unavailable' && citationOcrNotice(page, false)?.kind !== 'low-confidence')
        if (!row) return null
        const currentPage = await getMaterialPage(courseId, material.id, row.number)
        const { page } = currentPage
        if (currentPage.version !== material.version || page.number !== row.number ||
          page.status === 'unavailable' || citationOcrNotice(page, false)?.kind === 'low-confidence' || !(page.text.trim() || page.visual_text)) return null
        return { page: row.number, text: page.text, visualText: page.visual_text }
      })
      .then(result => { if (current && result) setTarget(result) })
      .catch(error => { if (current) denied(error) })
    return () => { current = false }
  }, [courseId, material.id, material.version, material.updated_at, denied])
  if (!target) return null
  const reference = copy.pageRef(material.page_kind, target.page)
  const excerpt = pagePrompt(target.text, target.visualText, ux)
  const truncated = excerpt.length < pagePrompt(target.text, target.visualText, ux, true).length
  const limitNotice = target.visualText
    ? ux('\n\n（已截取1000字，含画面识别内容）', '\n\n(The 1000-character excerpt includes the visual transcription.)')
    : ux('\n\n（已截取前1000字）', '\n\n(Only the first 1000 characters are included.)')
  const prompt = ux(
    `请用「${material.filename}」的${reference}解释这段原文：`,
    `Explain this passage from “${material.filename}”, ${reference}:`,
  ) + '\n\n' + excerpt + (truncated ? limitNotice : '')
  return <div className="mt-2 flex flex-wrap gap-2">
    <SourceConversationAction courseId={courseId} workspace={workspace}
      returnTo={`/courses/${encodeURIComponent(courseId)}?${new URLSearchParams({ material: material.id, version: material.version, page: String(target.page) })}#materials`}
      label={ux('用这一页提问', 'Ask about this page')} prompt={prompt} />
    <StudyFromSource courseId={courseId} materialId={material.id} version={material.version} workspace={workspace} page={target.page} />
  </div>
}

/** One open original page, plus the quote the point pointed at when it has one. */
interface PagePanel {
  materialId: string
  version: string
  page: number
  text: string
  visualText?: string
  visualRead?: boolean
  visionError?: string
  reading?: boolean
  images?: number
  quote?: string
  title?: string
  /** Any evidence row for this quote came through OCR. */
  evidenceOcr?: boolean
  stale?: boolean
  reason?: string
  failed?: boolean
  loading: boolean
}

type CourseMaterialsProps = {
  courseId: string
  onAccessDenied?: () => void
  active?: boolean
  visible?: boolean
  humanities?: boolean
  view?: 'all' | 'materials' | 'points'
  action?: CourseMaterialAction | null
  renderPractice?: (
    material: { id: string; version?: string; status?: string; filename?: string },
    removed: boolean,
    refreshMaterials: () => void,
    filenames: string[],
  ) => React.ReactNode
  onReadinessChange?: (readiness: CourseMaterialsReadiness) => void
}

/**
 * Course material: upload the original, see what each page yielded, check a
 * knowledge point back against the text it came from.
 *
 * The layout carries the meaning — a page strip shows which pages were read, a
 * card shows one claim with the page it sits on, and opening it shows the quote
 * beside the page text. Nothing is labelled that the structure already says.
 */
export function CourseMaterials(props: CourseMaterialsProps) {
  const accountEpoch = useAccountEpoch()
  const workspace = activeWorkspaceId()
  const scope = JSON.stringify([accountEpoch, workspace, props.courseId])
  const [blocked, setBlocked] = useState<string>()
  const { copy } = useSpaceCopy()
  const { onAccessDenied } = props
  const deny = useCallback(() => {
    setBlocked(scope)
    onAccessDenied?.()
  }, [scope, onAccessDenied])
  if (blocked === scope) return <p role="alert">{copy('无权限或课程不存在', 'Access denied or course not found.')}</p>
  return <CourseMaterialsView key={scope} {...props} workspace={workspace} onAccessDenied={deny} />
}

function CourseMaterialsView({
  courseId,
  active = true,
  humanities = false,
  renderPractice,
  onAccessDenied,
  onReadinessChange,
  view = 'all',
  action: headerAction,
  visible = true,
  workspace,
}: CourseMaterialsProps & { workspace: string; onAccessDenied: () => void }) {
  const { copy, locale } = useStudioCopy()
  const { copy: ux } = useSpaceCopy()
  const { t } = useTranslation()
  const [materials, setMaterials] = useState<CourseMaterial[]>([])
  const [jobs, setJobs] = useState<Record<string, MaterialJob>>({})
  const [capability, setCapability] = useState<MaterialCapability | null>(null)
  const [pageRows, setPageRows] = useState<Record<string, { version: string; rows: PageRow[] | null }>>({})
  const selectionKey = courseRecoveryKey(workspace, courseId, 'selection')
  const [link, setLink] = useState(initialMaterialLink)
  const [rejectedLink, setRejectedLink] = useState(false)
  const action = headerAction ?? link
  const [chosenId, setSelectedId] = useState(() => action?.materialId || readCourseValue(selectionKey) || '')
  const [loading, setLoading] = useState(true)
  const [loadFailed, setLoadFailed] = useState(false)
  const [fileProblem, setFileProblem] = useState<FileProblem | null>(null)
  const [actionError, setActionError] = useState('')
  const [uploading, setUploading] = useState(false)
  const [batchProgress, setBatchProgress] = useState<{ ids: string[]; total: number }>({ ids: [], total: 0 })
  const [batchProblems, setBatchProblems] = useState<{ file: File; message: string }[]>([])
  const [confirmPage, setConfirmPage] = useState(false)
  const [visionTarget, setVisionTarget] = useState<{ material: CourseMaterial; changed?: boolean } | null>(null)
  const [replacement, setReplacement] = useState<Replacement | null>(null)
  const [replacing, setReplacing] = useState(false)
  const [sameBytesUpload, setSameBytesUpload] = useState<{ file: File; details: SameBytesConfirmationDetails } | null>(null)
  const [includeFullPage, setIncludeFullPage] = useState(false)
  const filePending = useRef(false)
  const fileBusy = uploading || replacing
  const replacementTarget = useRef<ReplacementTarget | null>(null)
  const replacementInput = useRef<HTMLInputElement | null>(null)
  const [retryingId, setRetryingId] = useState<string | null>(null)
  const [removal, setRemoval] = useState<CourseMaterial | null>(null)
  const [removing, setRemoving] = useState(false)
  const [lastRemoved, setLastRemoved] = useState<CourseMaterial | null>(null)
  const [removeFailed, setRemoveFailed] = useState(false)
  const [confirming, setConfirming] = useState<{ materialId: string; pointId: string } | null>(null)
  const [panel, setPanel] = useState<PagePanel | null>(null)
  const [quiz, setQuiz] = useState<{ target: Extract<StudyTarget, { kind: 'page' }>; scan: boolean } | null>(null)
  const quizLabel = railCopy[locale.startsWith('zh') ? 'zh' : 'en'].quiz
  const [viewedPages, setViewedPages] = useState<Record<string, { version: string; number: number }>>({})
  const [humanitiesLocation, setHumanitiesLocation] = useState<{ materialId: string; page: number } | null>(null)
  const [choosePractice, setChoosePractice] = useState(false)
  const handledAction = useRef<CourseMaterialAction | null>(null)
  const pageRequest = useRef(0)
  const pageLauncher = useRef<HTMLButtonElement | null>(null)
  const pagePosition = useRef<HTMLParagraphElement | null>(null)
  const [practice, setPractice] = useState<{ point: KnowledgePoint; materialId: string; title?: string } | null>(null)
  const [practiceSourceOpen, setPracticeSourceOpen] = useState(false)
  const inputRef = useRef<HTMLInputElement | null>(null)
  const headingRef = useRef<HTMLHeadingElement | null>(null)
  const requestRef = useRef(0)
  const selectionRevision = useRef(0)

  const denied = useCallback((error: unknown) => {
    if (!(error instanceof ApiError) || ![401, 403, 404].includes(error.status ?? 0)) return false
    onAccessDenied()
    return true
  }, [onAccessDenied])

  async function selectMaterial(id: string, userChoice = true) {
    if (userChoice) selectionRevision.current++
    pageRequest.current++
    if (invalidLink) {
      // The file may have changed between listing its metadata and fetching
      // the page. Keep the link blocked until the new choice is confirmed.
      const revision = selectionRevision.current
      const current = await load(undefined, true)
      if (revision !== selectionRevision.current || !current?.some(file => file.id === id)) return
    }
    setActionError('')
    setPanel(null)
    setSelectedId(id)
    setLink(null)
    setRejectedLink(false)
    // Replace an old deep link only after choosing a new source. Otherwise
    // reload would override the stored choice with a previous page or file.
    const url = new URL(window.location.href)
    if (link || url.searchParams.has('material')) {
      url.searchParams.set('material', id)
      for (const key of ['version', 'page', 'point', 'citation']) url.searchParams.delete(key)
      window.history.replaceState(window.history.state, '', url)
    }
  }

  const load = useCallback(async (signal?: AbortSignal, silent = false) => {
    const requestId = ++requestRef.current
    const isCurrent = () => !signal?.aborted && requestRef.current === requestId
    if (!silent) setLoading(true)
    try {
      const payload = await listCourseMaterials(courseId)
      if (!isCurrent()) return
      setMaterials(payload.materials)
      setCapability(payload.capability)
      setPanel(previous => previous && payload.materials.some(file =>
        file.id === previous.materialId && file.version === previous.version) ? previous : null)
      setLoadFailed(false)
      return payload.materials
    } catch (error) {
      if (isCurrent() && !denied(error)) setLoadFailed(true)
    } finally {
      if (isCurrent()) setLoading(false)
    }
  }, [courseId, denied])

  const refreshMaterials = useCallback(() => { void load(undefined, true) }, [load])

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load, locale])

  useEffect(() => {
    if (loading || fileBusy || removing || retryingId) return
    const controller = new AbortController()
    const refresh = () => { void load(controller.signal, true) }
    window.addEventListener('focus', refresh)
    window.addEventListener('pageshow', refresh)
    return () => {
      controller.abort()
      window.removeEventListener('focus', refresh)
      window.removeEventListener('pageshow', refresh)
    }
  }, [fileBusy, loading, removing, retryingId, load])

  // A parse is a background job, so the page keeps asking until it lands.
  useEffect(() => {
    const pending = materials.filter(inFlight)
    if (!pending.length) return
    let active = true
    let checking = false
    const timer = window.setInterval(() => {
      if (checking) return
      checking = true
      void Promise.allSettled(pending.map(material => getCourseMaterial(courseId, material.id)))
        .then(outcomes => {
          if (!active) return
          if (outcomes.some(result => result.status === 'rejected' && denied(result.reason))) return
          const results = outcomes.flatMap(outcome => outcome.status === 'fulfilled' ? [outcome.value] : [])
          if (!results.length) return
          setJobs(current => {
            const next = { ...current }
            for (const result of results) {
              if (result.job) next[result.material.id] = result.job
            }
            return next
          })
          setMaterials(current => current.map(item => {
            if (!inFlight(item)) return item
            return results.find(result => result.material.id === item.id && result.material.version === item.version)?.material ?? item
          }))
        })
        .finally(() => { checking = false })
    }, 1200)
    return () => {
      active = false
      window.clearInterval(timer)
    }
  }, [materials, courseId, denied])

  const linked = link && linkedOriginal(link, materials)
  const selectedId = linked?.id ?? chosenId
  const resolving = Boolean(link?.kind === 'read' && linked && waitingForFirstPages(linked))
  const invalidLink = link?.kind === 'read' && (rejectedLink || !linked || !matchesLink(link, linked))
  const needsSelection = invalidLink && !loading && !loadFailed && !resolving

  // Without a choice, keep course-wide discovery. A deliberate selection,
  // including a failed file or a removed deep link, never borrows another file.
  const readable = useMemo(
    () => invalidLink ? [] : materials.filter(material => (!selectedId || material.id === selectedId) && hasReadablePages(material)),
    [materials, selectedId, invalidLink],
  )
  const firstCitation = useMemo(
    () => pickFirstCitation(readable, locale, selectedId),
    [readable, locale, selectedId],
  )
  const selected = invalidLink ? undefined : selectedId
    ? materials.find(material => material.id === selectedId)
    : firstCitation?.material ?? readable[0] ?? materials[0]
  const missingSelection = Boolean(!invalidLink && selectedId && !selected && !loading && !loadFailed)
  useEffect(() => {
    if (!invalidLink && selectedId) storeCourseValue(selectionKey, selectedId)
  }, [invalidLink, selectedId, selectionKey])

  useLayoutEffect(() => {
    // Invalidate reads from the old version before the new selection paints.
    pageRequest.current++
  }, [selected?.id, selected?.version])

  useLayoutEffect(() => {
    if (!needsSelection && !(link?.kind === 'read' && panel?.stale)) return
    // A second check can fail after the list response. Remove the old
    // reader as well as the course citation and give the learner a way back.
    setRejectedLink(true)
    setPanel(null)
  }, [needsSelection, link, panel?.stale])

  const displayedMaterial = panel && materials.find(material => material.id === panel.materialId)
  const panelMaterial = displayedMaterial?.version === panel?.version ? displayedMaterial : undefined
  const panelCanTurnPages = !panel?.title || panelMaterial?.filename.toLowerCase().endsWith('.pdf')
  const lastPage = selected ? viewedPages[selected.id] : undefined
  const selectedPage = lastPage && selected && lastPage.version === selected.version && lastPage.number <= selected.page_count ? lastPage.number : 1
  const longSelected = Boolean(selected && selected.page_count > shortPageListLimit)
  const names = useMemo(() => materialNames(materials, locale), [materials, locale])
  const photoAwaitingConsent = selected && awaitingVision(selected.status, selected.reason)
  const legacyPdf = selected?.parser === 'pymupdf' && selected.parser_signature.split('|').includes('page-text-v1')
  const selectedName = selected ? names.get(selected.id) ?? selected.filename : ''

  const practiceOptions = useMemo(() => readable.flatMap(material => material.knowledge_points
    .filter(point => point.status !== 'stale' && point.page >= 1 && point.page <= material.page_count)
    .map(point => ({ point, material }))), [readable])
  const selectedPracticePoints = useMemo(() => new Set(practiceOptions
    .filter(option => option.material.id === selected?.id)
    .map(option => option.point.id)), [practiceOptions, selected?.id])
  const knowledgePointCount = practiceOptions.length
  const readingMaterial = selected && hasReadablePages(selected) ? selected : undefined
  const explicitPage = lastPage?.version === selected?.version ? lastPage?.number : undefined
  const sourcePage = explicitPage ?? (action?.materialId === selected?.id ? action?.page : undefined)
  usePublishSource(courseId, workspace, readingMaterial?.version ? courseSourceHref({
    kind: 'page', courseId, materialId: readingMaterial.id, version: readingMaterial.version, page: sourcePage ?? selectedPage,
  }, workspace) : undefined)
  const startQuiz = useCallback((material: CourseMaterial, page?: number) => {
    setQuiz({
      target: { kind: 'page', courseId, materialId: material.id, version: material.version, page: page ?? 1 },
      scan: !page,
    })
  }, [courseId])
  useEffect(() => {
    const raw = browserStorage.readRaw('session', IMPORT_INTENT_KEY)
    if (!raw) return
    const query = new URLSearchParams(window.location.search)
    const explicit = ['citation', 'conversation', 'point', 'page', 'version'].some(key => query.has(key))
    // An explicit destination wins even while a new file is being parsed.
    if (!explicit && (loading || (selected && waitingForFirstPages(selected)))) return
    browserStorage.removeRaw('session', IMPORT_INTENT_KEY)
    if (explicit || !visible || !active || view === 'points' || !readingMaterial || loadFailed || invalidLink ||
        headerAction || selectionRevision.current || readingMaterial.course_id !== courseId) return
    if (readImportIntent(raw, {
      principalEpoch: recoveryPrincipalEpoch(), workspace, courseId, materialId: readingMaterial.id,
    }, Date.now())) startQuiz(readingMaterial)
  }, [active, visible, view, loading, selected, readingMaterial, workspace, courseId, headerAction, invalidLink, loadFailed, startQuiz])
  const quizMaterial = quiz && materials.find(item => item.id === quiz.target.materialId && item.version === quiz.target.version)
  const quizOpen = Boolean(quizMaterial && visible)
  const readableWithoutPoints = !loading && !firstCitation && knowledgePointCount === 0
    && readable.length > 0
  const glossaryRevision = materials.filter(material => !inFlight(material))
    .map(material => `${material.id}:${material.version}:${material.status}`).join('|')

  // Existing practice stays available while a separate file is still reading.
  const readiness = useMemo<CourseMaterialsReadiness>(() => {
    const processing = fileBusy || materials.some(inFlight)
    const busy = loading || processing
    const reason: CourseMaterialsReadiness['reason'] = loading
      ? 'loading'
      : readingMaterial || knowledgePointCount > 0
        ? null
        : processing
          ? 'processing'
          : !materials.length
            ? (loadFailed || fileProblem || actionError ? 'error' : 'no-materials')
            : 'no-points'
    return {
      courseId, ready: reason === null, busy, reason, knowledgePointCount,
      materialCount: loading || loadFailed ? undefined : materials.length,
      requiresSelection: needsSelection || missingSelection,
      readableMaterial: readingMaterial ? { id: readingMaterial.id, filename: readingMaterial.filename } : undefined,
    }
  }, [courseId, loadFailed, fileProblem, actionError, fileBusy, knowledgePointCount, loading, materials, readingMaterial, needsSelection, missingSelection])

  useEffect(() => {
    onReadinessChange?.(readiness)
  }, [onReadinessChange, readiness])

  // Page status only: the text of a page is read when a student opens it.
  useEffect(() => {
    if (!selected || pageRows[selected.id]?.version === selected.version || waitingForFirstPages(selected) || humanities || view === 'points') return
    let active = true
    const { id: materialId, version } = selected
    void listMaterialPages(courseId, materialId)
      .then(payload => {
        if (active && payload.version === version) setPageRows(current => ({ ...current, [materialId]: { version, rows: payload.pages } }))
      })
      .catch(error => {
        if (active && denied(error)) return
        if (active) setPageRows(current => ({ ...current, [materialId]: { version, rows: null } }))
      })
    return () => { active = false }
  }, [selected, pageRows, courseId, humanities, view, denied])

  // The first-citation card can belong to a material other than the selected
  // one. Its page row carries the low-confidence reason, so load that small
  // status list even when the page strip itself is not showing this material.
  useEffect(() => {
    const material = firstCitation?.material
    const selectedEffectCoversIt = material?.id === selected?.id && !humanities && view !== 'points'
    if (!material || selectedEffectCoversIt || pageRows[material.id]?.version === material.version) return
    let active = true
    const { id: materialId, version } = material
    void listMaterialPages(courseId, materialId)
      .then(payload => {
        if (active && payload.version === version) setPageRows(current => ({ ...current, [materialId]: { version, rows: payload.pages } }))
      })
      .catch(error => {
        if (active && denied(error)) return
        if (active) setPageRows(current => ({ ...current, [materialId]: { version, rows: null } }))
      })
    return () => { active = false }
  }, [firstCitation, selected?.id, pageRows, courseId, humanities, view, denied])

  const selectedPageRows = selected ? pageRows[selected.id] : undefined
  const selectedRows = selectedPageRows?.version === selected?.version ? selectedPageRows?.rows : undefined
  const rows = useMemo(() => {
    return new Map((selectedRows ?? []).map(row => [row.number, row]))
  }, [selectedRows])
  const scanRows = useMemo(
    () => (selectedRows ?? []).filter(row => row.reason === 'image_only'),
    [selectedRows],
  )
  const scanBanner = selected && scanRows.length
    ? { scanned: scanRows.length, total: selected.page_count || (selectedRows?.length ?? scanRows.length) }
    : null

  const firstCitationPageRows = firstCitation ? pageRows[firstCitation.material.id] : undefined
  const firstCitationRows = firstCitation && firstCitationPageRows?.version === firstCitation.material.version
    ? firstCitationPageRows.rows
    : undefined
  const firstCitationRow = firstCitation
    ? firstCitationRows?.find(row => row.number === firstCitation.point.page) ?? null
    : null
  const firstCitationNotice = firstCitation
    ? citationOcrNotice(firstCitationRow, firstCitation.evidence.ocr)
    : null
  const citationWarningText = (notice: CitationOcrNotice) => citationOcrWarningText(
    notice,
    copy.courseware,
    notice.confidence !== undefined
      ? t('learner.courseMaterials.ocrConfidence', { percent: Math.round(notice.confidence * 100) })
      : null,
  )
  const firstCitationWarning = firstCitationNotice ? citationWarningText(firstCitationNotice) : null

  function chooseReplacement(material: CourseMaterial, label: string) {
    replacementTarget.current = { material, label }
    replacementInput.current?.click()
  }

  function applyFileReceipt({ material, job }: { material: CourseMaterial; job?: MaterialJob }) {
    if (job) setJobs(current => ({ ...current, [material.id]: job }))
    setMaterials(current => current.some(item => item.id === material.id)
      ? current.map(item => item.id === material.id ? material : item)
      : [material, ...current])
    setPageRows(current => {
      const next = { ...current }
      delete next[material.id]
      return next
    })
    setPanel(current => current?.materialId === material.id && current.version !== material.version ? null : current)
  }

  async function onUpload(file: File | undefined, confirmReplace = false) {
    if (!file || filePending.current) return
    const rejection = precheckCourseMaterialFile(file, capability?.max_bytes)
    if (rejection) {
      setFileProblem({ text: `${file.name} · ${courseFileRejectionCopy(rejection, ux)}` })
      return
    }
    const selection = selectionRevision.current
    filePending.current = true
    setUploading(true)
    setFileProblem(null)
    try {
      const payload = await uploadCourseMaterial(courseId, file, capability?.max_bytes, { confirmReplace })
      applyFileReceipt(payload)
      if (selectionRevision.current === selection) selectMaterial(payload.material.id, false)
      setSameBytesUpload(null)
    } catch (uploadError) {
      if (denied(uploadError)) return
      const confirmation = courseMaterialConfirmationFromError(uploadError)
      if (!confirmReplace && confirmation) {
        setSameBytesUpload({ file, details: confirmation })
        return
      }
      const rejectionCopy = describeCourseFileError(uploadError, ux)
      setFileProblem(rejectionCopy
        ? { text: `${file.name} · ${rejectionCopy}` }
        : { text: `${file.name} · ${copy.courseware.uploadFailure}`, retry: { kind: 'upload', file } })
    } finally {
      filePending.current = false
      setUploading(false)
    }
  }

  async function onBatchUpload(files: File[]) {
    if (!files.length || filePending.current) return
    setBatchProblems([])
    setBatchProgress({ ids: [], total: files.length })
    if (files.length === 1) {
      await onUpload(files[0])
      return
    }
    const boundary = captureClientBoundary()
    const selection = selectionRevision.current
    filePending.current = true
    setUploading(true)
    setFileProblem(null)
    try {
      let blocked = false
      const failures = await importMaterialBatch(files, file => uploadCourseMaterial(courseId, file, capability?.max_bytes).catch(error => {
        if (boundary.isCurrent() && denied(error)) blocked = true
        throw error
      }), receipt => {
        applyFileReceipt(receipt)
        if (selectionRevision.current === selection) selectMaterial(receipt.material.id, false)
        setBatchProgress(previous => ({ ...previous, ids: [...previous.ids, receipt.material.id] }))
      }, () => !blocked && boundary.isCurrent())
      if (!blocked && boundary.isCurrent()) setBatchProblems(failures.map(({ file, error }) => ({
        file, message: courseMaterialConfirmationFromError(error)
          ? ux('原件已存在。请确认是否重新读取。', 'An identical original exists. Confirm whether to read it again.')
          : describeCourseFileError(error, ux) ?? copy.courseware.uploadFailure,
      })))
    } finally {
      filePending.current = false
      if (boundary.isCurrent()) setUploading(false)
    }
  }

  async function onReplace(target: Replacement) {
    if (filePending.current) return
    filePending.current = true
    setReplacing(true)
    setFileProblem(null)
    try {
      applyFileReceipt(await replaceCourseMaterial(
        courseId, target.material.id, target.file, target.material.version, capability?.max_bytes,
      ))
    } catch (replacementError) {
      if (denied(replacementError)) return
      const rejectionCopy = describeCourseFileError(replacementError, ux)
      if (rejectionCopy) {
        setFileProblem({ text: `${target.file.name} · ${rejectionCopy}` })
        return
      }
      const detail = replacementError instanceof ApiError && replacementError.status === 409
        ? ux('当前原件已更新或仍在解析。请确认原件后再选择替换文件。', 'The original changed or is still being read. Check the current file before choosing a replacement.')
        : ux('暂时无法确认替换结果。', 'The replacement could not be confirmed.')
      try {
        applyFileReceipt(await getCourseMaterial(courseId, target.material.id))
        setFileProblem({
          text: `${detail} ${ux('已从服务器刷新当前原件。', 'The current file has been refreshed from the server.')}`,
        })
      } catch (error) {
        if (denied(error)) return
        setFileProblem({
          text: `${detail} ${ux('请重试读取当前原件。', 'Try reading the current file again.')}`,
          retry: { kind: 'readback', materialId: target.material.id },
        })
      }
    } finally {
      setReplacement(null)
      filePending.current = false
      setReplacing(false)
    }
  }

  async function retryFileProblem() {
    const retry = fileProblem?.retry
    if (filePending.current || !retry) return
    if (retry.kind === 'upload') {
      await onUpload(retry.file)
      return
    }
    filePending.current = true
    setReplacing(true)
    try {
      applyFileReceipt(await getCourseMaterial(courseId, retry.materialId))
      setFileProblem(null)
    } catch (error) {
      // Re-reading a lost receipt must never send the replacement again.
      denied(error)
    } finally {
      filePending.current = false
      setReplacing(false)
    }
  }

  async function onRetry(material: CourseMaterial, recipient?: string) {
    if (retryingId || inFlight(material) || filePending.current) return
    if (needsVision(material.reason) && !recipient) { setVisionTarget({ material }); return }
    setRetryingId(material.id)
    setActionError('')
    try {
      const payload = recipient
        ? await retryCourseMaterial(courseId, material.id, { version: material.version, recipient })
        : await retryCourseMaterial(courseId, material.id)
      applyFileReceipt(payload)
    } catch (error) {
      if (denied(error)) return
      if (recipient && error instanceof ApiError && error.code === 'vision_recipient_changed') {
        setVisionTarget({ material, changed: true })
      } else if (recipient && error instanceof ApiError && error.status === 409) {
        await load()
        setActionError(ux('照片已更换。请查看当前原件，再确认读取。', 'The photo changed. Check the current original and confirm again.'))
      } else setActionError(copy.courseware.uploadFailure)
    } finally {
      setRetryingId(null)
    }
  }

  async function onDelete(material: CourseMaterial) {
    if (removing || filePending.current) return
    setRemoving(true)
    setRemoveFailed(false)
    try {
      await deleteCourseMaterial(courseId, material.id)
      setLastRemoved(material)
      setMaterials(current => current.filter(item => item.id !== material.id))
      setSelectedId(current => current || material.id)
      setPanel(current => current?.materialId === material.id ? null : current)
      setRemoval(null)
      requestAnimationFrame(() => headingRef.current?.focus({ preventScroll: true }))
    } catch (error) {
      if (!denied(error)) setRemoveFailed(true)
    } finally {
      setRemoving(false)
    }
  }

  const openPage = useCallback(async (material: CourseMaterial, number: number) => {
    const request = ++pageRequest.current
    setViewedPages(current => ({ ...current, [material.id]: { version: material.version, number } }))
    setIncludeFullPage(false)
    setPanel({ materialId: material.id, version: material.version, page: number, text: '', loading: true })
    try {
      const payload = await getMaterialPage(courseId, material.id, number)
      if (request !== pageRequest.current) return
      setPanel(current => {
        if (!current) return current
        if (payload.version !== material.version || payload.page.number !== number) {
          return { ...current, stale: true, loading: false }
        }
        const { text, visual_text, visual_read, images, reason } = payload.page
        return { ...current, text, visualText: visual_text, visualRead: visual_read, images, reason, loading: false }
      })
    } catch (error) {
      if (request === pageRequest.current && !denied(error)) {
        setPanel(current => current ? { ...current, failed: true, loading: false } : current)
      }
    }
  }, [courseId, denied])

  useEffect(() => {
    if (!action || handledAction.current === action || loading || invalidLink) return
    handledAction.current = action
    if (action.kind === 'select') {
      setSelectedId(action.materialId ?? '')
      return
    }
    if (action.kind === 'practice') {
      if (practiceOptions.length === 1) {
        const [{ material, point }] = practiceOptions
        setPractice({ point, materialId: material.id })
      } else setChoosePractice(true)
      return
    }
    const material = action === link ? linked : materials.find(item => item.id === action.materialId)
    if (action.materialId) setSelectedId(action.materialId)
    if (!material || !hasReadablePages(material)) {
      setActionError(copy.courseware.staleQuote)
      return
    }
    selectionRevision.current++
    const request = ++pageRequest.current
    if (!matchesLink(action, material)) {
      setActionError(copy.courseware.staleQuote)
      return
    }
    const point = material.knowledge_points.find(item => item.id === action.point)
    if (point) { void openPoint(material, point); return }
    const read = (page: number) => {
      if (humanities) {
        setHumanitiesLocation({ materialId: material.id, page })
        requestAnimationFrame(() => document.getElementById('course-source-reader')?.focus())
      } else void openPage(material, page)
    }
    if (action.page && action.page <= material.page_count) { read(action.page); return }
    let activeRequest = true
    void listMaterialPages(courseId, material.id).then(({ pages, version }) => {
      if (!activeRequest || request !== pageRequest.current) return
      if (version !== material.version) {
        if (link?.kind === 'read') setRejectedLink(true)
        setActionError(copy.courseware.staleQuote)
        return
      }
      const first = pages.find(page => page.status === 'available' || page.status === 'partial')
      if (first) read(first.number)
      else setActionError(copy.courseware.noPoints)
    }).catch(error => { if (activeRequest && request === pageRequest.current && !denied(error)) setActionError(copy.courseware.loadFailure) })
    return () => { activeRequest = false }
  // The request is new only when dispatched by the course header. Material
  // metadata updates during parsing must not consume or cancel the click.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [action, courseId, loading, invalidLink, openPage])

  const openPoint = useCallback(async (material: CourseMaterial, point: KnowledgePoint) => {
    const request = ++pageRequest.current
    setIncludeFullPage(false)
    setPanel({ materialId: material.id, version: material.version, page: point.page, text: '', loading: true, title: point.title, evidenceOcr: point.evidence.some(item => item.ocr) })
    try {
      const reading = await readPointEvidence(courseId, point.id)
      if (request !== pageRequest.current) return
      if (reading.point_id !== point.id || reading.material_id !== material.id ||
        reading.version !== material.version || reading.page !== point.page) {
        setPanel({ materialId: material.id, version: material.version, page: point.page, text: '', loading: false, title: point.title, stale: true })
        return
      }
      const page = await getMaterialPage(courseId, material.id, reading.page)
      if (request !== pageRequest.current) return
      const evidence = Array.isArray(reading.evidence) && reading.evidence.length ? reading.evidence : point.evidence
      setPanel({
        materialId: material.id,
        version: page?.version ?? material.version,
        page: reading.page,
        text: page?.page.text ?? '',
        images: page?.page.images,
        visualText: page?.page.visual_text,
        visualRead: page?.page.visual_read,
        loading: false,
        quote: reading.quote,
        title: point.title,
        evidenceOcr: evidence.some(item => item.ocr),
        stale: reading.stale || reading.reason !== 'ok' || !page || page.version !== reading.version || page.page.number !== point.page,
      })
    } catch (error) {
      if (request !== pageRequest.current || denied(error)) return
      setPanel({ materialId: material.id, version: material.version, page: point.page, text: '', loading: false, title: point.title, stale: true })
    }
  }, [courseId, denied])

  async function onConfirm(material: CourseMaterial, point: KnowledgePoint) {
    if (confirming || point.status === 'stale') return
    setConfirming({ materialId: material.id, pointId: point.id })
    setActionError('')
    try {
      const updated = await confirmKnowledgePoint(courseId, material.id, point.id, {
        confirmed: point.status !== 'confirmed',
        alignmentVersion: material.alignment_version,
      })
      setMaterials(current => current.map(item => (item.id === material.id ? updated : item)))
    } catch (error) {
      if (!denied(error)) setActionError(copy.courseware.confirmFailure)
    } finally {
      setConfirming(null)
    }
  }

  async function readPage(target: PagePanel, recipient: string) {
    setConfirmPage(false)
    const request = pageRequest.current
    setPanel({ ...target, reading: true, visionError: undefined })
    try {
      const { material, page } = await readMaterialPageWithVision(courseId, target.materialId, target.page, target.version, recipient)
      setMaterials(current => current.map(item => item.id === material.id && item.version === material.version ? material : item))
      setPageRows(current => {
        const entry = current[material.id]
        if (entry?.version !== material.version || !entry.rows) return current
        const rows = entry.rows.map(row => row.number === page.number
          ? { ...row, status: page.status, reason: page.reason, characters: page.characters, visual_read: page.visual_read }
          : row)
        return { ...current, [material.id]: { version: material.version, rows } }
      })
      if (request === pageRequest.current) {
        setPanel({
          ...target, text: page.text, visualText: page.visual_text, visualRead: page.visual_read,
          reason: page.reason, reading: false, visionError: undefined,
        })
      }
    } catch (error) {
      if (request !== pageRequest.current || denied(error)) return
      const code = error instanceof ApiError ? error.code : ''
      if (code === 'vision_recipient_changed') {
        setPanel({ ...target, reading: false, visionError: code })
        setConfirmPage(true)
        return
      }
      const changed = error instanceof ApiError && error.status === 409 && code !== 'vision_read_in_progress'
      setPanel({ ...target, reading: false, visionError: changed ? 'version_conflict' : code || 'vision_read_failed' })
    }
  }

  const isPdf = panelMaterial?.filename.toLowerCase().endsWith('.pdf')
  const pageErrors: Record<string, string> = {
    vision_recipient_changed: ux('请重新确认接收图片的模型。', 'Confirm the model that will receive the image again.'),
    vision_model_required: ux('请在模型设置中连接或切换到支持图片的视觉模型后重试。', 'Connect or switch to a vision-capable model in settings, then try again.'),
    vision_read_failed: ux('画面识别失败，原有文字已保留。请稍后重试。', 'Could not read the page image. Your text is unchanged. Try again later.'),
    vision_read_in_progress: ux('本页正在识别，请稍后重新打开查看。', 'This page is already being read. Reopen it shortly.'),
    image_unreadable: ux('无法辨认本页画面，请检查原件或换用更清晰的文件。', 'This page was illegible. Check the original or try a clearer file.'),
    version_conflict: ux('文件已更新，请刷新并查看当前原件后再确认。', 'The file changed. Refresh and check the current original before confirming again.'),
  }
  const pageReturnTo = panel ? `/courses/${encodeURIComponent(courseId)}?${new URLSearchParams({ material: panel.materialId, version: panel.version, page: String(panel.page) })}#materials` : undefined
  const scanPanel = panel?.reason === 'image_only'
  const panelPageRows = panel ? pageRows[panel.materialId] : undefined
  const panelRows = panel && panelPageRows?.version === panel.version ? panelPageRows.rows : undefined
  const panelRow = panel ? panelRows?.find(row => row.number === panel.page) ?? null : null
  const panelOcrNotice = panel?.quote ? citationOcrNotice(panelRow, panel.evidenceOcr === true) : null
  const panelOcrWarning = panelOcrNotice ? citationWarningText(panelOcrNotice) : null
  const panelText = pagePrompt(panel?.text ?? '', panel?.visualText, ux, true)
  const panelTextExceedsPromptLimit = panelText.length > 1000
  const panelPromptText = includeFullPage ? panelText : pagePrompt(panel?.text ?? '', panel?.visualText, ux)
  const excerptLabel = panel?.visualText
    ? ux('只截取1000字', 'Use 1000 characters')
    : ux('只截取前1000字', 'Use only the first 1000 characters')

  const batch = materials.filter(material => batchProgress.ids.includes(material.id))
  const complete = batch.filter(material => material.status === 'ready').length
  const partial = batch.filter(material => material.status === 'partial').length
  const tooLarge = batchProblems.filter(({ file }) =>
    precheckCourseMaterialFile(file, capability?.max_bytes)?.code === 'file_too_large').length
  const failed = batch.filter(material => material.status === 'failed').length + batchProblems.length - tooLarge
  const reading = batch.filter(inFlight).length
  const practiceSource = selected ?? (missingSelection ? { id: selectedId } : null)
  return <>
  {quiz && quizMaterial && visible && <WorkbenchEntry {...quiz} filename={quizMaterial.filename} onAccessDenied={onAccessDenied}
    onReload={() => { setQuiz(null); void load() }}
    onClose={page => {
      setQuiz(null)
      if (page) void openPage(quizMaterial, page)
    }} />}
  {!humanities && practiceSource && renderPractice?.(practiceSource, !selected, refreshMaterials, materials.map(file => file.filename))}
  <section hidden={!visible} inert={quizOpen} aria-hidden={quizOpen || undefined} style={quizOpen ? { visibility: 'hidden' } : undefined} {...(view !== 'points' && materialDropHandlers(files => { void onBatchUpload(files) }, fileBusy))} className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
    <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
      <h2 ref={headingRef} tabIndex={-1} className="font-serif text-lg font-semibold outline-none">{view === 'points' ? copy.courseware.points : copy.courseware.title}</h2>
      {active && view !== 'points' && readingMaterial && <button type="button" className={secondaryClass}
        onClick={() => startQuiz(readingMaterial, sourcePage)}>{quizLabel}</button>}
      {view !== 'points' && materials.length > 0 && <button type="button" onClick={() => inputRef.current?.click()}
        disabled={fileBusy} aria-busy={uploading} className={secondaryClass}>
        <FileText className="h-4 w-4" aria-hidden />
        {uploading ? copy.courseware.uploading : copy.courseware.add}
      </button>}
      <input ref={inputRef} data-course-material-upload={courseId} type="file" multiple hidden accept={courseMaterialFileAccept} disabled={fileBusy} onChange={event => {
        const files = Array.from(event.currentTarget.files ?? [])
        event.currentTarget.value = ''
        void onBatchUpload(files)
      }} />
      <input ref={replacementInput} type="file" hidden accept={courseMaterialFileAccept} disabled={fileBusy}
        aria-label={ux('选择替换文件', 'Choose replacement file')}
        onChange={event => {
          const file = event.currentTarget.files?.[0]
          event.currentTarget.value = ''
          const target = replacementTarget.current
          replacementTarget.current = null
          if (!target || !file || filePending.current) return
          const rejection = precheckCourseMaterialFile(file, capability?.max_bytes, { requireFilename: false })
          if (rejection) {
            setFileProblem({ text: `${file.name} · ${courseFileRejectionCopy(rejection, ux)}` })
            return
          }
          setFileProblem(null)
          setReplacement({ ...target, file })
        }} />
    </div>

    {view !== 'points' && <ImportPrivacy workspace={workspace} />}
    {batchProgress.total > 1 && <p role="status" className="my-2 text-xs tabular-nums">{ux(
      `已导入 ${batchProgress.ids.length} / ${batchProgress.total}`, `Imported ${batchProgress.ids.length} / ${batchProgress.total}`,
    )} <span>{ux(
      `完整可读 ${complete} · 部分可读 ${partial} · 读取中 ${reading} · 失败 ${failed} · 超限 ${tooLarge}`,
      `Fully readable ${complete} · Partly readable ${partial} · Reading ${reading} · Failed ${failed} · Oversized ${tooLarge}`,
    )}</span></p>}
    {batchProblems.map(({ file, message }, index) => <MaterialsAlert key={index}
      text={`${file.name} · ${message}`} retryLabel={copy.courseware.loadRetry} busy={fileBusy}
      retry={precheckCourseMaterialFile(file, capability?.max_bytes) ? undefined : () => {
        setBatchProblems(items => items.filter(item => item.file !== file))
        void onUpload(file)
      }} />)}
    {loadFailed && <MaterialsAlert text={copy.courseware.loadFailure} retryLabel={copy.courseware.loadRetry}
      busy={loading} retry={() => void load()} />}
    {fileProblem && <MaterialsAlert text={fileProblem.text} retryLabel={copy.courseware.loadRetry}
      busy={fileBusy} retry={fileProblem.retry ? () => void retryFileProblem() : undefined} />}
    {resolving && <p role="status" className="mb-3 text-sm">{copy.courseware.loading}</p>}
    {needsSelection && <div role="alert" className="mb-3 rounded-xl border border-amber-500/30 bg-amber-500/5 p-3 text-sm leading-6">
      <p>{ux(
        '原链接已失效，无法核实指定的原页或引文。请重新选择文件以查看当前版本。',
        'The link no longer identifies a valid page or quote. Choose a file again to view the current version.',
      )}</p>
      {linked && <button type="button" className={secondaryClass} onClick={() => selectMaterial(linked.id)}>
        {ux('选择当前版本', 'Select current version')}
      </button>}
    </div>}
    {actionError && !invalidLink && <MaterialsAlert text={actionError} retryLabel={copy.courseware.loadRetry} busy={loading} retry={() => {
      setActionError('')
      void load()
    }} />}

    {firstCitation && <aside aria-label={copy.courseware.firstCitation} className="mb-3 rounded-xl border border-[var(--border)] bg-[var(--muted)]/20 p-3">
      <p className="text-xs font-medium text-[var(--muted-foreground)]">{copy.courseware.firstCitation}</p>
      <h3 className="mt-1 text-sm font-semibold leading-6">{firstCitation.point.title}</h3>
      {firstCitationWarning && <CitationOcrWarning text={firstCitationWarning} className="mt-2" />}
      <blockquote className="mt-1 line-clamp-2 whitespace-pre-line border-l-2 border-[var(--ring)] pl-3 text-sm leading-6 text-[var(--muted-foreground)]">
        {firstCitation.quote.split(/\r?\n/).slice(0, 2).join('\n')}
      </blockquote>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <span className="flex min-w-0 max-w-full items-baseline text-xs text-[var(--muted-foreground)]">
          <span className="min-w-0 truncate" title={firstCitation.material.filename}>{firstCitation.material.filename}</span>
          <span className="shrink-0">{` · ${copy.courseware.pageRef(firstCitation.material.page_kind, firstCitation.point.page)}`}</span>
        </span>
        <button type="button" className={secondaryClass} onClick={() => void openPoint(firstCitation.material, firstCitation.point)}>
          {copy.courseware.viewOriginalPage}
        </button>
      </div>
    </aside>}

    {readableWithoutPoints && <div role="status" className="mb-3 rounded-xl border border-[var(--border)] bg-[var(--muted)]/20 px-3 py-2 text-sm leading-6">
      <p>{copy.courseware.readableNoPoints}</p>
      {readingMaterial && !quizOpen && <MaterialPageActions key={`${readingMaterial.id}:${readingMaterial.version}`} courseId={courseId} material={readingMaterial} workspace={workspace} copy={copy.courseware} ux={ux} denied={denied} />}
    </div>}

    {scanBanner && <div role="note" className="mb-3 flex items-start gap-2 rounded-xl border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-sm leading-6">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
      <p>{copy.courseware.scanBanner(scanBanner.scanned, scanBanner.total)}</p>
    </div>}

    {loading && !materials.length && <p role="status" className="py-3 text-sm text-[var(--muted-foreground)]">{copy.courseware.loading}</p>}
    {!loading && !materials.length && !loadFailed && !actionError && <div className="rounded-xl border border-dashed border-[var(--border)] bg-[var(--muted)]/20 p-4">
      <p className="text-sm leading-7 text-[var(--muted-foreground)]">{copy.courseware.empty}</p>
      {view !== 'points' && <button type="button" onClick={() => inputRef.current?.click()}
        disabled={fileBusy} aria-busy={uploading} className={`${primaryClass} mt-4`}>
        <FileText className="h-4 w-4" aria-hidden />
        {uploading ? copy.courseware.uploading : copy.courseware.add}
      </button>}
    </div>}

    {missingSelection && !actionError && !lastRemoved && <p role="status" className="mb-3 text-sm">
      {ux('原资料已不在课程中。请恢复原件或选择其他文件。', 'The original handout is missing. Restore it or choose another file.')}
    </p>}
    {(materials.length > 1 || ((missingSelection || needsSelection) && materials.length > 0)) && <div className="mb-3 flex flex-wrap gap-2">
      {materials.map(material => <Tooltip key={material.id} label={names.get(material.id) ?? material.filename} side="top" className="min-w-0 max-w-full">
        <button type="button" onClick={() => selectMaterial(material.id)} aria-pressed={material.id === selected?.id}
          className={`motion-press min-h-11 min-w-0 max-w-full truncate rounded-full border px-3 text-left text-xs transition-colors ${material.id === selected?.id ? 'border-[var(--ring)] bg-[var(--muted)]/60 font-medium' : 'border-[var(--border)] text-[var(--muted-foreground)] hover:bg-[var(--muted)]/40'}`}>{names.get(material.id)}</button>
      </Tooltip>)}
    </div>}

    {selected && <div className="space-y-4">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-2">
        <span className="min-w-0 max-w-full truncate text-sm font-medium" title={selectedName}>{selectedName}</span>
        <span aria-live="polite" className="text-xs text-[var(--muted-foreground)]">{photoAwaitingConsent ? ux('已保存，等待读取图片', 'Saved · awaiting image reading') : copy.courseware.status[selected.status] ?? selected.status}</span>
        {selected.page_count > 0 && <span className="text-xs text-[var(--muted-foreground)]">
          {ux(
            `可阅读 ${selected.counts.available + selected.counts.partial}/${selected.page_count} 页`,
            `${selected.counts.available + selected.counts.partial}/${selected.page_count} pages readable`,
          )}
          {selected.counts.unavailable ? ` · ${selected.counts.unavailable} ${copy.courseware.pageState.unavailable}` : ''}
          {' · '}
          {selected.knowledge_points.length
            ? ux(`已提取 ${selected.knowledge_points.length} 个知识点`, `${selected.knowledge_points.length} knowledge points extracted`)
            : ux('尚未提取出知识点', 'No knowledge points extracted yet')}
        </span>}
        {!photoAwaitingConsent && (legacyPdf || selected.status !== 'ready' || !selected.knowledge_points.length) && (selected.status !== 'failed' || view === 'points') && <Tooltip className="sm:ml-auto" label={copy.courseware.retryHint}>
          <button type="button" onClick={() => void onRetry(selected)} disabled={inFlight(selected) || fileBusy || Boolean(retryingId)} aria-busy={inFlight(selected) || retryingId === selected.id} className={secondaryClass}>
            <RefreshCw className="h-4 w-4" aria-hidden />{retryingId === selected.id ? ux('正在重新读取…', 'Starting another read…') : copy.courseware.retry}
          </button>
        </Tooltip>}
      </div>

      {photoAwaitingConsent && <div className="rounded-xl border border-[var(--border)] px-3 py-2 text-sm leading-6">
        <p>{reasonText(copy.courseware, selected.reason || 'vision_consent_required')}</p>
        <div className="mt-2 flex flex-wrap gap-2">
          {selected.reason === 'vision_model_required' && <a href={scopedUrl('/settings/llm', workspace)} className={primaryClass}>
            {ux('连接视觉模型', 'Connect a vision model')}</a>}
          <button type="button" className={selected.reason === 'vision_model_required' ? secondaryClass : primaryClass}
            disabled={fileBusy || Boolean(retryingId)} onClick={() => setVisionTarget({ material: selected })}>
            {ux('用视觉模型读取', 'Read with vision model')}
          </button>
        </div>
      </div>}
      {selected.status === 'failed' && !photoAwaitingConsent && <div className="rounded-xl border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-sm leading-6">
        <p>{reasonText(copy.courseware, selected.reason || 'read_failed')}</p>
        {selected.reason === 'vision_model_required' && <a href={scopedUrl('/settings/llm', workspace)} className="inline-flex min-h-9 items-center underline">
          {ux('连接视觉模型', 'Connect a vision model')}
        </a>}
        {view !== 'points' && <div className="mt-2 flex flex-wrap items-center gap-2">
          <button type="button" className={primaryClass} disabled={fileBusy || Boolean(retryingId) || Boolean(confirming)}
            onClick={() => chooseReplacement(selected, selectedName)}>
            {ux('换一份文件', 'Choose another file')}
          </button>
          <button type="button" className={secondaryClass} disabled={fileBusy || Boolean(retryingId) || Boolean(confirming)}
            onClick={() => void onRetry(selected)}>
            {needsVision(selected.reason) ? ux('用视觉模型读取', 'Read with vision model') : copy.courseware.retry}
          </button>
          <button type="button" className={secondaryClass} disabled={fileBusy || Boolean(retryingId) || Boolean(confirming)}
            onClick={() => { setRemoveFailed(false); setRemoval(selected) }}>
            {ux('移除', 'Remove')}
          </button>
        </div>}
      </div>}

      {inFlight(selected) && (() => {
        const job = jobs[selected.id]
        const total = job?.pages_total ?? 0
        const pagesDone = Math.max(0, Math.min(job?.pages_done ?? 0, total))
        return <div className="rounded-xl border border-[var(--border)] bg-[var(--muted)]/20 px-3 py-2" aria-label={t('learner.courseMaterials.jobMessage')}>
          <p className="flex flex-wrap items-baseline gap-x-2 text-sm text-[var(--muted-foreground)]">
            {total > 0
              ? <span className="tabular-nums">{t('learner.courseMaterials.jobProgress', { done: pagesDone, total })}</span>
              : <span className="text-xs">{t('learner.courseMaterials.jobWaiting')}</span>}
          </p>
          {total > 0 && <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-[var(--muted)]" role="progressbar"
            aria-label={t('learner.courseMaterials.jobMessage')} aria-valuenow={pagesDone} aria-valuemin={0} aria-valuemax={total}>
            <div className="h-full origin-left rounded-full bg-[var(--foreground)]/45 transition-transform duration-[var(--motion-panel)] motion-reduce:transition-none"
              style={{ transform: `scaleX(${pagesDone / total})` }} />
          </div>}
        </div>
      })()}

      {view !== 'points' && humanities && selected.page_count > 0 && !waitingForFirstPages(selected) &&
        <div id="course-source-reader" tabIndex={-1}>
          <CourseHumanitiesAnalysis key={`${selected.id}:${selected.version}:${humanitiesLocation?.page ?? 1}`}
            courseId={courseId} material={selected} workspace={workspace} active={active}
            initialPage={humanitiesLocation?.materialId === selected.id ? humanitiesLocation.page : 1} />
        </div>}

      {view !== 'points' && !humanities && selected.page_count > 0 && !waitingForFirstPages(selected) && <div className="flex flex-wrap items-center gap-2" role="group" aria-label={copy.courseware.pages}>
        {(longSelected ? [selectedPage] : Array.from({ length: selected.page_count }, (_, index) => index + 1)).map(number => {
          const row = rows.get(number)
          const state = row?.status ?? (selectedRows ? 'unavailable' : undefined)
          const detail = row ? reasonText(copy.courseware, row.reason) : selectedRows ? copy.courseware.truncated : ''
          const reference = copy.courseware.pageRef(selected.page_kind, number)
          const label = longSelected ? copy.courseware.pagePosition(reference, selected.page_count) : reference
          const confidence = row?.ocr && typeof row.ocr_confidence === 'number'
            ? t('learner.courseMaterials.ocrConfidence', { percent: Math.round(row.ocr_confidence * 100) })
            : null
          const ocrHint = row?.ocr
            ? (confidence ? `${copy.courseware.ocr} (${confidence})` : copy.courseware.ocr)
            : ''
          const hint = [detail, ocrHint].filter(Boolean).join(' · ')
          return <Tooltip key={longSelected ? 'current' : number} label={hint || label}>
            <button ref={number === selectedPage ? pageLauncher : undefined} type="button" aria-haspopup="dialog"
              onClick={event => {
                event.currentTarget.focus({ preventScroll: true })
                void openPage(selected, number)
              }} aria-label={label}
              className={`motion-press relative min-h-11 min-w-11 rounded-lg border px-2 text-xs tabular-nums transition-colors hover:bg-[var(--muted)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] ${state ? pageTone[state] : 'border-[var(--border)] text-[var(--foreground)]'}`}>
              {longSelected ? label : number}
              {row?.ocr && <span className="absolute -right-0.5 -top-0.5 h-1.5 w-1.5 rounded-full bg-sky-500" aria-hidden />}
            </button>
          </Tooltip>
        })}
        {longSelected && <PageJump key={`${selected.id}:${selected.version}`}
          page={selectedPage} total={selected.page_count} copy={copy.courseware} onOpen={page => void openPage(selected, page)} />}
      </div>}

      {view !== 'materials' && !inFlight(selected) && (!selected.knowledge_points.length
        ? <div className="text-sm leading-7 text-[var(--muted-foreground)]">
          <p>{copy.courseware.noPoints}</p>
          {selected.counts.available + selected.counts.partial > 0 && view !== 'points' && !quizOpen &&
            <MaterialPageActions key={`${selected.id}:${selected.version}`} courseId={courseId} material={selected} workspace={workspace} copy={copy.courseware} ux={ux} denied={denied} />}
        </div>
        : <ul className="grid gap-3 sm:grid-cols-2">
          {selected.knowledge_points.map(point => {
            const recordingPoint = confirming?.materialId === selected.id && confirming.pointId === point.id
            const confirmed = point.status === 'confirmed'
            return <li key={point.id} className="min-w-0 rounded-xl border border-[var(--border)] p-3">
            <p className="text-sm font-medium leading-6">{point.title}</p>
            <p className="mt-1 line-clamp-2 text-xs leading-6 text-[var(--muted-foreground)]">{point.summary}</p>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <button type="button" onClick={() => void openPoint(selected, point)} aria-label={copy.courseware.pageRef(selected?.page_kind ?? 'page', point.page)} className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-[var(--border)] px-2 text-xs hover:bg-[var(--muted)]/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]">
                {copy.courseware.pageRef(selected?.page_kind ?? 'page', point.page)}
              </button>
              {selectedPracticePoints.has(point.id) && <button type="button" onClick={() => setPractice({ point, materialId: selected.id })} aria-label={`${copy.practice.open}: ${point.title}`} className="motion-press inline-flex min-h-9 items-center gap-1 rounded-lg border border-[var(--border)] px-2 text-xs hover:bg-[var(--muted)]/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] [@media(pointer:coarse)]:min-h-11">
                <PencilLine className="h-3.5 w-3.5" aria-hidden />{ux('练一道', 'Practise one question')}
              </button>}
              {point.status !== 'stale' && <StudyFromSource courseId={courseId} materialId={selected.id} version={selected.version} workspace={workspace} point={point.id} />}
              {point.syllabus_matches.slice(0, 1).map(match => <span key={match.unit_id} className="rounded-full bg-[var(--muted)]/60 px-2 py-0.5 text-xs text-[var(--muted-foreground)]">
                {selected.units.find(unit => unit.unit_id === match.unit_id)?.title ?? copy.courseware.candidate}
              </span>)}
              {point.status !== 'stale' && <button type="button" onClick={() => void onConfirm(selected, point)}
                disabled={Boolean(confirming)} aria-busy={recordingPoint} className={`motion-press ml-auto inline-flex min-h-9 items-center gap-1 rounded-lg border px-2 text-xs transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] disabled:opacity-60 [@media(pointer:coarse)]:min-h-11 ${confirmed ? 'border-transparent bg-[var(--primary)]/10 font-medium' : 'border-[var(--border)] hover:bg-[var(--muted)]/50'}`}>
                {confirmed ? <Undo2 className="h-3.5 w-3.5" aria-hidden /> : <Check className="h-3.5 w-3.5" aria-hidden />}
                {recordingPoint ? copy.saving : confirmed ? ux('取消确认', 'Undo confirmation') : copy.courseware.confirm}
              </button>}
            </div>
          </li>
          })}
        </ul>)}

      {view !== 'materials' && !inFlight(selected) && selected.units.length > 0 && <div className="rounded-xl border border-[var(--border)] p-3">
        <p className="text-xs font-medium text-[var(--muted-foreground)]">{copy.courseware.units}</p>
        <ul className="mt-2 space-y-1.5">
          {selected.units.map(unit => <li key={unit.unit_id} className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-sm">
            <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${
              unit.status === 'confirmed'
                ? 'bg-[var(--primary)]/10 text-[var(--foreground)]'
                : unit.status === 'candidate'
                  ? 'bg-amber-500/15 text-amber-800 dark:text-amber-300'
                  : 'bg-[var(--muted)]/60 text-[var(--muted-foreground)]'
            }`}>
              {String(copy.courseware[alignmentLabel[unit.status] ?? 'unmatched'])}
            </span>
            <span className="min-w-0 flex-1 truncate">{unit.title}</span>
            {unit.weight !== null && unit.weight !== undefined && <span className="text-[10.5px] tabular-nums text-[var(--muted-foreground)]">w{unit.weight}</span>}
            {unit.exam_date && <span className="text-[10.5px] tabular-nums text-[var(--muted-foreground)]">{unit.exam_date}</span>}
            {unit.candidates.length > 0 && <span className="text-[10.5px] text-[var(--muted-foreground)]" title={unit.candidates.map(candidate => candidate.title).join(' · ')}>
              {t('learner.courseMaterials.unitCandidates', { count: unit.candidates.length })}
            </span>}
          </li>)}
        </ul>
      </div>}

      {view !== 'points' && <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-t border-[var(--border)] pt-2">
        {capability && <p className="text-xs text-[var(--muted-foreground)]">{copy.courseware.formats}</p>}
        <div className="flex flex-wrap items-center gap-2">
          <a href={courseMaterialOriginalUrl(courseId, selected.id, selected.version, workspace, selectedPage)} className={secondaryClass}>
            {ux('下载原件', 'Download original file')}
          </a>
          <button type="button" className={secondaryClass} disabled={fileBusy || Boolean(retryingId) || Boolean(confirming) || inFlight(selected)}
            onClick={event => {
              event.currentTarget.focus({ preventScroll: true })
              chooseReplacement(selected, selectedName)
            }}>
            {ux('替换此文件', 'Replace this file')}
          </button>
          <button key={selected.id} type="button" className="motion-press inline-flex min-h-11 items-center gap-1.5 rounded-lg px-2 text-xs text-[var(--muted-foreground)] transition-colors hover:text-[var(--destructive)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] disabled:opacity-60"
            disabled={fileBusy || Boolean(retryingId) || Boolean(confirming)} onClick={() => { setRemoveFailed(false); setRemoval(selected) }}>
            <Trash2 size={15} aria-hidden />{ux('移除课件', 'Remove material')}
          </button>
        </div>
      </div>}
    </div>}

    {view !== 'points' && <RemovedCourseMaterials courseId={courseId} lastRemoved={lastRemoved} onRestore={restored => {
      setMaterials(current => [...current.filter(item => item.id !== restored.id), restored])
      selectMaterial(restored.id)
      setLastRemoved(current => current?.id === restored.id ? null : current)
      requestAnimationFrame(() => headingRef.current?.focus({ preventScroll: true }))
    }} />}
    {view !== 'materials' && <CourseGlossary courseId={courseId} refreshKey={glossaryRevision} />}

  </section>

    <VisionReadDialog filename={visionTarget?.material.filename} recipientChanged={visionTarget?.changed} onCancel={() => setVisionTarget(null)}
      onConfirm={recipient => { const material = visionTarget?.material; setVisionTarget(null); if (material) void onRetry(material, recipient) }} />
    <ConfirmDialog open={Boolean(sameBytesUpload)} title={ux('这份文件已经上传过', 'This file was already uploaded')} tone="danger"
      confirmLabel={ux('继续并重新读取', 'Continue and read again')} cancelLabel={ux('取消', 'Cancel')}
      busy={uploading} busyLabel={copy.courseware.uploading}
      onConfirm={() => { if (sameBytesUpload) void onUpload(sameBytesUpload.file, true) }}
      onCancel={() => { if (!filePending.current) setSameBytesUpload(null) }}>
      {sameBytesUpload && <div className="space-y-2 [overflow-wrap:anywhere]">
        <p><span className="font-medium">{ux('已保存文件', 'Saved file')}</span> · {sameBytesUpload.details.existingFilename}</p>
        <p><span className="font-medium">{ux('这次选择', 'This upload')}</span> · {sameBytesUpload.file.name}</p>
        <p>{ux(
          '两份文件内容完全相同。继续会沿用已保存的原件并重新读取，不会新增重复资料。',
          'The two files are byte-for-byte identical. Continuing reuses the saved original and reads it again instead of adding a duplicate.',
        )}</p>
        <p>{ux(
          `会保留 ${sameBytesUpload.details.confirmedCount} 个已确认知识点。`,
          `${sameBytesUpload.details.confirmedCount} confirmed knowledge ${sameBytesUpload.details.confirmedCount === 1 ? 'point' : 'points'} will be preserved.`,
        )}</p>
      </div>}
    </ConfirmDialog>

    <ConfirmDialog open={Boolean(replacement)} title={ux('替换此文件', 'Replace this file')} tone="danger"
      confirmLabel={ux('替换', 'Replace')} busy={replacing} busyLabel={ux('正在替换…', 'Replacing…')}
      onConfirm={() => { if (replacement) void onReplace(replacement) }}
      onCancel={() => { if (!filePending.current) setReplacement(null) }}>
      {replacement && <div className="space-y-2 [overflow-wrap:anywhere]">
        <p><span className="font-medium">{ux('当前文件', 'Current file')}</span> · {replacement.label}</p>
        <p><span className="font-medium">{ux('新文件', 'New file')}</span> · {replacement.file.name}</p>
        <p>{ux('新文件将替换当前原件并重新读取。指向旧原件的引文会标为已失效。', 'The new file will replace this original and be read again. Citations to the old version will be marked out of date.')}</p>
      </div>}
    </ConfirmDialog>

    <ConfirmDialog open={Boolean(removal)} title={ux('移除课件', 'Remove material')} tone="danger"
      confirmLabel={copy.courseware.delete} cancelLabel={ux('取消', 'Cancel')}
      busy={removing} busyLabel={ux('正在移除…', 'Removing…')}
      onConfirm={() => { if (removal) void onDelete(removal) }}
      onCancel={() => { if (!removing) setRemoval(null) }}>
      {removal && <div className="space-y-2">
        <p className="break-words text-sm font-medium text-[var(--foreground)]">{names.get(removal.id) ?? removal.filename}</p>
        <p className="text-sm leading-6 text-[var(--muted-foreground)]">
          {copy.courseware.confirmDelete}{' '}
          {ux(
            '可在“已移除的课件”中恢复原件和知识点。',
            'You can restore the original and its knowledge points from Removed materials.',
          )}
        </p>
        {removeFailed && <p role="alert" className="text-sm text-[var(--destructive)]">{copy.courseware.deleteFailure}</p>}
      </div>}
    </ConfirmDialog>

    {confirmPage && panel && panelMaterial && <VisionReadDialog filename={panelMaterial.filename} page={panel.page}
      recipientChanged={panel.visionError === 'vision_recipient_changed'}
      onCancel={() => setConfirmPage(false)} onConfirm={recipient => void readPage(panel, recipient)} />}
    <Modal isOpen={Boolean(panel) && !quizMaterial} title={copy.courseware.originalPage} width="xl" suspended={confirmPage || Boolean(practice) || Boolean(replacement)} onClose={() => {
      pageRequest.current++
      setPanel(null)
      setIncludeFullPage(false)
      requestAnimationFrame(() => {
        if (document.activeElement === document.body) (pageLauncher.current ?? headingRef.current)?.focus({ preventScroll: true })
      })
    }} footer={panel && panelMaterial && panelCanTurnPages && !panel.stale && panelMaterial.page_count > 1 ? (
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" aria-disabled={panel.page === 1} className={`${secondaryClass} aria-disabled:opacity-50`}
          onClick={() => { if (panel.page > 1) void openPage(panelMaterial, panel.page - 1) }}>{t('Previous page')}</button>
        <button type="button" aria-disabled={panel.page === panelMaterial.page_count} className={`${secondaryClass} aria-disabled:opacity-50`}
          onClick={() => { if (panel.page < panelMaterial.page_count) void openPage(panelMaterial, panel.page + 1) }}>{t('Next page')}</button>
        {panelMaterial.page_count > shortPageListLimit && <PageJump page={panel.page} total={panelMaterial.page_count}
          copy={copy.courseware} onOpen={page => void openPage(panelMaterial, page)} />}
      </div>
    ) : undefined}>
      {panel && <div className="p-4 sm:p-5">
        <div className="mb-3 flex items-center justify-between gap-3">
          <p ref={pagePosition} tabIndex={-1} role="status" className="break-words text-sm font-medium">
            {displayedMaterial?.filename} · {panelMaterial
              ? copy.courseware.pagePosition(copy.courseware.pageRef(panelMaterial.page_kind, panel.page), panelMaterial.page_count)
              : copy.courseware.pageRef('page', panel.page)}
            {panel.loading ? ` · ${copy.courseware.loading}` : !panelText && !panel.stale && !panel.failed
              ? ` · ${copy.courseware.pageState.unavailable}` : null}
          </p>
        </div>
        {panel.title && <p className="mb-2 text-xs text-[var(--muted-foreground)]">{panel.title}</p>}
        {panel.stale && <p className="mb-2 flex items-start gap-2 rounded-xl border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-sm leading-6">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />{copy.courseware.staleQuote}
        </p>}
        {scanPanel && !panel.loading && !panel.stale && !panel.failed && <div role="status" className="mb-3 rounded-xl border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-sm leading-6">
          <p>{copy.courseware.scanPage}</p>
          {panelMaterial && <button type="button" className={`${secondaryClass} mt-2`} disabled={fileBusy}
            onClick={() => chooseReplacement(panelMaterial, names.get(panelMaterial.id) ?? panelMaterial.filename)}>
            {copy.courseware.replaceWithTextPdf}
          </button>}
        </div>}
        {panel.quote && panelOcrWarning && !panel.stale && !scanPanel && <CitationOcrWarning text={panelOcrWarning} className="mb-2" />}
        {panel.quote && !panel.stale && !scanPanel && <blockquote className="mb-3 border-l-2 border-[var(--ring)] pl-3 text-sm leading-7">{panel.quote}</blockquote>}
        {!panel.loading && !panel.stale && !panel.failed && <div className="mb-3 flex flex-wrap items-center gap-2">
          <a className={secondaryClass} href={courseMaterialOriginalUrl(courseId, panel.materialId, panel.version, workspace, panel.page)}>
            {ux('下载原件', 'Download original')}
          </a>
          {isPdf && <>
            <button type="button" className={secondaryClass} disabled={panel.reading || panel.visionError === 'version_conflict'}
              aria-busy={panel.reading} onClick={() => setConfirmPage(true)}>
              {panel.reading ? ux('正在识别画面…', 'Reading image…') : panel.visualRead
                ? ux('重新识别画面', 'Read image again') : ux('识别本页画面', 'Read page image')}
            </button>
            <SourceConversationAction courseId={courseId} workspace={workspace} returnTo={pageReturnTo}
              label={ux('带画面提问', 'Ask with image')}
              prompt={ux(`请解释所附第 ${panel.page} 页画面中的内容。`, `Explain the attached image of page ${panel.page}.`)}
              pageImage={() => materialPageAttachment(courseId, panel.materialId, panel.page, panel.version)} />
          </>}
          {panelMaterial && panel.text && <button type="button" className={secondaryClass}
            onClick={() => startQuiz(panelMaterial, panel.page)}>{quizLabel}</button>}
          {panelText && <>
          <SourceConversationAction courseId={courseId} workspace={workspace} returnTo={pageReturnTo}
            label={ux('就这页提问', 'Ask about this page')}
            prompt={ux(`请用「${panelMaterial?.filename}」的${copy.courseware.pageRef(panelMaterial?.page_kind ?? 'page', panel.page)}解释这段原文：`, `Explain this excerpt from “${panelMaterial?.filename}”, ${copy.courseware.pageRef(panelMaterial?.page_kind ?? 'page', panel.page)}:`) + '\n\n' + panelPromptText} />
          <StudyFromSource courseId={courseId} materialId={panel.materialId} version={panel.version} workspace={workspace} page={panel.page} />
          {practiceOptions.filter(option => option.material.id === panel.materialId && option.point.page === panel.page)
            .slice(0, 1).map(({ point, material }) => <button key={point.id} type="button" className={secondaryClass}
              onClick={() => setPractice({ point, materialId: material.id })}>{ux('练一道', 'Practise one question')}</button>)}
          </>}
          {isPdf && <p className="basis-full text-xs text-[var(--muted-foreground)]">
            {ux('带画面提问会将本页图片附到草稿，点击发送后才会发给模型。', 'Ask with image attaches this page to your draft. It goes to the model only when you send.')}
          </p>}
          {panel.visionError && <div role="alert" className="basis-full text-sm text-[var(--destructive)]">
            {pageErrors[panel.visionError] ?? pageErrors.vision_read_failed}
            {panel.visionError === 'vision_model_required' && <a className="ml-2 underline" href={scopedUrl('/settings/llm', workspace)}>
              {ux('模型设置', 'Model settings')}
            </a>}
          </div>}
          {panelTextExceedsPromptLimit && <div className="flex basis-full flex-wrap items-center gap-2 text-xs text-[var(--muted-foreground)]">
            <span role="status">{includeFullPage
              ? ux('提问将使用整页原文。', 'The question will use the full page.')
              : panel.visualText ? ux('已截取1000字，含画面识别内容。', 'The 1000-character excerpt includes the visual transcription.')
              : ux('已截取前1000字。', 'Only the first 1000 characters will be used.')}</span>
            <button type="button" className={secondaryClass} aria-pressed={includeFullPage}
              onClick={() => setIncludeFullPage(current => !current)}>
              {includeFullPage ? excerptLabel : ux('使用整页原文', 'Use the full page')}
            </button>
          </div>}
        </div>}
        <div className="min-h-0 flex-1 overflow-y-auto rounded-xl bg-[var(--muted)]/30 p-3">
          <MaterialOriginalPdfViewer courseId={courseId} materialId={panel.materialId} version={panel.version}
            filename={panel.stale ? undefined : panelMaterial?.filename} workspace={workspace}
            page={panel.loading || panel.failed ? null : panel.page} images={panel.images} visualRead={panel.visualRead}>
            {panel.loading
              ? <p className="text-sm text-[var(--muted-foreground)]">{copy.courseware.loading}</p>
              : panel.failed ? <div role="alert" className="space-y-2 text-sm">
                <p>{copy.courseware.loadFailure}</p>
                {panelMaterial && <button type="button" className={secondaryClass} onClick={() => {
                  pagePosition.current?.focus({ preventScroll: true })
                  void openPage(panelMaterial, panel.page)
                }}>{copy.courseware.loadRetry}</button>}
              </div> : panel.stale ? null : panel.visualText ? <div className="space-y-2 text-sm leading-7">
                {panel.text && <>
                  <h4 className="font-medium">{ux('原文文字', 'Original text')}</h4>
                  <p className="whitespace-pre-wrap break-words">{panel.text}</p>
                </>}
                <CitationOcrWarning text={ux('视觉识别内容（由视觉模型读取，请对照原页画面核对）', 'Visual transcription (read by a vision model, check against the original page)')} />
                <p className="whitespace-pre-wrap break-words">{panel.visualText}</p>
              </div> : <p className="whitespace-pre-wrap break-words text-sm leading-7">{panel.text || (scanPanel ? '' : reasonText(copy.courseware, panel.reason || 'empty_page'))}</p>}
          </MaterialOriginalPdfViewer>
        </div>
      </div>}
    </Modal>

    <Modal isOpen={choosePractice || Boolean(practice)} width="lg" title={practice?.title ?? practice?.point.title ?? ux('选择知识点练习', 'Choose a topic to practise')}
      suspended={practiceSourceOpen} onClose={() => {
        setChoosePractice(false)
        setPractice(null)
        setPracticeSourceOpen(false)
      }}>
      <div className="space-y-2 p-4 sm:p-5">
        {practice ? <CoursePractice courseId={courseId} pointId={practice.point.id} materialId={practice.materialId}
          onTopicChange={title => setPractice(choice => choice && { ...choice, title })}
          onSourceOpenChange={setPracticeSourceOpen} /> :
          practiceOptions.map(({ material, point }) => {
            const source = `${material.filename} · ${copy.courseware.pageRef(material.page_kind, point.page)}`
            return <Tooltip key={`${material.id}:${point.id}`} label={`${point.title} · ${source}`} side="top" as="div" className="min-w-0">
              <button type="button" className={`${secondaryClass} w-full justify-start text-left`}
                onClick={() => { setChoosePractice(false); setPractice({ point, materialId: material.id }) }}>
                <span className="min-w-0 truncate">{point.title} <span className="text-[var(--muted-foreground)]">· {source}</span></span>
              </button>
            </Tooltip>
          })}
        {!practice && !practiceOptions.length && <p>{copy.courseware.noPoints}</p>}
      </div>
    </Modal>
  </>
}

function reasonText(materials: MaterialsCopy, reason: string): string {
  if (!reason) return ''
  return materials.reasons[reason as keyof MaterialsCopy['reasons']] ?? materials.reasons.read_failed
}

export default CourseMaterials

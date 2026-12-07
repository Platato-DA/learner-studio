'use client'

import { useMemo, useRef, useState } from 'react'
import {
  AlertTriangle,
  ChevronLeft,
  ChevronRight,
  FileDown,
  LoaderCircle,
  Lock,
  RotateCcw,
  Ruler,
  Unlock,
  Upload,
} from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type {
  SchemaDriftWarning,
  SchemaGateMissingReason,
  SchemaLayoutMeasurementRecord,
  SchemaLayoutMeasurementReport,
  SchemaRevisionSnapshot,
  SchemaSectionDraft,
  SchemaTargetedRevisionProposal,
  SchemaWritingProject,
} from '@/contracts/generated/api'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { fieldClass, primaryClass, secondaryClass } from '@/features/learner-studio/shared'
import {
  applyWritingRevision,
  buildWritingDocx,
  downloadWritingArtifact,
  lockWritingGate3,
  measureWritingLayout,
  measureWritingWordPdf,
  proposeWritingRevision,
  rollbackWritingRevision,
  unlockWritingGate3,
  writingPreviewUrl,
  type WritingWorkbenchError,
} from '../api'
import type { WritingWorkbenchController } from '../state'
import { writingErrorText, writingMissingReasonText } from '../shared'
import type { WritingArtifactKind } from '../types'

type WritingProject = SchemaWritingProject
type Measurement = SchemaLayoutMeasurementRecord | SchemaLayoutMeasurementReport

const PARAGRAPH_SEPARATOR = /(?:\r\n|\r|\n)[ \t]*(?:\r\n|\r|\n)+/
const MAX_WORD_PDF_BYTES = 60 * 1024 * 1024
const BUILD_BUSY_KEY = 'writing.phase6.buildDocx'
const MEASURE_BUSY_KEY = 'writing.phase6.measure'
const WORD_PDF_BUSY_KEY = 'writing.phase6.measureWordPdf'
const PROPOSE_BUSY_KEY = 'writing.phase65.propose'
const APPLY_BUSY_KEY = 'writing.phase65.apply'
const ROLLBACK_BUSY_KEY = 'writing.phase65.rollback'
const GATE3_LOCK_BUSY_KEY = 'writing.gate3.lock'
const GATE3_UNLOCK_BUSY_KEY = 'writing.gate3.unlock'

function splitDraftParagraphs(markdown: string): string[] {
  return markdown
    .split(PARAGRAPH_SEPARATOR)
    .map(part => part.trim())
    .filter(part => part.length > 0)
}

function countOccurrences(text: string, excerpt: string): number {
  if (!excerpt) return 0
  let count = 0
  let cursor = 0
  while (cursor <= text.length) {
    const found = text.indexOf(excerpt, cursor)
    if (found < 0) break
    count += 1
    cursor = found + 1
  }
  return count
}

function clampPage(value: number, maximum: number): number {
  if (!Number.isFinite(value)) return 1
  return Math.min(Math.max(1, Math.trunc(value)), Math.max(1, maximum))
}

function compactText(text: string, limit = 72): string {
  const chars = Array.from(text.replace(/\s+/g, ' ').trim())
  if (chars.length <= limit) return chars.join('')
  return `${chars.slice(0, limit).join('')}…`
}

function formatTimestamp(value: string | null | undefined, locale: string): string {
  if (!value) return ''
  const timestamp = Date.parse(value)
  if (Number.isNaN(timestamp)) return value
  return new Date(timestamp).toLocaleString(locale, { dateStyle: 'medium', timeStyle: 'short' })
}

function formatRatio(value: number): string {
  return `${(value * 100).toFixed(1)}%`
}

function formatDelta(value: number): string {
  return value > 0 ? `+${value}` : String(value)
}

function sameMeasurementIdentity(
  report: SchemaLayoutMeasurementReport,
  record: SchemaLayoutMeasurementRecord,
): boolean {
  return (
    report.mode === record.mode &&
    report.measured_at === record.measured_at &&
    report.content_fingerprint === record.content_fingerprint
  )
}

function proposalConsumed(project: WritingProject, proposal: SchemaTargetedRevisionProposal): boolean {
  return (project.revision_history ?? []).some(snapshot => snapshot.proposal_id === proposal.proposal_id)
}

function measurementFingerprintLabel(value: string | null | undefined): string {
  return value ?? ''
}

function DriftWarningList({
  title,
  warnings,
  noneLabel,
  categoryLabel,
  expectedLabel,
  actualLabel,
}: {
  title: string
  warnings: readonly SchemaDriftWarning[]
  noneLabel: string
  categoryLabel: (category: SchemaDriftWarning['category']) => string
  expectedLabel: string
  actualLabel: string
}) {
  return (
    <div className="min-w-0">
      <h5 className="text-sm font-medium">{title}</h5>
      {warnings.length === 0 ? (
        <p className="mt-1 text-sm text-[var(--muted-foreground)]">{noneLabel}</p>
      ) : (
        <ul className="mt-2 space-y-2">
          {warnings.map((warning, index) => (
            <li
              key={`${warning.category}-${index}`}
              className="rounded-xl border border-[var(--warning)] bg-[var(--warning-surface)] p-3"
            >
              <p className="break-words text-sm font-medium text-[var(--warning-foreground)]">
                {warning.message}
              </p>
              <dl className="mt-2 grid gap-2 text-xs leading-5 text-[var(--warning-foreground)]">
                <div>
                  <dt className="font-medium">{categoryLabel(warning.category)}</dt>
                </div>
                {warning.expected && (
                  <div className="min-w-0">
                    <dt className="font-medium">{expectedLabel}</dt>
                    <dd className="break-words">{warning.expected}</dd>
                  </div>
                )}
                {warning.actual && (
                  <div className="min-w-0">
                    <dt className="font-medium">{actualLabel}</dt>
                    <dd className="break-words">{warning.actual}</dd>
                  </div>
                )}
              </dl>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function PreviewImage({
  src,
  page,
  onRetry,
}: {
  src: string
  page: number
  onRetry: () => void
}) {
  const { t } = useTranslation()
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading')
  return (
    <div className="rounded-xl border border-[var(--border)] bg-[var(--background)] p-3">
      {status === 'loading' && (
        <div role="status" className="flex min-h-48 items-center justify-center gap-2 text-sm text-[var(--muted-foreground)]">
          <LoaderCircle size={16} className="animate-spin" aria-hidden />
          {t('ww.layoutRevision.preview.loading')}
        </div>
      )}
      {status === 'error' && (
        <div role="alert" className="flex min-h-48 flex-col items-center justify-center gap-3 text-center">
          <AlertTriangle size={20} aria-hidden className="text-[var(--warning-foreground)]" />
          <p className="max-w-md text-sm leading-6 text-[var(--muted-foreground)]">
            {t('ww.layoutRevision.preview.error')}
          </p>
          <button type="button" className={secondaryClass} onClick={onRetry}>
            <RotateCcw size={15} aria-hidden />
            {t('ww.layoutRevision.preview.retry')}
          </button>
        </div>
      )}
      <img
        src={src}
        alt={t('ww.layoutRevision.preview.imageAlt', { page })}
        onLoad={() => setStatus('ready')}
        onError={() => setStatus('error')}
        className={status === 'ready'
          ? 'mx-auto max-h-[68vh] w-auto max-w-full object-contain'
          : 'h-0 w-0 opacity-0'}
      />
    </div>
  )
}

export function LayoutRevisionPhase({ controller }: { controller: WritingWorkbenchController }) {
  const { t, i18n } = useTranslation()
  const project = controller.project
  const sections = useMemo<readonly SchemaSectionDraft[]>(
    () => project?.section_drafts ?? [],
    [project],
  )
  const paragraphPreviewRef = useRef<HTMLTextAreaElement | null>(null)
  const [measureAfterBuild, setMeasureAfterBuild] = useState(true)
  const [detailedMeasurement, setDetailedMeasurement] = useState<SchemaLayoutMeasurementReport | null>(null)
  const [wordPdfFile, setWordPdfFile] = useState<File | null>(null)
  const [wordPdfNotice, setWordPdfNotice] = useState<string | null>(null)
  const [previewPageChoice, setPreviewPageChoice] = useState(1)
  const [previewAttempt, setPreviewAttempt] = useState(0)
  const [sectionChoice, setSectionChoice] = useState('')
  const [paragraphChoice, setParagraphChoice] = useState(0)
  const [targetExcerpt, setTargetExcerpt] = useState('')
  const [occurrenceChoice, setOccurrenceChoice] = useState('')
  const [instruction, setInstruction] = useState('')
  const [toleranceInput, setToleranceInput] = useState('')
  const [revisionFormNotice, setRevisionFormNotice] = useState<string | null>(null)
  const [selectedProposalChoice, setSelectedProposalChoice] = useState('')
  const [useOverrideText, setUseOverrideText] = useState(false)
  const [overrideText, setOverrideText] = useState('')
  const [rollbackSnapshotId, setRollbackSnapshotId] = useState<string | null>(null)
  const [gateConfirmed, setGateConfirmed] = useState(false)
  const [unlockReason, setUnlockReason] = useState('')
  const [unlockDialogOpen, setUnlockDialogOpen] = useState(false)

  const selectedSection = sections.find(section => section.section_id === sectionChoice) ?? sections[0] ?? null
  const paragraphs = useMemo(
    () => (selectedSection ? splitDraftParagraphs(selectedSection.markdown) : []),
    [selectedSection],
  )
  const paragraphIndex = paragraphs.length === 0 ? 0 : Math.min(paragraphChoice, paragraphs.length - 1)
  const selectedParagraph = paragraphs[paragraphIndex] ?? ''
  const occurrenceCount = useMemo(
    () => countOccurrences(selectedParagraph, targetExcerpt),
    [selectedParagraph, targetExcerpt],
  )

  const proposals = useMemo(
    () => [...(project?.revision_proposals ?? [])].reverse(),
    [project],
  )
  const selectedProposal = proposals.find(proposal => proposal.proposal_id === selectedProposalChoice) ?? proposals[0] ?? null
  const revisionHistory = useMemo(
    () => [...(project?.revision_history ?? [])].reverse(),
    [project],
  )

  const measurementRecord = project?.layout_measurement ?? null
  const currentDetailedMeasurement = detailedMeasurement && measurementRecord && sameMeasurementIdentity(detailedMeasurement, measurementRecord)
    ? detailedMeasurement
    : null
  const measurement: Measurement | null = currentDetailedMeasurement ?? measurementRecord
  const measurementPageCount = measurement?.actual_pages ?? 0
  const previewPage = clampPage(previewPageChoice, measurementPageCount)
  const previewAvailable = Boolean(
    measurementRecord &&
    !measurementRecord.stale &&
    measurementRecord.measured_pdf_sha256 &&
    measurementPageCount > 0,
  )
  const previewUrl = writingPreviewUrl(controller.taskId, previewPage)

  const gates = project?.gates
  const gate2 = gates?.gate2 ?? null
  const gate3 = gates?.gate3 ?? null
  const gate2Locked = gate2?.state === 'locked'
  const gate3Locked = gate3?.state === 'locked'
  const signedOff = project?.phase === 'signed_off' || gate3Locked
  const mutationLocked = controller.busyKey !== null
  const busy = (key: string) => controller.busyKey === key

  const docxExport = project?.docx_export ?? null
  const exportDownloadReady = Boolean(docxExport && !docxExport.stale)
  const fingerprintMismatch = Boolean(
    docxExport &&
    measurementRecord &&
    !docxExport.stale &&
    !measurementRecord.stale &&
    docxExport.content_fingerprint !== measurementRecord.content_fingerprint,
  )

  const gate3ErrorReasons = controller.error?.reason === 'gate3_lock_rejected'
    ? controller.error.missing_reasons ?? []
    : []
  const visibleGate3Reasons = gate3ErrorReasons.length > 0
    ? gate3ErrorReasons
    : gate3?.missing_reasons ?? []

  function categoryLabel(category: SchemaDriftWarning['category']): string {
    if (category === 'footnote_drift') return t('ww.layoutRevision.warnings.category.footnote')
    if (category === 'colloquial_introduced') return t('ww.layoutRevision.warnings.category.colloquial')
    return t('ww.layoutRevision.warnings.category.fact')
  }

  function errorText(error: WritingWorkbenchError): string {
    switch (error.reason) {
      case 'stale_project_version':
        return t('ww.layoutRevision.errors.staleProjectVersion')
      case 'gate2_not_locked':
        return t('ww.layoutRevision.errors.gate2NotLocked')
      case 'gate3_locked':
      case 'gate3_already_locked':
        return t('ww.layoutRevision.errors.gate3Locked')
      case 'gate3_not_locked':
        return t('ww.layoutRevision.errors.gate3NotLocked')
      case 'footnote_consistency_invalid':
      case 'invalid_footnote_structure':
        return t('ww.layoutRevision.errors.footnoteConsistencyInvalid')
      case 'docx_export_missing':
        return t('ww.layoutRevision.errors.docxExportMissing')
      case 'docx_export_stale':
        return t('ww.layoutRevision.errors.docxExportStale')
      case 'layout_engine_unavailable':
        return t('ww.layoutRevision.errors.layoutEngineUnavailable')
      case 'pdf_glyphs_unreadable':
        return t('ww.layoutRevision.errors.pdfGlyphsUnreadable')
      case 'libreoffice_timeout':
        return t('ww.layoutRevision.errors.libreofficeTimeout')
      case 'libreoffice_start_failed':
      case 'libreoffice_conversion_failed':
        return t('ww.layoutRevision.errors.libreofficeConversionFailed')
      case 'invalid_pdf':
        return t('ww.layoutRevision.errors.invalidPdf')
      case 'pdf_too_large':
        return t('ww.layoutRevision.errors.pdfTooLarge')
      case 'empty_pdf':
        return t('ww.layoutRevision.errors.emptyPdf')
      case 'unsupported_pdf_extension':
        return t('ww.layoutRevision.errors.unsupportedPdfExtension')
      case 'invalid_multipart_form':
        return t('ww.layoutRevision.errors.invalidMultipartForm')
      case 'invalid_original_filename':
        return t('ww.layoutRevision.errors.invalidOriginalFilename')
      case 'artifact_missing':
      case 'artifact_invalid':
      case 'artifact_hash_mismatch':
      case 'artifact_size_invalid':
      case 'measurement_pdf_hash_mismatch':
      case 'insecure_path':
        return t('ww.layoutRevision.errors.artifactIntegrityInvalid')
      case 'invalid_revision_target':
        return t('ww.layoutRevision.errors.invalidRevisionTarget')
      case 'unknown_section_id':
        return t('ww.layoutRevision.errors.unknownSection')
      case 'revision_paragraph_not_found':
        return t('ww.layoutRevision.errors.revisionParagraphNotFound')
      case 'revision_excerpt_not_found':
        return t('ww.layoutRevision.errors.revisionExcerptNotFound')
      case 'ambiguous_revision_target':
        return t('ww.layoutRevision.errors.ambiguousRevisionTarget')
      case 'revision_occurrence_not_found':
        return t('ww.layoutRevision.errors.revisionOccurrenceNotFound')
      case 'revision_target_splits_footnote_anchor':
        return t('ww.layoutRevision.errors.revisionSplitsFootnoteAnchor')
      case 'invalid_revision_replacement':
        return t('ww.layoutRevision.errors.invalidRevisionReplacement')
      case 'revision_replacement_splits_paragraph':
        return t('ww.layoutRevision.errors.revisionSplitsParagraph')
      case 'revision_replacement_contains_footnote_definition':
        return t('ww.layoutRevision.errors.revisionContainsFootnoteDefinition')
      case 'too_many_revision_proposals':
        return t('ww.layoutRevision.errors.tooManyRevisionProposals')
      case 'too_many_revision_snapshots':
        return t('ww.layoutRevision.errors.tooManyRevisionSnapshots')
      case 'unknown_revision_proposal':
        return t('ww.layoutRevision.errors.unknownRevisionProposal')
      case 'unknown_revision_snapshot':
        return t('ww.layoutRevision.errors.unknownRevisionSnapshot')
      case 'revision_proposal_already_applied':
        return t('ww.layoutRevision.errors.revisionProposalAlreadyApplied')
      case 'stale_revision_proposal':
        return t('ww.layoutRevision.errors.staleRevisionProposal')
      case 'footnote_drift':
        return t('ww.layoutRevision.errors.footnoteDrift')
      case 'revision_colloquial_introduced':
        return t('ww.layoutRevision.errors.colloquialIntroduced')
      case 'revision_proposal_unqualified':
        return t('ww.layoutRevision.errors.revisionProposalUnqualified')
      case 'revision_char_delta_out_of_tolerance':
        return t('ww.layoutRevision.errors.charDeltaOutOfTolerance')
      case 'revision_snapshot_already_rolled_back':
        return t('ww.layoutRevision.errors.revisionSnapshotAlreadyRolledBack')
      case 'revision_rollback_source_changed':
        return t('ww.layoutRevision.errors.rollbackSourceChanged')
      case 'gate3_lock_rejected':
        return t('ww.layoutRevision.errors.gate3LockRejected')
      case 'invalid_gate3_unlock_reason':
        return t('ww.layoutRevision.errors.invalidGate3UnlockReason')
      case 'model_not_configured':
        return t('ww.layoutRevision.errors.modelNotConfigured')
      case 'model_timeout':
        return t('ww.layoutRevision.errors.modelTimeout')
      case 'model_upstream_failed':
        return t('ww.layoutRevision.errors.modelUpstreamFailed')
      case 'model_response_invalid':
        return t('ww.layoutRevision.errors.modelResponseInvalid')
      case 'model_access_denied':
        return t('ww.layoutRevision.errors.modelAccessDenied')
      default:
        return writingErrorText(t, error)
    }
  }

  function missingReasonText(reason: SchemaGateMissingReason): string {
    switch (reason.code) {
      case 'gate2_not_locked':
        return t('ww.layoutRevision.gate3.missing.gate2NotLocked')
      case 'footnote_consistency_invalid':
        return t('ww.layoutRevision.gate3.missing.footnoteConsistencyInvalid')
      case 'missing_docx_export':
        return t('ww.layoutRevision.gate3.missing.missingDocxExport')
      case 'stale_docx_export':
        return t('ww.layoutRevision.gate3.missing.staleDocxExport')
      case 'docx_artifact_integrity_invalid':
        return t('ww.layoutRevision.gate3.missing.docxArtifactIntegrityInvalid')
      case 'confirmation_required':
        return t('ww.layoutRevision.gate3.missing.confirmationRequired')
      default:
        return writingMissingReasonText(t, reason)
    }
  }

  function measurementModeLabel(mode: Measurement['mode']): string {
    if (mode === 'libreoffice_measured') return t('ww.layoutRevision.measurement.mode.libreoffice')
    if (mode === 'word_pdf_measured') return t('ww.layoutRevision.measurement.mode.wordPdf')
    return t('ww.layoutRevision.measurement.mode.estimated')
  }

  function tailStatusLabel(status: Measurement['tail_page_margin_status']): string {
    if (status === 'within_target') return t('ww.layoutRevision.measurement.tailStatus.within')
    if (status === 'too_tight_overflow_risk') return t('ww.layoutRevision.measurement.tailStatus.tight')
    return t('ww.layoutRevision.measurement.tailStatus.sparse')
  }

  function validateWordPdf(file: File): string | null {
    if (!file.name.toLowerCase().endsWith('.pdf')) {
      return t('ww.layoutRevision.wordPdf.errors.onlyPdf')
    }
    if (file.size === 0) {
      return t('ww.layoutRevision.wordPdf.errors.empty')
    }
    if (file.size > MAX_WORD_PDF_BYTES) {
      return t('ww.layoutRevision.wordPdf.errors.tooLarge')
    }
    return null
  }

  async function handleBuildDocx() {
    controller.clearError()
    const result = await controller.mutate(BUILD_BUSY_KEY, expectedUpdatedAt =>
      buildWritingDocx(
        controller.taskId,
        { measure_after_build: measureAfterBuild },
        expectedUpdatedAt,
      ),
    )
    if (result?.measurement) setDetailedMeasurement(result.measurement)
  }

  async function handleMeasureLayout() {
    controller.clearError()
    const result = await controller.mutate(MEASURE_BUSY_KEY, expectedUpdatedAt =>
      measureWritingLayout(controller.taskId, {}, expectedUpdatedAt),
    )
    if (result?.measurement) setDetailedMeasurement(result.measurement)
  }

  async function handleWordPdfUpload() {
    if (!wordPdfFile) {
      setWordPdfNotice(t('ww.layoutRevision.wordPdf.errors.chooseFile'))
      return
    }
    const validation = validateWordPdf(wordPdfFile)
    if (validation) {
      setWordPdfNotice(validation)
      return
    }
    setWordPdfNotice(null)
    controller.clearError()
    const result = await controller.mutate(WORD_PDF_BUSY_KEY, expectedUpdatedAt =>
      measureWritingWordPdf(controller.taskId, wordPdfFile, expectedUpdatedAt),
    )
    if (result?.measurement) {
      setDetailedMeasurement(result.measurement)
      setWordPdfFile(null)
    }
  }

  function useParagraphSelection() {
    const control = paragraphPreviewRef.current
    if (!control) return
    const start = Math.min(control.selectionStart, control.selectionEnd)
    const end = Math.max(control.selectionStart, control.selectionEnd)
    if (end <= start) {
      setRevisionFormNotice(t('ww.layoutRevision.revision.form.errors.noSelection'))
      return
    }
    setRevisionFormNotice(null)
    setTargetExcerpt(control.value.slice(start, end))
    setOccurrenceChoice('')
  }

  function useWholeParagraph() {
    if (!selectedParagraph) return
    setRevisionFormNotice(null)
    setTargetExcerpt(selectedParagraph)
    setOccurrenceChoice('')
  }

  async function generateProposal() {
    if (!project || !selectedSection) {
      setRevisionFormNotice(t('ww.layoutRevision.revision.form.errors.noSection'))
      return
    }
    if (!selectedParagraph) {
      setRevisionFormNotice(t('ww.layoutRevision.revision.form.errors.noParagraph'))
      return
    }
    if (!targetExcerpt.trim()) {
      setRevisionFormNotice(t('ww.layoutRevision.revision.form.errors.excerptRequired'))
      return
    }
    if (occurrenceCount === 0) {
      setRevisionFormNotice(t('ww.layoutRevision.revision.form.errors.excerptNotFound'))
      return
    }
    let occurrenceIndex: number | undefined
    if (occurrenceCount > 1) {
      if (!occurrenceChoice) {
        setRevisionFormNotice(t('ww.layoutRevision.revision.form.errors.occurrenceRequired'))
        return
      }
      const chosen = Number(occurrenceChoice)
      if (!Number.isInteger(chosen) || chosen < 1 || chosen > occurrenceCount) {
        setRevisionFormNotice(t('ww.layoutRevision.revision.form.errors.occurrenceInvalid'))
        return
      }
      occurrenceIndex = chosen - 1
    }
    if (!instruction.trim()) {
      setRevisionFormNotice(t('ww.layoutRevision.revision.form.errors.instructionRequired'))
      return
    }
    let charTolerance: number | undefined
    const toleranceText = toleranceInput.trim()
    if (toleranceText) {
      const parsed = Number(toleranceText)
      if (!Number.isInteger(parsed) || parsed < 0 || parsed > 20000) {
        setRevisionFormNotice(t('ww.layoutRevision.revision.form.errors.toleranceInvalid'))
        return
      }
      charTolerance = parsed
    }
    setRevisionFormNotice(null)
    controller.clearError()
    const result = await controller.mutate(PROPOSE_BUSY_KEY, expectedUpdatedAt =>
      proposeWritingRevision(
        controller.taskId,
        {
          section_id: selectedSection.section_id,
          paragraph_index: paragraphIndex,
          target_excerpt: targetExcerpt,
          occurrence_index: occurrenceIndex,
          instruction,
          char_tolerance: charTolerance,
        },
        expectedUpdatedAt,
      ),
    )
    if (result?.proposal) {
      setSelectedProposalChoice(result.proposal.proposal_id)
      setUseOverrideText(false)
      setOverrideText('')
    }
  }

  function proposalTargetStillExact(proposal: SchemaTargetedRevisionProposal): boolean {
    const draft = sections.find(section => section.section_id === proposal.section_id)
    if (!draft) return false
    const draftParagraphs = splitDraftParagraphs(draft.markdown)
    const paragraph = draftParagraphs[proposal.paragraph_index]
    if (!paragraph) return false
    return countOccurrences(paragraph, proposal.target_excerpt) > proposal.occurrence_index
  }

  async function applySelectedProposal() {
    if (!selectedProposal) return
    controller.clearError()
    const result = await controller.mutate(APPLY_BUSY_KEY, expectedUpdatedAt =>
      applyWritingRevision(
        controller.taskId,
        {
          proposal_id: selectedProposal.proposal_id,
          override_text: useOverrideText ? overrideText : undefined,
        },
        expectedUpdatedAt,
      ),
    )
    if (result) {
      setUseOverrideText(false)
      setOverrideText('')
    }
  }

  function snapshotStillExact(snapshot: SchemaRevisionSnapshot): boolean {
    const draft = sections.find(section => section.section_id === snapshot.section_id)
    return draft?.markdown === snapshot.after_markdown
  }

  async function confirmRollback() {
    if (!rollbackSnapshotId) return
    controller.clearError()
    const result = await controller.mutate(ROLLBACK_BUSY_KEY, expectedUpdatedAt =>
      rollbackWritingRevision(controller.taskId, rollbackSnapshotId, {}, expectedUpdatedAt),
    )
    if (result) setRollbackSnapshotId(null)
  }

  async function lockFinalGate() {
    if (!gateConfirmed) return
    controller.clearError()
    const result = await controller.mutate(GATE3_LOCK_BUSY_KEY, expectedUpdatedAt =>
      lockWritingGate3(controller.taskId, { confirmed: true }, expectedUpdatedAt),
    )
    if (result) setGateConfirmed(false)
  }

  async function handleArtifactDownload(kind: WritingArtifactKind) {
    controller.clearError()
    await controller.run(`artifact:download:${kind}`, () => downloadWritingArtifact(controller.taskId, kind))
  }

  async function confirmUnlockGate() {
    controller.clearError()
    const result = await controller.mutate(GATE3_UNLOCK_BUSY_KEY, expectedUpdatedAt =>
      unlockWritingGate3(controller.taskId, { reason: unlockReason }, expectedUpdatedAt),
    )
    if (result) {
      setUnlockDialogOpen(false)
      setUnlockReason('')
    }
  }

  if (!project) {
    return (
      <div role="status" className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-5 text-sm text-[var(--muted-foreground)]">
        {t('ww.layoutRevision.projectLoading')}
      </div>
    )
  }

  const selectedProposalConsumed = selectedProposal ? proposalConsumed(project, selectedProposal) : false
  const selectedProposalExact = selectedProposal ? proposalTargetStillExact(selectedProposal) : false
  const selectedProposalHasWarnings = Boolean(
    selectedProposal &&
    ((selectedProposal.footnote_drift ?? []).length > 0 || (selectedProposal.colloquial_warnings ?? []).length > 0),
  )
  const selectedProposalOutsideTolerance = Boolean(selectedProposal && !selectedProposal.within_tolerance)
  const applyBlockedByProposalQuality = !useOverrideText && (selectedProposalHasWarnings || selectedProposalOutsideTolerance)
  const applyDisabled = Boolean(
    mutationLocked ||
    !selectedProposal ||
    selectedProposalConsumed ||
    !selectedProposalExact ||
    gate3Locked ||
    !gate2Locked ||
    applyBlockedByProposalQuality,
  )
  const rollbackSnapshot = rollbackSnapshotId
    ? revisionHistory.find(snapshot => snapshot.snapshot_id === rollbackSnapshotId) ?? null
    : null
  const sectionTitles = new Map(sections.map(section => [section.section_id, section.title]))
  const rollbackUnavailableReason = gate3Locked
    ? t('ww.layoutRevision.history.rollbackGate3Locked')
    : t('ww.layoutRevision.history.rollbackChanged')

  return (
    <div className="min-w-0 space-y-5">
      <header className="min-w-0">
        <p className="text-xs font-medium uppercase tracking-wide text-[var(--muted-foreground)]">
          {t('ww.layoutRevision.eyebrow')}
        </p>
        <h1 className="mt-1 text-2xl font-semibold leading-9 [overflow-wrap:anywhere]">
          {t('ww.layoutRevision.title')}
        </h1>
        <p className="mt-1 text-sm leading-6 text-[var(--muted-foreground)]">
          {t('ww.layoutRevision.subtitle')}
        </p>
      </header>

      {controller.error && (
        <div role="alert" className="rounded-xl border border-[var(--destructive)] bg-[var(--destructive)]/10 p-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium">{t('ww.layoutRevision.error.title')}</p>
              <p className="mt-1 break-words text-sm leading-6">{errorText(controller.error)}</p>
            </div>
            <button type="button" className={secondaryClass} onClick={controller.clearError}>
              {t('ww.layoutRevision.error.dismiss')}
            </button>
          </div>
        </div>
      )}

      <section aria-labelledby="writing-layout-export" className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 id="writing-layout-export" className="flex items-center gap-2 text-lg font-medium">
              <FileDown size={18} aria-hidden />
              {t('ww.layoutRevision.export.title')}
            </h2>
            <p className="mt-1 text-sm leading-6 text-[var(--muted-foreground)]">
              {t('ww.layoutRevision.export.subtitle')}
            </p>
          </div>
          <span className="rounded-full border border-[var(--border)] px-2.5 py-1 text-xs">
            {!docxExport
              ? t('ww.layoutRevision.export.status.missing')
              : docxExport.stale
                ? t('ww.layoutRevision.export.status.stale')
                : t('ww.layoutRevision.export.status.current')}
          </span>
        </div>

        {!gate2Locked && (
          <p role="status" className="mt-3 rounded-lg border border-[var(--warning)] bg-[var(--warning-surface)] px-3 py-2 text-sm text-[var(--warning-foreground)]">
            {t('ww.layoutRevision.export.gate2Required')}
          </p>
        )}

        {docxExport ? (
          <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-2">
            <div className="min-w-0">
              <dt className="font-medium">{t('ww.layoutRevision.export.builtAt')}</dt>
              <dd className="mt-1 break-words text-[var(--muted-foreground)]">
                {formatTimestamp(docxExport.built_at, i18n.language)}
              </dd>
            </div>
            <div className="min-w-0">
              <dt className="font-medium">{t('ww.layoutRevision.export.polishApplied')}</dt>
              <dd className="mt-1 text-[var(--muted-foreground)]">
                {docxExport.polish_applied
                  ? t('ww.layoutRevision.boolean.yes')
                  : t('ww.layoutRevision.boolean.no')}
              </dd>
            </div>
            <div className="min-w-0 sm:col-span-2">
              <dt className="font-medium">{t('ww.layoutRevision.export.contentFingerprint')}</dt>
              <dd className="mt-1 break-all font-mono text-xs text-[var(--muted-foreground)]">
                {measurementFingerprintLabel(docxExport.content_fingerprint)}
              </dd>
            </div>
            <div className="min-w-0 sm:col-span-2">
              <dt className="font-medium">{t('ww.layoutRevision.export.docxSha')}</dt>
              <dd className="mt-1 break-all font-mono text-xs text-[var(--muted-foreground)]">
                {docxExport.docx_sha256}
              </dd>
            </div>
            {docxExport.stale && (
              <div className="min-w-0 sm:col-span-2">
                <dt className="font-medium">{t('ww.layoutRevision.export.staleReason')}</dt>
                <dd className="mt-1 break-words text-[var(--warning-foreground)]">
                  {docxExport.stale_reason}
                </dd>
              </div>
            )}
          </dl>
        ) : (
          <p className="mt-4 text-sm text-[var(--muted-foreground)]">
            {t('ww.layoutRevision.export.empty')}
          </p>
        )}

        {fingerprintMismatch && (
          <p role="alert" className="mt-3 rounded-lg border border-[var(--warning)] bg-[var(--warning-surface)] px-3 py-2 text-sm text-[var(--warning-foreground)]">
            {t('ww.layoutRevision.export.fingerprintMismatch')}
          </p>
        )}

        <label className="mt-4 flex min-h-11 cursor-pointer items-start gap-3 rounded-xl border border-[var(--border)] px-3 py-2.5">
          <input
            type="checkbox"
            checked={measureAfterBuild}
            disabled={busy(BUILD_BUSY_KEY)}
            onChange={event => setMeasureAfterBuild(event.target.checked)}
            className="mt-1 size-4 accent-[var(--primary)]"
          />
          <span className="min-w-0 flex-1">
            <span className="block text-sm font-medium">{t('ww.layoutRevision.export.measureAfterBuild')}</span>
            <span className="mt-0.5 block text-xs leading-5 text-[var(--muted-foreground)]">
              {t('ww.layoutRevision.export.measureAfterBuildHint')}
            </span>
          </span>
        </label>

        <div className="mt-4 flex flex-wrap items-center gap-2">
          <button
            type="button"
            className={primaryClass}
            disabled={mutationLocked || !gate2Locked}
            aria-busy={busy(BUILD_BUSY_KEY) || undefined}
            onClick={() => void handleBuildDocx()}
          >
            {busy(BUILD_BUSY_KEY) && <LoaderCircle size={16} className="animate-spin" aria-hidden />}
            {busy(BUILD_BUSY_KEY)
              ? t('ww.layoutRevision.export.building')
              : docxExport
                ? t('ww.layoutRevision.export.rebuild')
                : t('ww.layoutRevision.export.build')}
          </button>
          {exportDownloadReady ? (
            <>
              <button type="button" className={secondaryClass} disabled={mutationLocked}
                aria-busy={busy('artifact:download:docx') || undefined}
                onClick={() => void handleArtifactDownload('docx')}>
                {busy('artifact:download:docx') ? <LoaderCircle size={15} className="animate-spin" aria-hidden /> : <FileDown size={15} aria-hidden />}
                {t('ww.layoutRevision.export.downloadDocx')}
              </button>
              <button type="button" className={secondaryClass} disabled={mutationLocked}
                aria-busy={busy('artifact:download:pdf') || undefined}
                onClick={() => void handleArtifactDownload('pdf')}>
                {busy('artifact:download:pdf') ? <LoaderCircle size={15} className="animate-spin" aria-hidden /> : <FileDown size={15} aria-hidden />}
                {t('ww.layoutRevision.export.downloadPdf')}
              </button>
            </>
          ) : (
            <p className="text-sm text-[var(--muted-foreground)]">
              {t('ww.layoutRevision.export.downloadUnavailable')}
            </p>
          )}
        </div>
      </section>

      <section aria-labelledby="writing-layout-measurement" className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 id="writing-layout-measurement" className="flex items-center gap-2 text-lg font-medium">
              <Ruler size={18} aria-hidden />
              {t('ww.layoutRevision.measurement.title')}
            </h2>
            <p className="mt-1 text-sm leading-6 text-[var(--muted-foreground)]">
              {t('ww.layoutRevision.measurement.subtitle')}
            </p>
          </div>
          {measurement && (
            <span className="rounded-full border border-[var(--border)] px-2.5 py-1 text-xs">
              {measurementModeLabel(measurement.mode)}
            </span>
          )}
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-2">
          <button
            type="button"
            className={primaryClass}
            disabled={mutationLocked || !gate2Locked || !docxExport || docxExport.stale}
            aria-busy={busy(MEASURE_BUSY_KEY) || undefined}
            onClick={() => void handleMeasureLayout()}
          >
            {busy(MEASURE_BUSY_KEY) && <LoaderCircle size={16} className="animate-spin" aria-hidden />}
            {busy(MEASURE_BUSY_KEY)
              ? t('ww.layoutRevision.measurement.measuring')
              : t('ww.layoutRevision.measurement.measure')}
          </button>
        </div>

        <div className="mt-5 rounded-xl border border-[var(--border)] bg-[var(--background)] p-3">
          <h3 className="text-sm font-medium">{t('ww.layoutRevision.wordPdf.title')}</h3>
          <p className="mt-1 text-xs leading-5 text-[var(--muted-foreground)]">
            {t('ww.layoutRevision.wordPdf.hint')}
          </p>
          <div className="mt-3 grid gap-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end">
            <label className="block min-w-0">
              <span className="mb-1 block text-sm font-medium">{t('ww.layoutRevision.wordPdf.choose')}</span>
              <input
                type="file"
                accept=".pdf,application/pdf"
                className={fieldClass}
                disabled={mutationLocked}
                onChange={event => {
                  const file = event.target.files?.[0] ?? null
                  setWordPdfFile(file)
                  setWordPdfNotice(file ? validateWordPdf(file) : null)
                }}
              />
            </label>
            <button
              type="button"
              className={secondaryClass}
              disabled={mutationLocked || !wordPdfFile || Boolean(wordPdfNotice)}
              aria-busy={busy(WORD_PDF_BUSY_KEY) || undefined}
              onClick={() => void handleWordPdfUpload()}
            >
              {busy(WORD_PDF_BUSY_KEY)
                ? <LoaderCircle size={16} className="animate-spin" aria-hidden />
                : <Upload size={15} aria-hidden />}
              {busy(WORD_PDF_BUSY_KEY)
                ? t('ww.layoutRevision.wordPdf.uploading')
                : t('ww.layoutRevision.wordPdf.upload')}
            </button>
          </div>
          {wordPdfFile && (
            <p className="mt-2 break-words text-xs text-[var(--muted-foreground)]">
              {t('ww.layoutRevision.wordPdf.selected', {
                name: wordPdfFile.name,
                size: (wordPdfFile.size / (1024 * 1024)).toFixed(1),
              })}
            </p>
          )}
          {wordPdfNotice && (
            <p role="alert" className="mt-2 rounded-lg border border-[var(--destructive)] bg-[var(--destructive)]/10 px-3 py-2 text-sm">
              {wordPdfNotice}
            </p>
          )}
        </div>

        {measurement ? (
          <div className="mt-5 space-y-4">
            {measurement.stale && (
              <div role="alert" className="rounded-xl border border-[var(--warning)] bg-[var(--warning-surface)] px-3 py-2">
                <p className="text-sm font-medium text-[var(--warning-foreground)]">
                  {t('ww.layoutRevision.measurement.staleTitle')}
                </p>
                <p className="mt-1 break-words text-sm text-[var(--warning-foreground)]">
                  {measurement.stale_reason}
                </p>
              </div>
            )}

            <dl className="grid gap-3 text-sm sm:grid-cols-2">
              <div className="min-w-0">
                <dt className="font-medium">{t('ww.layoutRevision.measurement.modeLabel')}</dt>
                <dd className="mt-1 text-[var(--muted-foreground)]">{measurementModeLabel(measurement.mode)}</dd>
              </div>
              <div className="min-w-0">
                <dt className="font-medium">{t('ww.layoutRevision.measurement.measuredAt')}</dt>
                <dd className="mt-1 text-[var(--muted-foreground)]">
                  {formatTimestamp(measurement.measured_at, i18n.language)}
                </dd>
              </div>
              <div className="min-w-0">
                <dt className="font-medium">{t('ww.layoutRevision.measurement.pages')}</dt>
                <dd className="mt-1 text-[var(--muted-foreground)]">
                  {t('ww.layoutRevision.measurement.pagesValue', {
                    actual: measurement.actual_pages,
                    target: measurement.target_pages,
                    delta: formatDelta(measurement.page_delta),
                  })}
                </dd>
              </div>
              <div className="min-w-0">
                <dt className="font-medium">{t('ww.layoutRevision.measurement.tailRatio')}</dt>
                <dd className="mt-1 text-[var(--muted-foreground)]">
                  {t('ww.layoutRevision.measurement.tailRatioValue', {
                    ratio: formatRatio(measurement.tail_page_margin_ratio),
                    min: formatRatio(project.layout?.tail_page_safety_margin_ratio_min ?? 0),
                    max: formatRatio(project.layout?.tail_page_safety_margin_ratio_max ?? 0),
                    status: tailStatusLabel(measurement.tail_page_margin_status),
                  })}
                </dd>
              </div>
              <div className="min-w-0 sm:col-span-2">
                <dt className="font-medium">{t('ww.layoutRevision.measurement.fontStatus')}</dt>
                <dd className="mt-1 break-words text-[var(--muted-foreground)]">
                  {measurement.target_font_matched
                    ? t('ww.layoutRevision.measurement.fontMatched')
                    : measurement.font_substitution_warning ?? t('ww.layoutRevision.measurement.fontNotMeasured')}
                </dd>
              </div>
              {measurement.unavailable_reason && (
                <div className="min-w-0 sm:col-span-2">
                  <dt className="font-medium">{t('ww.layoutRevision.measurement.unavailableReason')}</dt>
                  <dd className="mt-1 break-words text-[var(--warning-foreground)]">
                    {measurement.unavailable_reason}
                  </dd>
                </div>
              )}
              <div className="min-w-0 sm:col-span-2">
                <dt className="font-medium">{t('ww.layoutRevision.measurement.contentFingerprint')}</dt>
                <dd className="mt-1 break-all font-mono text-xs text-[var(--muted-foreground)]">
                  {measurement.content_fingerprint}
                </dd>
              </div>
            </dl>

            {currentDetailedMeasurement ? (
              <div className="space-y-4">
                <div>
                  <h3 className="text-sm font-medium">{t('ww.layoutRevision.measurement.fontsTitle')}</h3>
                  {(currentDetailedMeasurement.embedded_fonts ?? []).length === 0 ? (
                    <p className="mt-1 text-sm text-[var(--muted-foreground)]">
                      {t('ww.layoutRevision.measurement.fontsEmpty')}
                    </p>
                  ) : (
                    <ul className="mt-2 flex flex-wrap gap-2 text-xs">
                      {(currentDetailedMeasurement.embedded_fonts ?? []).map(font => (
                        <li key={font} className="rounded-full border border-[var(--border)] px-2.5 py-1">{font}</li>
                      ))}
                    </ul>
                  )}
                </div>
                <div className="min-w-0">
                  <h3 className="text-sm font-medium">{t('ww.layoutRevision.measurement.shortTailTitle')}</h3>
                  {(currentDetailedMeasurement.short_tail_lines ?? []).length === 0 ? (
                    <p className="mt-1 text-sm text-[var(--muted-foreground)]">
                      {t('ww.layoutRevision.measurement.shortTailEmpty')}
                    </p>
                  ) : (
                    <ul className="mt-2 max-h-64 space-y-2 overflow-y-auto pr-1">
                      {(currentDetailedMeasurement.short_tail_lines ?? []).map((line, index) => {
                        const sectionTitle = line.section_id
                          ? sectionTitles.get(line.section_id) ?? line.section_id
                          : t('ww.layoutRevision.measurement.unmappedSection')
                        const paragraphLabel = line.paragraph_index === null || line.paragraph_index === undefined
                          ? t('ww.layoutRevision.measurement.unmappedParagraph')
                          : String(line.paragraph_index + 1)
                        return (
                          <li key={`${line.page_number}-${index}`} className="rounded-xl border border-[var(--border)] bg-[var(--background)] p-3 text-sm leading-6">
                            {t('ww.layoutRevision.measurement.shortTailLine', {
                              page: line.page_number,
                              section: sectionTitle,
                              paragraph: paragraphLabel,
                              width: formatRatio(line.width_ratio),
                              count: line.char_count,
                              text: line.line_text,
                            })}
                          </li>
                        )
                      })}
                    </ul>
                  )}
                </div>
              </div>
            ) : (
              <p className="rounded-lg border border-[var(--border)] bg-[var(--background)] px-3 py-2 text-sm text-[var(--muted-foreground)]">
                {t('ww.layoutRevision.measurement.detailsUnavailable')}
              </p>
            )}
          </div>
        ) : (
          <p className="mt-5 text-sm text-[var(--muted-foreground)]">
            {t('ww.layoutRevision.measurement.empty')}
          </p>
        )}
      </section>

      <section aria-labelledby="writing-layout-preview" className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 id="writing-layout-preview" className="text-lg font-medium">
              {t('ww.layoutRevision.preview.title')}
            </h2>
            <p className="mt-1 text-sm leading-6 text-[var(--muted-foreground)]">
              {t('ww.layoutRevision.preview.subtitle')}
            </p>
          </div>
          {measurementPageCount > 0 && (
            <p className="text-sm text-[var(--muted-foreground)]">
              {t('ww.layoutRevision.preview.pageCount', { count: measurementPageCount })}
            </p>
          )}
        </div>

        {!measurement && (
          <p className="mt-4 text-sm text-[var(--muted-foreground)]">
            {t('ww.layoutRevision.preview.measureFirst')}
          </p>
        )}
        {measurement?.stale && (
          <p role="status" className="mt-4 rounded-lg border border-[var(--warning)] bg-[var(--warning-surface)] px-3 py-2 text-sm text-[var(--warning-foreground)]">
            {t('ww.layoutRevision.preview.stale')}
          </p>
        )}
        {measurement && !measurement.stale && !measurement.measured_pdf_sha256 && (
          <p className="mt-4 text-sm text-[var(--muted-foreground)]">
            {t('ww.layoutRevision.preview.estimatedUnavailable')}
          </p>
        )}

        {previewAvailable && (
          <div className="mt-4 max-w-3xl space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                className={secondaryClass}
                disabled={previewPage <= 1}
                aria-label={t('ww.layoutRevision.preview.previousAria')}
                onClick={() => setPreviewPageChoice(previewPage - 1)}
              >
                <ChevronLeft size={16} aria-hidden />
                {t('ww.layoutRevision.preview.previous')}
              </button>
              <label className="flex min-h-11 items-center gap-2 text-sm">
                <span>{t('ww.layoutRevision.preview.page')}</span>
                <input
                  type="number"
                  min={1}
                  max={measurementPageCount}
                  inputMode="numeric"
                  value={previewPage}
                  onChange={event => setPreviewPageChoice(clampPage(Number(event.target.value), measurementPageCount))}
                  className={`${fieldClass} w-24`}
                  aria-label={t('ww.layoutRevision.preview.pageInputAria')}
                />
                <span className="text-[var(--muted-foreground)]">
                  {t('ww.layoutRevision.preview.of', { total: measurementPageCount })}
                </span>
              </label>
              <button
                type="button"
                className={secondaryClass}
                disabled={previewPage >= measurementPageCount}
                aria-label={t('ww.layoutRevision.preview.nextAria')}
                onClick={() => setPreviewPageChoice(previewPage + 1)}
              >
                {t('ww.layoutRevision.preview.next')}
                <ChevronRight size={16} aria-hidden />
              </button>
            </div>
            <PreviewImage
              key={`${previewPage}:${previewAttempt}`}
              src={previewUrl}
              page={previewPage}
              onRetry={() => setPreviewAttempt(value => value + 1)}
            />
          </div>
        )}
      </section>

      <section aria-labelledby="writing-targeted-revision" className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
        <div className="min-w-0">
          <h2 id="writing-targeted-revision" className="text-lg font-medium">
            {t('ww.layoutRevision.revision.title')}
          </h2>
          <p className="mt-1 text-sm leading-6 text-[var(--muted-foreground)]">
            {t('ww.layoutRevision.revision.subtitle')}
          </p>
        </div>

        {sections.length === 0 ? (
          <p className="mt-4 text-sm text-[var(--muted-foreground)]">
            {t('ww.layoutRevision.revision.noSections')}
          </p>
        ) : (
          <div className="mt-5 grid gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
            <form
              className="min-w-0 space-y-4"
              onSubmit={event => {
                event.preventDefault()
                void generateProposal()
              }}
            >
              <h3 className="text-sm font-medium">{t('ww.layoutRevision.revision.form.title')}</h3>
              <label className="block">
                <span className="mb-1 block text-sm font-medium">{t('ww.layoutRevision.revision.form.section')}</span>
                <select
                  className={fieldClass}
                  value={selectedSection?.section_id ?? ''}
                  disabled={mutationLocked}
                  onChange={event => {
                    setSectionChoice(event.target.value)
                    setParagraphChoice(0)
                    setTargetExcerpt('')
                    setOccurrenceChoice('')
                    setRevisionFormNotice(null)
                  }}
                >
                  {sections.map(section => (
                    <option key={section.section_id} value={section.section_id}>{section.title}</option>
                  ))}
                </select>
              </label>

              <label className="block">
                <span className="mb-1 block text-sm font-medium">{t('ww.layoutRevision.revision.form.paragraph')}</span>
                <select
                  className={fieldClass}
                  value={paragraphIndex}
                  disabled={mutationLocked || paragraphs.length === 0}
                  onChange={event => {
                    setParagraphChoice(Number(event.target.value))
                    setTargetExcerpt('')
                    setOccurrenceChoice('')
                    setRevisionFormNotice(null)
                  }}
                >
                  {paragraphs.map((paragraph, index) => (
                    <option key={`${selectedSection?.section_id ?? 'section'}-${index}`} value={index}>
                      {t('ww.layoutRevision.revision.form.paragraphOption', {
                        index: index + 1,
                        excerpt: compactText(paragraph, 48),
                      })}
                    </option>
                  ))}
                </select>
              </label>

              <label className="block">
                <span className="mb-1 block text-sm font-medium">{t('ww.layoutRevision.revision.form.paragraphPreview')}</span>
                <textarea
                  ref={paragraphPreviewRef}
                  readOnly
                  rows={5}
                  value={selectedParagraph}
                  className={`${fieldClass} resize-y whitespace-pre-wrap`}
                  aria-label={t('ww.layoutRevision.revision.form.paragraphPreviewAria')}
                />
              </label>
              <div className="flex flex-wrap gap-2">
                <button type="button" className={secondaryClass} disabled={!selectedParagraph} onClick={useParagraphSelection}>
                  {t('ww.layoutRevision.revision.form.useSelection')}
                </button>
                <button type="button" className={secondaryClass} disabled={!selectedParagraph} onClick={useWholeParagraph}>
                  {t('ww.layoutRevision.revision.form.useWholeParagraph')}
                </button>
              </div>

              <label className="block">
                <span className="mb-1 block text-sm font-medium">{t('ww.layoutRevision.revision.form.excerpt')}</span>
                <textarea
                  rows={4}
                  maxLength={20000}
                  value={targetExcerpt}
                  disabled={mutationLocked}
                  onChange={event => {
                    setTargetExcerpt(event.target.value)
                    setOccurrenceChoice('')
                    setRevisionFormNotice(null)
                  }}
                  className={`${fieldClass} resize-y whitespace-pre-wrap`}
                  aria-describedby="writing-revision-excerpt-state"
                />
              </label>
              <p id="writing-revision-excerpt-state" className="text-xs leading-5 text-[var(--muted-foreground)]">
                {targetExcerpt
                  ? occurrenceCount === 0
                    ? t('ww.layoutRevision.revision.form.excerptMissing')
                    : t('ww.layoutRevision.revision.form.occurrenceCount', { count: occurrenceCount })
                  : t('ww.layoutRevision.revision.form.excerptHint')}
              </p>

              {occurrenceCount > 1 && (
                <label className="block">
                  <span className="mb-1 block text-sm font-medium">{t('ww.layoutRevision.revision.form.occurrence')}</span>
                  <select
                    className={fieldClass}
                    value={occurrenceChoice}
                    disabled={mutationLocked}
                    onChange={event => {
                      setOccurrenceChoice(event.target.value)
                      setRevisionFormNotice(null)
                    }}
                  >
                    <option value="">{t('ww.layoutRevision.revision.form.occurrenceChoose')}</option>
                    {Array.from({ length: occurrenceCount }, (_, index) => (
                      <option key={index + 1} value={index + 1}>
                        {t('ww.layoutRevision.revision.form.occurrenceOption', { index: index + 1 })}
                      </option>
                    ))}
                  </select>
                </label>
              )}

              <label className="block">
                <span className="mb-1 block text-sm font-medium">{t('ww.layoutRevision.revision.form.instruction')}</span>
                <textarea
                  rows={4}
                  maxLength={4000}
                  value={instruction}
                  disabled={mutationLocked}
                  onChange={event => {
                    setInstruction(event.target.value)
                    setRevisionFormNotice(null)
                  }}
                  className={`${fieldClass} resize-y`}
                  placeholder={t('ww.layoutRevision.revision.form.instructionPlaceholder')}
                />
              </label>

              <label className="block">
                <span className="mb-1 block text-sm font-medium">{t('ww.layoutRevision.revision.form.tolerance')}</span>
                <input
                  type="number"
                  min={0}
                  max={20000}
                  step={1}
                  inputMode="numeric"
                  value={toleranceInput}
                  disabled={mutationLocked}
                  onChange={event => {
                    setToleranceInput(event.target.value)
                    setRevisionFormNotice(null)
                  }}
                  className={fieldClass}
                  placeholder={t('ww.layoutRevision.revision.form.tolerancePlaceholder')}
                />
                <span className="mt-1 block text-xs leading-5 text-[var(--muted-foreground)]">
                  {t('ww.layoutRevision.revision.form.toleranceHint')}
                </span>
              </label>

              {revisionFormNotice && (
                <p role="alert" className="rounded-lg border border-[var(--destructive)] bg-[var(--destructive)]/10 px-3 py-2 text-sm">
                  {revisionFormNotice}
                </p>
              )}

              <button
                type="submit"
                className={primaryClass}
                disabled={mutationLocked || !gate2Locked || gate3Locked}
                aria-busy={busy(PROPOSE_BUSY_KEY) || undefined}
              >
                {busy(PROPOSE_BUSY_KEY) && <LoaderCircle size={16} className="animate-spin" aria-hidden />}
                {busy(PROPOSE_BUSY_KEY)
                  ? t('ww.layoutRevision.revision.form.generating')
                  : t('ww.layoutRevision.revision.form.generate')}
              </button>
              {gate3Locked && (
                <p className="text-sm text-[var(--muted-foreground)]">
                  {t('ww.layoutRevision.revision.lockedByGate3')}
                </p>
              )}
            </form>

            <div className="min-w-0 space-y-4">
              <h3 className="text-sm font-medium">{t('ww.layoutRevision.revision.proposals.title')}</h3>
              {proposals.length === 0 ? (
                <p className="text-sm text-[var(--muted-foreground)]">
                  {t('ww.layoutRevision.revision.proposals.empty')}
                </p>
              ) : (
                <>
                  <fieldset className="max-h-56 space-y-2 overflow-y-auto rounded-xl border border-[var(--border)] p-3">
                    <legend className="px-1 text-xs font-medium text-[var(--muted-foreground)]">
                      {t('ww.layoutRevision.revision.proposals.choose')}
                    </legend>
                    {proposals.map(proposal => (
                      <label key={proposal.proposal_id} className="flex min-h-11 cursor-pointer items-start gap-3 rounded-lg px-2 py-2 hover:bg-[var(--muted)]/50">
                        <input
                          type="radio"
                          name="writing-revision-proposal"
                          checked={(selectedProposal?.proposal_id ?? '') === proposal.proposal_id}
                          onChange={() => {
                            setSelectedProposalChoice(proposal.proposal_id)
                            setUseOverrideText(false)
                            setOverrideText('')
                          }}
                          className="mt-1 size-4 accent-[var(--primary)]"
                        />
                        <span className="min-w-0 flex-1 text-sm leading-6">
                          <span className="block break-words font-medium">
                            {t('ww.layoutRevision.revision.proposals.item', {
                              section: sectionTitles.get(proposal.section_id) ?? proposal.section_id,
                              index: proposal.paragraph_index + 1,
                            })}
                          </span>
                          <span className="block break-words text-xs text-[var(--muted-foreground)]">
                            {t('ww.layoutRevision.revision.proposals.meta', {
                              when: formatTimestamp(proposal.created_at, i18n.language),
                              excerpt: compactText(proposal.target_excerpt, 56),
                            })}
                          </span>
                        </span>
                      </label>
                    ))}
                  </fieldset>

                  {selectedProposal && (
                    <article className="min-w-0 rounded-xl border border-[var(--border)] bg-[var(--background)] p-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <h4 className="text-sm font-medium">{t('ww.layoutRevision.revision.proposal.title')}</h4>
                        <span className="rounded-full border border-[var(--border)] px-2.5 py-1 text-xs">
                          {selectedProposalConsumed
                            ? t('ww.layoutRevision.revision.proposal.applied')
                            : selectedProposalExact
                              ? t('ww.layoutRevision.revision.proposal.targetExact')
                              : t('ww.layoutRevision.revision.proposal.targetChanged')}
                        </span>
                      </div>

                      {!selectedProposalExact && !selectedProposalConsumed && (
                        <p role="status" className="mt-3 rounded-lg border border-[var(--warning)] bg-[var(--warning-surface)] px-3 py-2 text-sm text-[var(--warning-foreground)]">
                          {t('ww.layoutRevision.revision.proposal.targetChangedHint')}
                        </p>
                      )}

                      <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-2">
                        <div>
                          <dt className="font-medium">{t('ww.layoutRevision.revision.proposal.originalChars')}</dt>
                          <dd className="mt-1 text-[var(--muted-foreground)]">{selectedProposal.original_chars}</dd>
                        </div>
                        <div>
                          <dt className="font-medium">{t('ww.layoutRevision.revision.proposal.revisedChars')}</dt>
                          <dd className="mt-1 text-[var(--muted-foreground)]">{selectedProposal.revised_chars}</dd>
                        </div>
                        <div>
                          <dt className="font-medium">{t('ww.layoutRevision.revision.proposal.charDelta')}</dt>
                          <dd className="mt-1 text-[var(--muted-foreground)]">{formatDelta(selectedProposal.char_delta)}</dd>
                        </div>
                        <div>
                          <dt className="font-medium">{t('ww.layoutRevision.revision.proposal.charTolerance')}</dt>
                          <dd className="mt-1 text-[var(--muted-foreground)]">
                            {t('ww.layoutRevision.revision.proposal.toleranceValue', {
                              tolerance: selectedProposal.char_tolerance,
                              state: selectedProposal.within_tolerance
                                ? t('ww.layoutRevision.revision.proposal.withinTolerance')
                                : t('ww.layoutRevision.revision.proposal.outsideTolerance'),
                            })}
                          </dd>
                        </div>
                        <div>
                          <dt className="font-medium">{t('ww.layoutRevision.revision.proposal.occurrence')}</dt>
                          <dd className="mt-1 text-[var(--muted-foreground)]">{selectedProposal.occurrence_index + 1}</dd>
                        </div>
                        <div>
                          <dt className="font-medium">{t('ww.layoutRevision.revision.proposal.createdAt')}</dt>
                          <dd className="mt-1 text-[var(--muted-foreground)]">
                            {formatTimestamp(selectedProposal.created_at, i18n.language)}
                          </dd>
                        </div>
                        <div className="sm:col-span-2">
                          <dt className="font-medium">{t('ww.layoutRevision.revision.proposal.sourceFingerprint')}</dt>
                          <dd className="mt-1 break-all font-mono text-xs text-[var(--muted-foreground)]">
                            {selectedProposal.source_content_fingerprint}
                          </dd>
                        </div>
                      </dl>

                      <div className="mt-4 grid gap-3">
                        <div>
                          <h5 className="text-sm font-medium">{t('ww.layoutRevision.revision.proposal.targetExcerpt')}</h5>
                          <pre className="mt-1 max-h-40 overflow-y-auto whitespace-pre-wrap break-words rounded-lg bg-[var(--card)] p-3 text-sm leading-6">{selectedProposal.target_excerpt}</pre>
                        </div>
                        <div>
                          <h5 className="text-sm font-medium">{t('ww.layoutRevision.revision.proposal.revisedText')}</h5>
                          <pre className="mt-1 max-h-40 overflow-y-auto whitespace-pre-wrap break-words rounded-lg bg-[var(--card)] p-3 text-sm leading-6">{selectedProposal.revised_text}</pre>
                        </div>
                        <div>
                          <h5 className="text-sm font-medium">{t('ww.layoutRevision.revision.proposal.instruction')}</h5>
                          <p className="mt-1 break-words rounded-lg bg-[var(--card)] p-3 text-sm leading-6">{selectedProposal.instruction}</p>
                        </div>
                      </div>

                      <div className="mt-4 grid gap-4">
                        <DriftWarningList
                          title={t('ww.layoutRevision.revision.proposal.footnoteDrift')}
                          warnings={selectedProposal.footnote_drift ?? []}
                          noneLabel={t('ww.layoutRevision.revision.proposal.noFootnoteDrift')}
                          categoryLabel={categoryLabel}
                          expectedLabel={t('ww.layoutRevision.warnings.expected')}
                          actualLabel={t('ww.layoutRevision.warnings.actual')}
                        />
                        <DriftWarningList
                          title={t('ww.layoutRevision.revision.proposal.colloquialWarnings')}
                          warnings={selectedProposal.colloquial_warnings ?? []}
                          noneLabel={t('ww.layoutRevision.revision.proposal.noColloquialWarnings')}
                          categoryLabel={categoryLabel}
                          expectedLabel={t('ww.layoutRevision.warnings.expected')}
                          actualLabel={t('ww.layoutRevision.warnings.actual')}
                        />
                      </div>

                      {applyBlockedByProposalQuality && (
                        <p className="mt-4 rounded-lg border border-[var(--warning)] bg-[var(--warning-surface)] px-3 py-2 text-sm text-[var(--warning-foreground)]">
                          {t('ww.layoutRevision.revision.apply.qualityBlocked')}
                        </p>
                      )}

                      <label className="mt-4 flex min-h-11 cursor-pointer items-start gap-3 rounded-xl border border-[var(--border)] px-3 py-2.5">
                        <input
                          type="checkbox"
                          checked={useOverrideText}
                          disabled={mutationLocked || selectedProposalConsumed}
                          onChange={event => setUseOverrideText(event.target.checked)}
                          className="mt-1 size-4 accent-[var(--primary)]"
                        />
                        <span className="min-w-0 flex-1">
                          <span className="block text-sm font-medium">{t('ww.layoutRevision.revision.apply.useOverride')}</span>
                          <span className="mt-0.5 block text-xs leading-5 text-[var(--muted-foreground)]">
                            {t('ww.layoutRevision.revision.apply.overrideHint')}
                          </span>
                        </span>
                      </label>
                      {useOverrideText && (
                        <label className="mt-3 block">
                          <span className="mb-1 block text-sm font-medium">{t('ww.layoutRevision.revision.apply.overrideText')}</span>
                          <textarea
                            rows={4}
                            maxLength={20000}
                            value={overrideText}
                            disabled={mutationLocked}
                            onChange={event => setOverrideText(event.target.value)}
                            className={`${fieldClass} resize-y whitespace-pre-wrap`}
                          />
                        </label>
                      )}

                      <div className="mt-4 flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          className={primaryClass}
                          disabled={applyDisabled}
                          aria-busy={busy(APPLY_BUSY_KEY) || undefined}
                          onClick={() => void applySelectedProposal()}
                        >
                          {busy(APPLY_BUSY_KEY) && <LoaderCircle size={16} className="animate-spin" aria-hidden />}
                          {busy(APPLY_BUSY_KEY)
                            ? t('ww.layoutRevision.revision.apply.applying')
                            : useOverrideText
                              ? t('ww.layoutRevision.revision.apply.applyOverride')
                              : t('ww.layoutRevision.revision.apply.apply')}
                        </button>
                      </div>
                      <p className="mt-2 text-xs leading-5 text-[var(--muted-foreground)]">
                        {t('ww.layoutRevision.revision.apply.fingerprintHint')}
                      </p>
                    </article>
                  )}
                </>
              )}
            </div>
          </div>
        )}
      </section>

      <section aria-labelledby="writing-revision-history" className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
        <h2 id="writing-revision-history" className="text-lg font-medium">
          {t('ww.layoutRevision.history.title')}
        </h2>
        <p className="mt-1 text-sm leading-6 text-[var(--muted-foreground)]">
          {t('ww.layoutRevision.history.exactOnly')}
        </p>
        {revisionHistory.length === 0 ? (
          <p className="mt-4 text-sm text-[var(--muted-foreground)]">
            {t('ww.layoutRevision.history.empty')}
          </p>
        ) : (
          <ul className="mt-4 space-y-3">
            {revisionHistory.map(snapshot => {
              const exact = snapshotStillExact(snapshot)
              const rolledBack = Boolean(snapshot.rolled_back_at)
              const canRollback = exact && !rolledBack && !gate3Locked && !mutationLocked
              return (
                <li key={snapshot.snapshot_id} className="rounded-xl border border-[var(--border)] bg-[var(--background)] p-3">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <p className="break-words text-sm font-medium">
                        {t('ww.layoutRevision.history.item', {
                          section: sectionTitles.get(snapshot.section_id) ?? snapshot.section_id,
                          index: snapshot.paragraph_index + 1,
                        })}
                      </p>
                      <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                        {formatTimestamp(snapshot.created_at, i18n.language)}
                      </p>
                      <p className="mt-2 text-sm text-[var(--muted-foreground)]">
                        {rolledBack
                          ? t('ww.layoutRevision.history.rolledBack')
                          : exact
                            ? t('ww.layoutRevision.history.exactCurrent')
                            : rollbackUnavailableReason}
                      </p>
                    </div>
                    <button
                      type="button"
                      className={secondaryClass}
                      disabled={!canRollback}
                      onClick={() => setRollbackSnapshotId(snapshot.snapshot_id)}
                    >
                      <RotateCcw size={15} aria-hidden />
                      {t('ww.layoutRevision.history.rollback')}
                    </button>
                  </div>
                </li>
              )
            })}
          </ul>
        )}
      </section>

      <section aria-labelledby="writing-gate3" className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 id="writing-gate3" className="flex items-center gap-2 text-lg font-medium">
              {gate3Locked ? <Lock size={18} aria-hidden /> : <Unlock size={18} aria-hidden />}
              {t('ww.layoutRevision.gate3.title')}
            </h2>
            <p className="mt-1 text-sm leading-6 text-[var(--muted-foreground)]">
              {gate3Locked
                ? t('ww.layoutRevision.gate3.signedOffSubtitle')
                : t('ww.layoutRevision.gate3.subtitle')}
            </p>
          </div>
          <span className="rounded-full border border-[var(--border)] px-2.5 py-1 text-xs">
            {gate3Locked
              ? t('ww.layoutRevision.gate3.state.signedOff')
              : t('ww.layoutRevision.gate3.state.open')}
          </span>
        </div>

        {visibleGate3Reasons.length > 0 && (
          <div role="alert" className="mt-4 rounded-xl border border-[var(--warning)] bg-[var(--warning-surface)] p-3">
            <p className="text-sm font-medium text-[var(--warning-foreground)]">
              {t('ww.layoutRevision.gate3.missingTitle')}
            </p>
            <ul className="mt-2 list-inside list-disc space-y-1 text-sm leading-6 text-[var(--warning-foreground)]">
              {visibleGate3Reasons.map((reason, index) => (
                <li key={`${reason.code}-${index}`}>{missingReasonText(reason)}</li>
              ))}
            </ul>
          </div>
        )}

        {gate3Locked ? (
          <div className="mt-4 space-y-4">
            <dl className="grid gap-3 text-sm sm:grid-cols-2">
              <div>
                <dt className="font-medium">{t('ww.layoutRevision.gate3.lockedAt')}</dt>
                <dd className="mt-1 text-[var(--muted-foreground)]">
                  {formatTimestamp(gate3?.locked_at, i18n.language)}
                </dd>
              </div>
              <div>
                <dt className="font-medium">{t('ww.layoutRevision.gate3.phase')}</dt>
                <dd className="mt-1 text-[var(--muted-foreground)]">
                  {signedOff
                    ? t('ww.layoutRevision.gate3.phaseSignedOff')
                    : t('ww.layoutRevision.gate3.phaseLocked')}
                </dd>
              </div>
            </dl>
            {exportDownloadReady && (
              <div className="flex flex-wrap gap-2">
                <button type="button" className={secondaryClass} disabled={mutationLocked}
                  aria-busy={busy('artifact:download:docx') || undefined}
                  onClick={() => void handleArtifactDownload('docx')}>
                  {busy('artifact:download:docx') ? <LoaderCircle size={15} className="animate-spin" aria-hidden /> : <FileDown size={15} aria-hidden />}
                  {t('ww.layoutRevision.export.downloadDocx')}
                </button>
                <button type="button" className={secondaryClass} disabled={mutationLocked}
                  aria-busy={busy('artifact:download:pdf') || undefined}
                  onClick={() => void handleArtifactDownload('pdf')}>
                  {busy('artifact:download:pdf') ? <LoaderCircle size={15} className="animate-spin" aria-hidden /> : <FileDown size={15} aria-hidden />}
                  {t('ww.layoutRevision.export.downloadPdf')}
                </button>
              </div>
            )}
            <div className="rounded-xl border border-[var(--border)] bg-[var(--background)] p-3">
              <label className="block">
                <span className="mb-1 block text-sm font-medium">{t('ww.layoutRevision.gate3.unlockReason')}</span>
                <input
                  type="text"
                  maxLength={1000}
                  value={unlockReason}
                  disabled={mutationLocked}
                  onChange={event => setUnlockReason(event.target.value)}
                  className={fieldClass}
                  placeholder={t('ww.layoutRevision.gate3.unlockReasonPlaceholder')}
                />
              </label>
              <button
                type="button"
                className={`${secondaryClass} mt-3`}
                disabled={mutationLocked}
                onClick={() => setUnlockDialogOpen(true)}
              >
                <Unlock size={15} aria-hidden />
                {t('ww.layoutRevision.gate3.unlockToRevise')}
              </button>
            </div>
          </div>
        ) : (
          <div className="mt-4 space-y-4">
            {gate3?.unlocked_at && (
              <div className="rounded-xl border border-[var(--warning)] bg-[var(--warning-surface)] p-3 text-sm text-[var(--warning-foreground)]">
                <p>
                  {t('ww.layoutRevision.gate3.unlockedAt', {
                    when: formatTimestamp(gate3.unlocked_at, i18n.language),
                  })}
                </p>
                {gate3.unlock_reason && <p className="mt-1 break-words">{gate3.unlock_reason}</p>}
                {gate3.downstream_state === 'needs_refresh' && (
                  <p className="mt-1">{t('ww.layoutRevision.gate3.needsRefresh')}</p>
                )}
              </div>
            )}
            <label className="flex min-h-11 cursor-pointer items-start gap-3 rounded-xl border border-[var(--border)] px-3 py-2.5">
              <input
                type="checkbox"
                checked={gateConfirmed}
                disabled={mutationLocked}
                onChange={event => setGateConfirmed(event.target.checked)}
                className="mt-1 size-4 accent-[var(--primary)]"
              />
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-medium">{t('ww.layoutRevision.gate3.confirm')}</span>
                <span className="mt-0.5 block text-xs leading-5 text-[var(--muted-foreground)]">
                  {t('ww.layoutRevision.gate3.confirmHint')}
                </span>
              </span>
            </label>
            <button
              type="button"
              className={primaryClass}
              disabled={mutationLocked || !gateConfirmed}
              aria-busy={busy(GATE3_LOCK_BUSY_KEY) || undefined}
              onClick={() => void lockFinalGate()}
            >
              {busy(GATE3_LOCK_BUSY_KEY) && <LoaderCircle size={16} className="animate-spin" aria-hidden />}
              {busy(GATE3_LOCK_BUSY_KEY)
                ? t('ww.layoutRevision.gate3.locking')
                : t('ww.layoutRevision.gate3.lock')}
            </button>
          </div>
        )}
      </section>

      <ConfirmDialog
        open={rollbackSnapshotId !== null}
        title={t('ww.layoutRevision.history.confirmTitle')}
        confirmLabel={t('ww.layoutRevision.history.confirmAction')}
        cancelLabel={t('ww.layoutRevision.history.confirmCancel')}
        tone="danger"
        busy={busy(ROLLBACK_BUSY_KEY)}
        busyLabel={t('ww.layoutRevision.history.confirmBusy')}
        onCancel={() => {
          if (!busy(ROLLBACK_BUSY_KEY)) setRollbackSnapshotId(null)
        }}
        onConfirm={() => void confirmRollback()}
      >
        {rollbackSnapshot && (
          <div className="space-y-2">
            <p>
              {t('ww.layoutRevision.history.confirmBody', {
                section: sectionTitles.get(rollbackSnapshot.section_id) ?? rollbackSnapshot.section_id,
                index: rollbackSnapshot.paragraph_index + 1,
              })}
            </p>
            <p>{t('ww.layoutRevision.history.exactOnly')}</p>
          </div>
        )}
      </ConfirmDialog>

      <ConfirmDialog
        open={unlockDialogOpen}
        title={t('ww.layoutRevision.gate3.unlockConfirmTitle')}
        confirmLabel={t('ww.layoutRevision.gate3.unlockConfirmAction')}
        cancelLabel={t('ww.layoutRevision.gate3.unlockConfirmCancel')}
        tone="danger"
        busy={busy(GATE3_UNLOCK_BUSY_KEY)}
        busyLabel={t('ww.layoutRevision.gate3.unlocking')}
        onCancel={() => {
          if (!busy(GATE3_UNLOCK_BUSY_KEY)) setUnlockDialogOpen(false)
        }}
        onConfirm={() => void confirmUnlockGate()}
      >
        <p>{t('ww.layoutRevision.gate3.unlockConfirmBody')}</p>
      </ConfirmDialog>
    </div>
  )
}

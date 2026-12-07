'use client'

import { useId, useMemo, useState } from 'react'
import { AlertTriangle, LoaderCircle } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { SchemaPolishDecisionSubmission, SchemaWritingProject } from '../types'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { fieldClass, primaryClass, secondaryClass } from '@/features/learner-studio/shared'
import {
  applyWritingPolishDecisions,
  runWritingVoicePolish,
  scanWritingDraftStyle,
} from '../api'
import type { WritingWorkbenchController } from '../state'
import { WritingErrorNotice } from '../shared'

type WritingProject = SchemaWritingProject
type PolishRun = NonNullable<WritingProject['polish_run']>
type PolishedParagraph = NonNullable<PolishRun['paragraphs']>[number]
type StyleScanFinding = NonNullable<PolishRun['findings']>[number]
type DriftWarning = NonNullable<PolishedParagraph['drift_warnings']>[number]
type Decision = 'accept' | 'reject' | 'edit'

type LocalDecision = {
  decision: Decision
  editedText: string
}

type DecisionStore = {
  fingerprint: string
  values: Record<string, LocalDecision>
}

type ScanStore = {
  taskId: string
  signature: string
  findings: readonly StyleScanFinding[]
}

const PARAGRAPH_SEPARATOR = /(?:\r\n|\r|\n)[ \t]*(?:\r\n|\r|\n)+/
const SCAN_BUSY_KEY = 'writing.phase5.scan'
const POLISH_BUSY_KEY = 'writing.phase5.polish'
const APPLY_BUSY_KEY = 'writing.phase5.apply'

function hashText(value: string): string {
  let hash = 5381
  for (let index = 0; index < value.length; index += 1) {
    hash = (hash * 33) ^ value.charCodeAt(index)
  }
  return (hash >>> 0).toString(36)
}

function scanSignature(project: WritingProject): string {
  return (project.section_drafts ?? [])
    .map(draft =>
      [
        draft.section_id,
        draft.updated_at ?? '',
        String(draft.char_count),
        String(draft.markdown.length),
        hashText(draft.markdown),
      ].join(':'),
    )
    .join('|')
}

function paragraphKey(paragraph: Pick<PolishedParagraph, 'section_id' | 'paragraph_index'>): string {
  return `${paragraph.section_id}:${paragraph.paragraph_index}`
}

function polishFingerprint(run: PolishRun | null | undefined, taskId: string): string {
  if (!run) return `${taskId}:none`
  const paragraphs = (run.paragraphs ?? [])
    .map(paragraph => {
      const warnings = (paragraph.drift_warnings ?? [])
        .map(warning =>
          [warning.category, warning.message, warning.expected ?? '', warning.actual ?? ''].join(':'),
        )
        .join(',')
      return [
        paragraph.section_id,
        paragraph.paragraph_index,
        paragraph.decision,
        hashText(paragraph.original_text),
        hashText(paragraph.polished_text),
        hashText(paragraph.edited_text ?? ''),
        hashText(warnings),
      ].join(':')
    })
    .join(';')
  return [
    taskId,
    run.created_at ?? '',
    String(run.anchored_to_class_a),
    String(run.stale),
    run.stale_reason ?? '',
    paragraphs,
  ].join('|')
}

function paragraphDomId(paragraph: Pick<PolishedParagraph, 'section_id' | 'paragraph_index'>): string {
  return `writing-polish-${paragraph.section_id}-${paragraph.paragraph_index}`
}

function scanCategoryRank(category: string): number {
  if (category === 'meta_narration') return 0
  if (category === 'symmetric_cliche') return 1
  if (category === 'colloquial_redline') return 2
  return 3
}

function compactContext(text: string, edge: 'prefix' | 'suffix'): string {
  const limit = 96
  const chars = Array.from(text)
  if (chars.length <= limit) return text
  if (edge === 'prefix') return `…${chars.slice(-limit).join('')}`
  return `${chars.slice(0, limit).join('')}…`
}

function compactMiddle(text: string): string {
  const chars = Array.from(text)
  if (chars.length <= 420) return text
  return `${chars.slice(0, 220).join('')}…${chars.slice(-180).join('')}`
}

function inlineDiff(original: string, polished: string) {
  const before = Array.from(original)
  const after = Array.from(polished)
  let prefixLength = 0
  while (
    prefixLength < before.length &&
    prefixLength < after.length &&
    before[prefixLength] === after[prefixLength]
  ) {
    prefixLength += 1
  }
  let suffixLength = 0
  while (
    suffixLength < before.length - prefixLength &&
    suffixLength < after.length - prefixLength &&
    before[before.length - 1 - suffixLength] === after[after.length - 1 - suffixLength]
  ) {
    suffixLength += 1
  }
  return {
    prefix: before.slice(0, prefixLength).join(''),
    removed: before.slice(prefixLength, before.length - suffixLength).join(''),
    added: after.slice(prefixLength, after.length - suffixLength).join(''),
    suffix: before.slice(before.length - suffixLength).join(''),
  }
}

function formatTimestamp(value: string, locale: string): string {
  const timestamp = Date.parse(value)
  if (Number.isNaN(timestamp)) return value
  return new Date(timestamp).toLocaleString(locale, { dateStyle: 'medium', timeStyle: 'short' })
}

function polishStaleReasonKey(reason: string | null | undefined): string {
  if (reason === 'Class-A handwritten samples changed; rerun Phase 5 voice polish.') {
    return 'ww.polish.run.staleReason.classAChanged'
  }
  if (reason === 'Gate 2 was unlocked; polish must be rerun.') {
    return 'ww.polish.run.staleReason.gate2Unlocked'
  }
  return 'ww.polish.run.staleReason.generic'
}

function warningClasses(category: DriftWarning['category']): string {
  if (category === 'fact_drift') {
    return 'border-[var(--destructive)] bg-[var(--destructive)]/10'
  }
  if (category === 'footnote_drift') {
    return 'border-[var(--warning)] bg-[var(--warning-surface)]'
  }
  return 'border-[var(--primary)] bg-[var(--primary)]/10'
}

function CompactDiff({
  original,
  polished,
  originalLabel,
  polishedLabel,
  unchangedLabel,
}: {
  original: string
  polished: string
  originalLabel: string
  polishedLabel: string
  unchangedLabel: string
}) {
  if (original === polished) {
    return <p className="text-sm text-[var(--muted-foreground)]">{unchangedLabel}</p>
  }
  const diff = inlineDiff(original, polished)
  const prefix = compactContext(diff.prefix, 'prefix')
  const suffix = compactContext(diff.suffix, 'suffix')
  return (
    <div className="grid gap-2 sm:grid-cols-2">
      <div className="min-w-0 rounded-lg border border-[var(--border)] bg-[var(--background)] p-3">
        <p className="mb-1 text-xs font-medium text-[var(--muted-foreground)]">{originalLabel}</p>
        <p className="whitespace-pre-wrap text-sm leading-6 [overflow-wrap:anywhere]">
          <span>{prefix}</span>
          {diff.removed && (
            <del className="rounded bg-[var(--destructive)]/10 px-0.5 text-[var(--destructive)] decoration-2">
              {compactMiddle(diff.removed)}
            </del>
          )}
          <span>{suffix}</span>
        </p>
      </div>
      <div className="min-w-0 rounded-lg border border-[var(--border)] bg-[var(--background)] p-3">
        <p className="mb-1 text-xs font-medium text-[var(--muted-foreground)]">{polishedLabel}</p>
        <p className="whitespace-pre-wrap text-sm leading-6 [overflow-wrap:anywhere]">
          <span>{prefix}</span>
          {diff.added && (
            <ins className="rounded bg-[var(--success)]/10 px-0.5 text-[var(--success-foreground)] no-underline">
              {compactMiddle(diff.added)}
            </ins>
          )}
          <span>{suffix}</span>
        </p>
      </div>
    </div>
  )
}

function ParagraphReviewCard({
  paragraph,
  sectionTitle,
  localDecision,
  disabled,
  applyBusy,
  onDecision,
  onEditText,
  onClear,
}: {
  paragraph: PolishedParagraph
  sectionTitle: string
  localDecision: LocalDecision | undefined
  disabled: boolean
  applyBusy: boolean
  onDecision: (decision: Decision) => void
  onEditText: (text: string) => void
  onClear: () => void
}) {
  const { t } = useTranslation()
  const id = useId()
  const editId = `${id}-edit`
  const editHintId = `${id}-edit-hint`
  const warnings = paragraph.drift_warnings ?? []
  const serverPending = paragraph.decision === 'pending'
  const effectiveDecision = serverPending ? localDecision?.decision ?? 'pending' : paragraph.decision
  const hasDrift = warnings.length > 0
  const acceptBlocked = hasDrift
  const controlsDisabled = disabled || !serverPending
  const statusLabels = {
    pending: t('ww.polish.review.status.pending'),
    accept: t('ww.polish.review.status.accept'),
    reject: t('ww.polish.review.status.reject'),
    edit: t('ww.polish.review.status.edit'),
  }
  const warningLabels: Record<DriftWarning['category'], string> = {
    footnote_drift: t('ww.polish.warnings.category.footnoteDrift'),
    fact_drift: t('ww.polish.warnings.category.factDrift'),
    colloquial_introduced: t('ww.polish.warnings.category.colloquialIntroduced'),
  }
  const editText = localDecision?.editedText ?? paragraph.edited_text ?? paragraph.polished_text

  return (
    <article
      id={paragraphDomId(paragraph)}
      className="scroll-mt-24 rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="break-words text-base font-medium leading-7">
            {t('ww.polish.review.paragraphTitle', {
              section: sectionTitle,
              index: paragraph.paragraph_index + 1,
            })}
          </h3>
          <p className="mt-1 text-xs text-[var(--muted-foreground)]">
            {statusLabels[effectiveDecision]}
          </p>
        </div>
        {serverPending && (
          <div
            role="group"
            aria-label={t('ww.polish.review.decisionGroup')}
            className="flex flex-wrap gap-2"
          >
            <button
              type="button"
              aria-pressed={localDecision?.decision === 'accept'}
              disabled={controlsDisabled || acceptBlocked}
              onClick={() => onDecision('accept')}
              className={`${secondaryClass} ${localDecision?.decision === 'accept' ? 'border-[var(--primary)] bg-[var(--primary)]/10 font-medium' : ''}`}
            >
              {t('ww.polish.review.accept')}
            </button>
            <button
              type="button"
              aria-pressed={localDecision?.decision === 'reject'}
              disabled={controlsDisabled}
              onClick={() => onDecision('reject')}
              className={`${secondaryClass} ${localDecision?.decision === 'reject' ? 'border-[var(--primary)] bg-[var(--primary)]/10 font-medium' : ''}`}
            >
              {t('ww.polish.review.reject')}
            </button>
            <button
              type="button"
              aria-pressed={localDecision?.decision === 'edit'}
              disabled={controlsDisabled}
              onClick={() => onDecision('edit')}
              className={`${secondaryClass} ${localDecision?.decision === 'edit' ? 'border-[var(--primary)] bg-[var(--primary)]/10 font-medium' : ''}`}
            >
              {t('ww.polish.review.edit')}
            </button>
            {localDecision && (
              <button type="button" disabled={controlsDisabled} onClick={onClear} className={secondaryClass}>
                {t('ww.polish.review.clear')}
              </button>
            )}
          </div>
        )}
      </div>

      {acceptBlocked && serverPending && (
        <p className="mt-3 rounded-lg border border-[var(--warning)] bg-[var(--warning-surface)] px-3 py-2 text-sm text-[var(--warning-foreground)]">
          {t('ww.polish.review.acceptDisabledDrift')}
        </p>
      )}

      {warnings.length > 0 && (
        <div className="mt-4 space-y-2" aria-label={t('ww.polish.warnings.title')}>
          {warnings.map((warning, index) => (
            <div
              key={`${warning.category}-${index}`}
              className={`rounded-xl border px-3 py-2 ${warningClasses(warning.category)}`}
            >
              <div className="flex min-w-0 items-start gap-2">
                <AlertTriangle size={16} className="mt-1 shrink-0" aria-hidden />
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium">{warningLabels[warning.category]}</p>
                  <p className="mt-0.5 break-words text-sm leading-6">{warning.message}</p>
                  {(warning.expected != null || warning.actual != null) && (
                    <dl className="mt-2 grid gap-2 text-xs sm:grid-cols-2">
                      <div className="min-w-0">
                        <dt className="font-medium">{t('ww.polish.warnings.expected')}</dt>
                        <dd className="mt-0.5 break-words">{warning.expected ?? '—'}</dd>
                      </div>
                      <div className="min-w-0">
                        <dt className="font-medium">{t('ww.polish.warnings.actual')}</dt>
                        <dd className="mt-0.5 break-words">{warning.actual ?? '—'}</dd>
                      </div>
                    </dl>
                  )}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="mt-4 grid gap-3 xl:grid-cols-2">
        <section className="min-w-0 rounded-xl border border-[var(--border)] bg-[var(--background)] p-3">
          <h4 className="text-xs font-medium uppercase tracking-wide text-[var(--muted-foreground)]">
            {t('ww.polish.review.original')}
          </h4>
          <div className="mt-2 whitespace-pre-wrap break-words text-sm leading-7 [overflow-wrap:anywhere]">
            {paragraph.original_text}
          </div>
        </section>
        <section className="min-w-0 rounded-xl border border-[var(--border)] bg-[var(--background)] p-3">
          <h4 className="text-xs font-medium uppercase tracking-wide text-[var(--muted-foreground)]">
            {t('ww.polish.review.polished')}
          </h4>
          <div className="mt-2 whitespace-pre-wrap break-words text-sm leading-7 [overflow-wrap:anywhere]">
            {paragraph.polished_text}
          </div>
        </section>
      </div>

      <div className="mt-3">
        <h4 className="mb-2 text-xs font-medium uppercase tracking-wide text-[var(--muted-foreground)]">
          {t('ww.polish.review.diff')}
        </h4>
        <CompactDiff
          original={paragraph.original_text}
          polished={paragraph.polished_text}
          originalLabel={t('ww.polish.review.original')}
          polishedLabel={t('ww.polish.review.polished')}
          unchangedLabel={t('ww.polish.review.noDiff')}
        />
        <details className="mt-2 rounded-xl border border-[var(--border)] bg-[var(--background)]">
          <summary className="min-h-11 cursor-pointer select-none rounded-xl px-3 py-2.5 text-sm text-[var(--foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]">
            {t('ww.polish.review.exactDiff')}
          </summary>
          {paragraph.diff_text ? (
            <pre className="max-h-80 overflow-auto border-t border-[var(--border)] px-3 py-3 text-xs leading-5 whitespace-pre">
              {paragraph.diff_text}
            </pre>
          ) : (
            <p className="border-t border-[var(--border)] px-3 py-3 text-sm text-[var(--muted-foreground)]">
              {t('ww.polish.review.noDiff')}
            </p>
          )}
        </details>
      </div>

      {serverPending && localDecision?.decision === 'edit' && (
        <div className="mt-4">
          <label htmlFor={editId} className="text-sm font-medium">
            {t('ww.polish.review.editLabel')}
          </label>
          <textarea
            id={editId}
            value={editText}
            disabled={applyBusy}
            onChange={event => onEditText(event.target.value)}
            rows={6}
            aria-describedby={editHintId}
            className={`${fieldClass} mt-2 min-h-32 resize-y whitespace-pre-wrap leading-6`}
          />
          <p id={editHintId} className="mt-1 text-xs leading-5 text-[var(--muted-foreground)]">
            {t('ww.polish.review.editHint')}
          </p>
        </div>
      )}

      {!serverPending && paragraph.decision === 'edit' && paragraph.edited_text && (
        <section className="mt-4 rounded-xl border border-[var(--border)] bg-[var(--background)] p-3">
          <h4 className="text-xs font-medium uppercase tracking-wide text-[var(--muted-foreground)]">
            {t('ww.polish.review.edited')}
          </h4>
          <div className="mt-2 whitespace-pre-wrap break-words text-sm leading-7 [overflow-wrap:anywhere]">
            {paragraph.edited_text}
          </div>
        </section>
      )}
    </article>
  )
}

function PolishPhaseContent({
  controller,
  project,
}: {
  controller: WritingWorkbenchController
  project: WritingProject
}) {
  const { t, i18n } = useTranslation()
  const [scanState, setScanState] = useState<ScanStore | null>(null)
  const [decisionStore, setDecisionStore] = useState<DecisionStore>({ fingerprint: '', values: {} })
  const [advanceToLayout, setAdvanceToLayout] = useState(false)
  const [confirmRerun, setConfirmRerun] = useState(false)

  const polishRun = project.polish_run ?? null
  const paragraphs = useMemo(() => polishRun?.paragraphs ?? [], [polishRun])
  const draftSignature = useMemo(() => scanSignature(project), [project])
  const fingerprint = useMemo(
    () => polishFingerprint(polishRun, controller.taskId),
    [polishRun, controller.taskId],
  )
  const decisions = useMemo(
    () => (decisionStore.fingerprint === fingerprint ? decisionStore.values : {}),
    [decisionStore, fingerprint],
  )
  const decisionsWereReset =
    decisionStore.fingerprint !== fingerprint && Object.keys(decisionStore.values).length > 0

  const sectionTitles = useMemo(() => {
    const titles = new Map<string, string>()
    for (const draft of project.section_drafts ?? []) titles.set(draft.section_id, draft.title)
    return titles
  }, [project.section_drafts])

  const paragraphByKey = useMemo(() => {
    const rows = new Map<string, PolishedParagraph>()
    for (const paragraph of paragraphs) rows.set(paragraphKey(paragraph), paragraph)
    return rows
  }, [paragraphs])

  const scanIsCurrent =
    scanState !== null && scanState.taskId === controller.taskId && scanState.signature === draftSignature
  const scanIsStale = scanState !== null && !scanIsCurrent
  const visibleFindings = useMemo(() => {
    if (scanState && scanIsCurrent) return scanState.findings
    if (scanIsStale) return []
    return polishRun?.findings ?? []
  }, [scanIsCurrent, scanIsStale, scanState, polishRun])
  const findingsFromRun = !scanIsCurrent && !scanIsStale && Boolean(polishRun)

  const groupedFindings = useMemo(() => {
    const groups = new Map<string, StyleScanFinding[]>()
    for (const finding of visibleFindings) {
      const rows = groups.get(finding.category) ?? []
      rows.push(finding)
      groups.set(finding.category, rows)
    }
    return [...groups.entries()].sort(
      ([first], [second]) => scanCategoryRank(first) - scanCategoryRank(second),
    )
  }, [visibleFindings])

  const submissions = useMemo<SchemaPolishDecisionSubmission[]>(() => {
    const rows: SchemaPolishDecisionSubmission[] = []
    for (const paragraph of paragraphs) {
      if (paragraph.decision !== 'pending') continue
      const local = decisions[paragraphKey(paragraph)]
      if (!local) continue
      rows.push({
        section_id: paragraph.section_id,
        paragraph_index: paragraph.paragraph_index,
        decision: local.decision,
        ...(local.decision === 'edit' ? { edited_text: local.editedText } : {}),
      })
    }
    return rows
  }, [decisions, paragraphs])

  const validationIssue = useMemo(() => {
    for (const paragraph of paragraphs) {
      if (paragraph.decision !== 'pending') continue
      const local = decisions[paragraphKey(paragraph)]
      if (!local) continue
      if (local.decision === 'edit' && !local.editedText.trim()) return 'editRequired'
      if (local.decision === 'edit' && PARAGRAPH_SEPARATOR.test(local.editedText)) return 'separator'
      if (local.decision === 'accept' && (paragraph.drift_warnings ?? []).length > 0) return 'acceptDrift'
    }
    return null
  }, [decisions, paragraphs])

  const scanCategoryLabels: Record<string, string> = {
    meta_narration: t('ww.polish.scan.category.metaNarration'),
    symmetric_cliche: t('ww.polish.scan.category.symmetricCliche'),
    colloquial_redline: t('ww.polish.scan.category.colloquialRedline'),
  }
  const validationMessage =
    validationIssue === 'editRequired'
      ? t('ww.polish.apply.validation.editRequired')
      : validationIssue === 'separator'
        ? t('ww.polish.apply.validation.separator')
        : validationIssue === 'acceptDrift'
          ? t('ww.polish.apply.validation.acceptDrift')
          : null

  const scanBusy = controller.busyKey === SCAN_BUSY_KEY
  const polishBusy = controller.busyKey === POLISH_BUSY_KEY
  const applyBusy = controller.busyKey === APPLY_BUSY_KEY
  const anyBusy = controller.busyKey !== null
  const gate2Locked = project.gates?.gate2?.state === 'locked'
  const voiceAnchorMissing = polishRun
    ? !polishRun.anchored_to_class_a
    : !project.digest?.style_profile_a
  const serverResolvedCount = paragraphs.filter(paragraph => paragraph.decision !== 'pending').length
  const serverPendingCount = paragraphs.length - serverResolvedCount
  const decidedCount = submissions.length
  const undecidedCount = Math.max(0, serverPendingCount - decidedCount)
  const actionsLocked = anyBusy || controller.conflict || !gate2Locked
  const canApply =
    decidedCount > 0 &&
    validationIssue === null &&
    !actionsLocked &&
    !polishRun?.stale &&
    paragraphs.length > 0

  function updateDecision(paragraph: PolishedParagraph, decision: Decision) {
    const key = paragraphKey(paragraph)
    setDecisionStore(current => {
      const base = current.fingerprint === fingerprint ? current.values : {}
      const existing = base[key]
      return {
        fingerprint,
        values: {
          ...base,
          [key]: {
            decision,
            editedText: existing?.editedText ?? paragraph.edited_text ?? paragraph.polished_text,
          },
        },
      }
    })
  }

  function updateEditText(paragraph: PolishedParagraph, text: string) {
    const key = paragraphKey(paragraph)
    setDecisionStore(current => {
      const base = current.fingerprint === fingerprint ? current.values : {}
      const existing = base[key] ?? { decision: 'edit' as const, editedText: paragraph.polished_text }
      return {
        fingerprint,
        values: {
          ...base,
          [key]: { ...existing, decision: 'edit', editedText: text },
        },
      }
    })
  }

  function clearDecision(paragraph: PolishedParagraph) {
    const key = paragraphKey(paragraph)
    setDecisionStore(current => {
      const base = current.fingerprint === fingerprint ? current.values : {}
      const values = { ...base }
      delete values[key]
      return { fingerprint, values }
    })
  }

  async function runScan() {
    controller.clearError()
    const signature = draftSignature
    const result = await controller.run(SCAN_BUSY_KEY, () => scanWritingDraftStyle(controller.taskId))
    if (result) {
      setScanState({ taskId: controller.taskId, signature, findings: result.findings ?? [] })
    }
  }

  async function executePolishRun() {
    setConfirmRerun(false)
    controller.clearError()
    const result = await controller.mutate(POLISH_BUSY_KEY, (expectedUpdatedAt: string) =>
      runWritingVoicePolish(controller.taskId, {}, expectedUpdatedAt),
    )
    if (result) {
      setDecisionStore({
        fingerprint: polishFingerprint(result.project.polish_run, controller.taskId),
        values: {},
      })
    }
  }

  function startPolishRun() {
    if (polishRun) setConfirmRerun(true)
    else void executePolishRun()
  }

  async function applyDecisions() {
    if (!canApply) return
    controller.clearError()
    const result = await controller.mutate(APPLY_BUSY_KEY, (expectedUpdatedAt: string) =>
      applyWritingPolishDecisions(
        controller.taskId,
        { decisions: submissions, advance_to_layout: advanceToLayout },
        expectedUpdatedAt,
      ),
    )
    if (result) {
      setDecisionStore({
        fingerprint: polishFingerprint(result.project.polish_run, controller.taskId),
        values: {},
      })
    }
  }

  return (
    <div className="min-w-0 space-y-5">
      <header className="min-w-0">
        <h1 className="text-2xl font-semibold leading-9 [overflow-wrap:anywhere]">
          {t('ww.polish.title')}
        </h1>
        <p className="mt-1 text-sm leading-6 text-[var(--muted-foreground)]">
          {t('ww.polish.subtitle')}
        </p>
      </header>

      {controller.error && <WritingErrorNotice error={controller.error} />}

      {controller.conflict && (
        <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--warning)] bg-[var(--warning-surface)] p-4">
          <p className="min-w-0 flex-1 text-sm leading-6 text-[var(--warning-foreground)]">
            {t('ww.polish.conflict')}
          </p>
          <button type="button" className={secondaryClass} onClick={() => void controller.reload()}>
            {t('ww.polish.reload')}
          </button>
        </div>
      )}

      {!gate2Locked && (
        <div role="alert" className="rounded-xl border border-[var(--warning)] bg-[var(--warning-surface)] p-4 text-sm text-[var(--warning-foreground)]">
          {t('ww.polish.gate2Required')}
        </div>
      )}

      {decisionsWereReset && (
        <div role="status" className="rounded-xl border border-[var(--border)] bg-[var(--card)] p-3 text-sm text-[var(--muted-foreground)]">
          {t('ww.polish.runChanged')}
        </div>
      )}

      <section aria-labelledby="writing-polish-scan" className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 id="writing-polish-scan" className="text-lg font-medium">
              {t('ww.polish.scan.title')}
            </h2>
            <p className="mt-1 text-sm leading-6 text-[var(--muted-foreground)]">
              {t('ww.polish.scan.subtitle')}
            </p>
          </div>
          <button
            type="button"
            className={secondaryClass}
            disabled={actionsLocked}
            aria-busy={scanBusy || undefined}
            onClick={() => void runScan()}
          >
            {scanBusy && <LoaderCircle size={16} className="animate-spin" aria-hidden />}
            {scanBusy ? t('ww.polish.scan.running') : t('ww.polish.scan.action')}
          </button>
        </div>

        {scanIsStale && (
          <p role="status" className="mt-3 rounded-lg border border-[var(--warning)] bg-[var(--warning-surface)] px-3 py-2 text-sm text-[var(--warning-foreground)]">
            {t('ww.polish.scan.stale')}
          </p>
        )}
        {findingsFromRun && (
          <p className="mt-3 text-xs text-[var(--muted-foreground)]">
            {t('ww.polish.scan.fromRun')}
          </p>
        )}

        <div className="mt-4" aria-live="polite">
          {visibleFindings.length === 0 ? (
            <p className="text-sm text-[var(--muted-foreground)]">
              {scanIsCurrent || findingsFromRun
                ? t('ww.polish.scan.none')
                : t('ww.polish.scan.empty')}
            </p>
          ) : (
            <div className="space-y-4">
              <p className="text-sm text-[var(--muted-foreground)]">
                {t('ww.polish.scan.count', { count: visibleFindings.length })}
              </p>
              {groupedFindings.map(([category, findings]) => (
                <section key={category} className="min-w-0">
                  <h3 className="text-sm font-medium">
                    {scanCategoryLabels[category] ?? t('ww.polish.scan.category.unknown')}
                  </h3>
                  <ul className="mt-2 space-y-2">
                    {findings.map((finding, index) => {
                      const section = sectionTitles.get(finding.section_id) ?? finding.section_id
                      const location = t('ww.polish.scan.location', {
                        section,
                        index: finding.paragraph_index + 1,
                      })
                      const targetId = `writing-polish-${finding.section_id}-${finding.paragraph_index}`
                      return (
                        <li key={`${finding.section_id}-${finding.paragraph_index}-${index}`} className="rounded-xl border border-[var(--border)] bg-[var(--background)] p-3">
                          {paragraphs.length > 0 ? (
                            <a href={`#${targetId}`} className="text-sm font-medium text-[var(--primary)] underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]">
                              {location}
                            </a>
                          ) : (
                            <p className="text-sm font-medium">{location}</p>
                          )}
                          <p className="mt-2 break-words text-xs text-[var(--muted-foreground)]">
                            <span className="font-medium">{t('ww.polish.scan.pattern')}</span>{' '}
                            {finding.pattern}
                          </p>
                          <blockquote className="mt-2 border-l-2 border-[var(--border)] pl-3 text-sm leading-6 [overflow-wrap:anywhere]">
                            <span className="sr-only">{t('ww.polish.scan.excerpt')}</span>
                            {finding.matched_text}
                          </blockquote>
                          <p className="mt-2 break-words text-sm leading-6">
                            <span className="font-medium">{t('ww.polish.scan.suggestion')}</span>{' '}
                            {finding.suggestion}
                          </p>
                        </li>
                      )
                    })}
                  </ul>
                </section>
              ))}
            </div>
          )}
        </div>
      </section>

      <section aria-labelledby="writing-polish-run" className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 id="writing-polish-run" className="text-lg font-medium">
              {t('ww.polish.run.title')}
            </h2>
            {polishRun?.created_at && (
              <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                {t('ww.polish.run.createdAt', {
                  when: formatTimestamp(polishRun.created_at, i18n.language),
                })}
              </p>
            )}
          </div>
          <button
            type="button"
            className={primaryClass}
            disabled={actionsLocked}
            aria-busy={polishBusy || undefined}
            onClick={startPolishRun}
          >
            {polishBusy && <LoaderCircle size={16} className="animate-spin" aria-hidden />}
            {polishBusy
              ? t('ww.polish.run.running')
              : polishRun
                ? t('ww.polish.run.rerun')
                : t('ww.polish.run.action')}
          </button>
        </div>

        {voiceAnchorMissing && (
          <div className="mt-3 rounded-xl border border-[var(--warning)] bg-[var(--warning-surface)] px-3 py-2">
            <p className="text-sm font-medium text-[var(--warning-foreground)]">
              {t('ww.polish.classAMissing.title')}
            </p>
            <p className="mt-1 text-sm leading-6 text-[var(--warning-foreground)]">
              {t('ww.polish.classAMissing.body')}
            </p>
          </div>
        )}

        {polishRun && (
          <div className="mt-3 flex flex-wrap gap-2 text-xs">
            <span className="rounded-full border border-[var(--border)] px-2.5 py-1">
              {polishRun.anchored_to_class_a
                ? t('ww.polish.run.anchored')
                : t('ww.polish.run.notAnchored')}
            </span>
            <span className="rounded-full border border-[var(--border)] px-2.5 py-1">
              {t('ww.polish.review.count', { count: paragraphs.length })}
            </span>
          </div>
        )}

        {polishRun?.stale && (
          <div role="alert" className="mt-3 rounded-xl border border-[var(--destructive)] bg-[var(--destructive)]/10 px-3 py-2">
            <p className="text-sm font-medium">{t('ww.polish.run.staleTitle')}</p>
            <p className="mt-1 break-words text-sm leading-6">
              {t(polishStaleReasonKey(polishRun.stale_reason))}
            </p>
          </div>
        )}

        {!polishRun && (
          <p className="mt-4 text-sm leading-6 text-[var(--muted-foreground)]">
            {t('ww.polish.run.empty')}
          </p>
        )}
      </section>

      {polishRun && (
        <>
          <section aria-labelledby="writing-polish-apply" className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <h2 id="writing-polish-apply" className="text-lg font-medium">
                  {t('ww.polish.apply.title')}
                </h2>
                <p className="mt-1 text-sm leading-6 text-[var(--muted-foreground)]">
                  {t('ww.polish.apply.summary', {
                    decided: decidedCount,
                    pending: undecidedCount,
                    resolved: serverResolvedCount,
                  })}
                </p>
              </div>
              <button
                type="button"
                className={primaryClass}
                disabled={!canApply}
                aria-busy={applyBusy || undefined}
                onClick={() => void applyDecisions()}
              >
                {applyBusy && <LoaderCircle size={16} className="animate-spin" aria-hidden />}
                {applyBusy
                  ? t('ww.polish.apply.running')
                  : t('ww.polish.apply.action', { count: decidedCount })}
              </button>
            </div>

            <label className="mt-4 flex min-h-11 cursor-pointer items-start gap-3 rounded-xl border border-[var(--border)] px-3 py-2.5">
              <input
                type="checkbox"
                checked={advanceToLayout}
                disabled={applyBusy}
                onChange={event => setAdvanceToLayout(event.target.checked)}
                className="mt-1 size-4 accent-[var(--primary)]"
              />
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-medium">{t('ww.polish.apply.advance')}</span>
                <span className="mt-0.5 block text-xs leading-5 text-[var(--muted-foreground)]">
                  {t('ww.polish.apply.advanceHint')}
                </span>
              </span>
            </label>

            {advanceToLayout && undecidedCount > 0 && (
              <p className="mt-2 text-sm leading-6 text-[var(--warning-foreground)]">
                {t('ww.polish.apply.advancePendingHint')}
              </p>
            )}
            <p className="mt-2 text-xs leading-5 text-[var(--muted-foreground)]">
              {t('ww.polish.apply.onceHint')}
            </p>
            {validationMessage && (
              <p role="alert" className="mt-2 rounded-lg border border-[var(--destructive)] bg-[var(--destructive)]/10 px-3 py-2 text-sm">
                {validationMessage}
              </p>
            )}
            {polishRun.stale && (
              <p className="mt-2 text-sm text-[var(--muted-foreground)]">
                {t('ww.polish.apply.staleDisabled')}
              </p>
            )}
          </section>

          <section aria-labelledby="writing-polish-review" className="min-w-0">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h2 id="writing-polish-review" className="text-lg font-medium">
                {t('ww.polish.review.title')}
              </h2>
              <p className="text-sm text-[var(--muted-foreground)]">
                {t('ww.polish.review.count', { count: paragraphs.length })}
              </p>
            </div>
            {paragraphs.length === 0 ? (
              <p className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 text-sm text-[var(--muted-foreground)]">
                {t('ww.polish.review.empty')}
              </p>
            ) : (
              <div className="space-y-4">
                {paragraphs.map(paragraph => {
                  const key = paragraphKey(paragraph)
                  return (
                    <ParagraphReviewCard
                      key={key}
                      paragraph={paragraph}
                      sectionTitle={sectionTitles.get(paragraph.section_id) ?? paragraph.section_id}
                      localDecision={decisions[key]}
                      disabled={actionsLocked || Boolean(polishRun.stale)}
                      applyBusy={applyBusy}
                      onDecision={decision => updateDecision(paragraph, decision)}
                      onEditText={text => updateEditText(paragraph, text)}
                      onClear={() => clearDecision(paragraph)}
                    />
                  )
                })}
              </div>
            )}
          </section>
        </>
      )}

      <ConfirmDialog
        open={confirmRerun}
        title={t('ww.polish.run.confirmTitle')}
        confirmLabel={t('ww.polish.run.confirmAction')}
        cancelLabel={t('ww.polish.run.cancel')}
        tone="danger"
        busy={polishBusy}
        busyLabel={t('ww.polish.run.running')}
        onCancel={() => setConfirmRerun(false)}
        onConfirm={() => void executePolishRun()}
      >
        {t('ww.polish.run.confirmBody')}
      </ConfirmDialog>
    </div>
  )
}

function PolishPhaseLoading() {
  const { t } = useTranslation()
  return (
    <div role="status" className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 text-sm text-[var(--muted-foreground)]">
      {t('ww.polish.loading')}
    </div>
  )
}

export function PolishPhase({ controller }: { controller: WritingWorkbenchController }) {
  const project = controller.project
  if (!project) return <PolishPhaseLoading />
  return <PolishPhaseContent controller={controller} project={project} />
}

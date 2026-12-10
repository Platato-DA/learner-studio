'use client'

import { useId, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import type {
  SchemaBrainstormCard,
  SchemaBrainstormCardKind,
  SchemaBrainstormDecisionSubmission,
  SchemaBudgetSectionKind,
  SchemaCharacterBudget,
  SchemaChecklistSourceType,
  SchemaGateMissingReason,
  SchemaManualBudgetAdjustment,
  SchemaSaveBrainstormDecisionsPayload,
  SchemaSectionCharacterBudget,
  SchemaVerificationChecklistItem,
  SchemaVerificationState,
  SchemaWritingProject,
} from '@/contracts/generated/api'
import { fieldClass, primaryClass, secondaryClass } from '@/features/learner-studio/shared'
import {
  lockWritingGate1,
  runWritingBrainstorm,
  saveWritingBrainstormDecisions,
  unlockWritingGate1,
} from '../api'
import type { WritingWorkbenchController } from '../state'
import { checklistElementText } from '../checklist-element'

type Translate = (key: string, values?: Record<string, unknown>) => string

type DecisionDraft =
  | { type: 'option'; optionId: string }
  | { type: 'custom'; text: string }

type BudgetRowDraft = {
  min: string
  max: string
  note: string
}

type SaveDecisionsInput = Omit<SchemaSaveBrainstormDecisionsPayload, 'expected_updated_at'>

type DecisionEditState = {
  taskId: string
  values: Record<string, DecisionDraft | undefined>
}

type BudgetEditState = {
  taskId: string
  rows: Record<string, BudgetRowDraft>
}

const EMPTY_BUDGET_ROW: BudgetRowDraft = { min: '', max: '', note: '' }

function localizedError(t: Translate, reason: string | undefined): string {
  switch (reason) {
    case 'stale_project_version': return t('ww.errors.staleProjectVersion')
    case 'gate1_locked': return t('ww.errors.gate1Locked')
    case 'gate1_lock_rejected': return t('ww.errors.gate1LockRejected')
    case 'gate1_already_locked': return t('ww.errors.gate1AlreadyLocked')
    case 'gate1_not_locked': return t('ww.errors.gate1NotLocked')
    case 'gate3_locked': return t('ww.errors.gate3Locked')
    case 'missing_digest': return t('ww.errors.missingDigest')
    case 'invalid_digest': return t('ww.errors.invalidDigest')
    case 'invalid_decision_submission': return t('ww.errors.invalidDecision')
    case 'duplicate_decision_submission': return t('ww.errors.duplicateDecision')
    case 'unknown_brainstorm_card': return t('ww.errors.unknownBrainstormCard')
    case 'invalid_selected_option': return t('ww.errors.invalidSelectedOption')
    case 'invalid_manual_adjustment': return t('ww.errors.invalidBudgetAdjustment')
    case 'unknown_budget_section': return t('ww.errors.unknownBudgetSection')
    case 'manual_adjustment_section_required': return t('ww.errors.invalidBudgetAdjustment')
    case 'model_access_denied': return t('ww.errors.modelAccessDenied')
    case 'model_not_configured': return t('ww.errors.modelNotConfigured')
    case 'model_timeout': return t('ww.errors.modelTimeout')
    case 'model_response_invalid': return t('ww.errors.modelResponseInvalid')
    case 'model_upstream_failed': return t('ww.errors.modelUpstreamFailed')
    case 'task_not_found': return t('ww.errors.taskNotFound')
    case 'task_archived': return t('ww.errors.taskArchived')
    case 'task_workspace_mismatch': return t('ww.errors.workspaceMismatch')
    case 'workspace_archived': return t('ww.errors.workspaceArchived')
    case 'network_error': return t('ww.errors.network')
    case 'internal_error': return t('ww.errors.internal')
    default: return t('ww.errors.generic')
  }
}

function cardKindText(t: Translate, kind: SchemaBrainstormCardKind): string {
  switch (kind) {
    case 'title': return t('ww.blueprint.cardKinds.title')
    case 'stance': return t('ww.blueprint.cardKinds.stance')
    case 'case_or_subject': return t('ww.blueprint.cardKinds.case_or_subject')
    case 'conflict_closure': return t('ww.blueprint.cardKinds.conflict_closure')
    case 'discipline_focus': return t('ww.blueprint.cardKinds.discipline_focus')
    case 'evidence_method': return t('ww.blueprint.cardKinds.evidence_method')
    default: return t('ww.blueprint.cardKinds.unknown')
  }
}

function budgetKindText(t: Translate, kind: SchemaBudgetSectionKind): string {
  switch (kind) {
    case 'title': return t('ww.blueprint.budgetKinds.title')
    case 'abstract': return t('ww.blueprint.budgetKinds.abstract')
    case 'body': return t('ww.blueprint.budgetKinds.body')
    case 'conclusion': return t('ww.blueprint.budgetKinds.conclusion')
    case 'footnote_reference_share': return t('ww.blueprint.budgetKinds.footnote_reference_share')
    case 'other': return t('ww.blueprint.budgetKinds.other')
    default: return t('ww.blueprint.budgetKinds.unknown')
  }
}

function sourceTypeText(t: Translate, kind: SchemaChecklistSourceType): string {
  switch (kind) {
    case 'statute': return t('ww.blueprint.sourceTypes.statute')
    case 'judgment_or_case': return t('ww.blueprint.sourceTypes.judgment_or_case')
    case 'journal_article': return t('ww.blueprint.sourceTypes.journal_article')
    case 'standard': return t('ww.blueprint.sourceTypes.standard')
    case 'dataset': return t('ww.blueprint.sourceTypes.dataset')
    case 'course_material': return t('ww.blueprint.sourceTypes.course_material')
    case 'format_reference': return t('ww.blueprint.sourceTypes.format_reference')
    case 'student_work': return t('ww.blueprint.sourceTypes.student_work')
    case 'other': return t('ww.blueprint.sourceTypes.other')
    default: return t('ww.blueprint.sourceTypes.unknown')
  }
}

function verificationStateText(t: Translate, state: SchemaVerificationState): string {
  switch (state) {
    case 'needs_human_check': return t('ww.blueprint.verificationStates.needs_human_check')
    case 'verified_primary': return t('ww.blueprint.verificationStates.verified_primary')
    case 'secondary_cited': return t('ww.blueprint.verificationStates.secondary_cited')
    default: return t('ww.blueprint.verificationStates.unknown')
  }
}

function gate1(project: SchemaWritingProject | null) {
  return project?.gates?.gate1
}

function decisionFromCard(card: SchemaBrainstormCard): DecisionDraft | undefined {
  if (card.decision?.selected_option_id) return { type: 'option', optionId: card.decision.selected_option_id }
  if (card.decision?.custom_text) return { type: 'custom', text: card.decision.custom_text }
  return undefined
}

function sameDecision(left: DecisionDraft | undefined, right: DecisionDraft | undefined): boolean {
  if (!left || !right) return left === right
  if (left.type !== right.type) return false
  return left.type === 'option' && right.type === 'option'
    ? left.optionId === right.optionId
    : left.type === 'custom' && right.type === 'custom' && left.text === right.text
}

function validDecision(card: SchemaBrainstormCard, draft: DecisionDraft | undefined): boolean {
  if (!draft) return false
  if (draft.type === 'option') return card.options.some(option => option.id === draft.optionId)
  return draft.text.trim().length > 0 && draft.text.length <= 2000
}

function submissionFor(card: SchemaBrainstormCard, draft: DecisionDraft): SchemaBrainstormDecisionSubmission | null {
  if (!validDecision(card, draft)) return null
  return draft.type === 'option'
    ? { card_id: card.id, selected_option_id: draft.optionId }
    : { card_id: card.id, custom_text: draft.text.trim() }
}

function formatWhen(value: string | null | undefined, language: string, fallback: string): string {
  if (!value) return fallback
  const time = new Date(value).getTime()
  if (!Number.isFinite(time)) return fallback
  return new Date(value).toLocaleString(language)
}

function pageRange(budget: SchemaCharacterBudget): string {
  return `${budget.estimated_min_pages.toFixed(1)}–${budget.estimated_max_pages.toFixed(1)}`
}

function Panel({ title, children, actions }: {
  title: string
  children: ReactNode
  actions?: ReactNode
}) {
  return <section className="min-w-0 space-y-4 rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-base font-semibold">{title}</h2>
      {actions}
    </div>
    {children}
  </section>
}

function MissingReasonList({ reasons }: { reasons: readonly SchemaGateMissingReason[] }) {
  if (reasons.length === 0) return null
  return <ul className="list-disc space-y-1 pl-5 text-sm leading-6">
    {reasons.map((reason, index) => <li key={`${reason.code}:${reason.field}:${index}`}>{reason.message}</li>)}
  </ul>
}

function DownstreamNotice({ project }: { project: SchemaWritingProject }) {
  const { t } = useTranslation()
  const state = gate1(project)?.downstream_state
  if (state !== 'stale' && state !== 'needs_refresh') return null
  return <div role="status" className="rounded-xl border border-[var(--border)] bg-[var(--muted)]/35 px-4 py-3 text-sm leading-6">
    {state === 'needs_refresh'
      ? t('ww.gate1.downstreamNeedsRefresh')
      : t('ww.gate1.downstreamStale')}
  </div>
}

function budgetRowValid(section: SchemaSectionCharacterBudget, row: BudgetRowDraft): {
  meaningful: boolean
  invalid: boolean
  adjustment: SchemaManualBudgetAdjustment | null
} {
  const minText = row.min.trim()
  const maxText = row.max.trim()
  const note = row.note.trim()
  if (!minText && !maxText && !note) return { meaningful: false, invalid: false, adjustment: null }
  if (!minText && !maxText) return { meaningful: true, invalid: true, adjustment: null }
  const min = minText ? Number(minText) : null
  const max = maxText ? Number(maxText) : null
  const numeric = (value: number | null) => value === null || (Number.isInteger(value) && value >= 0 && value <= 1000000)
  if (!numeric(min) || !numeric(max)) return { meaningful: true, invalid: true, adjustment: null }
  const mergedMin = min ?? section.min_chars
  const mergedMax = max ?? section.max_chars
  if (mergedMin > mergedMax) return { meaningful: true, invalid: true, adjustment: null }
  return {
    meaningful: true,
    invalid: false,
    adjustment: {
      section_id: section.id,
      note,
      ...(min !== null ? { min_chars: min } : {}),
      ...(max !== null ? { max_chars: max } : {}),
    },
  }
}

function DecisionCard({ card, draft, disabled, onChange }: {
  card: SchemaBrainstormCard
  draft: DecisionDraft | undefined
  disabled: boolean
  onChange: (draft: DecisionDraft | undefined) => void
}) {
  const { t } = useTranslation()
  const baseId = useId()
  const customChecked = draft?.type === 'custom'
  const customInvalid = customChecked && draft.text.trim().length === 0
  return <fieldset className="min-w-0 space-y-3 rounded-xl border border-[var(--border)] p-4" aria-describedby={`${baseId}-recommendation`}>
    <legend className="px-1 text-sm font-medium">
      {cardKindText(t, card.kind)}
      {card.required && <span className="ml-2 rounded-full bg-[var(--muted)] px-2 py-0.5 text-xs font-normal text-[var(--muted-foreground)]">{t('ww.blueprint.required')}</span>}
    </legend>
    <p className="text-sm leading-6 text-[var(--foreground)]">{card.prompt}</p>
    <div className="space-y-2">
      {card.options.map(option => {
        const checked = draft?.type === 'option' && draft.optionId === option.id
        const recommended = option.id === card.recommended_option_id
        return <label key={option.id} className={`flex min-h-11 items-start gap-3 rounded-xl border p-3 text-sm leading-6 transition-colors ${checked ? 'border-[var(--ring)] bg-[var(--muted)]/35' : 'border-[var(--border)]'}`}>
          <input type="radio" className="mt-1.5" name={`${baseId}-choice`} checked={checked} disabled={disabled}
            onChange={() => onChange({ type: 'option', optionId: option.id })} />
          <span className="min-w-0 flex-1">
            <span className="flex flex-wrap items-center gap-2 font-medium [overflow-wrap:anywhere]">
              <span>{option.text}</span>
              {recommended && <span className="rounded-full bg-[var(--primary)] px-2 py-0.5 text-xs font-medium text-[var(--primary-foreground)]">{t('ww.blueprint.recommended')}</span>}
            </span>
            {option.detail && <span className="mt-1 block text-xs leading-5 text-[var(--muted-foreground)] [overflow-wrap:anywhere]">{option.detail}</span>}
          </span>
        </label>
      })}
      <label className={`flex min-h-11 items-start gap-3 rounded-xl border p-3 text-sm leading-6 ${customChecked ? 'border-[var(--ring)] bg-[var(--muted)]/35' : 'border-[var(--border)]'}`}>
        <input type="radio" className="mt-1.5" name={`${baseId}-choice`} checked={customChecked} disabled={disabled}
          onChange={() => onChange({ type: 'custom', text: customChecked && draft.type === 'custom' ? draft.text : '' })} />
        <span className="min-w-0 flex-1">
          <span className="font-medium">{t('ww.blueprint.customChoice')}</span>
          <textarea value={customChecked && draft.type === 'custom' ? draft.text : ''} rows={3} maxLength={2000}
            disabled={disabled}
            aria-label={t('ww.blueprint.customAnswerLabel')}
            aria-invalid={customInvalid}
            onFocus={() => { if (!customChecked) onChange({ type: 'custom', text: '' }) }}
            onChange={event => onChange({ type: 'custom', text: event.target.value })}
            className={`${fieldClass} mt-2 min-h-20 resize-y text-[13px] leading-6`} />
        </span>
      </label>
    </div>
    {customInvalid && <p role="alert" className="text-xs leading-5 text-[var(--destructive)]">{t('ww.blueprint.customRequired')}</p>}
    <div id={`${baseId}-recommendation`} className="rounded-xl bg-[var(--muted)]/30 px-3 py-2 text-xs leading-5 text-[var(--muted-foreground)]">
      <span className="font-medium text-[var(--foreground)]">{t('ww.blueprint.recommendationReason')}</span>
      <p className="mt-1">{card.recommendation_reason}</p>
    </div>
  </fieldset>
}

function BudgetTable({ budget, rows, disabled, onRowChange }: {
  budget: SchemaCharacterBudget
  rows: Record<string, BudgetRowDraft>
  disabled: boolean
  onRowChange: (sectionId: string, row: BudgetRowDraft) => void
}) {
  const { t } = useTranslation()
  return <div className="space-y-4">
    <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <div className="rounded-xl bg-[var(--muted)]/30 p-3">
        <dt className="text-xs text-[var(--muted-foreground)]">{t('ww.blueprint.budget.perPage')}</dt>
        <dd className="mt-1 text-sm font-medium">{t('ww.blueprint.budget.rangeChars', { min: budget.per_page_capacity_min, max: budget.per_page_capacity_max })}</dd>
      </div>
      <div className="rounded-xl bg-[var(--muted)]/30 p-3">
        <dt className="text-xs text-[var(--muted-foreground)]">{t('ww.blueprint.budget.targetPages')}</dt>
        <dd className="mt-1 text-sm font-medium">{budget.target_pages}</dd>
      </div>
      <div className="rounded-xl bg-[var(--muted)]/30 p-3">
        <dt className="text-xs text-[var(--muted-foreground)]">{t('ww.blueprint.budget.totalRange')}</dt>
        <dd className="mt-1 text-sm font-medium">{t('ww.blueprint.budget.rangeChars', { min: budget.total_min_chars, max: budget.total_max_chars })}</dd>
      </div>
      <div className="rounded-xl bg-[var(--muted)]/30 p-3">
        <dt className="text-xs text-[var(--muted-foreground)]">{t('ww.blueprint.budget.estimatedPages')}</dt>
        <dd className="mt-1 text-sm font-medium">{pageRange(budget)}</dd>
      </div>
    </dl>
    {budget.cross_page_warnings && budget.cross_page_warnings.length > 0 && <div role="status" className="rounded-xl border border-[var(--border)] bg-[var(--muted)]/30 p-3">
      <h3 className="text-sm font-medium">{t('ww.blueprint.budget.warningsTitle')}</h3>
      <ul className="mt-2 list-disc space-y-1 pl-5 text-sm leading-6">
        {budget.cross_page_warnings.map((warning, index) => <li key={`${warning.code}:${warning.section_id ?? ''}:${index}`}>{warning.message}</li>)}
      </ul>
    </div>}
    <div className="overflow-x-auto rounded-xl border border-[var(--border)]">
      <table className="min-w-[720px] w-full border-collapse text-sm">
        <caption className="sr-only">{t('ww.blueprint.budget.tableCaption')}</caption>
        <thead className="bg-[var(--muted)]/35 text-left text-xs text-[var(--muted-foreground)]">
          <tr>
            <th scope="col" className="px-3 py-2 font-medium">{t('ww.blueprint.budget.section')}</th>
            <th scope="col" className="px-3 py-2 font-medium">{t('ww.blueprint.budget.currentMin')}</th>
            <th scope="col" className="px-3 py-2 font-medium">{t('ww.blueprint.budget.currentMax')}</th>
            <th scope="col" className="px-3 py-2 font-medium">{t('ww.blueprint.budget.adjustMin')}</th>
            <th scope="col" className="px-3 py-2 font-medium">{t('ww.blueprint.budget.adjustMax')}</th>
            <th scope="col" className="px-3 py-2 font-medium">{t('ww.blueprint.budget.note')}</th>
          </tr>
        </thead>
        <tbody>
          {budget.sections.map(section => {
            const row = rows[section.id] ?? EMPTY_BUDGET_ROW
            const validity = budgetRowValid(section, row)
            return <tr key={section.id} className="border-t border-[var(--border)] align-top">
              <th scope="row" className="px-3 py-3 text-left font-medium">
                <span className="block [overflow-wrap:anywhere]">{section.title}</span>
                <span className="mt-1 block text-xs font-normal text-[var(--muted-foreground)]">{budgetKindText(t, section.kind)}</span>
              </th>
              <td className="px-3 py-3">{section.min_chars}</td>
              <td className="px-3 py-3">{section.max_chars}</td>
              <td className="px-3 py-3">
                <input value={row.min} inputMode="numeric" disabled={disabled} aria-label={t('ww.blueprint.budget.adjustMinLabel', { section: section.title })}
                  aria-invalid={validity.invalid}
                  onChange={event => onRowChange(section.id, { ...row, min: event.target.value })}
                  className={`${fieldClass} min-h-10 w-24 px-2 py-1.5`} />
              </td>
              <td className="px-3 py-3">
                <input value={row.max} inputMode="numeric" disabled={disabled} aria-label={t('ww.blueprint.budget.adjustMaxLabel', { section: section.title })}
                  aria-invalid={validity.invalid}
                  onChange={event => onRowChange(section.id, { ...row, max: event.target.value })}
                  className={`${fieldClass} min-h-10 w-24 px-2 py-1.5`} />
              </td>
              <td className="px-3 py-3">
                <input value={row.note} maxLength={1000} disabled={disabled} aria-label={t('ww.blueprint.budget.noteLabel', { section: section.title })}
                  onChange={event => onRowChange(section.id, { ...row, note: event.target.value })}
                  className={`${fieldClass} min-h-10 w-48 px-2 py-1.5`} />
                {validity.invalid && <p role="alert" className="mt-1 text-xs leading-5 text-[var(--destructive)]">{t('ww.blueprint.budget.invalidAdjustment')}</p>}
              </td>
            </tr>
          })}
        </tbody>
      </table>
    </div>
    <p className="text-xs leading-5 text-[var(--muted-foreground)]">
      {t('ww.blueprint.budget.manualCount', { count: budget.manual_adjustments?.length ?? 0 })}
    </p>
  </div>
}

function ChecklistPreview({ items }: { items: readonly SchemaVerificationChecklistItem[] }) {
  const { t } = useTranslation()
  if (items.length === 0) {
    return <p className="text-sm leading-6 text-[var(--muted-foreground)]">{t('ww.blueprint.checklist.empty')}</p>
  }
  return <ul className="space-y-2">
    {items.map(item => <li key={item.id} className="rounded-xl border border-[var(--border)] p-3">
      <div className="flex flex-wrap items-center gap-2">
        <p className="min-w-0 flex-1 text-sm font-medium [overflow-wrap:anywhere]">{checklistElementText(t, item.element)}</p>
        <span className="rounded-full bg-[var(--muted)] px-2 py-0.5 text-xs text-[var(--muted-foreground)]">{verificationStateText(t, item.state)}</span>
        <span className="rounded-full bg-[var(--muted)] px-2 py-0.5 text-xs text-[var(--muted-foreground)]">{sourceTypeText(t, item.source_type)}</span>
      </div>
      {item.oral_defense_notes && <details className="mt-2">
        <summary className="min-h-11 cursor-pointer text-sm text-[var(--foreground)] underline-offset-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]">
          {t('ww.blueprint.checklist.defenseNotes')}
        </summary>
        <p className="mt-1 whitespace-pre-wrap text-sm leading-6 text-[var(--muted-foreground)] [overflow-wrap:anywhere]">{item.oral_defense_notes}</p>
      </details>}
    </li>)}
  </ul>
}

export function BlueprintPhase({ controller }: { controller: WritingWorkbenchController }) {
  const { t, i18n } = useTranslation()
  const project = controller.project
  const [decisionEdits, setDecisionEdits] = useState<DecisionEditState | null>(null)
  const [budgetEdits, setBudgetEdits] = useState<BudgetEditState | null>(null)
  const [confirmBrainstorm, setConfirmBrainstorm] = useState(false)
  const [confirmLock, setConfirmLock] = useState(false)
  const [lockResponseReasons, setLockResponseReasons] = useState<readonly SchemaGateMissingReason[]>([])
  const [unlockOpen, setUnlockOpen] = useState(false)
  const [unlockReason, setUnlockReason] = useState('')
  const confirmLockId = useId()
  const unlockReasonId = useId()

  const cards = project?.brainstorm_cards ?? []
  const activeDecisionEdits = decisionEdits?.taskId === controller.taskId ? decisionEdits : null
  const activeBudgetEdits = budgetEdits?.taskId === controller.taskId ? budgetEdits : null
  const baseDecisionDrafts = Object.fromEntries(cards.map(card => [card.id, decisionFromCard(card)]))
  const decisionDrafts = activeDecisionEdits?.values ?? baseDecisionDrafts
  const budgetRows = activeBudgetEdits?.rows ?? {}

  if (!project) {
    return <section aria-busy={controller.loading} className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
      <p role="status" className="text-sm text-[var(--muted-foreground)]">
        {controller.loading ? t('ww.blueprint.loading') : t('ww.blueprint.unavailable')}
      </p>
    </section>
  }

  const gate = gate1(project)
  const gateLocked = gate?.state === 'locked'
  const busy = controller.busyKey !== null
  const brainstormBusy = controller.busyKey === 'blueprint:brainstorm'
  const saveBusy = controller.busyKey === 'blueprint:save'
  const lockBusy = controller.busyKey === 'gate1:lock'
  const unlockBusy = controller.busyKey === 'gate1:unlock'
  const errorText = controller.error ? localizedError(t, controller.error.reason) : null
  const budget = project.budget ?? null

  const decisionRows = cards.map(card => ({ card, draft: decisionDrafts[card.id] }))
  const invalidDecisionCount = decisionRows.filter(({ card, draft }) => draft !== undefined && !validDecision(card, draft)).length
  const submissions = decisionRows.flatMap(({ card, draft }) => {
    if (!draft) return []
    const submission = submissionFor(card, draft)
    return submission ? [submission] : []
  })
  const decisionsChanged = decisionRows.some(({ card, draft }) => !sameDecision(draft, decisionFromCard(card)))
  const decisionsEdited = activeDecisionEdits !== null
  const budgetValidity = (budget?.sections ?? []).map(section => budgetRowValid(section, budgetRows[section.id] ?? EMPTY_BUDGET_ROW))
  const invalidBudget = budgetValidity.some(row => row.invalid)
  const newAdjustments = budgetValidity.flatMap(row => row.adjustment ? [row.adjustment] : [])
  const budgetEdited = budgetValidity.some(row => row.meaningful)
  const mustRebuildMissingBudget = budget === null && submissions.length > 0
  const canSave = !busy && !gateLocked && cards.length > 0 && submissions.length > 0
    && invalidDecisionCount === 0 && !invalidBudget
    && (decisionsChanged || budgetEdited || mustRebuildMissingBudget)

  function updateDecision(cardId: string, draft: DecisionDraft | undefined) {
    setDecisionEdits({
      taskId: controller.taskId,
      values: { ...decisionDrafts, [cardId]: draft },
    })
  }

  function updateBudgetRow(sectionId: string, row: BudgetRowDraft) {
    setBudgetEdits({
      taskId: controller.taskId,
      rows: { ...budgetRows, [sectionId]: row },
    })
  }

  function resetDecisionDrafts() {
    setDecisionEdits(null)
    setBudgetEdits(null)
  }

  function runBrainstorm() {
    setConfirmBrainstorm(false)
    if (busy || gateLocked) return
    void controller.mutate('blueprint:brainstorm', expectedUpdatedAt => (
      runWritingBrainstorm(controller.taskId, {}, expectedUpdatedAt)
    )).then(result => {
      if (result) {
        setDecisionEdits(null)
        setBudgetEdits(null)
      }
    })
  }

  function requestBrainstorm() {
    if (cards.length > 0 || decisionsChanged || budgetEdited) setConfirmBrainstorm(true)
    else runBrainstorm()
  }

  function saveBlueprint() {
    if (!canSave) return
    const preservedAdjustments = [...(budget?.manual_adjustments ?? []), ...newAdjustments]
    const input: SaveDecisionsInput = {
      decisions: submissions,
      ...(preservedAdjustments.length > 0 ? { budget_adjustments: preservedAdjustments } : {}),
    }
    void controller.mutate('blueprint:save', expectedUpdatedAt => (
      saveWritingBrainstormDecisions(controller.taskId, input, expectedUpdatedAt)
    )).then(result => {
      if (result) {
        setDecisionEdits(null)
        setBudgetEdits(null)
      }
    })
  }

  function lockGate() {
    if (!confirmLock || busy || gateLocked) return
    void controller.mutate('gate1:lock', expectedUpdatedAt => (
      lockWritingGate1(controller.taskId, { confirmed: true }, expectedUpdatedAt)
    )).then(result => {
      if (!result) return
      if (result.locked) {
        setConfirmLock(false)
        setLockResponseReasons([])
      } else {
        setLockResponseReasons(result.missing_reasons ?? [])
      }
    })
  }

  function unlockGate() {
    if (busy || !gateLocked) return
    void controller.mutate('gate1:unlock', expectedUpdatedAt => (
      unlockWritingGate1(controller.taskId, { reason: unlockReason.trim() }, expectedUpdatedAt)
    )).then(result => {
      if (result) {
        setUnlockOpen(false)
        setUnlockReason('')
      }
    })
  }

  const errorMissingReasons = controller.error?.reason === 'gate1_lock_rejected'
    ? controller.error.missing_reasons ?? []
    : []
  const missingReasons = gate?.missing_reasons?.length
    ? gate.missing_reasons
    : errorMissingReasons.length > 0
      ? errorMissingReasons
      : lockResponseReasons
  const requiredMissingCount = cards.filter(card => card.required && !validDecision(card, decisionDrafts[card.id])).length

  return <section aria-labelledby="writing-blueprint-title" aria-busy={busy} className="min-w-0 space-y-5">
    <header className="space-y-2">
      <h1 id="writing-blueprint-title" className="text-xl font-semibold">{t('ww.blueprint.title')}</h1>
      <p className="max-w-3xl text-sm leading-6 text-[var(--muted-foreground)]">{t('ww.blueprint.lead')}</p>
    </header>

    {errorText && <div role="alert" className="rounded-xl border border-[var(--border)] bg-[var(--card)] px-4 py-3 text-sm leading-6 text-[var(--destructive)]">
      {errorText}
    </div>}
    <DownstreamNotice project={project} />
    {!project.digest && <div role="status" className="rounded-xl border border-[var(--border)] bg-[var(--muted)]/35 px-4 py-3 text-sm leading-6">
      {t('ww.blueprint.digestMissing')}
    </div>}

    <Panel title={t('ww.blueprint.brainstormTitle')} actions={<button type="button"
      onClick={requestBrainstorm} disabled={busy || gateLocked || !project.digest} className={cards.length === 0 ? primaryClass : secondaryClass}>
      {brainstormBusy
        ? t('ww.blueprint.brainstormRunning')
        : cards.length === 0
          ? t('ww.blueprint.brainstormRun')
          : t('ww.blueprint.brainstormRegenerate')}
    </button>}>
      {cards.length === 0 ? <p className="text-sm leading-6 text-[var(--muted-foreground)]">{t('ww.blueprint.noCards')}</p> :
        <div className="space-y-4">
          {decisionsEdited && <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-[var(--muted)]/30 px-3 py-2">
            <p className="text-xs leading-5 text-[var(--muted-foreground)]">{t('ww.blueprint.unsavedProtected')}</p>
            <button type="button" onClick={resetDecisionDrafts} disabled={busy} className="min-h-11 px-2 text-xs underline underline-offset-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]">
              {t('ww.blueprint.discardLocalEdits')}
            </button>
          </div>}
          {cards.map(card => <DecisionCard key={card.id} card={card} draft={decisionDrafts[card.id]} disabled={busy || gateLocked}
            onChange={draft => updateDecision(card.id, draft)} />)}
        </div>}
      <div className="flex flex-wrap items-center gap-3 border-t border-[var(--border)] pt-4">
        <button type="button" onClick={saveBlueprint} disabled={!canSave} className={primaryClass}>
          {saveBusy ? t('ww.blueprint.saving') : t('ww.blueprint.save')}
        </button>
        {invalidDecisionCount > 0 && <p role="alert" className="text-xs leading-5 text-[var(--destructive)]">{t('ww.blueprint.invalidDecisions')}</p>}
        {invalidBudget && <p role="alert" className="text-xs leading-5 text-[var(--destructive)]">{t('ww.blueprint.budget.invalidAdjustment')}</p>}
        {!decisionsChanged && !budgetEdited && submissions.length > 0 && budget !== null && <p className="text-xs leading-5 text-[var(--muted-foreground)]">{t('ww.blueprint.noUnsavedChanges')}</p>}
        {requiredMissingCount > 0 && <p role="status" className="text-xs leading-5 text-[var(--muted-foreground)]">
          {t('ww.blueprint.requiredMissing', { count: requiredMissingCount })}
        </p>}
      </div>
    </Panel>

    <Panel title={t('ww.blueprint.budget.title')}>
      {budget ? <BudgetTable budget={budget} rows={budgetRows} disabled={busy || gateLocked}
        onRowChange={updateBudgetRow} /> :
        <p className="text-sm leading-6 text-[var(--muted-foreground)]">{t('ww.blueprint.budget.empty')}</p>}
    </Panel>

    <Panel title={t('ww.blueprint.checklist.title')}>
      <p className="text-sm leading-6 text-[var(--muted-foreground)]">{t('ww.blueprint.checklist.lead')}</p>
      <ChecklistPreview items={project.checklist ?? []} />
    </Panel>

    <Panel title={t('ww.gate1.title')} actions={gateLocked
      ? <button type="button" onClick={() => setUnlockOpen(true)} disabled={busy} className={secondaryClass}>
        {t('ww.gate1.unlockAction')}
      </button>
      : <button type="button" onClick={lockGate} disabled={!confirmLock || busy || gateLocked} className={primaryClass}>
        {lockBusy ? t('ww.gate1.locking') : t('ww.gate1.lockAction')}
      </button>}>
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="rounded-full bg-[var(--muted)] px-2.5 py-1 text-xs font-medium">
            {gateLocked ? t('ww.gate1.locked') : t('ww.gate1.unlocked')}
          </span>
          {gate?.locked_at && <span className="text-xs text-[var(--muted-foreground)]">
            {t('ww.gate1.lockedAt', { when: formatWhen(gate.locked_at, i18n.language, t('ww.gate1.timeUnknown')) })}
          </span>}
          {gate?.unlocked_at && !gateLocked && <span className="text-xs text-[var(--muted-foreground)]">
            {t('ww.gate1.unlockedAt', { when: formatWhen(gate.unlocked_at, i18n.language, t('ww.gate1.timeUnknown')) })}
          </span>}
        </div>
        {gate?.unlock_reason && !gateLocked && <p className="text-sm leading-6 text-[var(--muted-foreground)]">
          {t('ww.gate1.unlockReason', { reason: gate.unlock_reason })}
        </p>}
        {missingReasons && missingReasons.length > 0 && <div className="rounded-xl border border-[var(--border)] p-3">
          <h3 className="text-sm font-medium">{t('ww.gate1.missingTitle')}</h3>
          <div className="mt-2"><MissingReasonList reasons={missingReasons} /></div>
        </div>}
        {!gateLocked && <div className="space-y-2">
          <label htmlFor={confirmLockId} className="flex min-h-11 items-start gap-2.5 text-sm leading-6">
            <input id={confirmLockId} type="checkbox" className="mt-1.5" checked={confirmLock} disabled={busy}
              onChange={event => setConfirmLock(event.target.checked)} />
            <span>{t('ww.gate1.confirmLock')}</span>
          </label>
          <p className="text-xs leading-5 text-[var(--muted-foreground)]">{t('ww.gate1.lockHelp')}</p>
        </div>}
        {gateLocked && <p className="text-sm leading-6 text-[var(--muted-foreground)]">{t('ww.gate1.lockedHelp')}</p>}
      </div>
    </Panel>

    <ConfirmDialog open={confirmBrainstorm}
      title={t('ww.blueprint.regenerateTitle')}
      confirmLabel={t('ww.blueprint.regenerateConfirm')}
      cancelLabel={t('ww.actions.cancel')}
      busyLabel={t('ww.blueprint.brainstormRunning')}
      tone="danger" busy={brainstormBusy}
      onCancel={() => { if (!brainstormBusy) setConfirmBrainstorm(false) }}
      onConfirm={runBrainstorm}>
      {t('ww.blueprint.regenerateBody')}
    </ConfirmDialog>

    <ConfirmDialog open={unlockOpen}
      title={t('ww.gate1.unlockTitle')}
      confirmLabel={t('ww.gate1.unlockConfirm')}
      cancelLabel={t('ww.actions.cancel')}
      busyLabel={t('ww.gate1.unlocking')}
      tone="danger" busy={unlockBusy}
      onCancel={() => { if (!unlockBusy) setUnlockOpen(false) }}
      onConfirm={unlockGate}>
      <div className="space-y-3">
        <p>{t('ww.gate1.unlockBody')}</p>
        <label htmlFor={unlockReasonId} className="block text-sm font-medium">{t('ww.gate1.unlockReasonLabel')}</label>
        <textarea id={unlockReasonId} value={unlockReason} rows={3} maxLength={1000}
          onChange={event => setUnlockReason(event.target.value)}
          className={`${fieldClass} min-h-20 resize-y text-[13px] leading-6`} />
      </div>
    </ConfirmDialog>
  </section>
}

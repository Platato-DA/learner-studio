'use client'

import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  CircleDashed,
  FileCheck2,
  Link2,
  Lock,
  LockOpen,
  Plus,
  RefreshCw,
  ShieldCheck,
  Trash2,
  XCircle,
} from 'lucide-react'
import { useMemo, useState, useId } from 'react'
import { useTranslation } from 'react-i18next'
import type {
  SchemaAutoVerificationCoverage,
  SchemaBudgetStatus,
  SchemaChecklistSourceType,
  SchemaFootnoteConsistencyReport,
  SchemaFootnoteEntry,
  SchemaGateMissingReason,
  SchemaPrimaryVerificationDetails,
  SchemaSectionCharacterBudget,
  SchemaUpdateChecklistItemPayload,
  SchemaUpdateSectionDraftPayload,
  SchemaVerificationChecklistItem,
  SchemaVerificationMethod,
  SchemaVerificationState,
  SchemaWritingProject,
} from '@/contracts/generated/api'
import { fieldClass, primaryClass, secondaryClass } from '@/features/learner-studio/shared'
import {
  autoVerifyWritingChecklist,
  generateWritingSectionDrafts,
  lockWritingGate2,
  unlockWritingGate2,
  updateWritingChecklistItem,
  updateWritingSectionDraft,
} from '../api'
import type { WritingWorkbenchController } from '../state'
import { checklistElementFromItemId, checklistElementText } from '../checklist-element'

type Translate = (key: string, values?: Record<string, unknown>) => string

type ChecklistMutationInput = Omit<SchemaUpdateChecklistItemPayload, 'expected_updated_at'>
type SectionMutationInput = Omit<SchemaUpdateSectionDraftPayload, 'expected_updated_at'>

type PrimaryDetailsDraft = {
  statuteVersion: string
  caseNumber: string
  court: string
  presidingJudge: string
  keyNumbersText: string
  verbatimExcerpt: string
  originalPageNumbers: string
  standardNumber: string
  originalDataReference: string
  otherReference: string
}

type ChecklistEditorState = {
  targetState: SchemaVerificationState
  locator: string
  verificationMethod: SchemaVerificationMethod
  verifiedExcerpt: string
  primaryDetails: PrimaryDetailsDraft
  secondarySourceNote: string
  secondaryConfirmed: boolean
  dirty: boolean
  baseVersion: string
  acknowledgedVersion: string
}

type FootnoteEditorRow = {
  id: string
  number: string
  text: string
  checklistItemId: string
  citationKind: SchemaFootnoteEntry['citation_kind']
}

type SectionEditorState = {
  markdown: string
  footnotes: FootnoteEditorRow[]
  dirty: boolean
  baseVersion: string
  acknowledgedVersion: string
}

type LocalIssue = {
  code: string
  field?: string
  emphasis?: 'verification' | 'footnote' | 'draft' | 'other'
  values?: Record<string, unknown>
}

type FootnoteFinding = {
  kind: 'missing' | 'orphan' | 'empty' | 'duplicate' | 'repeat' | 'order'
  sectionId: string
  label: string
  detail?: string
}

type EffectiveSection = {
  sectionId: string
  title: string
  markdown: string
  footnotes: Array<Pick<SchemaFootnoteEntry, 'id' | 'number' | 'text'>>
}

type FootnoteAnalysis = {
  backendValid: boolean
  findings: FootnoteFinding[]
  distribution: Record<string, number>
  counts: Record<FootnoteFinding['kind'], number>
}

const verificationStates: SchemaVerificationState[] = [
  'needs_human_check',
  'verified_primary',
  'secondary_cited',
]

const cardClass = 'min-w-0 rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5'
const badgeClass = 'inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium'
const mutedBadge = 'border-[var(--border)] text-[var(--muted-foreground)]'
const okBadge = 'border-[var(--primary)]/45 text-[var(--primary)]'
const warnBadge = 'border-[var(--destructive)]/55 text-[var(--destructive)]'
const detailTextClass = 'text-xs leading-5 text-[var(--muted-foreground)]'

function verificationStateText(t: Translate, state: SchemaVerificationState): string {
  switch (state) {
    case 'needs_human_check': return t('ww.verifyDraft.state.needs_human_check')
    case 'verified_primary': return t('ww.verifyDraft.state.verified_primary')
    case 'secondary_cited': return t('ww.verifyDraft.state.secondary_cited')
    default: return t('ww.verifyDraft.state.unknown')
  }
}

function verificationStateDescription(t: Translate, state: SchemaVerificationState): string {
  switch (state) {
    case 'needs_human_check': return t('ww.verifyDraft.stateDescription.needs_human_check')
    case 'verified_primary': return t('ww.verifyDraft.stateDescription.verified_primary')
    case 'secondary_cited': return t('ww.verifyDraft.stateDescription.secondary_cited')
    default: return ''
  }
}

function sourceTypeText(t: Translate, sourceType: SchemaChecklistSourceType): string {
  switch (sourceType) {
    case 'statute': return t('ww.verifyDraft.sourceType.statute')
    case 'judgment_or_case': return t('ww.verifyDraft.sourceType.judgment_or_case')
    case 'journal_article': return t('ww.verifyDraft.sourceType.journal_article')
    case 'standard': return t('ww.verifyDraft.sourceType.standard')
    case 'dataset': return t('ww.verifyDraft.sourceType.dataset')
    case 'course_material': return t('ww.verifyDraft.sourceType.course_material')
    case 'format_reference': return t('ww.verifyDraft.sourceType.format_reference')
    case 'student_work': return t('ww.verifyDraft.sourceType.student_work')
    case 'other': return t('ww.verifyDraft.sourceType.other')
    default: return t('ww.verifyDraft.sourceType.unknown')
  }
}

function verificationMethodText(t: Translate, method: SchemaVerificationMethod | null | undefined): string {
  switch (method) {
    case 'local_primary': return t('ww.verifyDraft.method.local_primary')
    case 'human_primary': return t('ww.verifyDraft.method.human_primary')
    default: return t('ww.verifyDraft.method.none')
  }
}

function budgetStatusText(t: Translate, status: SchemaBudgetStatus): string {
  switch (status) {
    case 'within': return t('ww.verifyDraft.budget.within')
    case 'under': return t('ww.verifyDraft.budget.under')
    case 'over': return t('ww.verifyDraft.budget.over')
    default: return t('ww.verifyDraft.budget.unknown')
  }
}

function gateDownstreamText(t: Translate, state: string | null | undefined): string {
  switch (state) {
    case 'current': return t('ww.verifyDraft.gate.downstreamState.current')
    case 'stale': return t('ww.verifyDraft.gate.downstreamState.stale')
    case 'needs_refresh': return t('ww.verifyDraft.gate.downstreamState.needs_refresh')
    default: return t('ww.verifyDraft.gate.downstreamState.unknown')
  }
}

function citationKindText(t: Translate, kind: SchemaFootnoteEntry['citation_kind']): string {
  switch (kind) {
    case 'primary': return t('ww.verifyDraft.citationKind.primary')
    case 'secondary': return t('ww.verifyDraft.citationKind.secondary')
    default: return t('ww.verifyDraft.citationKind.unknown')
  }
}

function fieldLabel(t: Translate, field: string): string {
  switch (field) {
    case 'locator': return t('ww.verifyDraft.field.locator')
    case 'state': return t('ww.verifyDraft.field.state')
    case 'web_candidates': return t('ww.verifyDraft.field.webCandidates')
    case 'verified_excerpt': return t('ww.verifyDraft.field.verifiedExcerpt')
    case 'verification_method': return t('ww.verifyDraft.field.verificationMethod')
    case 'primary_details.required': return t('ww.verifyDraft.field.primaryDetailsRequired')
    case 'statute_version': return t('ww.verifyDraft.field.statuteVersion')
    case 'case_number': return t('ww.verifyDraft.field.caseNumber')
    case 'court': return t('ww.verifyDraft.field.court')
    case 'presiding_judge': return t('ww.verifyDraft.field.presidingJudge')
    case 'key_numbers_or_verbatim_excerpt': return t('ww.verifyDraft.field.keyNumbersOrVerbatimExcerpt')
    case 'verbatim_excerpt': return t('ww.verifyDraft.field.verbatimExcerpt')
    case 'original_page_numbers': return t('ww.verifyDraft.field.originalPageNumbers')
    case 'standard_number': return t('ww.verifyDraft.field.standardNumber')
    case 'original_data_reference': return t('ww.verifyDraft.field.originalDataReference')
    case 'original_page_numbers_or_other_reference': return t('ww.verifyDraft.field.originalPageNumbersOrOtherReference')
    case 'other_reference': return t('ww.verifyDraft.field.otherReference')
    case 'secondary_source_note': return t('ww.verifyDraft.field.secondarySourceNote')
    case 'secondary_confirmed': return t('ww.verifyDraft.field.secondaryConfirmed')
    default: return field
  }
}

function gateReasonText(t: Translate, code: string): string {
  switch (code) {
    case 'gate1_not_locked': return t('ww.verifyDraft.gate.reason.gate1_not_locked')
    case 'checklist_needs_human_check': return t('ww.verifyDraft.gate.reason.checklist_needs_human_check')
    case 'missing_primary_detail': return t('ww.verifyDraft.gate.reason.missing_primary_detail')
    case 'conflicting_verification_evidence': return t('ww.verifyDraft.gate.reason.conflicting_verification_evidence')
    case 'missing_secondary_source_note': return t('ww.verifyDraft.gate.reason.missing_secondary_source_note')
    case 'secondary_confirmation_required': return t('ww.verifyDraft.gate.reason.secondary_confirmation_required')
    case 'invalid_citation': return t('ww.verifyDraft.gate.reason.invalid_citation')
    case 'missing_budget': return t('ww.verifyDraft.gate.reason.missing_budget')
    case 'missing_section_draft': return t('ww.verifyDraft.gate.reason.missing_section_draft')
    case 'empty_section_draft': return t('ww.verifyDraft.gate.reason.empty_section_draft')
    case 'unresolved_verification_placeholder': return t('ww.verifyDraft.gate.reason.unresolved_verification_placeholder')
    case 'footnote_consistency_invalid': return t('ww.verifyDraft.gate.reason.footnote_consistency_invalid')
    case 'confirmation_required': return t('ww.verifyDraft.gate.reason.confirmation_required')
    case 'artifact_too_large': return t('ww.verifyDraft.gate.reason.artifact_too_large')
    case 'gate2_already_locked': return t('ww.verifyDraft.gate.reason.gate2_already_locked')
    case 'gate2_not_locked': return t('ww.verifyDraft.gate.reason.gate2_not_locked')
    case 'gate3_locked': return t('ww.verifyDraft.gate.reason.gate3_locked')
    case 'insufficient_primary_evidence': return t('ww.verifyDraft.gate.reason.insufficient_primary_evidence')
    default: return t('ww.verifyDraft.gate.reason.unknown')
  }
}

function sectionIssueText(t: Translate, issue: LocalIssue): string {
  switch (issue.code) {
    case 'markdown_nul': return t('ww.verifyDraft.sectionIssue.markdown_nul')
    case 'markdown_too_long': return t('ww.verifyDraft.sectionIssue.markdown_too_long')
    case 'markdown_has_definitions': return t('ww.verifyDraft.sectionIssue.markdown_has_definitions')
    case 'duplicate_footnote_id': return t('ww.verifyDraft.sectionIssue.duplicate_footnote_id', issue.values)
    case 'duplicate_footnote_number': return t('ww.verifyDraft.sectionIssue.duplicate_footnote_number', issue.values)
    case 'invalid_footnote_id': return t('ww.verifyDraft.sectionIssue.invalid_footnote_id', issue.values)
    case 'invalid_footnote_number': return t('ww.verifyDraft.sectionIssue.invalid_footnote_number', issue.values)
    case 'empty_footnote_text': return t('ww.verifyDraft.sectionIssue.empty_footnote_text', issue.values)
    case 'footnote_id_conflict': return t('ww.verifyDraft.sectionIssue.footnote_id_conflict', issue.values)
    case 'footnote_number_conflict': return t('ww.verifyDraft.sectionIssue.footnote_number_conflict', issue.values)
    case 'unknown_checklist_item': return t('ww.verifyDraft.sectionIssue.unknown_checklist_item', issue.values)
    case 'citation_state_mismatch': return t('ww.verifyDraft.sectionIssue.citation_state_mismatch', issue.values)
    case 'citation_text_mismatch': return t('ww.verifyDraft.sectionIssue.citation_text_mismatch', issue.values)
    default: return t('ww.verifyDraft.sectionIssue.unknown')
  }
}

function isDraftableSection(section: SchemaSectionCharacterBudget): boolean {
  return section.kind !== 'title' && section.kind !== 'footnote_reference_share'
}

function emptyDetailsDraft(details?: SchemaPrimaryVerificationDetails | null): PrimaryDetailsDraft {
  return {
    statuteVersion: details?.statute_version ?? '',
    caseNumber: details?.case_number ?? '',
    court: details?.court ?? '',
    presidingJudge: details?.presiding_judge ?? '',
    keyNumbersText: (details?.key_numbers ?? []).join('\n'),
    verbatimExcerpt: details?.verbatim_excerpt ?? '',
    originalPageNumbers: details?.original_page_numbers ?? '',
    standardNumber: details?.standard_number ?? '',
    originalDataReference: details?.original_data_reference ?? '',
    otherReference: details?.other_reference ?? '',
  }
}

function baseItemEditor(item: SchemaVerificationChecklistItem, projectVersion: string): ChecklistEditorState {
  return {
    targetState: item.state,
    locator: item.locator ?? '',
    verificationMethod: 'human_primary',
    verifiedExcerpt: item.verified_excerpt ?? '',
    primaryDetails: emptyDetailsDraft(item.primary_details),
    secondarySourceNote: item.secondary_source_note ?? '',
    secondaryConfirmed: false,
    dirty: false,
    baseVersion: projectVersion,
    acknowledgedVersion: projectVersion,
  }
}

function textOrNull(value: string): string | null {
  const trimmed = value.trim()
  return trimmed ? trimmed : null
}

function detailsPayload(details: PrimaryDetailsDraft): SchemaPrimaryVerificationDetails {
  const keyNumbers = details.keyNumbersText.split('\n').map(row => row.trim()).filter(Boolean).slice(0, 50)
  return {
    statute_version: textOrNull(details.statuteVersion),
    case_number: textOrNull(details.caseNumber),
    court: textOrNull(details.court),
    presiding_judge: textOrNull(details.presidingJudge),
    key_numbers: keyNumbers,
    verbatim_excerpt: textOrNull(details.verbatimExcerpt),
    original_page_numbers: textOrNull(details.originalPageNumbers),
    standard_number: textOrNull(details.standardNumber),
    original_data_reference: textOrNull(details.originalDataReference),
    other_reference: textOrNull(details.otherReference),
  }
}

function primaryDetailMissingForSource(sourceType: SchemaChecklistSourceType, details: SchemaPrimaryVerificationDetails | null): string[] {
  if (!details) return ['primary_details.required']
  const present = (value: string | null | undefined) => Boolean(value && value.trim())
  const missing: string[] = []
  if (sourceType === 'statute') {
    if (!present(details.statute_version)) missing.push('statute_version')
    if (!present(details.verbatim_excerpt)) missing.push('verbatim_excerpt')
    if (!present(details.original_page_numbers)) missing.push('original_page_numbers')
  } else if (sourceType === 'judgment_or_case') {
    if (!present(details.case_number)) missing.push('case_number')
    if (!present(details.court)) missing.push('court')
    if (!present(details.presiding_judge)) missing.push('presiding_judge')
    if (!present(details.verbatim_excerpt)) missing.push('verbatim_excerpt')
    if (!present(details.original_page_numbers)) missing.push('original_page_numbers')
  } else if (sourceType === 'standard') {
    if (!present(details.standard_number)) missing.push('standard_number')
    if (!present(details.verbatim_excerpt)) missing.push('verbatim_excerpt')
  } else if (sourceType === 'dataset') {
    if (!present(details.original_data_reference)) missing.push('original_data_reference')
    if (!(details.key_numbers ?? []).length && !present(details.verbatim_excerpt)) missing.push('key_numbers_or_verbatim_excerpt')
  } else {
    if (!present(details.original_page_numbers) && !present(details.other_reference)) missing.push('original_page_numbers_or_other_reference')
    if (!present(details.verbatim_excerpt)) missing.push('verbatim_excerpt')
  }
  return missing
}

function primaryEditorMissing(sourceType: SchemaChecklistSourceType, editor: ChecklistEditorState): string[] {
  const missing: string[] = []
  if (!editor.locator.trim()) missing.push('locator')
  if (!editor.verifiedExcerpt.trim()) missing.push('verified_excerpt')
  if (editor.verificationMethod !== 'human_primary') missing.push('verification_method')
  missing.push(...primaryDetailMissingForSource(sourceType, detailsPayload(editor.primaryDetails)))
  return [...new Set(missing)]
}

function primaryItemMissing(item: SchemaVerificationChecklistItem): string[] {
  const missing: string[] = []
  if (!item.locator || !item.locator.trim()) missing.push('locator')
  if (!item.verified_excerpt || !item.verified_excerpt.trim()) missing.push('verified_excerpt')
  if (!item.verification_method) missing.push('verification_method')
  const detailsRequired = item.verification_method === 'human_primary' || (item.verification_method === 'local_primary' && item.primary_details != null)
  if (detailsRequired) missing.push(...primaryDetailMissingForSource(item.source_type, item.primary_details ?? null))
  return [...new Set(missing)]
}

function normalizeWhitespace(value: string): string {
  return value.replace(/\r\n/g, '\n').replace(/\r/g, '\n').split(/\s+/).filter(Boolean).join(' ')
}

const primaryDetailCitationLabels: Array<[keyof SchemaPrimaryVerificationDetails, string]> = [
  ['statute_version', '法规版本'],
  ['case_number', '案号'],
  ['court', '法院'],
  ['presiding_judge', '审判长'],
  ['standard_number', '标准号'],
  ['original_data_reference', '原始数据出处'],
  ['original_page_numbers', '原始页码'],
  ['other_reference', '其他原始出处'],
]

function fitCitationParts(base: string, parts: string[]): string {
  let text = `${base}。`
  for (const part of parts) {
    const candidate = `${text.slice(0, -1)}；${part}。`
    if ([...candidate].length <= 4000) text = candidate
  }
  return text
}

function citationTextFor(item: SchemaVerificationChecklistItem, kind: SchemaFootnoteEntry['citation_kind']): string {
  if (kind === 'secondary') return `二手来源说明：${(item.secondary_source_note ?? '').trim()}`
  const parts: string[] = []
  if (item.primary_details) {
    for (const [name, label] of primaryDetailCitationLabels) {
      const value = item.primary_details[name]
      if (typeof value === 'string' && value.trim()) parts.push(`${label}：${value.trim()}`)
    }
  }
  return fitCitationParts(`第一手核验来源：${(item.locator ?? '').trim()}`, parts)
}

function inlineAnchors(markdown: string): string[] {
  const anchors: string[] = []
  const pattern = /\[\^([^\]\s]+)\]/g
  for (const match of markdown.matchAll(pattern)) {
    const index = match.index ?? 0
    const lineStart = markdown.lastIndexOf('\n', Math.max(0, index - 1)) + 1
    const prefix = markdown.slice(lineStart, index)
    const after = markdown.slice(index + match[0].length, index + match[0].length + 1)
    const isDefinition = prefix.length <= 3 && prefix.replace(/[ \t]/g, '') === '' && after === ':'
    if (!isDefinition) anchors.push(match[1])
  }
  return anchors
}

function hasFootnoteDefinition(markdown: string): boolean {
  return /^[ \t]{0,3}\[\^[^\]\s]+\]:/m.test(markdown)
}

function emptyFootnoteCounts(): Record<FootnoteFinding['kind'], number> {
  return { missing: 0, orphan: 0, empty: 0, duplicate: 0, repeat: 0, order: 0 }
}

function analyzeFootnoteConsistency(
  sections: EffectiveSection[],
  allFootnotes: Array<Pick<SchemaFootnoteEntry, 'id' | 'number' | 'text'>>,
): FootnoteAnalysis {
  const findings: FootnoteFinding[] = []
  const distribution: Record<string, number> = {}
  const assignedSection = new Map<string, string>()
  const seenText = new Map<string, string>()

  for (const section of sections) {
    const anchors = inlineAnchors(section.markdown)
    const validLabels = new Set<string>()
    const rowIndexByLabel = new Map<string, number>()
    distribution[section.sectionId] = section.footnotes.length

    section.footnotes.forEach((footnote, index) => {
      validLabels.add(footnote.id)
      validLabels.add(String(footnote.number))
      rowIndexByLabel.set(footnote.id, index)
      rowIndexByLabel.set(String(footnote.number), index)
    })

    for (const footnote of section.footnotes) {
      const previousSection = assignedSection.get(footnote.id)
      if (previousSection && previousSection !== section.sectionId) {
        findings.push({ kind: 'duplicate', sectionId: section.sectionId, label: footnote.id, detail: previousSection })
      }
      if (!assignedSection.has(footnote.id)) assignedSection.set(footnote.id, section.sectionId)
      if (!footnote.text.trim()) {
        findings.push({ kind: 'empty', sectionId: section.sectionId, label: footnote.id })
      } else {
        const normalized = normalizeWhitespace(footnote.text)
        const previousId = seenText.get(normalized)
        if (previousId && previousId !== footnote.id) {
          findings.push({ kind: 'duplicate', sectionId: section.sectionId, label: footnote.id, detail: previousId })
        } else {
          seenText.set(normalized, footnote.id)
        }
      }
      if (!anchors.includes(footnote.id) && !anchors.includes(String(footnote.number))) {
        findings.push({ kind: 'missing', sectionId: section.sectionId, label: footnote.id, detail: String(footnote.number) })
      }
    }

    for (const anchor of anchors) {
      if (!validLabels.has(anchor)) findings.push({ kind: 'orphan', sectionId: section.sectionId, label: anchor.slice(0, 240) })
    }

    const anchorCounts = new Map<string, number>()
    for (const anchor of anchors) anchorCounts.set(anchor, (anchorCounts.get(anchor) ?? 0) + 1)
    for (const [anchor, count] of anchorCounts) {
      if (count > 1 && validLabels.has(anchor)) {
        findings.push({ kind: 'repeat', sectionId: section.sectionId, label: anchor, detail: String(count) })
      }
    }

    const sequence = anchors
      .map(anchor => ({ anchor, index: rowIndexByLabel.get(anchor) }))
      .filter((row): row is { anchor: string; index: number } => typeof row.index === 'number')
    let highest = -1
    let outOfOrder = false
    for (const row of sequence) {
      if (row.index < highest) outOfOrder = true
      highest = Math.max(highest, row.index)
    }
    if (outOfOrder) {
      findings.push({
        kind: 'order',
        sectionId: section.sectionId,
        label: sequence.map(row => `[^${row.anchor}]`).join(' '),
        detail: section.footnotes.map(row => `[^${row.number}]`).join(' '),
      })
    }
  }

  for (const footnote of allFootnotes) {
    if (!assignedSection.has(footnote.id)) {
      findings.push({ kind: 'missing', sectionId: '', label: footnote.id, detail: String(footnote.number) })
    }
  }

  const counts = emptyFootnoteCounts()
  for (const finding of findings) counts[finding.kind] += 1
  const backendValid = !findings.some(finding => finding.kind === 'missing' || finding.kind === 'orphan' || finding.kind === 'empty' || finding.kind === 'duplicate')
  return { backendValid, findings, distribution, counts }
}

function footnoteRowsFromProject(project: SchemaWritingProject, sectionId: string): FootnoteEditorRow[] {
  const draft = (project.section_drafts ?? []).find(row => row.section_id === sectionId)
  const footnotes = new Map((project.footnotes ?? []).map(row => [row.id, row]))
  return (draft?.footnote_ids ?? []).flatMap(id => {
    const footnote = footnotes.get(id)
    return footnote ? [{
      id: footnote.id,
      number: String(footnote.number),
      text: footnote.text,
      checklistItemId: footnote.checklist_item_id ?? '',
      citationKind: footnote.citation_kind,
    }] : []
  })
}

function baseSectionEditor(project: SchemaWritingProject, section: SchemaSectionCharacterBudget): SectionEditorState {
  const draft = (project.section_drafts ?? []).find(row => row.section_id === section.id)
  const version = project.updated_at ?? ''
  return {
    markdown: draft?.markdown ?? '',
    footnotes: footnoteRowsFromProject(project, section.id),
    dirty: false,
    baseVersion: version,
    acknowledgedVersion: version,
  }
}

function footnotePayloads(editor: SectionEditorState): SchemaFootnoteEntry[] {
  return editor.footnotes.map(row => ({
    id: row.id.trim(),
    number: Number(row.number),
    text: row.text,
    checklist_item_id: row.checklistItemId || null,
    citation_kind: row.citationKind,
  }))
}

function validateSectionEditor(
  project: SchemaWritingProject,
  section: SchemaSectionCharacterBudget,
  editor: SectionEditorState,
): LocalIssue[] {
  const issues: LocalIssue[] = []
  if (editor.markdown.includes('\x00')) issues.push({ code: 'markdown_nul' })
  if ([...editor.markdown].length > 1_000_000) issues.push({ code: 'markdown_too_long' })
  if (hasFootnoteDefinition(editor.markdown)) issues.push({ code: 'markdown_has_definitions' })

  const ids = new Set<string>()
  const numbers = new Set<number>()
  for (const row of editor.footnotes) {
    const id = row.id.trim()
    const number = Number(row.number)
    if (!/^[A-Za-z0-9_-]+$/.test(id) || id.length > 128) issues.push({ code: 'invalid_footnote_id', values: { id: id || ' ' } })
    if (ids.has(id)) issues.push({ code: 'duplicate_footnote_id', values: { id } })
    ids.add(id)
    if (!Number.isInteger(number) || number <= 0 || number > 100000) issues.push({ code: 'invalid_footnote_number', values: { number: row.number || ' ' } })
    if (numbers.has(number)) issues.push({ code: 'duplicate_footnote_number', values: { number } })
    numbers.add(number)
    if (!row.text.trim()) issues.push({ code: 'empty_footnote_text', values: { id } })
  }

  const drafts = project.section_drafts ?? []
  const oldIds = new Set(drafts.find(row => row.section_id === section.id)?.footnote_ids ?? [])
  const otherSectionIds = new Set(drafts.filter(row => row.section_id !== section.id).flatMap(row => [...(row.footnote_ids ?? [])]))
  const removableIds = new Set([...oldIds].filter(id => !otherSectionIds.has(id)))
  const preserved = (project.footnotes ?? []).filter(row => !removableIds.has(row.id))
  const preservedIds = new Set(preserved.map(row => row.id))
  const preservedNumbers = new Set(preserved.map(row => row.number))
  for (const row of editor.footnotes) {
    const id = row.id.trim()
    const number = Number(row.number)
    if (preservedIds.has(id)) issues.push({ code: 'footnote_id_conflict', values: { id } })
    if (Number.isInteger(number) && preservedNumbers.has(number)) issues.push({ code: 'footnote_number_conflict', values: { number } })
  }

  const checklist = new Map((project.checklist ?? []).map(row => [row.id, row]))
  for (const row of editor.footnotes) {
    if (!row.checklistItemId) continue
    const item = checklist.get(row.checklistItemId)
    if (!item) {
      issues.push({ code: 'unknown_checklist_item', values: { footnote: row.id, item: row.checklistItemId } })
      continue
    }
    const expectedState = row.citationKind === 'primary' ? 'verified_primary' : 'secondary_cited'
    if (item.state !== expectedState) {
      issues.push({ code: 'citation_state_mismatch', values: { footnote: row.id, item: item.id } })
      continue
    }
    if (row.text !== citationTextFor(item, row.citationKind)) {
      issues.push({ code: 'citation_text_mismatch', values: { footnote: row.id, item: item.id } })
    }
  }
  return issues
}

function charCount(value: string): number {
  return [...value].length
}

function localBudgetStatus(count: number, minimum: number, maximum: number): SchemaBudgetStatus {
  if (count < minimum) return 'under'
  if (count > maximum) return 'over'
  return 'within'
}

function projectFootnoteSections(project: SchemaWritingProject, draftableSections: SchemaSectionCharacterBudget[]): EffectiveSection[] {
  const footnotes = new Map((project.footnotes ?? []).map(row => [row.id, row]))
  return (project.section_drafts ?? []).map(draft => {
    const section = draftableSections.find(row => row.id === draft.section_id)
    return {
      sectionId: draft.section_id,
      title: draft.title || section?.title || draft.section_id,
      markdown: draft.markdown,
      footnotes: (draft.footnote_ids ?? []).flatMap(id => {
        const footnote = footnotes.get(id)
        return footnote ? [{ id: footnote.id, number: footnote.number, text: footnote.text }] : []
      }),
    }
  })
}

function computeGateBlockers(
  project: SchemaWritingProject,
  draftableSections: SchemaSectionCharacterBudget[],
  footnoteAnalysis: FootnoteAnalysis,
): LocalIssue[] {
  const issues: LocalIssue[] = []
  const push = (issue: LocalIssue) => {
    if (!issues.some(row => row.code === issue.code && row.field === issue.field)) issues.push(issue)
  }

  if (project.gates?.gate1?.state !== 'locked') {
    push({ code: 'gate1_not_locked', field: 'gates.gate1', emphasis: 'other' })
  }
  for (const item of project.checklist ?? []) {
    if (item.state === 'needs_human_check') {
      push({ code: 'checklist_needs_human_check', field: `checklist.${item.id}.state`, emphasis: 'verification', values: { item: item.id } })
    } else if (item.state === 'verified_primary') {
      for (const field of primaryItemMissing(item)) {
        push({ code: 'missing_primary_detail', field: `checklist.${item.id}.${field}`, emphasis: 'verification', values: { item: item.id, detail: field } })
      }
      if (item.secondary_source_note && item.secondary_source_note.trim()) {
        push({ code: 'conflicting_verification_evidence', field: `checklist.${item.id}.secondary_source_note`, emphasis: 'verification', values: { item: item.id } })
      }
    }
  }

  const checklist = new Map((project.checklist ?? []).map(row => [row.id, row]))
  for (const footnote of project.footnotes ?? []) {
    if (!footnote.checklist_item_id) continue
    const item = checklist.get(footnote.checklist_item_id)
    if (!item) {
      push({ code: 'invalid_citation', field: `footnotes.${footnote.id}.checklist_item_id`, emphasis: 'footnote', values: { footnote: footnote.id } })
      continue
    }
    const expectedState = footnote.citation_kind === 'primary' ? 'verified_primary' : 'secondary_cited'
    if (item.state !== expectedState || footnote.text !== citationTextFor(item, footnote.citation_kind)) {
      push({ code: 'invalid_citation', field: `footnotes.${footnote.id}.text`, emphasis: 'footnote', values: { footnote: footnote.id, item: item.id } })
    }
  }

  if (!project.budget) {
    push({ code: 'missing_budget', field: 'budget', emphasis: 'draft' })
  } else {
    const drafts = new Map((project.section_drafts ?? []).map(row => [row.section_id, row]))
    for (const section of draftableSections) {
      const draft = drafts.get(section.id)
      if (!draft) {
        push({ code: 'missing_section_draft', field: `section_drafts.${section.id}`, emphasis: 'draft', values: { section: section.title } })
      } else if (!draft.markdown.trim()) {
        push({ code: 'empty_section_draft', field: `section_drafts.${section.id}.markdown`, emphasis: 'draft', values: { section: section.title } })
      } else if (draft.markdown.includes('[待核验:')) {
        push({ code: 'unresolved_verification_placeholder', field: `section_drafts.${section.id}.markdown`, emphasis: 'verification', values: { section: section.title } })
      }
    }
  }
  if (!footnoteAnalysis.backendValid) {
    push({ code: 'footnote_consistency_invalid', field: 'footnotes', emphasis: 'footnote' })
  }
  return issues
}

function checklistFieldText(
  t: Translate,
  field: string,
  checklist: readonly SchemaVerificationChecklistItem[],
): string {
  const match = /^checklist\.([^.]+)(?:\.(.+))?$/.exec(field)
  if (!match) return field
  const itemKey = match[1]
  const item = checklist.find(row => row.id === itemKey)
  const element = item?.element ?? checklistElementFromItemId(itemKey)
  const itemText = checklistElementText(t, element)
  const detailPath = match[2]
  if (!detailPath) {
    return t('ww.verifyDraft.checklistItemReference', { item: itemText })
  }
  const detailKey = detailPath === 'primary_details'
    ? 'primary_details.required'
    : detailPath.replace(/^primary_details\./, '')
  const detail = fieldLabel(t, detailKey)
  if (detail === detailKey) {
    return t('ww.verifyDraft.checklistItemReference', { item: itemText })
  }
  return t('ww.verifyDraft.checklistItemFieldReference', { item: itemText, detail })
}

function serverReasonEmphasis(reason: SchemaGateMissingReason): 'verification' | 'footnote' | 'draft' | 'other' {
  const text = `${reason.code} ${reason.field}`
  if (text.includes('footnote') || text.includes('citation')) return 'footnote'
  if (text.includes('checklist') || text.includes('verification') || text.includes('secondary') || text.includes('primary')) return 'verification'
  if (text.includes('section_drafts') || text.includes('budget')) return 'draft'
  return 'other'
}

function emphasisText(t: Translate, emphasis: 'verification' | 'footnote' | 'draft' | 'other'): string {
  switch (emphasis) {
    case 'verification': return t('ww.verifyDraft.emphasis.verification')
    case 'footnote': return t('ww.verifyDraft.emphasis.footnote')
    case 'draft': return t('ww.verifyDraft.emphasis.draft')
    default: return t('ww.verifyDraft.emphasis.other')
  }
}

function StateBadge({ t, state }: { t: Translate; state: SchemaVerificationState }) {
  const Icon = state === 'verified_primary' ? CheckCircle2 : state === 'secondary_cited' ? ShieldCheck : CircleDashed
  const tone = state === 'needs_human_check' ? warnBadge : state === 'verified_primary' ? okBadge : mutedBadge
  return <span className={`${badgeClass} ${tone}`}><Icon size={13} aria-hidden />{verificationStateText(t, state)}</span>
}

function BudgetBadge({ t, status, unsaved }: { t: Translate; status: SchemaBudgetStatus; unsaved?: boolean }) {
  const tone = status === 'within' ? okBadge : status === 'over' ? warnBadge : mutedBadge
  return <span className={`${badgeClass} ${tone}`}>
    {budgetStatusText(t, status)}{unsaved ? ` · ${t('ww.verifyDraft.unsaved')}` : ''}
  </span>
}

function ChecklistItemCard({
  t,
  item,
  sectionTitle,
  editor,
  expanded,
  busy,
  externallyChanged,
  onToggle,
  onPatch,
  onReset,
  onAcknowledge,
  onSave,
  onAutoItem,
}: {
  t: Translate
  item: SchemaVerificationChecklistItem
  sectionTitle: string
  editor: ChecklistEditorState
  expanded: boolean
  busy: boolean
  externallyChanged: boolean
  onToggle: () => void
  onPatch: (patch: Partial<ChecklistEditorState>) => void
  onReset: () => void
  onAcknowledge: () => void
  onSave: () => void
  onAutoItem: () => void
}) {
  const baseId = useId()
  const panelId = `${baseId}-panel`
  const primaryMissing = editor.targetState === 'verified_primary' ? primaryEditorMissing(item.source_type, editor) : []
  const secondaryMissing = editor.targetState === 'secondary_cited'
    ? [
      ...(editor.secondarySourceNote.trim() ? [] : ['secondary_source_note']),
      ...(editor.secondaryConfirmed ? [] : ['secondary_confirmed']),
    ]
    : []
  const saveMissing = [...primaryMissing, ...secondaryMissing]
  const canSave = editor.dirty && !busy && !externallyChanged && saveMissing.length === 0
  const patchDetails = (patch: Partial<PrimaryDetailsDraft>) => {
    onPatch({ primaryDetails: { ...editor.primaryDetails, ...patch } })
  }
  const detailInput = (
    key: keyof PrimaryDetailsDraft,
    label: string,
    textarea = false,
  ) => {
    const id = `${baseId}-${key}`
    return <div className="space-y-1.5" key={key}>
      <label htmlFor={id} className="text-xs font-medium">{label}</label>
      {textarea
        ? <textarea id={id} rows={3} value={editor.primaryDetails[key]} disabled={busy || editor.targetState !== 'verified_primary'} onChange={event => patchDetails({ [key]: event.target.value })} className={`${fieldClass} min-h-20 resize-y text-[13px] leading-6`} />
        : <input id={id} value={editor.primaryDetails[key]} disabled={busy || editor.targetState !== 'verified_primary'} onChange={event => patchDetails({ [key]: event.target.value })} className={fieldClass} />}
    </div>
  }

  return <article className="min-w-0 rounded-xl border border-[var(--border)] bg-[var(--background)]">
    <div className="flex min-w-0 flex-wrap items-start gap-2 p-3">
      <button type="button" aria-expanded={expanded} aria-controls={panelId} onClick={onToggle}
        className="inline-flex min-h-11 min-w-0 flex-1 items-start gap-2 rounded-lg px-1 py-1 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]">
        {expanded ? <ChevronDown size={16} aria-hidden className="mt-1 shrink-0" /> : <ChevronRight size={16} aria-hidden className="mt-1 shrink-0" />}
        <span className="min-w-0 flex-1">
          <span className="block break-words text-sm font-medium leading-6">{checklistElementText(t, item.element)}</span>
          <span className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-[var(--muted-foreground)]">
            <span>{sourceTypeText(t, item.source_type)}</span>
            <span>{t('ww.verifyDraft.owningSection', { section: sectionTitle })}</span>
          </span>
        </span>
      </button>
      <StateBadge t={t} state={item.state} />
    </div>

    {expanded && <div id={panelId} className="space-y-4 border-t border-[var(--border)] p-3 sm:p-4">
      <dl className="grid gap-3 text-sm sm:grid-cols-2">
        <div className="min-w-0">
          <dt className="text-xs font-medium text-[var(--muted-foreground)]">{t('ww.verifyDraft.candidateExcerpt')}</dt>
          <dd className="mt-1 whitespace-pre-wrap break-words leading-6">{item.candidate_excerpt || t('ww.verifyDraft.none')}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-xs font-medium text-[var(--muted-foreground)]">{t('ww.verifyDraft.defenseNotes')}</dt>
          <dd className="mt-1 whitespace-pre-wrap break-words leading-6">{item.oral_defense_notes || t('ww.verifyDraft.none')}</dd>
        </div>
        <div>
          <dt className="text-xs font-medium text-[var(--muted-foreground)]">{t('ww.verifyDraft.currentMethod')}</dt>
          <dd className="mt-1">{verificationMethodText(t, item.verification_method)}</dd>
        </div>
        <div>
          <dt className="text-xs font-medium text-[var(--muted-foreground)]">{t('ww.verifyDraft.sourceIds')}</dt>
          <dd className="mt-1 break-all">{(item.source_ids ?? []).join(', ') || t('ww.verifyDraft.none')}</dd>
        </div>
      </dl>

      {(item.web_candidates ?? []).length > 0 && <section aria-labelledby={`${baseId}-web-candidates`} className="rounded-xl border border-dashed border-[var(--border)] p-3">
        <h4 id={`${baseId}-web-candidates`} className="flex items-center gap-2 text-sm font-medium"><Link2 size={14} aria-hidden />{t('ww.verifyDraft.webCandidatesTitle')}</h4>
        <p className="mt-1 text-xs leading-5 text-[var(--muted-foreground)]">{t('ww.verifyDraft.webCandidatesHint')}</p>
        <ul className="mt-2 space-y-2">
          {(item.web_candidates ?? []).map(candidate => <li key={candidate.id} className="min-w-0 rounded-lg bg-[var(--muted)]/35 p-2.5">
            <a href={candidate.url} target="_blank" rel="noreferrer" className="break-words text-sm font-medium text-[var(--primary)] underline underline-offset-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]">{candidate.title}</a>
            <p className="mt-1 break-all text-xs text-[var(--muted-foreground)]">{candidate.url}</p>
            <p className="mt-1 whitespace-pre-wrap break-words text-xs leading-5">{candidate.snippet}</p>
            <p className="mt-1 text-xs font-medium text-[var(--destructive)]">{t('ww.verifyDraft.webCandidateNotVerified')}</p>
          </li>)}
        </ul>
      </section>}

      {externallyChanged && <div role="alert" className="rounded-xl border border-[var(--destructive)]/55 p-3 text-sm">
        <p className="flex items-start gap-2"><AlertTriangle size={15} aria-hidden className="mt-0.5 shrink-0 text-[var(--destructive)]" />{t('ww.verifyDraft.externalItemChange')}</p>
        <div className="mt-2 flex flex-wrap gap-2">
          <button type="button" className={secondaryClass} onClick={onAcknowledge}>{t('ww.verifyDraft.keepLocalEdits')}</button>
          <button type="button" className={secondaryClass} onClick={onReset}>{t('ww.verifyDraft.reloadServerItem')}</button>
        </div>
      </div>}

      <form className="space-y-3" onSubmit={event => { event.preventDefault(); onSave() }}>
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label htmlFor={`${baseId}-target-state`} className="text-xs font-medium">{t('ww.verifyDraft.targetState')}</label>
            <select id={`${baseId}-target-state`} value={editor.targetState} disabled={busy} onChange={event => onPatch({ targetState: event.target.value as SchemaVerificationState })} className={fieldClass}>
              <option value="needs_human_check">{verificationStateText(t, 'needs_human_check')}</option>
              <option value="verified_primary">{verificationStateText(t, 'verified_primary')}</option>
              <option value="secondary_cited">{verificationStateText(t, 'secondary_cited')}</option>
            </select>
          </div>
          <div className="space-y-1.5">
            <label htmlFor={`${baseId}-method`} className="text-xs font-medium">{t('ww.verifyDraft.verificationMethod')}</label>
            <select id={`${baseId}-method`} value={editor.verificationMethod} disabled={busy || editor.targetState !== 'verified_primary'} onChange={event => onPatch({ verificationMethod: event.target.value as SchemaVerificationMethod })} className={fieldClass}>
              <option value="human_primary">{verificationMethodText(t, 'human_primary')}</option>
            </select>
            <p className={detailTextClass}>{t('ww.verifyDraft.manualMethodHint')}</p>
          </div>
        </div>

        {editor.targetState === 'verified_primary' && <div className="space-y-3 rounded-xl border border-[var(--border)] p-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <label htmlFor={`${baseId}-locator`} className="text-xs font-medium">{t('ww.verifyDraft.locator')}</label>
              <input id={`${baseId}-locator`} value={editor.locator} disabled={busy} onChange={event => onPatch({ locator: event.target.value })} className={fieldClass} maxLength={1000} />
            </div>
            <div className="space-y-1.5">
              <label htmlFor={`${baseId}-verified-excerpt`} className="text-xs font-medium">{t('ww.verifyDraft.verifiedExcerpt')}</label>
              <textarea id={`${baseId}-verified-excerpt`} rows={3} value={editor.verifiedExcerpt} disabled={busy} onChange={event => onPatch({ verifiedExcerpt: event.target.value })} className={`${fieldClass} min-h-20 resize-y text-[13px] leading-6`} maxLength={4000} />
            </div>
          </div>
          <fieldset className="space-y-3">
            <legend className="text-sm font-medium">{t('ww.verifyDraft.primaryDetails')}</legend>
            <p className={detailTextClass}>{t('ww.verifyDraft.primaryDetailsHint')}</p>
            <div className="grid gap-3 sm:grid-cols-2">
              {item.source_type === 'statute' && detailInput('statuteVersion', t('ww.verifyDraft.field.statuteVersion'))}
              {item.source_type === 'judgment_or_case' && detailInput('caseNumber', t('ww.verifyDraft.field.caseNumber'))}
              {item.source_type === 'judgment_or_case' && detailInput('court', t('ww.verifyDraft.field.court'))}
              {item.source_type === 'judgment_or_case' && detailInput('presidingJudge', t('ww.verifyDraft.field.presidingJudge'))}
              {item.source_type === 'standard' && detailInput('standardNumber', t('ww.verifyDraft.field.standardNumber'))}
              {item.source_type === 'dataset' && detailInput('originalDataReference', t('ww.verifyDraft.field.originalDataReference'))}
              {item.source_type === 'dataset' && detailInput('keyNumbersText', t('ww.verifyDraft.field.keyNumbers'), true)}
              {detailInput('verbatimExcerpt', t('ww.verifyDraft.field.verbatimExcerpt'), true)}
              {(item.source_type === 'statute' || item.source_type === 'judgment_or_case' || item.source_type === 'journal_article' || item.source_type === 'course_material' || item.source_type === 'format_reference' || item.source_type === 'student_work' || item.source_type === 'other') && detailInput('originalPageNumbers', t('ww.verifyDraft.field.originalPageNumbers'))}
              {(item.source_type === 'journal_article' || item.source_type === 'course_material' || item.source_type === 'format_reference' || item.source_type === 'student_work' || item.source_type === 'other') && detailInput('otherReference', t('ww.verifyDraft.field.otherReference'))}
            </div>
          </fieldset>
        </div>}

        {editor.targetState === 'secondary_cited' && <div className="space-y-3 rounded-xl border border-[var(--border)] p-3">
          <div className="space-y-1.5">
            <label htmlFor={`${baseId}-secondary-note`} className="text-xs font-medium">{t('ww.verifyDraft.secondarySourceNote')}</label>
            <textarea id={`${baseId}-secondary-note`} rows={3} value={editor.secondarySourceNote} disabled={busy} onChange={event => onPatch({ secondarySourceNote: event.target.value })} className={`${fieldClass} min-h-20 resize-y text-[13px] leading-6`} maxLength={2000} />
            <p className={detailTextClass}>{t('ww.verifyDraft.secondaryNoteHint')}</p>
          </div>
          <label className="flex min-h-11 items-start gap-2 text-sm leading-6">
            <input type="checkbox" checked={editor.secondaryConfirmed} disabled={busy} onChange={event => onPatch({ secondaryConfirmed: event.target.checked })} className="mt-1 size-4 accent-[var(--primary)]" />
            <span>{t('ww.verifyDraft.secondaryConfirm')}</span>
          </label>
        </div>}

        {editor.targetState === 'needs_human_check' && editor.dirty && <p role="status" className="rounded-xl border border-dashed border-[var(--border)] p-3 text-sm text-[var(--muted-foreground)]">{t('ww.verifyDraft.resetEvidenceWarning')}</p>}

        {saveMissing.length > 0 && editor.dirty && <div role="status" className="rounded-xl border border-dashed border-[var(--border)] p-3">
          <p className="text-sm font-medium">{t('ww.verifyDraft.requiredBeforeSave')}</p>
          <ul className="mt-1 flex flex-wrap gap-1.5 text-xs text-[var(--muted-foreground)]">
            {[...new Set(saveMissing)].map(field => <li key={field} className="rounded-full border border-[var(--border)] px-2 py-0.5">{fieldLabel(t, field)}</li>)}
          </ul>
        </div>}

        <div className="flex flex-wrap gap-2">
          <button type="submit" disabled={!canSave} className={primaryClass}>{busy ? t('ww.verifyDraft.saving') : t('ww.verifyDraft.saveItem')}</button>
          <button type="button" disabled={!editor.dirty || busy} onClick={onReset} className={secondaryClass}>{t('ww.verifyDraft.discardItemEdits')}</button>
          {item.state === 'needs_human_check' && <button type="button" disabled={busy} onClick={onAutoItem} className={secondaryClass}><RefreshCw size={14} aria-hidden />{t('ww.verifyDraft.autoVerifyItem')}</button>}
        </div>
      </form>
    </div>}
  </article>
}

function FootnoteEditor({
  t,
  baseId,
  row,
  index,
  total,
  busy,
  checklist,
  expectedCitation,
  onPatch,
  onMove,
  onRemove,
  onFillCitation,
}: {
  t: Translate
  baseId: string
  row: FootnoteEditorRow
  index: number
  total: number
  busy: boolean
  checklist: SchemaVerificationChecklistItem[]
  expectedCitation: string | null
  onPatch: (patch: Partial<FootnoteEditorRow>) => void
  onMove: (direction: -1 | 1) => void
  onRemove: () => void
  onFillCitation: () => void
}) {
  const idPrefix = `${baseId}-fn-${index}`
  return <div className="space-y-3 rounded-xl border border-[var(--border)] p-3" role="group" aria-label={t('ww.verifyDraft.footnoteGroup', { number: row.number || index + 1 })}>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <p className="text-sm font-medium">{t('ww.verifyDraft.footnoteHeading', { number: row.number || index + 1 })}</p>
      <div className="flex gap-1">
        <button type="button" disabled={busy || index === 0} onClick={() => onMove(-1)} aria-label={t('ww.verifyDraft.moveFootnoteUp', { number: row.number || index + 1 })} className={secondaryClass}><ArrowUp size={14} aria-hidden /></button>
        <button type="button" disabled={busy || index === total - 1} onClick={() => onMove(1)} aria-label={t('ww.verifyDraft.moveFootnoteDown', { number: row.number || index + 1 })} className={secondaryClass}><ArrowDown size={14} aria-hidden /></button>
        <button type="button" disabled={busy} onClick={onRemove} aria-label={t('ww.verifyDraft.removeFootnote', { number: row.number || index + 1 })} className={secondaryClass}><Trash2 size={14} aria-hidden /></button>
      </div>
    </div>
    <div className="grid gap-3 sm:grid-cols-3">
      <div className="space-y-1.5">
        <label htmlFor={`${idPrefix}-id`} className="text-xs font-medium">{t('ww.verifyDraft.footnoteId')}</label>
        <input id={`${idPrefix}-id`} value={row.id} disabled={busy} onChange={event => onPatch({ id: event.target.value })} className={fieldClass} maxLength={128} />
      </div>
      <div className="space-y-1.5">
        <label htmlFor={`${idPrefix}-number`} className="text-xs font-medium">{t('ww.verifyDraft.footnoteNumber')}</label>
        <input id={`${idPrefix}-number`} type="number" min={1} max={100000} step={1} value={row.number} disabled={busy} onChange={event => onPatch({ number: event.target.value })} className={fieldClass} />
      </div>
      <div className="space-y-1.5">
        <label htmlFor={`${idPrefix}-kind`} className="text-xs font-medium">{t('ww.verifyDraft.citationKind')}</label>
        <select id={`${idPrefix}-kind`} value={row.citationKind} disabled={busy} onChange={event => onPatch({ citationKind: event.target.value as SchemaFootnoteEntry['citation_kind'] })} className={fieldClass}>
          <option value="primary">{citationKindText(t, 'primary')}</option>
          <option value="secondary">{citationKindText(t, 'secondary')}</option>
        </select>
      </div>
    </div>
    <div className="space-y-1.5">
      <label htmlFor={`${idPrefix}-checklist`} className="text-xs font-medium">{t('ww.verifyDraft.linkedChecklistItem')}</label>
      <select id={`${idPrefix}-checklist`} value={row.checklistItemId} disabled={busy} onChange={event => onPatch({ checklistItemId: event.target.value })} className={fieldClass}>
        <option value="">{t('ww.verifyDraft.noLinkedChecklistItem')}</option>
        {checklist.map(item => <option key={item.id} value={item.id}>{checklistElementText(t, item.element)}</option>)}
      </select>
    </div>
    <div className="space-y-1.5">
      <label htmlFor={`${idPrefix}-text`} className="text-xs font-medium">{t('ww.verifyDraft.footnoteText')}</label>
      <textarea id={`${idPrefix}-text`} rows={3} value={row.text} disabled={busy} onChange={event => onPatch({ text: event.target.value })} className={`${fieldClass} min-h-20 resize-y text-[13px] leading-6`} maxLength={4000} />
    </div>
    {expectedCitation && <div className="rounded-xl bg-[var(--muted)]/35 p-3">
      <p className="text-xs font-medium">{t('ww.verifyDraft.expectedCitationText')}</p>
      <p className="mt-1 whitespace-pre-wrap break-words text-xs leading-5 text-[var(--muted-foreground)]">{expectedCitation}</p>
      {row.text !== expectedCitation && <button type="button" disabled={busy} onClick={onFillCitation} className={`${secondaryClass} mt-2`}>{t('ww.verifyDraft.fillExpectedCitation')}</button>}
    </div>}
  </div>
}

function SectionDraftCard({
  t,
  project,
  section,
  editor,
  checklist,
  expanded,
  selected,
  busy,
  externallyChanged,
  validationIssues,
  onToggleExpanded,
  onToggleSelected,
  onPatch,
  onReset,
  onAcknowledge,
  onSave,
}: {
  t: Translate
  project: SchemaWritingProject
  section: SchemaSectionCharacterBudget
  editor: SectionEditorState
  checklist: SchemaVerificationChecklistItem[]
  expanded: boolean
  selected: boolean
  busy: boolean
  externallyChanged: boolean
  validationIssues: LocalIssue[]
  onToggleExpanded: () => void
  onToggleSelected: () => void
  onPatch: (updater: (current: SectionEditorState) => SectionEditorState) => void
  onReset: () => void
  onAcknowledge: () => void
  onSave: () => void
}) {
  const baseId = useId()
  const draft = (project.section_drafts ?? []).find(row => row.section_id === section.id)
  const count = charCount(editor.markdown)
  const liveStatus = localBudgetStatus(count, section.min_chars, section.max_chars)
  const panelId = `${baseId}-panel`
  const patchCurrent = (patch: Partial<SectionEditorState>) => onPatch(current => ({ ...current, ...patch }))
  const patchFootnote = (index: number, patch: Partial<FootnoteEditorRow>) => onPatch(current => ({
    ...current,
    footnotes: current.footnotes.map((row, rowIndex) => rowIndex === index ? { ...row, ...patch } : row),
  }))
  const moveFootnote = (index: number, direction: -1 | 1) => onPatch(current => {
    const target = index + direction
    if (target < 0 || target >= current.footnotes.length) return current
    const next = [...current.footnotes]
    const [row] = next.splice(index, 1)
    next.splice(target, 0, row)
    return { ...current, footnotes: next }
  })
  const removeFootnote = (index: number) => onPatch(current => ({ ...current, footnotes: current.footnotes.filter((_, rowIndex) => rowIndex !== index) }))
  const addFootnote = () => onPatch(current => {
    let index = current.footnotes.length + 1
    const used = new Set([...current.footnotes.map(row => row.id), ...(project.footnotes ?? []).map(row => row.id)])
    let id = `fn_${section.id.slice(0, 80)}_${index}`
    while (used.has(id) || id.length > 128) {
      index += 1
      id = `fn_${section.id.slice(0, 80)}_${index}`
    }
    const numbers = current.footnotes.map(row => Number(row.number)).filter(Number.isInteger)
    const number = String(Math.max(0, ...numbers) + 1)
    return {
      ...current,
      footnotes: [...current.footnotes, { id, number, text: '', checklistItemId: '', citationKind: 'primary' }],
    }
  })
  const canSave = editor.dirty && !busy && !externallyChanged && validationIssues.length === 0

  return <article className="min-w-0 rounded-xl border border-[var(--border)] bg-[var(--background)]">
    <div className="flex min-w-0 flex-wrap items-start gap-2 p-3">
      <label className="grid min-h-11 place-items-center">
        <input type="checkbox" checked={selected} disabled={busy} onChange={onToggleSelected} aria-label={t('ww.verifyDraft.selectSection', { section: section.title })} className="size-4 accent-[var(--primary)]" />
      </label>
      <button type="button" aria-expanded={expanded} aria-controls={panelId} onClick={onToggleExpanded}
        className="inline-flex min-h-11 min-w-0 flex-1 items-start gap-2 rounded-lg px-1 py-1 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]">
        {expanded ? <ChevronDown size={16} aria-hidden className="mt-1 shrink-0" /> : <ChevronRight size={16} aria-hidden className="mt-1 shrink-0" />}
        <span className="min-w-0 flex-1">
          <span className="block break-words text-sm font-medium leading-6">{section.title}</span>
          <span className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-[var(--muted-foreground)]">
            <span>{t('ww.verifyDraft.sectionId', { id: section.id })}</span>
            <span>{t('ww.verifyDraft.budgetRange', { min: section.min_chars, max: section.max_chars })}</span>
            <span>{t('ww.verifyDraft.charCount', { count })}</span>
            {draft?.updated_at && <time dateTime={draft.updated_at}>{t('ww.verifyDraft.savedAt', { time: new Date(draft.updated_at).toLocaleString() })}</time>}
          </span>
        </span>
      </button>
      <div className="flex flex-wrap gap-1">
        <BudgetBadge t={t} status={draft?.budget_status ?? liveStatus} unsaved={editor.dirty} />
        {editor.dirty && <span className={`${badgeClass} ${warnBadge}`}>{t('ww.verifyDraft.unsaved')}</span>}
      </div>
    </div>

    {expanded && <div id={panelId} className="space-y-4 border-t border-[var(--border)] p-3 sm:p-4">
      {externallyChanged && <div role="alert" className="rounded-xl border border-[var(--destructive)]/55 p-3 text-sm">
        <p className="flex items-start gap-2"><AlertTriangle size={15} aria-hidden className="mt-0.5 shrink-0 text-[var(--destructive)]" />{t('ww.verifyDraft.externalSectionChange')}</p>
        <div className="mt-2 flex flex-wrap gap-2">
          <button type="button" className={secondaryClass} onClick={onAcknowledge}>{t('ww.verifyDraft.keepLocalEdits')}</button>
          <button type="button" className={secondaryClass} onClick={onReset}>{t('ww.verifyDraft.reloadServerSection')}</button>
        </div>
      </div>}

      <form className="space-y-4" onSubmit={event => { event.preventDefault(); onSave() }}>
        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label htmlFor={`${baseId}-markdown`} className="text-xs font-medium">{t('ww.verifyDraft.markdown')}</label>
            <BudgetBadge t={t} status={liveStatus} unsaved={editor.dirty} />
          </div>
          <textarea id={`${baseId}-markdown`} rows={12} value={editor.markdown} disabled={busy}
            onChange={event => patchCurrent({ markdown: event.target.value })}
            className={`${fieldClass} min-h-56 resize-y font-mono text-[13px] leading-6`} maxLength={1000000} />
          <p className={detailTextClass}>{t('ww.verifyDraft.markdownHint')}</p>
        </div>

        {validationIssues.length > 0 && <div role="alert" className="rounded-xl border border-[var(--destructive)]/55 p-3">
          <p className="text-sm font-medium text-[var(--destructive)]">{t('ww.verifyDraft.sectionValidationTitle')}</p>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm leading-6">
            {validationIssues.map((issue, index) => <li key={`${issue.code}-${index}`}>{sectionIssueText(t, issue)}</li>)}
          </ul>
        </div>}

        <section aria-labelledby={`${baseId}-footnotes`} className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h4 id={`${baseId}-footnotes`} className="text-sm font-medium">{t('ww.verifyDraft.footnoteList')}</h4>
              <p className={detailTextClass}>{t('ww.verifyDraft.footnoteListHint')}</p>
            </div>
            <button type="button" disabled={busy} onClick={addFootnote} className={secondaryClass}><Plus size={14} aria-hidden />{t('ww.verifyDraft.addFootnote')}</button>
          </div>
          {editor.footnotes.length === 0 && <p className="text-sm text-[var(--muted-foreground)]">{t('ww.verifyDraft.noFootnotes')}</p>}
          {editor.footnotes.map((row, index) => {
            const linked = row.checklistItemId ? checklist.find(item => item.id === row.checklistItemId) : undefined
            const expectedCitation = linked ? citationTextFor(linked, row.citationKind) : null
            const fillCitation = () => {
              if (!expectedCitation) return
              patchFootnote(index, { text: expectedCitation })
            }
            return <FootnoteEditor
              key={index}
              t={t}
              baseId={baseId}
              row={row}
              index={index}
              total={editor.footnotes.length}
              busy={busy}
              checklist={checklist}
              expectedCitation={expectedCitation}
              onPatch={patch => patchFootnote(index, patch)}
              onMove={direction => moveFootnote(index, direction)}
              onRemove={() => removeFootnote(index)}
              onFillCitation={fillCitation}
            />
          })}
        </section>

        <div className="flex flex-wrap gap-2">
          <button type="submit" disabled={!canSave} className={primaryClass}>{busy ? t('ww.verifyDraft.saving') : t('ww.verifyDraft.saveSection')}</button>
          <button type="button" disabled={!editor.dirty || busy} onClick={onReset} className={secondaryClass}>{t('ww.verifyDraft.discardSectionEdits')}</button>
        </div>
      </form>
    </div>}
  </article>
}

function footnoteCountText(t: Translate, kind: FootnoteFinding['kind']): string {
  switch (kind) {
    case 'missing': return t('ww.verifyDraft.footnotes.count.missing')
    case 'orphan': return t('ww.verifyDraft.footnotes.count.orphan')
    case 'empty': return t('ww.verifyDraft.footnotes.count.empty')
    case 'duplicate': return t('ww.verifyDraft.footnotes.count.duplicate')
    case 'repeat': return t('ww.verifyDraft.footnotes.count.repeat')
    case 'order': return t('ww.verifyDraft.footnotes.count.order')
    default: return t('ww.verifyDraft.footnotes.count.unknown')
  }
}

function FootnoteReport({
  t,
  analysis,
  sectionTitle,
  serverReport,
}: {
  t: Translate
  analysis: FootnoteAnalysis
  sectionTitle: (sectionId: string) => string
  serverReport: SchemaFootnoteConsistencyReport | null
}) {
  const findingText = (finding: FootnoteFinding): string => {
    const values = {
      section: finding.sectionId ? sectionTitle(finding.sectionId) : t('ww.verifyDraft.unassignedFootnotes'),
      label: finding.label,
      detail: finding.detail ?? '',
    }
    switch (finding.kind) {
      case 'missing': return t('ww.verifyDraft.footnotes.missingDetail', values)
      case 'orphan': return t('ww.verifyDraft.footnotes.orphanDetail', values)
      case 'empty': return t('ww.verifyDraft.footnotes.emptyDetail', values)
      case 'duplicate': return t('ww.verifyDraft.footnotes.duplicateDetail', values)
      case 'repeat': return t('ww.verifyDraft.footnotes.repeatDetail', values)
      case 'order': return t('ww.verifyDraft.footnotes.orderDetail', values)
      default: return t('ww.verifyDraft.footnotes.unknownDetail')
    }
  }
  return <section aria-labelledby="writing-footnote-report" className={`${cardClass} space-y-3`}>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div>
        <h3 id="writing-footnote-report" className="text-sm font-semibold">{t('ww.verifyDraft.footnoteReportTitle')}</h3>
        <p className={detailTextClass}>{t('ww.verifyDraft.footnoteReportHint')}</p>
      </div>
      <span className={`${badgeClass} ${analysis.backendValid && analysis.counts.repeat + analysis.counts.order === 0 ? okBadge : warnBadge}`}>
        {analysis.backendValid && analysis.counts.repeat + analysis.counts.order === 0
          ? t('ww.verifyDraft.footnotes.valid')
          : t('ww.verifyDraft.footnotes.invalid')}
      </span>
    </div>
    <dl className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-6">
      {(['missing', 'orphan', 'empty', 'duplicate', 'repeat', 'order'] as const).map(kind => <div key={kind} className="rounded-lg bg-[var(--muted)]/35 p-2">
        <dt className="text-[var(--muted-foreground)]">{footnoteCountText(t, kind)}</dt>
        <dd className="mt-1 text-base font-semibold">{analysis.counts[kind]}</dd>
      </div>)}
    </dl>
    {analysis.findings.length === 0
      ? <p role="status" className="text-sm text-[var(--muted-foreground)]">{t('ww.verifyDraft.footnotes.noFindings')}</p>
      : <ul className="max-h-56 space-y-1 overflow-y-auto text-sm leading-6">
        {analysis.findings.map((finding, index) => <li key={`${finding.kind}-${finding.sectionId}-${finding.label}-${index}`} className="rounded-lg border border-[var(--border)] px-2.5 py-1.5">{findingText(finding)}</li>)}
      </ul>}
    {serverReport && <div role="status" className="rounded-xl bg-[var(--muted)]/35 p-3 text-xs leading-5 text-[var(--muted-foreground)]">
      {t('ww.verifyDraft.footnotes.serverReport', {
        orphan: (serverReport.orphan_anchors ?? []).length,
        unused: (serverReport.unused_footnotes ?? []).length,
        empty: (serverReport.empty_footnotes ?? []).length,
        duplicate: (serverReport.duplicate_footnotes ?? []).length,
      })}
    </div>}
  </section>
}

function Gate2Panel({
  t,
  controller,
  project,
  blockers,
  serverReasons,
  confirmed,
  setConfirmed,
  unlockReason,
  setUnlockReason,
  unlockConfirmed,
  setUnlockConfirmed,
  onLock,
  onUnlock,
}: {
  t: Translate
  controller: WritingWorkbenchController
  project: SchemaWritingProject
  blockers: LocalIssue[]
  serverReasons: readonly SchemaGateMissingReason[]
  confirmed: boolean
  setConfirmed: (value: boolean) => void
  unlockReason: string
  setUnlockReason: (value: string) => void
  unlockConfirmed: boolean
  setUnlockConfirmed: (value: boolean) => void
  onLock: () => void
  onUnlock: () => void
}) {
  const gate = project.gates?.gate2
  const locked = gate?.state === 'locked'
  const busy = controller.busyKey !== null
  const verificationCount = blockers.filter(issue => issue.emphasis === 'verification').length
  const footnoteCount = blockers.filter(issue => issue.emphasis === 'footnote').length
  const otherCount = blockers.length - verificationCount - footnoteCount
  return <section aria-labelledby="writing-gate2-title" className={`${cardClass} space-y-4`}>
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
        <h2 id="writing-gate2-title" className="flex items-center gap-2 text-base font-semibold">{locked ? <Lock size={17} aria-hidden /> : <LockOpen size={17} aria-hidden />}{t('ww.verifyDraft.gate.title')}</h2>
        <p className="mt-1 text-sm leading-6 text-[var(--muted-foreground)]">{t('ww.verifyDraft.gate.description')}</p>
      </div>
      <span className={`${badgeClass} ${locked ? okBadge : mutedBadge}`}>{locked ? t('ww.verifyDraft.gate.locked') : t('ww.verifyDraft.gate.unlocked')}</span>
    </div>

    <dl className="grid gap-2 text-xs text-[var(--muted-foreground)] sm:grid-cols-3">
      <div><dt className="font-medium">{t('ww.verifyDraft.gate.downstream')}</dt><dd className="mt-0.5">{gateDownstreamText(t, gate?.downstream_state)}</dd></div>
      <div><dt className="font-medium">{t('ww.verifyDraft.gate.lockedAt')}</dt><dd className="mt-0.5">{gate?.locked_at ? <time dateTime={gate.locked_at}>{new Date(gate.locked_at).toLocaleString()}</time> : t('ww.verifyDraft.none')}</dd></div>
      <div><dt className="font-medium">{t('ww.verifyDraft.gate.unlockedAt')}</dt><dd className="mt-0.5">{gate?.unlocked_at ? <time dateTime={gate.unlocked_at}>{new Date(gate.unlocked_at).toLocaleString()}</time> : t('ww.verifyDraft.none')}</dd></div>
    </dl>
    {gate?.unlock_reason && <p className="rounded-xl bg-[var(--muted)]/35 p-3 text-sm leading-6">{t('ww.verifyDraft.gate.unlockReason', { reason: gate.unlock_reason })}</p>}

    {!locked && <div className="space-y-3 rounded-xl border border-[var(--border)] p-3">
      <div className="flex flex-wrap gap-2 text-xs">
        <span className={`${badgeClass} ${verificationCount ? warnBadge : okBadge}`}>{t('ww.verifyDraft.gate.verificationBlockers', { count: verificationCount })}</span>
        <span className={`${badgeClass} ${footnoteCount ? warnBadge : okBadge}`}>{t('ww.verifyDraft.gate.footnoteBlockers', { count: footnoteCount })}</span>
        <span className={`${badgeClass} ${otherCount ? warnBadge : okBadge}`}>{t('ww.verifyDraft.gate.otherBlockers', { count: otherCount })}</span>
      </div>
      {blockers.length === 0
        ? <p role="status" className="text-sm text-[var(--muted-foreground)]">{t('ww.verifyDraft.gate.noLocalBlockers')}</p>
        : <ul className="max-h-64 space-y-1 overflow-y-auto text-sm leading-6">
          {blockers.map((issue, index) => <li key={`${issue.code}-${issue.field}-${index}`} className="rounded-lg border border-[var(--border)] px-2.5 py-1.5">
            <span className="mr-2 inline-block rounded-full border border-[var(--border)] px-1.5 py-0.5 text-xs">{emphasisText(t, issue.emphasis ?? 'other')}</span>
            {gateReasonText(t, issue.code)}
            {issue.field && <span className="ml-2 break-all text-xs text-[var(--muted-foreground)]">{checklistFieldText(t, issue.field, project.checklist ?? [])}</span>}
          </li>)}
        </ul>}
      {serverReasons.length > 0 && <div className="rounded-xl border border-[var(--destructive)]/55 p-3">
        <p className="text-sm font-medium text-[var(--destructive)]">{t('ww.verifyDraft.gate.serverMissingTitle')}</p>
        <ul className="mt-2 space-y-1 text-sm leading-6">
          {serverReasons.map((reason, index) => <li key={`${reason.code}-${reason.field}-${index}`}>
            <span className="mr-2 inline-block rounded-full border border-[var(--border)] px-1.5 py-0.5 text-xs">{emphasisText(t, serverReasonEmphasis(reason))}</span>
            {gateReasonText(t, reason.code)}
            {reason.field && <span className="ml-2 break-all text-xs text-[var(--muted-foreground)]">{checklistFieldText(t, reason.field, project.checklist ?? [])}</span>}
          </li>)}
        </ul>
      </div>}
    </div>}

    {!locked && <div className="space-y-3">
      <label className="flex min-h-11 items-start gap-2 text-sm leading-6">
        <input type="checkbox" checked={confirmed} disabled={busy} onChange={event => setConfirmed(event.target.checked)} className="mt-1 size-4 accent-[var(--primary)]" />
        <span>{t('ww.verifyDraft.gate.confirmLock')}</span>
      </label>
      <p className={detailTextClass}>{t('ww.verifyDraft.gate.snapshotNote')}</p>
      <button type="button" disabled={busy || !confirmed} onClick={onLock} className={primaryClass}>
        <Lock size={14} aria-hidden />{controller.busyKey === 'gate2:lock' ? t('ww.verifyDraft.gate.locking') : t('ww.verifyDraft.gate.lock')}
      </button>
    </div>}

    {locked && <div className="space-y-3 rounded-xl border border-[var(--border)] p-3">
      <p className="text-sm leading-6">{t('ww.verifyDraft.gate.unlockDescription')}</p>
      <div className="space-y-1.5">
        <label htmlFor="writing-gate2-unlock-reason" className="text-xs font-medium">{t('ww.verifyDraft.gate.unlockReasonLabel')}</label>
        <textarea id="writing-gate2-unlock-reason" rows={2} value={unlockReason} disabled={busy} onChange={event => setUnlockReason(event.target.value)} className={`${fieldClass} min-h-16 resize-y text-[13px] leading-6`} maxLength={1000} />
      </div>
      <label className="flex min-h-11 items-start gap-2 text-sm leading-6">
        <input type="checkbox" checked={unlockConfirmed} disabled={busy} onChange={event => setUnlockConfirmed(event.target.checked)} className="mt-1 size-4 accent-[var(--primary)]" />
        <span>{t('ww.verifyDraft.gate.confirmUnlock')}</span>
      </label>
      <button type="button" disabled={busy || !unlockConfirmed} onClick={onUnlock} className={secondaryClass}>
        <LockOpen size={14} aria-hidden />{controller.busyKey === 'gate2:unlock' ? t('ww.verifyDraft.gate.unlocking') : t('ww.verifyDraft.gate.unlock')}
      </button>
    </div>}
  </section>
}

export function VerifyDraftPhase({ controller }: { controller: WritingWorkbenchController }) {
  const { t: translate } = useTranslation()
  const t = (key: string, values?: Record<string, unknown>) => translate(key, values)
  const project = controller.project
  const [filter, setFilter] = useState<'all' | SchemaVerificationState>('all')
  const [allowWebSearch, setAllowWebSearch] = useState(false)
  const [autoCoverage, setAutoCoverage] = useState<SchemaAutoVerificationCoverage | null>(null)
  const [autoResultCount, setAutoResultCount] = useState(0)
  const [autoUsedWeb, setAutoUsedWeb] = useState(false)
  const [expandedItems, setExpandedItems] = useState<Record<string, boolean>>({})
  const [itemEdits, setItemEdits] = useState<Record<string, ChecklistEditorState>>({})
  const [selectedSectionIds, setSelectedSectionIds] = useState<string[]>([])
  const [expandedSections, setExpandedSections] = useState<Record<string, boolean>>({})
  const [sectionEdits, setSectionEdits] = useState<Record<string, SectionEditorState>>({})
  const [rewriteConfirmed, setRewriteConfirmed] = useState(false)
  const [serverFootnoteReport, setServerFootnoteReport] = useState<SchemaFootnoteConsistencyReport | null>(null)
  const [gateConfirmed, setGateConfirmed] = useState(false)
  const [unlockReason, setUnlockReason] = useState('')
  const [unlockConfirmed, setUnlockConfirmed] = useState(false)

  const checklist = useMemo(() => [...(project?.checklist ?? [])], [project?.checklist])
  const draftableSections = useMemo(() => (project?.budget?.sections ?? []).filter(isDraftableSection), [project?.budget?.sections])
  const sectionTitles = useMemo(() => new Map(draftableSections.map(section => [section.id, section.title])), [draftableSections])
  const sectionTitle = (sectionId: string) => sectionTitles.get(sectionId) ?? sectionId
  const projectVersion = project?.updated_at ?? ''
  const busy = controller.busyKey !== null

  const stateCounts = useMemo(() => {
    const counts: Record<SchemaVerificationState, number> = { needs_human_check: 0, verified_primary: 0, secondary_cited: 0 }
    for (const item of checklist) counts[item.state] += 1
    return counts
  }, [checklist])

  const groupedItems = useMemo(() => {
    const groups = new Map<SchemaVerificationState, SchemaVerificationChecklistItem[]>()
    for (const state of verificationStates) groups.set(state, [])
    for (const item of checklist) {
      if (filter !== 'all' && item.state !== filter) continue
      groups.get(item.state)?.push(item)
    }
    return groups
  }, [checklist, filter])

  const editorForItem = (item: SchemaVerificationChecklistItem) => itemEdits[item.id] ?? baseItemEditor(item, projectVersion)
  const editorForSection = (section: SchemaSectionCharacterBudget) => {
    if (!project) return { markdown: '', footnotes: [], dirty: false, baseVersion: '', acknowledgedVersion: '' }
    return sectionEdits[section.id] ?? baseSectionEditor(project, section)
  }

  const effectiveFootnoteAnalysis = useMemo(() => {
    if (!project) return { backendValid: true, findings: [], distribution: {}, counts: emptyFootnoteCounts() }
    const effectiveSections = draftableSections.flatMap(section => {
      const serverDraft = (project.section_drafts ?? []).find(row => row.section_id === section.id)
      const edited = sectionEdits[section.id]
      if (!serverDraft && !edited) return []
      const editor = edited ?? baseSectionEditor(project, section)
      if (!serverDraft && !editor.markdown.trim() && editor.footnotes.length === 0) return []
      return [{
        sectionId: section.id,
        title: section.title,
        markdown: editor.markdown,
        footnotes: editor.footnotes.map(row => ({ id: row.id.trim(), number: Number(row.number) || 0, text: row.text })),
      }]
    })
    const universe = new Map((project.footnotes ?? []).map(row => [row.id, { id: row.id, number: row.number, text: row.text }]))
    for (const section of draftableSections) {
      const edited = sectionEdits[section.id]
      if (!edited) continue
      const oldIds = new Set((project.section_drafts ?? []).find(row => row.section_id === section.id)?.footnote_ids ?? [])
      const otherIds = new Set((project.section_drafts ?? []).filter(row => row.section_id !== section.id).flatMap(row => [...(row.footnote_ids ?? [])]))
      const newIds = new Set(edited.footnotes.map(row => row.id.trim()))
      for (const oldId of oldIds) {
        if (!newIds.has(oldId) && !otherIds.has(oldId)) universe.delete(oldId)
      }
      for (const row of edited.footnotes) universe.set(row.id.trim(), { id: row.id.trim(), number: Number(row.number) || 0, text: row.text })
    }
    return analyzeFootnoteConsistency(effectiveSections, [...universe.values()])
  }, [project, draftableSections, sectionEdits])

  const serverFootnoteAnalysis = useMemo(() => {
    if (!project) return { backendValid: true, findings: [], distribution: {}, counts: emptyFootnoteCounts() }
    return analyzeFootnoteConsistency(projectFootnoteSections(project, draftableSections), (project.footnotes ?? []).map(row => ({ id: row.id, number: row.number, text: row.text })))
  }, [project, draftableSections])

  const gateBlockers = useMemo(() => project ? computeGateBlockers(project, draftableSections, serverFootnoteAnalysis) : [], [project, draftableSections, serverFootnoteAnalysis])
  const serverGateReasons = controller.error?.reason === 'gate2_lock_rejected'
    ? controller.error.missing_reasons ?? []
    : []

  if (!project) {
    return <div role="status" className={cardClass}><p className="text-sm text-[var(--muted-foreground)]">{t('ww.verifyDraft.loading')}</p></div>
  }

  const patchItem = (item: SchemaVerificationChecklistItem, patch: Partial<ChecklistEditorState>) => {
    const current = editorForItem(item)
    setItemEdits(previous => ({
      ...previous,
      [item.id]: { ...current, ...patch, dirty: true },
    }))
  }

  const saveItem = (item: SchemaVerificationChecklistItem) => {
    const editor = editorForItem(item)
    let input: ChecklistMutationInput
    if (editor.targetState === 'verified_primary') {
      input = {
        target_state: 'verified_primary',
        locator: textOrNull(editor.locator),
        verified_excerpt: textOrNull(editor.verifiedExcerpt),
        verification_method: 'human_primary',
        primary_details: detailsPayload(editor.primaryDetails),
        secondary_confirmed: false,
      }
    } else if (editor.targetState === 'secondary_cited') {
      input = {
        target_state: 'secondary_cited',
        secondary_source_note: textOrNull(editor.secondarySourceNote),
        secondary_confirmed: editor.secondaryConfirmed,
      }
    } else {
      input = { target_state: 'needs_human_check', secondary_confirmed: false }
    }
    void controller.mutate(`checklist:${item.id}`, expectedUpdatedAt => updateWritingChecklistItem(
      controller.taskId,
      item.id,
      input,
      expectedUpdatedAt,
    )).then(result => {
      if (result) {
        setItemEdits(previous => {
          const next = { ...previous }
          delete next[item.id]
          return next
        })
      }
    })
  }

  const runAutoVerify = (itemIds?: string[]) => {
    void controller.mutate('verify:auto', expectedUpdatedAt => autoVerifyWritingChecklist(
      controller.taskId,
      { allow_web_search: allowWebSearch, item_ids: itemIds ?? null },
      expectedUpdatedAt,
    )).then(result => {
      if (result) {
        setAutoCoverage(result.coverage)
        setAutoResultCount((result.items ?? []).length)
        setAutoUsedWeb(allowWebSearch)
      }
    })
  }

  const patchSection = (section: SchemaSectionCharacterBudget, updater: (current: SectionEditorState) => SectionEditorState) => {
    const current = editorForSection(section)
    const updated = updater(current)
    setSectionEdits(previous => ({
      ...previous,
      [section.id]: { ...updated, dirty: true },
    }))
  }

  const saveSection = (section: SchemaSectionCharacterBudget) => {
    const editor = editorForSection(section)
    const input: SectionMutationInput = {
      markdown: editor.markdown,
      footnotes: footnotePayloads(editor),
    }
    void controller.mutate(`section:${section.id}`, expectedUpdatedAt => updateWritingSectionDraft(
      controller.taskId,
      section.id,
      input,
      expectedUpdatedAt,
    )).then(result => {
      if (result) {
        setServerFootnoteReport(result.footnote_report)
        setSectionEdits(previous => {
          const next = { ...previous }
          delete next[section.id]
          return next
        })
      }
    })
  }

  const dirtySectionIds = Object.keys(sectionEdits).filter(id => sectionEdits[id]?.dirty)
  const validSelectedIds = selectedSectionIds.filter(id => draftableSections.some(section => section.id === id))
  const generationTargets = (scope: 'all' | 'selected') => scope === 'all' ? draftableSections.map(section => section.id) : validSelectedIds
  const dirtyTargets = (scope: 'all' | 'selected') => generationTargets(scope).filter(id => dirtySectionIds.includes(id))
  const existingTargets = (scope: 'all' | 'selected') => generationTargets(scope).filter(id => (project.section_drafts ?? []).some(row => row.section_id === id))
  const canGenerate = (scope: 'all' | 'selected') => {
    const targets = generationTargets(scope)
    return !busy && targets.length > 0 && dirtyTargets(scope).length === 0 && (existingTargets(scope).length === 0 || rewriteConfirmed)
  }

  const generateDrafts = (scope: 'all' | 'selected') => {
    const targets = generationTargets(scope)
    const input = { section_ids: scope === 'all' ? null : targets }
    void controller.mutate('draft:generate', expectedUpdatedAt => generateWritingSectionDrafts(
      controller.taskId,
      input,
      expectedUpdatedAt,
    )).then(result => {
      if (result) {
        setServerFootnoteReport(result.footnote_report)
        setRewriteConfirmed(false)
      }
    })
  }

  const lockGate = () => {
    void controller.mutate('gate2:lock', expectedUpdatedAt => lockWritingGate2(
      controller.taskId,
      { confirmed: gateConfirmed },
      expectedUpdatedAt,
    ))
  }

  const unlockGate = () => {
    void controller.mutate('gate2:unlock', expectedUpdatedAt => unlockWritingGate2(
      controller.taskId,
      { reason: unlockReason },
      expectedUpdatedAt,
    )).then(result => {
      if (result) {
        setUnlockConfirmed(false)
        setUnlockReason('')
      }
    })
  }

  const selectedDirtyTitles = dirtyTargets('selected').map(sectionTitle).join(', ')
  const allDirtyTitles = dirtyTargets('all').map(sectionTitle).join(', ')

  return <div className="min-w-0 space-y-6">
    <section aria-labelledby="writing-verify-title" className={`${cardClass} space-y-4`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 id="writing-verify-title" className="text-base font-semibold">{t('ww.verifyDraft.verifyTitle')}</h2>
          <p className="mt-1 text-sm leading-6 text-[var(--muted-foreground)]">{t('ww.verifyDraft.verifyDescription')}</p>
        </div>
        <div className="flex flex-wrap gap-1.5">
          <span className={`${badgeClass} ${warnBadge}`}>{t('ww.verifyDraft.counts.needs', { count: stateCounts.needs_human_check })}</span>
          <span className={`${badgeClass} ${okBadge}`}>{t('ww.verifyDraft.counts.primary', { count: stateCounts.verified_primary })}</span>
          <span className={`${badgeClass} ${mutedBadge}`}>{t('ww.verifyDraft.counts.secondary', { count: stateCounts.secondary_cited })}</span>
        </div>
      </div>

      <div className="rounded-xl border border-[var(--border)] p-3">
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex min-h-11 items-start gap-2 text-sm leading-6">
            <input type="checkbox" checked={allowWebSearch} disabled={busy} onChange={event => setAllowWebSearch(event.target.checked)} className="mt-1 size-4 accent-[var(--primary)]" />
            <span>{t('ww.verifyDraft.allowWebCandidates')}</span>
          </label>
          <button type="button" disabled={busy || checklist.length === 0} onClick={() => runAutoVerify()} className={primaryClass}>
            <RefreshCw size={14} aria-hidden />{controller.busyKey === 'verify:auto' ? t('ww.verifyDraft.autoVerifying') : t('ww.verifyDraft.autoVerify')}
          </button>
        </div>
        <p className="mt-2 text-xs leading-5 text-[var(--muted-foreground)]">{t('ww.verifyDraft.allowWebHint')}</p>
        {autoCoverage && <div role="status" className="mt-3 rounded-xl bg-[var(--muted)]/35 p-3">
          <p className="text-sm font-medium">{t('ww.verifyDraft.autoResult', { count: autoResultCount })}</p>
          <dl className="mt-2 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
            <div><dt className="text-[var(--muted-foreground)]">{t('ww.verifyDraft.coverage.complete')}</dt><dd>{autoCoverage.complete ? t('ww.verifyDraft.yes') : t('ww.verifyDraft.no')}</dd></div>
            <div><dt className="text-[var(--muted-foreground)]">{t('ww.verifyDraft.coverage.segments')}</dt><dd>{autoCoverage.included_segment_count}/{autoCoverage.total_segment_count}</dd></div>
            <div><dt className="text-[var(--muted-foreground)]">{t('ww.verifyDraft.coverage.omitted')}</dt><dd>{autoCoverage.omitted_segment_count}</dd></div>
            <div><dt className="text-[var(--muted-foreground)]">{t('ww.verifyDraft.coverage.truncated')}</dt><dd>{autoCoverage.truncated_segment_count}</dd></div>
            <div><dt className="text-[var(--muted-foreground)]">{t('ww.verifyDraft.coverage.excludedItems')}</dt><dd>{autoCoverage.items_excluded_by_segment_limit}</dd></div>
            <div><dt className="text-[var(--muted-foreground)]">{t('ww.verifyDraft.coverage.partialItems')}</dt><dd>{autoCoverage.items_partially_covered_by_segment_limit}</dd></div>
            <div><dt className="text-[var(--muted-foreground)]">{t('ww.verifyDraft.coverage.noSourceItems')}</dt><dd>{autoCoverage.items_without_source_segments}</dd></div>
            <div><dt className="text-[var(--muted-foreground)]">{t('ww.verifyDraft.coverage.limit')}</dt><dd>{autoCoverage.segment_limit}/{autoCoverage.segment_character_limit}</dd></div>
          </dl>
          {autoUsedWeb && <p className="mt-2 text-xs font-medium leading-5 text-[var(--destructive)]">{t('ww.verifyDraft.webCandidatesResultWarning')}</p>}
        </div>}
      </div>

      <fieldset className="space-y-2">
        <legend className="text-sm font-medium">{t('ww.verifyDraft.filterLegend')}</legend>
        <div className="flex flex-wrap gap-2">
          <button type="button" aria-pressed={filter === 'all'} onClick={() => setFilter('all')} className={`${secondaryClass} ${filter === 'all' ? 'border-[var(--primary)]' : ''}`}>{t('ww.verifyDraft.filter.all', { count: checklist.length })}</button>
          {verificationStates.map(state => <button key={state} type="button" aria-pressed={filter === state} onClick={() => setFilter(state)} className={`${secondaryClass} ${filter === state ? 'border-[var(--primary)]' : ''}`}>
            {verificationStateText(t, state)} · {stateCounts[state]}
          </button>)}
        </div>
      </fieldset>

      {checklist.length === 0 && <p role="status" className="text-sm text-[var(--muted-foreground)]">{t('ww.verifyDraft.emptyChecklist')}</p>}
      {verificationStates.map(state => {
        const items = groupedItems.get(state) ?? []
        if ((filter === 'all' || filter === state) && items.length === 0) return null
        if (filter !== 'all' && filter !== state) return null
        return <section key={state} aria-labelledby={`writing-verify-group-${state}`} className="space-y-3">
          <div>
            <h3 id={`writing-verify-group-${state}`} className="text-sm font-semibold">{verificationStateText(t, state)} · {items.length}</h3>
            <p className={detailTextClass}>{verificationStateDescription(t, state)}</p>
          </div>
          <div className="space-y-3">
            {items.map(item => {
              const editor = editorForItem(item)
              const externallyChanged = editor.dirty && editor.baseVersion !== projectVersion && editor.acknowledgedVersion !== projectVersion
              return <ChecklistItemCard
                key={item.id}
                t={t}
                item={item}
                sectionTitle={sectionTitle(item.owning_section_id)}
                editor={editor}
                expanded={expandedItems[item.id] ?? false}
                busy={busy}
                externallyChanged={externallyChanged}
                onToggle={() => setExpandedItems(previous => ({ ...previous, [item.id]: !(previous[item.id] ?? false) }))}
                onPatch={patch => patchItem(item, patch)}
                onReset={() => setItemEdits(previous => {
                  const next = { ...previous }
                  delete next[item.id]
                  return next
                })}
                onAcknowledge={() => setItemEdits(previous => previous[item.id] ? {
                  ...previous,
                  [item.id]: { ...previous[item.id], acknowledgedVersion: projectVersion },
                } : previous)}
                onSave={() => saveItem(item)}
                onAutoItem={() => runAutoVerify([item.id])}
              />
            })}
          </div>
        </section>
      })}
    </section>

    <section aria-labelledby="writing-draft-title" className={`${cardClass} space-y-4`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 id="writing-draft-title" className="text-base font-semibold">{t('ww.verifyDraft.draftTitle')}</h2>
          <p className="mt-1 text-sm leading-6 text-[var(--muted-foreground)]">{t('ww.verifyDraft.draftDescription')}</p>
        </div>
        <FileCheck2 size={20} aria-hidden className="text-[var(--muted-foreground)]" />
      </div>

      {draftableSections.length === 0 && <p role="status" className="text-sm text-[var(--muted-foreground)]">{t('ww.verifyDraft.noDraftableSections')}</p>}
      {draftableSections.length > 0 && <div className="space-y-3 rounded-xl border border-[var(--border)] p-3">
        <div className="flex flex-wrap gap-2">
          <button type="button" disabled={!canGenerate('all')} onClick={() => generateDrafts('all')} className={primaryClass}>
            {controller.busyKey === 'draft:generate' ? t('ww.verifyDraft.generating') : t('ww.verifyDraft.generateAll')}
          </button>
          <button type="button" disabled={!canGenerate('selected')} onClick={() => generateDrafts('selected')} className={secondaryClass}>
            {t('ww.verifyDraft.generateSelected', { count: validSelectedIds.length })}
          </button>
        </div>
        {(existingTargets('all').length > 0 || existingTargets('selected').length > 0) && <label className="flex min-h-11 items-start gap-2 text-sm leading-6">
          <input type="checkbox" checked={rewriteConfirmed} disabled={busy} onChange={event => setRewriteConfirmed(event.target.checked)} className="mt-1 size-4 accent-[var(--primary)]" />
          <span>{t('ww.verifyDraft.confirmRewrite')}</span>
        </label>}
        {(allDirtyTitles || selectedDirtyTitles) && <div role="alert" className="rounded-xl border border-[var(--destructive)]/55 p-3 text-sm leading-6">
          {allDirtyTitles && <p>{t('ww.verifyDraft.generateBlockedAll', { sections: allDirtyTitles })}</p>}
          {selectedDirtyTitles && <p>{t('ww.verifyDraft.generateBlockedSelected', { sections: selectedDirtyTitles })}</p>}
        </div>}
        <p className={detailTextClass}>{t('ww.verifyDraft.generationHint')}</p>
      </div>}

      <FootnoteReport t={t} analysis={effectiveFootnoteAnalysis} sectionTitle={sectionTitle} serverReport={serverFootnoteReport} />

      <div className="space-y-3">
        {draftableSections.map(section => {
          const editor = editorForSection(section)
          const externallyChanged = editor.dirty && editor.baseVersion !== projectVersion && editor.acknowledgedVersion !== projectVersion
          const validationIssues = validateSectionEditor(project, section, editor)
          const selected = validSelectedIds.includes(section.id)
          return <SectionDraftCard
            key={section.id}
            t={t}
            project={project}
            section={section}
            editor={editor}
            checklist={checklist}
            expanded={expandedSections[section.id] ?? false}
            selected={selected}
            busy={busy}
            externallyChanged={externallyChanged}
            validationIssues={validationIssues}
            onToggleExpanded={() => setExpandedSections(previous => ({ ...previous, [section.id]: !(previous[section.id] ?? false) }))}
            onToggleSelected={() => setSelectedSectionIds(previous => previous.includes(section.id) ? previous.filter(id => id !== section.id) : [...previous, section.id])}
            onPatch={updater => patchSection(section, updater)}
            onReset={() => setSectionEdits(previous => {
              const next = { ...previous }
              delete next[section.id]
              return next
            })}
            onAcknowledge={() => setSectionEdits(previous => previous[section.id] ? {
              ...previous,
              [section.id]: { ...previous[section.id], acknowledgedVersion: projectVersion },
            } : previous)}
            onSave={() => saveSection(section)}
          />
        })}
      </div>
    </section>

    <Gate2Panel
      t={t}
      controller={controller}
      project={project}
      blockers={gateBlockers}
      serverReasons={serverGateReasons}
      confirmed={gateConfirmed}
      setConfirmed={setGateConfirmed}
      unlockReason={unlockReason}
      setUnlockReason={setUnlockReason}
      unlockConfirmed={unlockConfirmed}
      setUnlockConfirmed={setUnlockConfirmed}
      onLock={lockGate}
      onUnlock={unlockGate}
    />

    {controller.conflict && <p role="alert" className="rounded-xl border border-[var(--destructive)]/55 p-3 text-sm text-[var(--destructive)]"><XCircle size={14} aria-hidden className="mr-1 inline" />{t('ww.verifyDraft.conflictNotice')}</p>}
  </div>
}

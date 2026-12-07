'use client'

import { useId, useRef, useState, type ChangeEvent, type KeyboardEvent, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import type {
  SchemaDigestOutlineItem,
  SchemaDisciplinePresetId,
  SchemaFormatSpecB,
  SchemaGateMissingReason,
  SchemaPatchWritingProjectConfigPayload,
  SchemaSampleClassification,
  SchemaStyleProfileA,
  SchemaSupplementaryMaterialInput,
  SchemaWritingDigest,
  SchemaWritingProject,
  SchemaWritingSample,
  SchemaWritingSourceRef,
} from '@/contracts/generated/api'
import { fieldClass, primaryClass, secondaryClass } from '@/features/learner-studio/shared'
import {
  deleteWritingSample,
  patchWritingProjectConfig,
  runWritingDigest,
  uploadWritingSample,
} from '../api'
import type { WritingWorkbenchController } from '../state'

const SAMPLE_ACCEPT = '.docx,.pdf,.md,.txt'
const MAX_SAMPLE_BYTES = 10 * 1024 * 1024
const SAMPLE_EXTENSIONS = new Set(['.docx', '.pdf', '.md', '.txt'])
const MAX_SUPPLEMENTARY_MATERIALS = 20

const PRESET_ORDER: readonly SchemaDisciplinePresetId[] = [
  'general_academic',
  'law_case_analysis',
  'social_business_report',
  'custom',
]

type Translate = (key: string, values?: Record<string, unknown>) => string

function localizedError(t: Translate, reason: string | undefined): string {
  switch (reason) {
    case 'stale_project_version': return t('ww.errors.staleProjectVersion')
    case 'gate1_locked': return t('ww.errors.gate1Locked')
    case 'gate1_already_locked': return t('ww.errors.gate1AlreadyLocked')
    case 'gate1_not_locked': return t('ww.errors.gate1NotLocked')
    case 'gate3_locked': return t('ww.errors.gate3Locked')
    case 'missing_digest': return t('ww.errors.missingDigest')
    case 'invalid_digest': return t('ww.errors.invalidDigest')
    case 'digest_generation_failed': return t('ww.errors.digestGenerationFailed')
    case 'digest_source_error': return t('ww.errors.digestSourceError')
    case 'source_material_not_found': return t('ww.errors.sourceMaterialMissing')
    case 'source_material_conflict': return t('ww.errors.sourceMaterialConflict')
    case 'unsupported_sample_extension': return t('ww.errors.unsupportedSampleExtension')
    case 'sample_too_large': return t('ww.errors.sampleTooLarge')
    case 'empty_sample': return t('ww.errors.emptySample')
    case 'sample_not_found': return t('ww.errors.sampleNotFound')
    case 'sample_derived_refresh_failed': return t('ww.errors.sampleRefreshFailed')
    case 'invalid_multipart_form': return t('ww.errors.invalidUpload')
    case 'invalid_original_filename': return t('ww.errors.invalidFilename')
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

function presetText(t: Translate, preset: SchemaDisciplinePresetId): string {
  switch (preset) {
    case 'general_academic': return t('ww.presets.general_academic')
    case 'law_case_analysis': return t('ww.presets.law_case_analysis')
    case 'social_business_report': return t('ww.presets.social_business_report')
    case 'custom': return t('ww.presets.custom')
    default: return t('ww.presets.unknown')
  }
}

function sourceKindText(t: Translate, kind: SchemaWritingSourceRef['kind']): string {
  switch (kind) {
    case 'course_material': return t('ww.digest.config.sourceKind.course_material')
    case 'web_link': return t('ww.digest.config.sourceKind.web_link')
    default: return t('ww.digest.config.sourceKind.unknown')
  }
}

type ConfigPatchInput = Partial<Pick<
  SchemaPatchWritingProjectConfigPayload,
  'assignment_prompt' | 'discipline_preset' | 'target_pages' | 'selected_sources'
>>

type SourceDraft = {
  key: string
  source: SchemaWritingSourceRef
  included: boolean
}

type ConfigEditState = {
  taskId: string
  assignmentPrompt?: string
  disciplinePreset?: SchemaDisciplinePresetId
  targetPages?: string
  sourceSignature?: string
  sourceDrafts?: SourceDraft[]
}

type ConfigEditPatch = Partial<Omit<ConfigEditState, 'taskId'>>

type SupplementaryRow = {
  id: string
  label: string
  text: string
}

type SampleClientError = 'extension' | 'empty' | 'size'

function gate1(project: SchemaWritingProject | null) {
  return project?.gates?.gate1
}

function sourceKey(source: SchemaWritingSourceRef): string {
  return JSON.stringify([
    source.library_id,
    source.kind,
    source.source_key,
    source.course_id ?? '',
    source.version ?? '',
  ])
}

function normalizedSource(source: SchemaWritingSourceRef): SchemaWritingSourceRef {
  return {
    kind: source.kind,
    library_id: source.library_id,
    source_key: source.source_key,
    label: source.label,
    ...(source.course_id != null ? { course_id: source.course_id } : {}),
    ...(source.version != null ? { version: source.version } : {}),
  }
}

function sourcesSignature(sources: readonly SchemaWritingSourceRef[]): string {
  return sources.map(sourceKey).join('\n')
}

function sameSourceList(
  left: readonly SchemaWritingSourceRef[],
  right: readonly SchemaWritingSourceRef[],
): boolean {
  return left.length === right.length && left.every((source, index) => {
    const other = right[index]
    return other !== undefined && sourceKey(source) === sourceKey(other)
  })
}

function fileExtension(filename: string): string {
  const index = filename.lastIndexOf('.')
  return index < 0 ? '' : filename.slice(index).toLowerCase()
}

function validateSampleFile(file: File): SampleClientError | null {
  if (!SAMPLE_EXTENSIONS.has(fileExtension(file.name))) return 'extension'
  if (file.size === 0) return 'empty'
  if (file.size > MAX_SAMPLE_BYTES) return 'size'
  return null
}

function sampleSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`
  return `${Math.max(1, Math.ceil(bytes / 1024))} KiB`
}

function formatWhen(value: string, language: string, fallback: string): string {
  const time = new Date(value).getTime()
  if (!Number.isFinite(time)) return fallback
  return new Date(value).toLocaleString(language)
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
  return <ul className="list-disc space-y-1 pl-5 text-sm leading-6 text-[var(--foreground)]">
    {reasons.map((reason, index) => <li key={`${reason.code}:${reason.field}:${index}`}>
      {reason.message}
    </li>)}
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

function outlineRows(items: readonly SchemaDigestOutlineItem[]): Array<{
  item: SchemaDigestOutlineItem
  depth: number
}> {
  const sorted = [...items].sort((left, right) => left.position - right.position || left.id.localeCompare(right.id))
  const ids = new Set(sorted.map(item => item.id))
  const children = new Map<string, SchemaDigestOutlineItem[]>()
  const roots: SchemaDigestOutlineItem[] = []
  for (const item of sorted) {
    if (item.parent_id && ids.has(item.parent_id)) {
      const rows = children.get(item.parent_id) ?? []
      rows.push(item)
      children.set(item.parent_id, rows)
    } else {
      roots.push(item)
    }
  }

  const rows: Array<{ item: SchemaDigestOutlineItem; depth: number }> = []
  const visiting = new Set<string>()
  const emitted = new Set<string>()
  const visit = (item: SchemaDigestOutlineItem, depth: number) => {
    if (visiting.has(item.id) || emitted.has(item.id)) return
    visiting.add(item.id)
    emitted.add(item.id)
    rows.push({ item, depth })
    for (const child of children.get(item.id) ?? []) visit(child, depth + 1)
    visiting.delete(item.id)
  }
  for (const item of roots) visit(item, 0)
  for (const item of sorted) {
    if (!emitted.has(item.id)) visit(item, 0)
  }
  return rows
}

function OutlineList({ items, emptyText }: {
  items: readonly SchemaDigestOutlineItem[]
  emptyText: string
}) {
  const { t } = useTranslation()
  if (items.length === 0) {
    return <p className="text-sm leading-6 text-[var(--muted-foreground)]">{emptyText}</p>
  }
  const depthClasses = ['ml-0', 'ml-4', 'ml-8', 'ml-12', 'ml-16', 'ml-20']
  return <ol className="space-y-2">
    {outlineRows(items).map(({ item, depth }) => <li key={item.id}
      className={`${depthClasses[Math.min(depth, depthClasses.length - 1)]} rounded-xl border border-[var(--border)] p-3`}>
      <p className="text-sm font-medium leading-6 [overflow-wrap:anywhere]">{item.title}</p>
      {item.summary && <p className="mt-1 text-sm leading-6 text-[var(--muted-foreground)] [overflow-wrap:anywhere]">{item.summary}</p>}
      {item.source_ids && item.source_ids.length > 0 && <p className="mt-1 text-xs leading-5 text-[var(--muted-foreground)]">
        {t('ww.digest.result.outlineSources', { count: item.source_ids.length })}
      </p>}
    </li>)}
  </ol>
}

function StyleProfileView({ profile }: { profile: SchemaStyleProfileA | null | undefined }) {
  const { t } = useTranslation()
  if (!profile) {
    return <p className="text-sm leading-6 text-[var(--muted-foreground)]">{t('ww.digest.result.noStyleProfile')}</p>
  }
  const stats = profile.sentence_length
  const statRows = [
    { label: t('ww.digest.result.sentenceCount'), value: stats.sample_count },
    { label: t('ww.digest.result.sentenceMin'), value: stats.minimum },
    { label: t('ww.digest.result.sentenceMax'), value: stats.maximum },
    { label: t('ww.digest.result.sentenceMean'), value: stats.mean },
    { label: t('ww.digest.result.sentenceMedian'), value: stats.median },
  ]
  return <div className="space-y-4">
    <dl className="grid grid-cols-2 gap-3 sm:grid-cols-5">
      {statRows.map(({ label, value }) => <div key={label} className="rounded-xl bg-[var(--muted)]/30 p-3">
        <dt className="text-xs text-[var(--muted-foreground)]">{label}</dt>
        <dd className="mt-1 text-sm font-medium">{typeof value === 'number' && !Number.isInteger(value) ? value.toFixed(1) : value}</dd>
      </div>)}
    </dl>
    <div className="grid gap-4 lg:grid-cols-2">
      <div>
        <h3 className="text-sm font-medium">{t('ww.digest.result.paragraphOpenings')}</h3>
        {profile.paragraph_opening_traits?.length ? <ul className="mt-2 list-disc space-y-1 pl-5 text-sm leading-6">
          {profile.paragraph_opening_traits.map(trait => <li key={trait}>{trait}</li>)}
        </ul> : <p className="mt-2 text-sm text-[var(--muted-foreground)]">{t('ww.digest.result.notSpecified')}</p>}
      </div>
      <div>
        <h3 className="text-sm font-medium">{t('ww.digest.result.connectiveHabits')}</h3>
        {profile.connective_habits?.length ? <ul className="mt-2 list-disc space-y-1 pl-5 text-sm leading-6">
          {profile.connective_habits.map(habit => <li key={habit}>{habit}</li>)}
        </ul> : <p className="mt-2 text-sm text-[var(--muted-foreground)]">{t('ww.digest.result.notSpecified')}</p>}
      </div>
    </div>
    {profile.evidence_excerpts && profile.evidence_excerpts.length > 0 && <div>
      <h3 className="text-sm font-medium">{t('ww.digest.result.styleEvidence')}</h3>
      <ul className="mt-2 space-y-2">
        {profile.evidence_excerpts.map((evidence, index) => <li key={`${evidence.sample_id}:${index}`}
          className="rounded-xl border border-[var(--border)] p-3 text-sm leading-6">
          <blockquote className="whitespace-pre-wrap [overflow-wrap:anywhere]">{evidence.excerpt}</blockquote>
          {evidence.note && <p className="mt-1 text-xs text-[var(--muted-foreground)]">{evidence.note}</p>}
        </li>)}
      </ul>
    </div>}
  </div>
}

function FormatSpecView({ spec }: { spec: SchemaFormatSpecB }) {
  const { t } = useTranslation()
  const notSpecified = t('ww.digest.result.notSpecified')
  const marginText = spec.margins
    ? t('ww.digest.result.marginsValue', {
      top: spec.margins.top_mm,
      bottom: spec.margins.bottom_mm,
      left: spec.margins.left_mm,
      right: spec.margins.right_mm,
    })
    : notSpecified
  return <div className="space-y-4">
    <dl className="grid gap-3 sm:grid-cols-2">
      <div className="rounded-xl bg-[var(--muted)]/30 p-3">
        <dt className="text-xs text-[var(--muted-foreground)]">{t('ww.digest.result.bodyFonts')}</dt>
        <dd className="mt-1 text-sm font-medium [overflow-wrap:anywhere]">
          {(spec.body_chinese_font_family ?? notSpecified) + ' / ' + (spec.body_western_font_family ?? notSpecified)}
        </dd>
      </div>
      <div className="rounded-xl bg-[var(--muted)]/30 p-3">
        <dt className="text-xs text-[var(--muted-foreground)]">{t('ww.digest.result.bodyMetrics')}</dt>
        <dd className="mt-1 text-sm font-medium">
          {t('ww.digest.result.bodyMetricsValue', {
            size: spec.body_font_size_pt ?? notSpecified,
            spacing: spec.body_fixed_line_spacing_pt ?? notSpecified,
          })}
        </dd>
      </div>
      <div className="rounded-xl bg-[var(--muted)]/30 p-3">
        <dt className="text-xs text-[var(--muted-foreground)]">{t('ww.digest.result.margins')}</dt>
        <dd className="mt-1 text-sm font-medium">{marginText}</dd>
      </div>
      <div className="rounded-xl bg-[var(--muted)]/30 p-3">
        <dt className="text-xs text-[var(--muted-foreground)]">{t('ww.digest.result.footnoteConvention')}</dt>
        <dd className="mt-1 text-sm font-medium [overflow-wrap:anywhere]">{spec.footnote_convention || notSpecified}</dd>
      </div>
    </dl>
    <div>
      <h3 className="text-sm font-medium">{t('ww.digest.result.headingStyles')}</h3>
      {spec.heading_styles?.length ? <ul className="mt-2 space-y-2">
        {spec.heading_styles.map((heading, index) => <li key={`${heading.level}:${heading.style_name}:${index}`}
          className="rounded-xl border border-[var(--border)] p-3 text-sm leading-6">
          <p className="font-medium">{t('ww.digest.result.headingItem', {
            level: heading.level,
            style: heading.style_name,
          })}</p>
          <p className="mt-1 text-xs leading-5 text-[var(--muted-foreground)]">
            {t('ww.digest.result.headingMetrics', {
              font: heading.chinese_font_family ?? heading.western_font_family ?? notSpecified,
              size: heading.font_size_pt ?? notSpecified,
              spacing: heading.fixed_line_spacing_pt ?? notSpecified,
            })}
          </p>
        </li>)}
      </ul> : <p className="mt-2 text-sm text-[var(--muted-foreground)]">{notSpecified}</p>}
    </div>
  </div>
}

function DigestResults({ digest }: { digest: SchemaWritingDigest }) {
  const { t } = useTranslation()
  const tabs = [
    ['logic', t('ww.digest.tabs.logic')],
    ['knowledge', t('ww.digest.tabs.knowledge')],
    ['mapping', t('ww.digest.tabs.mapping')],
    ['style', t('ww.digest.tabs.style')],
    ['format', t('ww.digest.tabs.format')],
    ['warnings', t('ww.digest.tabs.warnings', { count: digest.warnings?.length ?? 0 })],
  ] as const
  type TabId = typeof tabs[number][0]
  const [activeTab, setActiveTab] = useState<TabId>('logic')
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([])
  const baseId = useId()

  function moveTab(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const delta = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
    if (!delta) return
    event.preventDefault()
    const next = (index + delta + tabs.length) % tabs.length
    setActiveTab(tabs[next][0])
    tabRefs.current[next]?.focus()
  }

  return <section aria-labelledby="writing-digest-results-title" className="min-w-0 space-y-4 rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div>
        <h2 id="writing-digest-results-title" className="text-base font-semibold">{t('ww.digest.result.title')}</h2>
        <p className="mt-1 text-xs leading-5 text-[var(--muted-foreground)]">
          {t('ww.digest.result.sourceCount', { count: digest.source_manifest.length })}
        </p>
      </div>
    </div>
    <div role="tablist" aria-label={t('ww.digest.result.tabsLabel')}
      className="flex gap-2 overflow-x-auto pb-1">
      {tabs.map(([id, label], index) => <button key={id} ref={element => { tabRefs.current[index] = element }}
        type="button" role="tab" id={`${baseId}-tab-${id}`} aria-selected={activeTab === id}
        aria-controls={`${baseId}-panel`} tabIndex={activeTab === id ? 0 : -1}
        onClick={() => setActiveTab(id)} onKeyDown={event => moveTab(event, index)}
        className={`${activeTab === id ? primaryClass : secondaryClass} min-h-10 shrink-0 px-3 py-1.5 text-xs`}>
        {label}
      </button>)}
    </div>
    <div role="tabpanel" id={`${baseId}-panel`} aria-labelledby={`${baseId}-tab-${activeTab}`} className="min-w-0">
      {activeTab === 'logic' && <OutlineList items={digest.logic_outline ?? []} emptyText={t('ww.digest.result.emptyOutline')} />}
      {activeTab === 'knowledge' && <OutlineList items={digest.knowledge_outline ?? []} emptyText={t('ww.digest.result.emptyOutline')} />}
      {activeTab === 'mapping' && (digest.prompt_mapping?.length ? <ul className="space-y-3">
        {digest.prompt_mapping.map((mapping, index) => <li key={`${mapping.prompt_excerpt}:${index}`}
          className="rounded-xl border border-[var(--border)] p-3">
          <p className="text-sm font-medium leading-6 [overflow-wrap:anywhere]">{mapping.requirement}</p>
          <blockquote className="mt-2 border-l-2 border-[var(--border)] pl-3 text-sm leading-6 text-[var(--muted-foreground)] whitespace-pre-wrap [overflow-wrap:anywhere]">
            {mapping.prompt_excerpt}
          </blockquote>
          <p className="mt-2 text-xs leading-5 text-[var(--muted-foreground)]">
            {t('ww.digest.result.mappingLinks', {
              sources: mapping.source_ids?.length ?? 0,
              outlines: mapping.outline_item_ids?.length ?? 0,
            })}
          </p>
        </li>)}
      </ul> : <p className="text-sm leading-6 text-[var(--muted-foreground)]">{t('ww.digest.result.emptyMapping')}</p>)}
      {activeTab === 'style' && <StyleProfileView profile={digest.style_profile_a} />}
      {activeTab === 'format' && <FormatSpecView spec={digest.format_spec_b} />}
      {activeTab === 'warnings' && (digest.warnings?.length ? <ul className="list-disc space-y-2 pl-5 text-sm leading-6">
        {digest.warnings.map(warning => <li key={warning}>{warning}</li>)}
      </ul> : <p className="text-sm leading-6 text-[var(--muted-foreground)]">{t('ww.digest.result.noWarnings')}</p>)}
    </div>
  </section>
}

export function DigestPhase({ controller }: { controller: WritingWorkbenchController }) {
  const { t, i18n } = useTranslation()
  const project = controller.project
  const [configEdits, setConfigEdits] = useState<ConfigEditState | null>(null)
  const [configError, setConfigError] = useState<'prompt' | 'pages' | null>(null)
  const [sampleErrors, setSampleErrors] = useState<Partial<Record<SchemaSampleClassification, SampleClientError>>>({})
  const [pendingDelete, setPendingDelete] = useState<SchemaWritingSample | null>(null)
  const nextSupplementaryId = useRef(1)
  const [supplementaryRows, setSupplementaryRows] = useState<SupplementaryRow[]>([
    { id: 'supplementary-0', label: '', text: '' },
  ])
  const promptId = useId()
  const presetId = useId()
  const pagesId = useId()
  const sampleInputBaseId = useId()

  const selectedSources = project?.selected_sources ?? []
  const activeConfigEdits = configEdits?.taskId === controller.taskId ? configEdits : null
  const assignmentPrompt = activeConfigEdits?.assignmentPrompt ?? project?.assignment_prompt ?? ''
  const disciplinePreset = activeConfigEdits?.disciplinePreset ?? project?.discipline_preset ?? 'general_academic'
  const targetPages = activeConfigEdits?.targetPages ?? String(project?.target_pages ?? 10)
  const baseSourceDrafts = selectedSources.map(source => ({
    key: sourceKey(source),
    source: normalizedSource(source),
    included: true,
  }))
  const currentSourceSignature = sourcesSignature(selectedSources)
  const sourceDrafts = activeConfigEdits?.sourceSignature === currentSourceSignature
    ? activeConfigEdits.sourceDrafts ?? baseSourceDrafts
    : baseSourceDrafts
  const includedSources = sourceDrafts.filter(row => row.included).map(row => row.source)
  const targetPageNumber = Number(targetPages)
  const targetPagesValid = Number.isInteger(targetPageNumber) && targetPageNumber >= 1 && targetPageNumber <= 200
  const configDirty = project !== null && (
    assignmentPrompt !== project.assignment_prompt
    || disciplinePreset !== project.discipline_preset
    || targetPageNumber !== project.target_pages
    || !sameSourceList(includedSources, selectedSources)
  )
  if (!project) {
    return <section aria-busy={controller.loading} className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
      <p role="status" className="text-sm text-[var(--muted-foreground)]">
        {controller.loading ? t('ww.digest.loading') : t('ww.digest.unavailable')}
      </p>
    </section>
  }

  const gate = gate1(project)
  const gateLocked = gate?.state === 'locked'
  const busy = controller.busyKey !== null
  const digestRunning = controller.busyKey === 'digest:run'
  const uploadBusy = (classification: SchemaSampleClassification) => controller.busyKey === `sample:upload:${classification}`
  const deleteBusy = pendingDelete !== null && controller.busyKey === `sample:delete:${pendingDelete.id}`
  const errorText = controller.error ? localizedError(t, controller.error.reason) : null

  function updateConfigEdits(patch: ConfigEditPatch) {
    setConfigEdits(current => ({
      taskId: controller.taskId,
      ...(current?.taskId === controller.taskId ? current : {}),
      ...patch,
    }))
  }

  function patchConfig() {
    if (!project || busy || gateLocked || !configDirty) return
    if (!assignmentPrompt.trim()) {
      setConfigError('prompt')
      return
    }
    if (!targetPagesValid) {
      setConfigError('pages')
      return
    }
    setConfigError(null)
    const input: ConfigPatchInput = {
      ...(assignmentPrompt !== project.assignment_prompt ? { assignment_prompt: assignmentPrompt } : {}),
      ...(disciplinePreset !== project.discipline_preset ? { discipline_preset: disciplinePreset } : {}),
      ...(targetPageNumber !== project.target_pages ? { target_pages: targetPageNumber } : {}),
      ...(!sameSourceList(includedSources, selectedSources)
        ? { selected_sources: includedSources.map(normalizedSource) }
        : {}),
    }
    void controller.mutate('digest:config', expectedUpdatedAt => (
      patchWritingProjectConfig(controller.taskId, input, expectedUpdatedAt)
    )).then(result => {
      if (result) setConfigEdits(null)
    })
  }

  function resetConfig() {
    setConfigEdits(null)
    setConfigError(null)
  }

  function uploadSample(classification: SchemaSampleClassification, event: ChangeEvent<HTMLInputElement>) {
    const input = event.currentTarget
    const file = input.files?.[0]
    if (!file) return
    const clientError = validateSampleFile(file)
    if (clientError) {
      setSampleErrors(current => ({ ...current, [classification]: clientError }))
      input.value = ''
      return
    }
    setSampleErrors(current => ({ ...current, [classification]: undefined }))
    void controller.mutate(`sample:upload:${classification}`, expectedUpdatedAt => (
      uploadWritingSample(controller.taskId, { classification, file }, expectedUpdatedAt)
    )).finally(() => { input.value = '' })
  }

  function confirmDeleteSample() {
    if (!pendingDelete || busy) return
    const sample = pendingDelete
    void controller.mutate(`sample:delete:${sample.id}`, expectedUpdatedAt => (
      deleteWritingSample(controller.taskId, sample.id, expectedUpdatedAt)
    )).then(result => {
      if (result) setPendingDelete(null)
    })
  }

  function updateSupplementary(id: string, patch: Partial<Omit<SupplementaryRow, 'id'>>) {
    setSupplementaryRows(rows => rows.map(row => row.id === id ? { ...row, ...patch } : row))
  }

  function addSupplementaryRow() {
    if (supplementaryRows.length >= MAX_SUPPLEMENTARY_MATERIALS) return
    const id = `supplementary-${nextSupplementaryId.current}`
    nextSupplementaryId.current += 1
    setSupplementaryRows(rows => [...rows, { id, label: '', text: '' }])
  }

  function removeSupplementaryRow(id: string) {
    setSupplementaryRows(rows => rows.length === 1 ? rows : rows.filter(row => row.id !== id))
  }

  const supplementaryPayload: SchemaSupplementaryMaterialInput[] = supplementaryRows.flatMap(row => {
    const label = row.label.trim()
    const text = row.text.trim()
    return label && text ? [{ label, text }] : []
  })
  const supplementaryInvalid = supplementaryRows.some(row => {
    const hasLabel = row.label.trim().length > 0
    const hasText = row.text.trim().length > 0
    return hasLabel !== hasText
  })
  const classASamples = (project.samples ?? []).filter(sample => sample.classification === 'class_a_handwritten')
  const classBSamples = (project.samples ?? []).filter(sample => sample.classification === 'class_b_format_ref')
  const missingClassA = classASamples.length === 0
  const canRunDigest = !busy && !gateLocked && !configDirty && !supplementaryInvalid && project.assignment_prompt.trim().length > 0

  function runDigest() {
    if (!canRunDigest) return
    void controller.mutate('digest:run', expectedUpdatedAt => (
      runWritingDigest(controller.taskId, { supplementary_materials: supplementaryPayload }, expectedUpdatedAt)
    ))
  }

  function renderSampleSlot(classification: SchemaSampleClassification, samples: SchemaWritingSample[]) {
    const isClassA = classification === 'class_a_handwritten'
    const error = sampleErrors[classification]
    const inputId = `${sampleInputBaseId}-${classification}`
    const helpId = `${inputId}-help`
    const errorId = `${inputId}-error`
    return <div className="space-y-3 rounded-xl border border-[var(--border)] p-3">
      <div>
        <h3 className="text-sm font-medium">{isClassA ? t('ww.digest.samples.classATitle') : t('ww.digest.samples.classBTitle')}</h3>
        <p className="mt-1 text-xs leading-5 text-[var(--muted-foreground)]">{isClassA ? t('ww.digest.samples.classADescription') : t('ww.digest.samples.classBDescription')}</p>
      </div>
      {samples.length === 0 ? <p className="text-sm leading-6 text-[var(--muted-foreground)]">{t('ww.digest.samples.empty')}</p> :
        <ul className="space-y-2">
          {samples.map(sample => <li key={sample.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-[var(--muted)]/30 p-3">
            <div className="min-w-0">
              <p className="text-sm font-medium [overflow-wrap:anywhere]">{sample.original_filename}</p>
              <p className="mt-0.5 text-xs leading-5 text-[var(--muted-foreground)]">
                {t('ww.digest.samples.meta', {
                  size: sampleSize(sample.size_bytes),
                  when: formatWhen(sample.uploaded_at, i18n.language, t('ww.digest.samples.timeUnknown')),
                })}
              </p>
            </div>
            <button type="button" disabled={busy || gateLocked} onClick={() => setPendingDelete(sample)}
              className={`${secondaryClass} min-h-10 px-3 py-1.5 text-xs`}>
              {t('ww.digest.samples.delete')}
            </button>
          </li>)}
        </ul>}
      <div className="space-y-1.5">
        <label htmlFor={inputId} className="text-xs font-medium">{t('ww.digest.samples.uploadLabel')}</label>
        <input id={inputId} type="file" accept={SAMPLE_ACCEPT} multiple={false}
          disabled={busy || gateLocked} onChange={event => uploadSample(classification, event)}
          aria-describedby={error ? errorId : helpId}
          className="block w-full text-sm text-[var(--foreground)] file:mr-3 file:min-h-11 file:rounded-xl file:border file:border-[var(--border)] file:bg-[var(--background)] file:px-3 file:text-sm file:text-[var(--foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] disabled:opacity-50" />
        <p id={helpId} className="text-xs leading-5 text-[var(--muted-foreground)]">{t('ww.digest.samples.constraints')}</p>
        {error && <p id={errorId} role="alert" className="text-xs leading-5 text-[var(--destructive)]">
          {error === 'extension'
            ? t('ww.digest.samples.rejectExtension')
            : error === 'size'
              ? t('ww.digest.samples.rejectSize')
              : t('ww.digest.samples.rejectEmpty')}
        </p>}
        {uploadBusy(classification) && <p role="status" className="text-xs leading-5 text-[var(--muted-foreground)]">
          {t('ww.digest.samples.uploading')}
        </p>}
      </div>
    </div>
  }

  return <section aria-labelledby="writing-digest-title" aria-busy={busy}
    className="min-w-0 space-y-5">
    <header className="space-y-2">
      <h1 id="writing-digest-title" className="text-xl font-semibold">{t('ww.digest.title')}</h1>
      <p className="max-w-3xl text-sm leading-6 text-[var(--muted-foreground)]">{t('ww.digest.lead')}</p>
    </header>

    {errorText && <div role="alert" className="rounded-xl border border-[var(--border)] bg-[var(--card)] px-4 py-3 text-sm leading-6 text-[var(--destructive)]">
      {errorText}
    </div>}
    <DownstreamNotice project={project} />
    {gateLocked && <div role="status" className="rounded-xl border border-[var(--border)] bg-[var(--muted)]/35 px-4 py-3 text-sm leading-6">
      {t('ww.digest.lockedNotice')}
    </div>}

    <div className="grid min-w-0 gap-4 xl:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
      <Panel title={t('ww.digest.config.title')} actions={<div className="flex flex-wrap gap-2">
        {configDirty && <button type="button" onClick={resetConfig} disabled={busy}
          className={`${secondaryClass} min-h-10 px-3 py-1.5 text-xs`}>
          {t('ww.digest.config.reset')}
        </button>}
        <button type="button" onClick={patchConfig} disabled={busy || gateLocked || !configDirty}
          className={`${primaryClass} min-h-10 px-3 py-1.5 text-xs`}>
          {t('ww.digest.config.save')}
        </button>
      </div>}>
        <div className="space-y-4">
          <div className="space-y-1.5">
            <label htmlFor={promptId} className="text-sm font-medium">{t('ww.digest.config.promptLabel')}</label>
            <textarea id={promptId} value={assignmentPrompt} rows={5} maxLength={20000}
              disabled={gateLocked}
              onChange={event => { updateConfigEdits({ assignmentPrompt: event.target.value }); setConfigError(null) }}
              aria-invalid={configError === 'prompt'}
              className={`${fieldClass} min-h-28 resize-y text-[13px] leading-6`} />
            {configError === 'prompt' && <p role="alert" className="text-xs leading-5 text-[var(--destructive)]">{t('ww.digest.config.promptRequired')}</p>}
          </div>
          <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_8rem]">
            <div className="space-y-1.5">
              <label htmlFor={presetId} className="text-sm font-medium">{t('ww.digest.config.presetLabel')}</label>
              <select id={presetId} value={disciplinePreset} disabled={gateLocked}
                onChange={event => updateConfigEdits({ disciplinePreset: event.target.value as SchemaDisciplinePresetId })}
                className={fieldClass}>
                {PRESET_ORDER.map(preset => <option key={preset} value={preset}>{presetText(t, preset)}</option>)}
              </select>
            </div>
            <div className="space-y-1.5">
              <label htmlFor={pagesId} className="text-sm font-medium">{t('ww.digest.config.targetPages')}</label>
              <input id={pagesId} type="number" inputMode="numeric" min={1} max={200} step={1}
                value={targetPages} disabled={gateLocked}
                onChange={event => { updateConfigEdits({ targetPages: event.target.value }); setConfigError(null) }}
                aria-invalid={configError === 'pages' || !targetPagesValid}
                className={fieldClass} />
              {configError === 'pages' && <p role="alert" className="text-xs leading-5 text-[var(--destructive)]">{t('ww.digest.config.pagesInvalid')}</p>}
            </div>
          </div>
          <div className="space-y-2">
            <div>
              <h3 className="text-sm font-medium">{t('ww.digest.config.sourcesTitle')}</h3>
              <p className="mt-1 text-xs leading-5 text-[var(--muted-foreground)]">{t('ww.digest.config.sourcesHelp')}</p>
            </div>
            {sourceDrafts.length === 0 ? <p className="rounded-xl bg-[var(--muted)]/30 px-3 py-2 text-sm leading-6 text-[var(--muted-foreground)]">
              {t('ww.digest.config.noSources')}
            </p> : <ul className="space-y-2">
              {sourceDrafts.map(row => <li key={row.key} className="rounded-xl border border-[var(--border)] p-3">
                <label className="flex min-h-11 items-start gap-2.5 text-sm leading-6">
                  <input type="checkbox" className="mt-1.5" checked={row.included} disabled={gateLocked}
                    onChange={event => updateConfigEdits({
                      sourceSignature: currentSourceSignature,
                      sourceDrafts: sourceDrafts.map(item => item.key === row.key
                        ? { ...item, included: event.target.checked }
                        : item),
                    })} />
                  <span className="min-w-0">
                    <span className="block font-medium [overflow-wrap:anywhere]">{row.source.label || row.source.source_key}</span>
                    <span className="mt-0.5 block text-xs leading-5 text-[var(--muted-foreground)] [overflow-wrap:anywhere]">
                      {sourceKindText(t, row.source.kind)}
                    </span>
                  </span>
                </label>
              </li>)}
            </ul>}
            {configDirty && project.digest && <p role="status" className="text-xs leading-5 text-[var(--muted-foreground)]">
              {t('ww.digest.config.changeInvalidatesDigest')}
            </p>}
          </div>
        </div>
      </Panel>

      <div className="min-w-0 space-y-4">
        <Panel title={t('ww.digest.samples.title')}>
          <div className="space-y-4">
            {renderSampleSlot('class_a_handwritten', classASamples)}
            {renderSampleSlot('class_b_format_ref', classBSamples)}
          </div>
        </Panel>
      </div>
    </div>

    <Panel title={t('ww.digest.run.title')} actions={<button type="button"
      onClick={runDigest} disabled={!canRunDigest} className={primaryClass}>
      {digestRunning ? t('ww.digest.run.running') : t('ww.digest.run.action')}
    </button>}>
      <div className="space-y-4">
        <p className="text-sm leading-6 text-[var(--muted-foreground)]">{t('ww.digest.run.description')}</p>
        {missingClassA && <p role="status" className="rounded-xl bg-[var(--muted)]/35 px-3 py-2 text-sm leading-6">
          {t('ww.digest.run.missingClassAHint')}
        </p>}
        {configDirty && <p role="status" className="text-sm leading-6 text-[var(--muted-foreground)]">
          {t('ww.digest.run.saveConfigFirst')}
        </p>}
        <div className="space-y-3">
          {supplementaryRows.map((row, index) => <div key={row.id} className="rounded-xl border border-[var(--border)] p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label htmlFor={`${row.id}-label`} className="text-xs font-medium">
                {t('ww.digest.run.materialLabel', { number: index + 1 })}
              </label>
              {supplementaryRows.length > 1 && <button type="button" onClick={() => removeSupplementaryRow(row.id)}
                disabled={busy} className="min-h-11 px-2 text-xs underline underline-offset-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]">
                {t('ww.digest.run.removeMaterial')}
              </button>}
            </div>
            <input id={`${row.id}-label`} value={row.label} maxLength={240}
              onChange={event => updateSupplementary(row.id, { label: event.target.value })}
              placeholder={t('ww.digest.run.materialLabelPlaceholder')}
              className={`${fieldClass} mt-1.5`} />
            <label htmlFor={`${row.id}-text`} className="mt-3 block text-xs font-medium">
              {t('ww.digest.run.materialText')}
            </label>
            <textarea id={`${row.id}-text`} value={row.text} rows={4} maxLength={20000}
              onChange={event => updateSupplementary(row.id, { text: event.target.value })}
              placeholder={t('ww.digest.run.materialTextPlaceholder')}
              className={`${fieldClass} mt-1.5 min-h-24 resize-y text-[13px] leading-6`} />
          </div>)}
        </div>
        {supplementaryInvalid && <p role="alert" className="text-sm leading-6 text-[var(--destructive)]">
          {t('ww.digest.run.materialIncomplete')}
        </p>}
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" onClick={addSupplementaryRow}
            disabled={busy || supplementaryRows.length >= MAX_SUPPLEMENTARY_MATERIALS}
            className={secondaryClass}>
            {t('ww.digest.run.addMaterial')}
          </button>
          <p className="text-xs leading-5 text-[var(--muted-foreground)]">
            {t('ww.digest.run.materialCount', {
              count: supplementaryPayload.length,
              max: MAX_SUPPLEMENTARY_MATERIALS,
            })}
          </p>
        </div>
      </div>
    </Panel>

    {project.digest ? <DigestResults digest={project.digest} /> : <section className="rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-5">
      <h2 className="text-base font-semibold">{t('ww.digest.result.title')}</h2>
      <p className="mt-2 text-sm leading-6 text-[var(--muted-foreground)]">{t('ww.digest.result.empty')}</p>
    </section>}

    <ConfirmDialog open={pendingDelete !== null}
      title={t('ww.digest.samples.deleteTitle')}
      confirmLabel={t('ww.digest.samples.deleteConfirm')}
      cancelLabel={t('ww.actions.cancel')}
      busyLabel={t('ww.digest.samples.deleting')}
      tone="danger" busy={deleteBusy}
      onCancel={() => { if (!deleteBusy) setPendingDelete(null) }}
      onConfirm={confirmDeleteSample}>
      {pendingDelete && <span className="[overflow-wrap:anywhere]">
        {t('ww.digest.samples.deleteBody', { name: pendingDelete.original_filename })}
      </span>}
    </ConfirmDialog>
  </section>
}

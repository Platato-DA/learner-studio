'use client'

import { ArrowUpRight } from 'lucide-react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useEffect, useId, useMemo, useRef, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useAppShell } from '@/context/AppShellContext'
import type {
  SchemaCreateFromLibraryPayload,
  SchemaCreateFromLibraryResponse,
  SchemaDisciplinePresetId,
  SchemaGateState,
  SchemaListLibraryProjectsResponse,
  SchemaWritingPhase,
  SchemaWritingProjectSummary,
  SchemaWritingSourceRef,
} from '@/contracts/generated/api'
import { createWritingProjectFromLibrary, listLibraryWritingProjects } from '@/features/writing-workbench/api'
import { fieldClass, primaryClass, secondaryClass } from '@/features/learner-studio/shared'
import { refreshTaskBoard } from '@/lib/task-board-store'
import { navigateTask, scopedUrl } from '@/lib/workspace-scope'
import type { LibrarySource } from './api'
import { outputDate } from './output-api'

type Translate = (key: string, values?: Record<string, unknown>) => string

function phaseText(t: Translate, phase: SchemaWritingPhase): string {
  switch (phase) {
    case 'phase_01_digest': return t('writingEntry.phase.phase_01_digest')
    case 'phase_2_blueprint': return t('writingEntry.phase.phase_2_blueprint')
    case 'phase_34_verify_draft': return t('writingEntry.phase.phase_34_verify_draft')
    case 'phase_5_polish': return t('writingEntry.phase.phase_5_polish')
    case 'phase_6_layout': return t('writingEntry.phase.phase_6_layout')
    case 'phase_65_revision': return t('writingEntry.phase.phase_65_revision')
    case 'signed_off': return t('writingEntry.phase.signed_off')
    default: return t('writingEntry.phase.unknown')
  }
}

function presetText(t: Translate, preset: SchemaDisciplinePresetId): string {
  switch (preset) {
    case 'general_academic': return t('writingEntry.preset.general_academic')
    case 'law_case_analysis': return t('writingEntry.preset.law_case_analysis')
    case 'social_business_report': return t('writingEntry.preset.social_business_report')
    case 'custom': return t('writingEntry.preset.custom')
    default: return t('writingEntry.preset.unknown')
  }
}

function gateText(t: Translate, state: SchemaGateState): string {
  switch (state) {
    case 'locked': return t('writingEntry.gate.locked')
    case 'unlocked': return t('writingEntry.gate.unlocked')
    default: return t('writingEntry.gate.unknown')
  }
}

function writingSourceRefs(selected: LibrarySource[], libraryId: string): SchemaWritingSourceRef[] {
  const seen = new Set<string>()
  return selected.flatMap(source => {
    const kind = source.kind === 'web_link'
      ? 'web_link'
      : source.kind === 'material' || source.kind === 'course_material'
        ? 'course_material'
        : null
    if (!kind) return []
    const identity = `${kind}:${source.key}:${source.ref.version ?? ''}`
    if (seen.has(identity)) return []
    seen.add(identity)
    return [{
      kind,
      library_id: libraryId,
      source_key: source.key,
      label: source.label,
      ...(source.ref.course_id ? { course_id: source.ref.course_id } : {}),
      ...(source.ref.version ? { version: source.ref.version } : {}),
    }]
  })
}

export function WritingProjectsPanel({ libraryId, selected, active }: {
  libraryId: string
  selected: LibrarySource[]
  active: boolean
}) {
  const { t } = useTranslation()
  const { language } = useAppShell()
  const router = useRouter()
  const promptId = useId()
  const presetId = useId()
  const pagesId = useId()
  const errorId = useId()
  const [projects, setProjects] = useState<SchemaWritingProjectSummary[] | null>(null)
  const [listError, setListError] = useState(false)
  const [reload, setReload] = useState(0)
  const [prompt, setPrompt] = useState('')
  const [preset, setPreset] = useState<SchemaDisciplinePresetId>('general_academic')
  const [targetPages, setTargetPages] = useState('10')
  const [formError, setFormError] = useState(false)
  const [createError, setCreateError] = useState(false)
  const [creating, setCreating] = useState(false)
  const pendingCreate = useRef(false)

  const sources = useMemo(() => writingSourceRefs(selected, libraryId), [libraryId, selected])

  useEffect(() => {
    if (!active) return
    let current = true
    setProjects(null)
    setListError(false)
    listLibraryWritingProjects(libraryId)
      .then((response: SchemaListLibraryProjectsResponse) => {
        if (current) setProjects([...(response.items ?? [])])
      })
      .catch(() => {
        if (current) {
          setProjects([])
          setListError(true)
        }
      })
    return () => { current = false }
  }, [active, libraryId, reload])

  const pages = Number(targetPages)
  const pagesValid = Number.isInteger(pages) && pages >= 1 && pages <= 200
  const promptValid = prompt.trim().length > 0
  const invalidDescribedBy = formError ? errorId : undefined

  async function createProject(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pendingCreate.current) return
    if (!promptValid || !pagesValid) {
      setFormError(true)
      setCreateError(false)
      return
    }
    pendingCreate.current = true
    setCreating(true)
    setFormError(false)
    setCreateError(false)
    try {
      const input: SchemaCreateFromLibraryPayload = {
        library_id: libraryId,
        assignment_prompt: prompt.trim(),
        discipline_preset: preset,
        target_pages: pages,
        selected_sources: sources,
      }
      const response: SchemaCreateFromLibraryResponse = await createWritingProjectFromLibrary(input)
      await refreshTaskBoard().catch(() => undefined)
      const taskId = response.project.task_id
      navigateTask(scopedUrl(`/tasks/${encodeURIComponent(taskId)}/write`, response.project.workspace_id), path => router.push(path))
    } catch {
      setCreateError(true)
    } finally {
      pendingCreate.current = false
      setCreating(false)
    }
  }

  return <section aria-labelledby="writing-projects-title" className="space-y-3">
    <h3 id="writing-projects-title" className="text-sm font-medium">{t('writingEntry.title')}</h3>

    <form noValidate onSubmit={event => void createProject(event)} className="space-y-2 rounded-xl border border-[var(--border)] p-3">
      <div className="space-y-1.5">
        <label htmlFor={promptId} className="text-xs font-medium">{t('writingEntry.promptLabel')}</label>
        <textarea id={promptId} value={prompt} rows={3} maxLength={20000} required disabled={creating}
          onChange={event => { setPrompt(event.target.value); setFormError(false) }}
          placeholder={t('writingEntry.promptPlaceholder')} aria-invalid={formError && !promptValid}
          aria-describedby={invalidDescribedBy} className={`${fieldClass} min-h-20 resize-y text-[13px] leading-6`} />
      </div>
      <div className="grid grid-cols-[minmax(0,1fr)_5.5rem] gap-2">
        <div className="space-y-1.5">
          <label htmlFor={presetId} className="text-xs font-medium">{t('writingEntry.presetLabel')}</label>
          <select id={presetId} value={preset} disabled={creating} onChange={event => setPreset(event.target.value as SchemaDisciplinePresetId)}
            className={fieldClass}>
            <option value="general_academic">{t('writingEntry.preset.general_academic')}</option>
            <option value="law_case_analysis">{t('writingEntry.preset.law_case_analysis')}</option>
            <option value="social_business_report">{t('writingEntry.preset.social_business_report')}</option>
            <option value="custom">{t('writingEntry.preset.custom')}</option>
          </select>
        </div>
        <div className="space-y-1.5">
          <label htmlFor={pagesId} className="text-xs font-medium">{t('writingEntry.targetPages')}</label>
          <input id={pagesId} type="number" inputMode="numeric" min={1} max={200} step={1} required value={targetPages}
            disabled={creating} onChange={event => { setTargetPages(event.target.value); setFormError(false) }}
            aria-invalid={formError && !pagesValid} aria-describedby={invalidDescribedBy} className={fieldClass} />
        </div>
      </div>
      <p className="text-xs leading-5 text-[var(--muted-foreground)]">{t('writingEntry.selectedSources', { count: sources.length })}</p>
      {formError && <p id={errorId} role="alert" className="text-xs leading-5 text-[var(--destructive)]">{t('writingEntry.validationError')}</p>}
      {createError && <p role="alert" className="text-xs leading-5 text-[var(--destructive)]">{t('writingEntry.createError')}</p>}
      <button type="submit" disabled={creating} className={`${primaryClass} w-full`}>
        {creating ? t('writingEntry.creating') : t('writingEntry.create')}
      </button>
    </form>

    {listError ? <div role="alert" className="space-y-2 rounded-xl border border-[var(--border)] p-3 text-sm">
      <p>{t('writingEntry.listError')}</p>
      <button type="button" className={secondaryClass} onClick={() => setReload(value => value + 1)}>{t('writingEntry.retry')}</button>
    </div> : projects === null ? <p role="status" className="text-sm text-[var(--muted-foreground)]">{t('writingEntry.loading')}</p> :
      projects.length === 0 ? <p className="text-sm text-[var(--muted-foreground)]">{t('writingEntry.empty')}</p> :
        <ul className="space-y-2">
          {projects.map(project => {
            const href = scopedUrl(`/tasks/${encodeURIComponent(project.task_id)}/write`, project.workspace_id)
            return <li key={project.task_id}>
              <Link href={href} aria-label={t('writingEntry.openProject', { task: project.task_id })}
                className="flex min-h-11 items-start justify-between gap-2 rounded-xl border border-[var(--border)] px-3 py-2 transition-colors hover:bg-[var(--muted)]/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]">
                <span className="min-w-0 flex-1">
                  <span className="block text-sm font-medium leading-5 [overflow-wrap:anywhere]">{project.title}</span>
                  <span className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-[var(--muted-foreground)]">
                    <span>{phaseText(t, project.phase)}</span>
                    <span>{presetText(t, project.discipline_preset)}</span>
                  </span>
                  <span className="mt-1 grid grid-cols-[auto_minmax(0,1fr)] gap-x-2 gap-y-0.5 text-xs leading-5 text-[var(--muted-foreground)]">
                    <span>{t('writingEntry.targetPages')}</span><span>{project.target_pages}</span>
                    <span>{t('writingEntry.gates')}</span><span className="flex flex-wrap gap-1">
                      {([
                        { key: 'gate1', label: t('writingEntry.gate1'), state: project.gate1_state },
                        { key: 'gate2', label: t('writingEntry.gate2'), state: project.gate2_state },
                        { key: 'gate3', label: t('writingEntry.gate3'), state: project.gate3_state },
                      ] as const).map(gate => <span key={gate.key}
                        className="rounded-full border border-[var(--border)] px-1.5 py-0.5 text-[11px] leading-4">
                        {gate.label} {gateText(t, gate.state)}
                      </span>)}
                    </span>
                    <span>{t('writingEntry.updated')}</span><time dateTime={project.updated_at}>{outputDate(project.updated_at, language, t('writingEntry.timeUnknown'))}</time>
                    <span>{t('writingEntry.taskId')}</span><span className="[overflow-wrap:anywhere]">{project.task_id}</span>
                  </span>
                </span>
                <ArrowUpRight size={14} aria-hidden className="mt-1 shrink-0 text-[var(--muted-foreground)]" />
              </Link>
            </li>
          })}
        </ul>}
  </section>
}

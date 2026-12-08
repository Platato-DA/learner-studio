'use client'

import { ArrowLeft, LoaderCircle, RefreshCcw } from 'lucide-react'
import Link from 'next/link'
import { useMemo, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import type { SchemaDisciplinePresetId, SchemaWritingPhase } from '@/contracts/generated/api'
import { fieldClass, primaryClass, secondaryClass } from '@/features/learner-studio/shared'
import { scopedUrl } from '@/lib/workspace-scope'
import { WritingErrorNotice } from './shared'
import { WritingPhaseStepper, type WritingStepPhase } from './WritingPhaseStepper'
import { useWritingWorkbenchController } from './state'
import { DigestPhase } from './phases/DigestPhase'
import { BlueprintPhase } from './phases/BlueprintPhase'
import { VerifyDraftPhase } from './phases/VerifyDraftPhase'
import { PolishPhase } from './phases/PolishPhase'
import { LayoutRevisionPhase } from './phases/LayoutRevisionPhase'

const PRESETS: readonly SchemaDisciplinePresetId[] = [
  'general_academic',
  'law_case_analysis',
  'social_business_report',
  'custom',
]

function currentStep(phase: SchemaWritingPhase): WritingStepPhase {
  return phase === 'signed_off' ? 'phase_65_revision' : phase as WritingStepPhase
}

function projectTitle(prompt: string, fallback: string): string {
  const first = prompt.split(/\r?\n/).map(line => line.trim()).find(Boolean) ?? ''
  if (!first) return fallback
  return first.length > 96 ? `${first.slice(0, 95)}…` : first
}

function InitializeWritingProject({ controller }: { controller: ReturnType<typeof useWritingWorkbenchController> }) {
  const { t } = useTranslation()
  const [prompt, setPrompt] = useState('')
  const [preset, setPreset] = useState<SchemaDisciplinePresetId>('general_academic')
  const [targetPages, setTargetPages] = useState('10')
  const [validation, setValidation] = useState(false)
  const busy = controller.busyKey === 'writing.initialize'
  const pages = Number(targetPages)
  const valid = prompt.trim().length > 0 && Number.isInteger(pages) && pages >= 1 && pages <= 200

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!valid) {
      setValidation(true)
      return
    }
    const created = await controller.initialize({
      assignment_prompt: prompt.trim(),
      discipline_preset: preset,
      target_pages: pages,
    })
    if (!created) setValidation(false)
  }

  return <div className="mx-auto w-full max-w-2xl rounded-2xl border border-[var(--border)] bg-[var(--card)] p-4 sm:p-6">
    <h1 className="text-xl font-semibold">{t('ww.init.title')}</h1>
    <form noValidate className="mt-4 space-y-4" onSubmit={event => void submit(event)}>
      <div className="space-y-1.5">
        <label htmlFor="writing-init-prompt" className="text-sm font-medium">{t('ww.init.prompt')}</label>
        <textarea id="writing-init-prompt" required rows={5} maxLength={20000} value={prompt} disabled={busy}
          onChange={event => { setPrompt(event.target.value); setValidation(false) }}
          className={`${fieldClass} min-h-32 resize-y leading-6`} />
      </div>
      <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_8rem]">
        <div className="space-y-1.5">
          <label htmlFor="writing-init-preset" className="text-sm font-medium">{t('ww.init.preset')}</label>
          <select id="writing-init-preset" value={preset} disabled={busy} className={fieldClass}
            onChange={event => setPreset(event.target.value as SchemaDisciplinePresetId)}>
            {PRESETS.map(id => <option key={id} value={id}>{t(`ww.presets.${id}`)}</option>)}
          </select>
        </div>
        <div className="space-y-1.5">
          <label htmlFor="writing-init-pages" className="text-sm font-medium">{t('ww.init.targetPages')}</label>
          <input id="writing-init-pages" type="number" min={1} max={200} step={1} required value={targetPages} disabled={busy}
            onChange={event => { setTargetPages(event.target.value); setValidation(false) }} className={fieldClass} />
        </div>
      </div>
      {validation && <p role="alert" className="text-sm text-[var(--destructive)]">{t('ww.init.validation')}</p>}
      <button type="submit" disabled={busy} className={`${primaryClass} w-full`}>
        {busy && <LoaderCircle size={16} className="animate-spin" aria-hidden />}
        {busy ? t('ww.init.creating') : t('ww.init.create')}
      </button>
    </form>
  </div>
}

export function WritingWorkbench({ taskId }: { taskId: string }) {
  const { t } = useTranslation()
  const controller = useWritingWorkbenchController(taskId)
  const { project } = controller
  const [selection, setSelection] = useState<{ phase: WritingStepPhase; base: SchemaWritingPhase } | null>(null)
  const serverPhase = project ? currentStep(project.phase) : 'phase_01_digest'
  const selectedPhase = project && selection?.base === project.phase ? selection.phase : null
  const activePhase = selectedPhase ?? serverPhase

  const title = useMemo(
    () => projectTitle(project?.assignment_prompt ?? '', t('ww.shell.untitled')),
    [project?.assignment_prompt, t],
  )
  const workspace = project?.workspace_id ?? ''
  const backHref = scopedUrl(`/tasks/${encodeURIComponent(taskId)}`, workspace)
  const busy = Boolean(controller.busyKey)

  return <div className="dt-page-surface h-full min-h-0 w-full overflow-y-auto bg-[var(--background)] text-[var(--foreground)]">
    <div className="mx-auto flex min-h-full w-full max-w-none flex-col gap-4 px-3 py-4 sm:px-5 lg:px-8">
      <header className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <Link href={backHref} className="inline-flex min-h-11 items-center gap-2 rounded-xl px-2 text-sm text-[var(--muted-foreground)] transition-colors hover:bg-[var(--muted)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]">
            <ArrowLeft size={16} aria-hidden />{t('ww.shell.back')}
          </Link>
          {project && <div className="ml-auto flex flex-wrap items-center gap-2 text-xs text-[var(--muted-foreground)]">
            <span className="rounded-full border border-[var(--border)] px-2 py-1">{t(`ww.presets.${project.discipline_preset}`)}</span>
            <span className="rounded-full border border-[var(--border)] px-2 py-1">{t('ww.shell.targetPages', { count: project.target_pages })}</span>
            {busy && <span role="status" className="inline-flex items-center gap-1 rounded-full border border-[var(--border)] px-2 py-1"><LoaderCircle size={13} className="animate-spin" aria-hidden />{t('ww.shell.busy')}</span>}
          </div>}
        </div>
        {project && <div className="min-w-0">
          <h1 className="break-words text-xl font-semibold sm:text-2xl">{title}</h1>
        </div>}
        {project && <WritingPhaseStepper project={project} activePhase={activePhase} onSelect={phase => setSelection({ phase, base: project.phase })} />}
      </header>

      {controller.conflict && <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-[var(--warning)] bg-[var(--warning-surface)] p-3 text-sm text-[var(--warning-foreground)]">
        <span>{t('ww.shell.conflict')}</span>
        <button type="button" className={secondaryClass} onClick={() => void controller.reload()}>
          <RefreshCcw size={14} aria-hidden />{t('ww.shell.refresh')}
        </button>
      </div>}
      {controller.error && <WritingErrorNotice error={controller.error} action={
        <button type="button" className={secondaryClass} onClick={() => void controller.reload()}>{t('ww.shell.refresh')}</button>
      } />}

      {controller.loading && !project ? <p role="status" className="rounded-2xl border border-[var(--border)] p-4 text-sm text-[var(--muted-foreground)]">{t('ww.shell.loading')}</p> :
        controller.missing ? <InitializeWritingProject controller={controller} /> :
          project ? <>
            {selectedPhase && selectedPhase !== serverPhase && <p role="status" className="rounded-xl border border-[var(--border)] px-3 py-2 text-xs text-[var(--muted-foreground)]">
              {t('ww.shell.reviewingEarlier')}
            </p>}
            {activePhase === 'phase_01_digest' && <DigestPhase controller={controller} />}
            {activePhase === 'phase_2_blueprint' && <BlueprintPhase controller={controller} />}
            {activePhase === 'phase_34_verify_draft' && <VerifyDraftPhase controller={controller} />}
            {activePhase === 'phase_5_polish' && <PolishPhase controller={controller} />}
            {(activePhase === 'phase_6_layout' || activePhase === 'phase_65_revision') && <LayoutRevisionPhase controller={controller} />}
          </> : !controller.error && <p role="status" className="rounded-2xl border border-[var(--border)] p-4 text-sm text-[var(--muted-foreground)]">{t('ww.shell.loading')}</p>}
    </div>
  </div>
}

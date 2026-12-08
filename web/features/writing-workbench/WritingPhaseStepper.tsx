'use client'

import { Lock, RefreshCcw } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { SchemaWritingPhase, SchemaWritingProject } from '@/contracts/generated/api'

const PHASE_ORDER = [
  'phase_01_digest',
  'phase_2_blueprint',
  'phase_34_verify_draft',
  'phase_5_polish',
  'phase_6_layout',
  'phase_65_revision',
] as const

export type WritingStepPhase = (typeof PHASE_ORDER)[number]
type StepPhase = WritingStepPhase

function phaseIndex(phase: SchemaWritingPhase): number {
  if (phase === 'signed_off') return PHASE_ORDER.length - 1
  const index = PHASE_ORDER.indexOf(phase as StepPhase)
  return index < 0 ? 0 : index
}

function gateKey(index: number): 'gate1' | 'gate2' | 'gate3' | null {
  if (index === 1) return 'gate1'
  if (index === 2) return 'gate2'
  if (index === 5) return 'gate3'
  return null
}

export function WritingPhaseStepper({ project, activePhase, onSelect }: {
  project: SchemaWritingProject
  activePhase: StepPhase
  onSelect?: (phase: StepPhase) => void
}) {
  const { t } = useTranslation()
  const currentIndex = phaseIndex(project.phase)
  const allUnlocked = project.phase === 'signed_off'
  return <nav aria-label={t('ww.stepper.label')} className="overflow-x-auto overscroll-contain">
    <ol className="flex min-w-max items-center gap-1.5 pb-1">
      {PHASE_ORDER.map((phase, index) => {
        const current = phase === activePhase
        const complete = allUnlocked || index < currentIndex
        const available = allUnlocked || index <= currentIndex
        const gate = gateKey(index)
        const gateRecord = gate ? project.gates?.[gate] : null
        const refresh = gateRecord?.downstream_state === 'needs_refresh' || gateRecord?.downstream_state === 'stale'
        const gateLocked = gateRecord?.state === 'locked'
        const label = t(`ww.stepper.phases.${phase}`)
        return <li key={phase} className="flex items-center gap-1.5">
          {index > 0 && <span aria-hidden className="h-px w-3 bg-[var(--border)] sm:w-5" />}
          <button type="button" disabled={!available || !onSelect} aria-current={current ? 'step' : undefined}
            onClick={() => onSelect?.(phase)}
            className={`motion-press inline-flex min-h-11 max-w-44 items-center gap-1.5 rounded-xl border px-3 text-left text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)] disabled:cursor-not-allowed ${
              current
                ? 'border-[var(--primary)] bg-[var(--primary)] text-[var(--primary-foreground)]'
                : complete
                  ? 'border-[var(--border)] bg-[var(--muted)]/60 text-[var(--foreground)] hover:bg-[var(--muted)]'
                  : 'border-[var(--border)] text-[var(--muted-foreground)]'
            }`}>
            <span className="flex size-5 shrink-0 items-center justify-center rounded-full border border-current text-[10px]">{index + 1}</span>
            <span className="truncate">{label}</span>
            {refresh && <RefreshCcw size={13} aria-label={t('ww.stepper.needsRefresh')} />}
            {gateLocked && !refresh && <Lock size={13} aria-label={t('ww.stepper.locked')} />}
          </button>
        </li>
      })}
    </ol>
  </nav>
}

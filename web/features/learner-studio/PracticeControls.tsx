'use client'

import type { ComponentProps } from 'react'
import { ArrowLeft, ArrowRight } from 'lucide-react'
import { fieldClass, primaryClass, secondaryClass } from './shared'

export function PracticeAnswerInput(props: ComponentProps<'textarea'>) {
  return <textarea rows={3} {...props} className={`${fieldClass} resize-y leading-6 ${props.className ?? ''}`} />
}

export function PracticePager({ previous, next, onPrevious, onNext, disabled, highlightNext }: {
  previous?: string
  next?: string
  onPrevious: () => void
  onNext: () => void
  disabled?: boolean
  highlightNext?: boolean
}) {
  if (!previous && !next) return null
  return <div className="flex flex-wrap items-center justify-end gap-2 border-t border-[var(--border)] pt-3">
    {previous && <button type="button" onClick={onPrevious} disabled={disabled} className={`${secondaryClass} mr-auto`}>
      <ArrowLeft className="h-4 w-4" aria-hidden />{previous}
    </button>}
    {next && <button type="button" onClick={onNext} disabled={disabled} className={highlightNext ? primaryClass : secondaryClass}>
      {next}<ArrowRight className="h-4 w-4" aria-hidden />
    </button>}
  </div>
}

export const practiceVerdictTone: Record<string, string> = {
  correct: 'border-emerald-500/30 bg-emerald-500/5 text-emerald-800 dark:text-emerald-300',
  incorrect: 'border-red-500/30 bg-red-500/5 text-red-700 dark:text-red-300',
  needs_review: 'border-[var(--border)] bg-[var(--muted)]/40',
}

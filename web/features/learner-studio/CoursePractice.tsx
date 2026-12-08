'use client'

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { AlertTriangle, X } from 'lucide-react'
import Link from 'next/link'
import { ApiError } from '@/shared/api/errors'
import {
  getPracticeSet,
  practiceSetState,
  revealPracticeItem,
  reviewPracticeAttempt,
  submitPracticeAnswer,
  type PracticeAttemptResult,
  type PracticeItem,
  type PracticeReveal,
  type PracticeSet,
} from '@/lib/course-practice-api'
import { primaryClass, secondaryClass } from './shared'
import { useStudioCopy } from './copy'
import { useSpaceCopy } from './space-copy'
import { scopedUrl } from '@/lib/workspace-scope'
import { randomUuid } from '@/lib/random-uuid'
import type { CourseCitation } from '@/lib/course-citations'
import { CourseCitationDialog } from './CourseCitationDialog'
import { PracticeAnswerInput, PracticePager, practiceVerdictTone } from './PracticeControls'
import { getCourseMaterial, type KnowledgePoint } from '@/lib/course-materials-api'

type Phase = 'loading' | 'ready' | 'stale' | 'failed'
type PendingAction = 'submit' | 'reveal' | 'correct' | 'incorrect'

interface CoursePracticeProps {
  courseId: string
  pointId: string
  materialId: string
  version?: string
  onClose?: () => void
  onSourceOpenChange?: (open: boolean) => void
  onTopicChange?: (title: string) => void
}

/**
 * Cards for one knowledge point: recall, or fill in the term the original
 * passage omits.
 *
 * Two rules hold the whole surface together. The answer stays closed until the
 * student has answered, because a cloze card's own source passage contains it.
 * And a card the server refuses to grade — `needs_review` — is reported as
 * neither a mistake nor mastery, because that is exactly what the backend
 * decided: free text can be checked by a person or a model, not by a string
 * comparison.
 */
export function CoursePractice(props: CoursePracticeProps) {
  return <PracticeSession key={JSON.stringify([props.courseId, props.pointId, props.materialId, props.version])} {...props} />
}

function PracticeSession({ courseId, pointId, materialId, version, onClose, onSourceOpenChange, onTopicChange }: CoursePracticeProps) {
  const { copy } = useStudioCopy()
  const { copy: ux } = useSpaceCopy()
  const [phase, setPhase] = useState<Phase>('loading')
  const [selectedPoint, setSelectedPoint] = useState(pointId)
  const [set, setSet] = useState<PracticeSet | null>(null)
  const [index, setIndex] = useState(0)
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [results, setResults] = useState<Record<string, PracticeAttemptResult>>({})
  const [reveals, setReveals] = useState<Record<string, PracticeReveal>>({})
  const [pending, setPending] = useState<PendingAction | null>(null)
  const pendingRef = useRef<PendingAction | null>(null)
  const [reload, setReload] = useState(0)
  const [replacementTopics, setReplacementTopics] = useState<KnowledgePoint[]>([])
  const [earlierAnswers, setEarlierAnswers] = useState<Array<{
    version: string; itemId: string; answer: string; saved?: PracticeAttemptResult
  }>>([])
  // One envelope per round. Keep it after losing a response so the same
  // answer and id can be replayed, and after success to link an explicit redo.
  const attempts = useRef<Record<string, { answer: string; id: string }>>({})
  const retryOf = useRef<Record<string, string>>({})
  // Same receipt contract for the self-grading call.
  const reviewIds = useRef<Record<string, string>>({})
  const [gap, setGap] = useState('')
  const [failure, setFailure] = useState('')
  const [source, setSource] = useState<CourseCitation | null>(null)
  const sourceTrigger = useRef<HTMLButtonElement | null>(null)
  const sessionRef = useRef<HTMLDivElement | null>(null)
  const answerRef = useRef<HTMLTextAreaElement | null>(null)
  const promptRef = useRef<HTMLParagraphElement | null>(null)
  const outcomeRef = useRef<HTMLDivElement | null>(null)
  const moveFocus = useRef(false)
  const outcomeTrigger = useRef<Element | null>(null)

  const load = useCallback(async (signal?: AbortSignal) => {
    setPhase('loading')
    setFailure('')
    setGap('')
    setReplacementTopics([])
    try {
      const payload = await getPracticeSet(courseId, selectedPoint, materialId, signal)
      if (signal?.aborted) return
      setSet(payload)
      setIndex(0)
      setDrafts({})
      setResults({})
      setReveals({})
      attempts.current = {}
      retryOf.current = {}
      reviewIds.current = {}
      if (version && payload.source.version !== version) {
        setGap(copy.practice.staleVersion)
        setPhase('stale')
      } else setPhase(practiceSetState(payload))
    } catch (error) {
      if (signal?.aborted) return
      if (error instanceof ApiError && error.code === 'unknown_point') {
        if (version) {
          setGap(copy.practice.staleVersion)
          setPhase('stale')
          return
        }
        try {
          const { material } = await getCourseMaterial(courseId, materialId)
          if (signal?.aborted) return
          setReplacementTopics(material.knowledge_points.filter(point =>
            point.status !== 'stale' && point.page >= 1 && point.page <= material.page_count))
          setGap(copy.practice.pointChanged)
          setPhase('stale')
          return
        } catch {
          if (signal?.aborted) return
        }
      }
      setPhase('failed')
    }
  }, [courseId, selectedPoint, materialId, version, copy.practice.staleVersion, copy.practice.pointChanged])

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load, reload])

  useLayoutEffect(() => {
    // A topic chooser can replace its focused button inside an already-open modal.
    if (document.activeElement === document.body) sessionRef.current?.focus({ preventScroll: true })
  }, [])

  useEffect(() => {
    if (phase === 'ready' && document.activeElement === sessionRef.current) {
      promptRef.current?.focus({ preventScroll: true })
    }
  }, [phase])

  // A real dialog hands Escape back; nothing else here takes a bare key.
  useEffect(() => {
    if (!onClose || source) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose, source])

  const items = set?.items ?? []
  const current: PracticeItem | undefined = items[index]
  const result = current ? results[current.item_id] : undefined
  const revealed = current ? reveals[current.item_id] : undefined
  const draft = current ? drafts[current.item_id] ?? '' : ''
  const submitted = current ? attempts.current[current.item_id] : undefined
  const hasPrevious = index > 0
  const hasNext = index + 1 < items.length

  useEffect(() => {
    if (!moveFocus.current) return
    moveFocus.current = false
    promptRef.current?.focus()
  }, [index])

  useEffect(() => {
    const trigger = outcomeTrigger.current
    if (!trigger) return
    outcomeTrigger.current = null
    if (trigger === document.activeElement || document.activeElement === document.body) outcomeRef.current?.focus()
  }, [result, revealed])

  function moveToCard(nextIndex: number) {
    if (pendingRef.current) return
    moveFocus.current = true
    setFailure('')
    setIndex(nextIndex)
  }

  function readCurrentCards(topic?: KnowledgePoint) {
    sessionRef.current?.focus({ preventScroll: true })
    if (topic) {
      setSelectedPoint(topic.id)
      onTopicChange?.(topic.title)
    }
    setReload(count => count + 1)
  }

  async function runAction(action: PendingAction, apply: () => Promise<void>) {
    if (pendingRef.current) return
    outcomeTrigger.current = document.activeElement
    pendingRef.current = action
    setPending(action)
    setFailure('')
    try {
      await apply()
    } catch (error) {
      outcomeTrigger.current = null
      if (error instanceof ApiError && ['stale_item', 'unknown_item', 'unknown_point'].includes(error.code)) {
        const oldVersion = set?.source.version ?? ''
        setEarlierAnswers(previous => [
          ...previous.filter(entry => entry.version !== oldVersion || !(entry.itemId in drafts)),
          ...Object.entries(drafts).filter(([, answer]) => answer.trim()).map(([itemId, answer]) => ({
            itemId, version: oldVersion, answer, saved: results[itemId],
          })),
        ])
        setGap(error.code === 'unknown_item' ? copy.practice.staleItem : copy.practice.staleVersion)
        if (document.activeElement === document.body || sessionRef.current?.contains(document.activeElement)) {
          sessionRef.current?.focus({ preventScroll: true })
        }
        setPhase('stale')
      } else if (action === 'submit') setFailure(copy.practice.submitFailure)
      else if (action === 'reveal') setFailure(copy.practice.revealFailure)
      else setFailure(copy.practice.markFailure)
    } finally {
      pendingRef.current = null
      setPending(null)
    }
  }

  function submit() {
    const card = current
    const answer = draft.trim()
    if (!card || result || !answer) return
    void runAction('submit', async () => {
      const envelope = attempts.current[card.item_id] ?? { answer, id: randomUuid() }
      attempts.current[card.item_id] = envelope
      try {
        const outcome = await submitPracticeAnswer(courseId, selectedPoint, {
          itemId: card.item_id,
          answer: envelope.answer,
          materialId: card.citation.material_id,
          version: card.citation.version,
          attemptId: envelope.id,
          ...(retryOf.current[card.item_id] ? { retryOf: retryOf.current[card.item_id] } : {}),
        })
        setResults(previous => ({ ...previous, [card.item_id]: outcome }))
      } catch (error) {
        // A definitive input rejection leaves no attempt to replay.
        if (error instanceof ApiError && error.status === 422) delete attempts.current[card.item_id]
        throw error
      }
    })
  }

  function reveal() {
    const card = current
    if (!card || result || revealed || submitted) return
    void runAction('reveal', async () => {
      const outcome = await revealPracticeItem(courseId, selectedPoint, {
        itemId: card.item_id,
        materialId: card.citation.material_id,
        version: card.citation.version,
      })
      setReveals(previous => ({ ...previous, [card.item_id]: outcome }))
    })
  }

  // A needs_review verdict asks the reader to be the grader. The server only
  // accepts it on the attempt that is still queued, so the buttons live on the
  // card itself and the marked result replaces them.
  function review(verdict: 'correct' | 'incorrect') {
    const card = current
    if (!card || result?.verdict !== 'needs_review') return
    void runAction(verdict, async () => {
      const reviewId = reviewIds.current[card.item_id] ?? randomUuid()
      reviewIds.current[card.item_id] = reviewId
      const outcome = await reviewPracticeAttempt(courseId, selectedPoint, card.item_id, { verdict, reviewId })
      delete reviewIds.current[card.item_id]
      setResults(existing => ({ ...existing, [card.item_id]: outcome }))
    })
  }

  function redo() {
    if (!current || result?.verdict !== 'incorrect' || pendingRef.current) return
    const id = current.item_id
    const previous = attempts.current[id]
    if (!previous) return
    retryOf.current[id] = previous.id
    delete attempts.current[id]
    setDrafts(drafts => ({ ...drafts, [id]: '' }))
    setResults(results => {
      const next = { ...results }
      delete next[id]
      return next
    })
    setReveals(reveals => {
      const next = { ...reveals }
      delete next[id]
      return next
    })
    setFailure('')
    answerRef.current?.focus()
  }

  function openSource(trigger: HTMLButtonElement) {
    const citation = result?.citation
    if (!result || !citation?.material_id || !citation.version || !citation.page || source || !set) return
    sourceTrigger.current = trigger
    trigger.focus({ preventScroll: true })
    setSource({
      pointId: result.point_id,
      title: set.source.filename,
      pageKind: set.page_kind || 'page',
      page: citation.page,
      materialId: citation.material_id,
      version: citation.version,
    })
    onSourceOpenChange?.(true)
  }

  function closeSource() {
    setSource(null)
    onSourceOpenChange?.(false)
    const trigger = sourceTrigger.current
    requestAnimationFrame(() => {
      if (trigger?.isConnected && !trigger.closest('[inert]')) trigger.focus({ preventScroll: true })
    })
  }

  const pageRef = set ? copy.courseware.pageRef(set.page_kind || 'page', current?.citation.page ?? set.page) : ''
  const showHeader = Boolean(onClose || (phase === 'ready' && items.length > 1))
  const pendingLabel = pending === 'submit' ? copy.practice.submitting
    : pending === 'reveal' ? copy.practice.revealing : pending ? copy.practice.marking : ''

  return <div ref={sessionRef} tabIndex={-1} className="flex min-h-0 flex-1 flex-col gap-3 outline-none">
    {showHeader && <div className="flex items-center gap-3">
      {phase === 'ready' && items.length > 1 && <p className="mr-auto text-xs tabular-nums text-[var(--muted-foreground)]">
        {copy.practice.counter(index + 1, items.length)}
      </p>}
      {onClose && <button type="button" onClick={onClose} className={`${secondaryClass} ml-auto`} aria-label={copy.practice.close}>
        <X className="h-4 w-4" aria-hidden />
      </button>}
    </div>}

    <div className="min-h-0 flex-1 overflow-y-auto">
      {phase === 'loading' && <p role="status" className="py-2 text-sm text-[var(--muted-foreground)]">{copy.practice.loading}</p>}

      {phase === 'failed' && <div className="space-y-3">
        <p role="alert" className="flex items-start gap-2 rounded-xl border border-red-500/30 bg-red-500/5 px-3 py-2 text-sm leading-6 text-red-700 dark:text-red-300">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />{copy.practice.loadFailure}
        </p>
        <button type="button" onClick={() => readCurrentCards()} className={secondaryClass}>{copy.practice.retry}</button>
      </div>}

      {phase === 'stale' && <div className="space-y-3">
        <p role="alert" className="flex items-start gap-2 rounded-xl border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-sm leading-6">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />{gap || copy.practice.stale}
        </p>
        {version ? (
          <Link href={scopedUrl(`/courses/${encodeURIComponent(courseId)}#materials`)} className={secondaryClass}>
            {copy.practice.openCurrentCourse}
          </Link>
        ) : (
          <button type="button" onClick={() => readCurrentCards()} className={secondaryClass}>{copy.practice.readCurrent}</button>
        )}
        {replacementTopics.map(topic => (
          <button type="button" key={topic.id} className={`${secondaryClass} w-full justify-start text-left`}
            onClick={() => readCurrentCards(topic)}>
            {topic.title} · {copy.courseware.pageRef(set?.page_kind ?? 'page', topic.page)}
          </button>
        ))}
      </div>}

      {earlierAnswers.map(({ itemId, version: oldVersion, answer, saved }) => (
        <details key={JSON.stringify([oldVersion, itemId])} className="my-2 rounded-xl border border-[var(--border)] px-3 py-2 text-sm">
          <summary className="cursor-pointer font-medium">
            {saved ? copy.practice.previousSaved(copy.practice.verdicts[saved.verdict]) : copy.practice.previousDraft}
          </summary>
          <p className="mt-2 whitespace-pre-wrap break-words">{answer}</p>
        </details>
      ))}

      {phase === 'ready' && current && <div className="space-y-3">
        <p ref={promptRef} tabIndex={-1} className="break-words text-sm leading-7 outline-none">
          {current.kind === 'numeric' && set?.title ? copy.practice.numericPrompt(set.title) : current.prompt}
          {current.kind === 'numeric' && current.requires_unit && ` ${copy.practice.numericUnit}`}
          {current.kind === 'numeric' && current.tolerance && ` ${copy.practice.numericTolerance(current.tolerance)}`}
        </p>
        <p className="break-words text-xs text-[var(--muted-foreground)]">
          <span>{set?.source.filename}</span>
          <span aria-hidden> · </span>
          <span>{pageRef}</span>
        </p>

        <label htmlFor={`practice-answer-${pointId}`} className="sr-only">{copy.practice.answerLabel}</label>
        <PracticeAnswerInput
          ref={answerRef}
          id={`practice-answer-${pointId}`}
          value={draft}
          readOnly={Boolean(pending || result || submitted)}
          onChange={event => setDrafts(previous => ({ ...previous, [current.item_id]: event.target.value }))}
          onKeyDown={event => {
            // Enter belongs to the student's prose; only the modifier chord sends.
            if (!event.nativeEvent.isComposing && event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
              event.preventDefault()
              submit()
            }
          }}
        />

        {!result && <div className="flex flex-wrap items-center gap-2">
          <button type="button" onClick={submit} disabled={Boolean(pending) || !draft.trim()} aria-busy={pending === 'submit'} className={primaryClass}>
            {pending === 'submit' ? copy.practice.submitting : submitted ? copy.practice.retry : copy.practice.submit}
          </button>
          {!revealed && (!submitted || pending === 'submit') && <button type="button" onClick={reveal} disabled={Boolean(pending)} aria-busy={pending === 'reveal'} className={secondaryClass}>
            {pending === 'reveal' ? copy.practice.revealing : copy.practice.reveal}
          </button>}
        </div>}

        {failure && <p role="alert" className="flex items-start gap-2 rounded-xl border border-red-500/30 bg-red-500/5 px-3 py-2 text-sm leading-6 text-red-700 dark:text-red-300">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />{failure}
        </p>}

        <div ref={outcomeRef} tabIndex={-1} role="status" aria-live="polite" className="outline-none empty:!mt-0">
          {pendingLabel && <span className="sr-only">{pendingLabel}</span>}
          {revealed && !result && <div className="rounded-xl border border-amber-500/30 bg-amber-500/5 px-3 py-2.5">
            <p className="text-xs font-medium">{copy.practice.expected}</p>
            <p className="whitespace-pre-wrap break-words text-sm leading-6">{revealed.answer}</p>
            <p className="mt-1 text-xs leading-6 text-[var(--muted-foreground)]">{copy.practice.revealNote}</p>
          </div>}
          {result && <div className={`rounded-xl border px-3 py-2.5 ${practiceVerdictTone[result.verdict] ?? ''}`}>
            <p className="text-sm font-medium">{copy.practice.verdicts[result.verdict]}</p>
            {result.verification?.status === 'verified' && <p className="mt-0.5 text-xs leading-6">{copy.practice.numericVerified}</p>}
            {result.verdict === 'needs_review' && <p className="mt-0.5 text-xs leading-6">{copy.practice.needsReview}</p>}
            {result.review && <p className="mt-0.5 text-xs leading-6">{copy.practice.markedByYou}</p>}
            {result.assisted && <p className="mt-0.5 text-xs leading-6">{copy.practice.assisted}</p>}
            <p className="mt-1.5 text-xs text-[var(--muted-foreground)]">{current.kind === 'recall' ? copy.practice.passage : copy.practice.expected}</p>
            <p className="whitespace-pre-wrap break-words text-sm leading-6">{result.expected}</p>
          </div>}
        </div>
        {result?.verdict === 'needs_review' && <div className="flex flex-wrap items-center gap-2">
          <p className="w-full text-xs leading-6">{copy.practice.reviewPrompt}</p>
          <button type="button" onClick={() => review('correct')} disabled={Boolean(pending)} aria-busy={pending === 'correct'} className={primaryClass}>
            {pending === 'correct' ? copy.practice.marking : copy.practice.markCorrect}
          </button>
          <button type="button" onClick={() => review('incorrect')} disabled={Boolean(pending)} aria-busy={pending === 'incorrect'} className={secondaryClass}>
            {pending === 'incorrect' ? copy.practice.marking : copy.practice.markIncorrect}
          </button>
        </div>}
        {result && <div className="flex flex-wrap items-center gap-2">
          {result.citation?.material_id && result.citation.version && result.citation.page > 0 &&
            <button type="button" aria-haspopup="dialog" className={secondaryClass} disabled={Boolean(pending)}
              onClick={event => openSource(event.currentTarget)}>{copy.practice.viewSource}</button>}
          {result.verdict === 'incorrect' && <button type="button" className={secondaryClass} onClick={redo}>
            {copy.practice.redo}
          </button>}
        </div>}
        {result?.verdict === 'incorrect' && <div className="flex flex-wrap items-center gap-2">
          <Link className={secondaryClass} href={scopedUrl('/studio/review')}>{ux('查看与记录错因', 'Review and record mistakes')}</Link>
          <Link className={secondaryClass} href={scopedUrl(`/studio/plan?course=${encodeURIComponent(courseId)}`)}>{ux('查看复习建议', 'See review suggestions')}</Link>
        </div>}
        <PracticePager previous={hasPrevious ? ux('上一张', 'Previous card') : undefined}
          next={hasNext ? copy.practice.next : undefined}
          onPrevious={() => moveToCard(index - 1)} onNext={() => moveToCard(index + 1)}
          disabled={Boolean(pending)} highlightNext={Boolean(result && result.verdict !== 'needs_review')} />
      </div>}

      {phase === 'ready' && !current && <p className="text-sm leading-7 text-[var(--muted-foreground)]">{copy.practice.empty}</p>}
    </div>
    <CourseCitationDialog course={courseId} citation={source} exactLocation onClose={closeSource} />
  </div>
}

export default CoursePractice

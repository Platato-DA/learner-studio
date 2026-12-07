'use client'

import { useEffect, useId, useRef, useState } from 'react'
import { useAppShell } from '@/context/AppShellContext'
import { PracticeAnswerInput, PracticePager, practiceVerdictTone } from '@/features/learner-studio/PracticeControls'
import { primaryClass, secondaryClass } from '@/features/learner-studio/shared'
import { useStudioCopy } from '@/features/learner-studio/copy'
import { useSpaceCopy } from '@/features/learner-studio/space-copy'
import { randomUuid } from '@/lib/random-uuid'
import { studyRequest, StudyRequestError, type LibraryCitation } from './api'
import { outputDate, quizPath, type OutputReference, type Quiz, type QuizAttempt } from './output-api'
import { readDeskState, writeDeskState } from './state'

type Intent = { attempt_id: string; answers: Record<string, string>; redo_of?: string }
type Draft = { responses: Record<string, string>; index: number; redoOf?: string; intent?: Intent }

function emptyDraft(redoOf?: string): Draft { return { responses: {}, index: 0, redoOf } }
function hasAnswers(draft: Draft) { return Object.values(draft.responses).some(value => value.trim()) }

function quizResultValue(value: string, kind: Quiz['items'][number]['kind'], copy: (zh: string, en: string) => string) {
  if (kind !== 'truefalse') return value
  const normalized = String(value).trim().toLowerCase()
  if (normalized === 'true') return copy('正确', 'True')
  if (normalized === 'false') return copy('错误', 'False')
  return value
}

export function OutputCitation({ reference, open }: { reference: OutputReference; open: (citation: LibraryCitation) => void }) {
  const { copy } = useSpaceCopy()
  const citation = reference.citation
  if (!citation) return null
  if (reference.citation_status !== 'ok') {
    return <p className="text-xs text-[var(--muted-foreground)]">{copy('原出处已不可用。', 'The original source is unavailable.')}</p>
  }
  return <button type="button" className={secondaryClass} aria-haspopup="dialog" onClick={() => open(citation)}>
    {copy('查看出处', 'View source')}
  </button>
}

export function LibraryQuiz({ quiz, initialAttempts, library, workspace, deviceKey, openCitation }: {
  quiz: Quiz; initialAttempts: QuizAttempt[]; library: string; workspace: string; deviceKey: string
  openCitation: (citation: LibraryCitation) => void
}) {
  const { copy } = useSpaceCopy()
  const { copy: studio } = useStudioCopy()
  const { language } = useAppShell()
  const storageKey = `${deviceKey}:quiz:${quiz.id}`
  const [draft, setDraft] = useState(() => {
    const cached = readDeskState(storageKey, emptyDraft())
    return cached.intent && initialAttempts.some(row => row.client_attempt_id === cached.intent?.attempt_id) ? emptyDraft() : cached
  })
  const [attempts, setAttempts] = useState(initialAttempts)
  const [reading, setReading] = useState<string | undefined>(() => hasAnswers(draft) || draft.intent || draft.redoOf ? undefined : initialAttempts.at(-1)?.id)
  const [error, setError] = useState('')
  const [rejected, setRejected] = useState(false)
  const [busy, setBusy] = useState<'submit' | 'review' | 'read' | null>(null)
  const pending = useRef(false)
  const mounted = useRef(false)
  const prompt = useRef<HTMLHeadingElement>(null)
  const resultHeading = useRef<HTMLHeadingElement>(null)
  const focusOnQuestion = useRef(false)
  const focusOnResult = useRef(false)
  const inputId = useId()
  const path = quizPath(library, quiz.id)
  const attempt = attempts.find(row => row.id === reading)
  const allowed = attempts.find(row => row.id === draft.redoOf)?.redo_items ?? []
  const questions = draft.redoOf ? quiz.items.filter(item => allowed.includes(item.item_id)) : quiz.items
  const index = Math.min(draft.index, Math.max(0, questions.length - 1))
  const item = questions[index]
  const response = item ? draft.responses[item.item_id] ?? '' : ''
  const completed = questions.filter(row => draft.responses[row.item_id]?.trim()).length
  const unsettled = hasAnswers(draft) || Boolean(draft.intent || draft.redoOf)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  useEffect(() => {
    writeDeskState(storageKey, draft)
    if (focusOnQuestion.current && prompt.current) {
      focusOnQuestion.current = false
      prompt.current.focus()
    }
  }, [draft, storageKey, reading])

  useEffect(() => {
    if (!focusOnResult.current || !resultHeading.current) return
    focusOnResult.current = false
    resultHeading.current.focus()
  }, [reading, attempts])

  function updateDraft(next: Draft) {
    writeDeskState(storageKey, next)
    setDraft(next)
  }

  function openAttempt(id: string) {
    focusOnResult.current = true
    setReading(id)
    setError('')
    setRejected(false)
  }

  function begin(redoOf?: string) {
    focusOnQuestion.current = true
    updateDraft(emptyDraft(redoOf))
    setReading(undefined)
    setError('')
    setRejected(false)
  }

  async function submit() {
    if (pending.current || (!draft.intent && (!completed || completed < questions.length))) return
    const intent = draft.intent ?? {
      attempt_id: randomUuid(),
      answers: Object.fromEntries(questions.map(row => [row.item_id, draft.responses[row.item_id].trim()])),
      ...(draft.redoOf ? { redo_of: draft.redoOf } : {}),
    }
    updateDraft({ ...draft, intent })
    pending.current = true
    setBusy('submit')
    setError('')
    setRejected(false)
    try {
      const saved = await studyRequest<QuizAttempt>(`${path}/attempts`, workspace, intent)
      // A re-open reads a late receipt by client_attempt_id. An older dialog
      // must leave any new draft the learner started in that dialog alone.
      if (!mounted.current) return
      setAttempts(rows => rows.some(row => row.id === saved.id) ? rows.map(row => row.id === saved.id ? saved : row) : [...rows, saved])
      updateDraft(emptyDraft())
      openAttempt(saved.id)
    } catch (reason) {
      if (reason instanceof StudyRequestError && [400, 409].includes(reason.status)) {
        setRejected(true)
      }
      setError(reason instanceof Error ? reason.message : String(reason))
    } finally {
      pending.current = false
      setBusy(null)
    }
  }

  async function refreshAttempts() {
    if (pending.current) return
    pending.current = true
    setBusy('read')
    setError('')
    try {
      const { attempts: next } = await studyRequest<{ attempts: QuizAttempt[] }>(`${path}/attempts`, workspace)
      if (!mounted.current) return
      setAttempts(next)
      const saved = draft.intent && next.find(row => row.client_attempt_id === draft.intent?.attempt_id)
      if (saved) {
        updateDraft(emptyDraft())
        openAttempt(saved.id)
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason))
    } finally {
      pending.current = false
      setBusy(null)
    }
  }

  async function review(row: QuizAttempt, itemId: string, verdict: 'correct' | 'incorrect') {
    if (pending.current) return
    pending.current = true
    setBusy('review')
    setError('')
    try {
      const saved = await studyRequest<QuizAttempt>(`${path}/attempts/${encodeURIComponent(row.id)}/review`, workspace, { item_id: itemId, verdict })
      focusOnResult.current = true
      setAttempts(rows => rows.map(current => current.id === saved.id ? saved : current))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason))
    } finally {
      pending.current = false
      setBusy(null)
    }
  }

  function changeResponse(value: string) {
    if (item && !draft.intent) updateDraft({ ...draft, responses: { ...draft.responses, [item.item_id]: value } })
  }

  function move(next: number) {
    focusOnQuestion.current = true
    updateDraft({ ...draft, index: next })
  }

  return <div className="space-y-4 p-4">
    {attempt ? <>
      <h4 ref={resultHeading} tabIndex={-1} className="font-semibold outline-none">{copy('作答结果', 'Quiz results')}</h4>
      <Score attempt={attempt} announce />
      <ol className="space-y-3">
        {attempt.answers.map(answer => {
          const question = quiz.items.find(row => row.item_id === answer.item_id)
          if (!question) return null
          const verdict = answer.review?.verdict ?? answer.verdict
          return <li key={answer.item_id} className={`space-y-2 rounded-xl border p-3 text-sm ${practiceVerdictTone[verdict] ?? ''}`}>
            <p className="font-semibold">{question.prompt}</p>
            <p>{studio.practice.verdicts[verdict]}</p>
            {answer.review && <p className="text-xs">{studio.practice.markedByYou}</p>}
            <p className="whitespace-pre-wrap break-words">{studio.practice.answerLabel} · {quizResultValue(answer.response, question.kind, copy)}</p>
            <p className="whitespace-pre-wrap break-words">{studio.practice.expected} · {quizResultValue(question.answer, question.kind, copy)}</p>
            {question.explanation && <p className="whitespace-pre-wrap break-words">{question.explanation}</p>}
            <div className="flex flex-wrap gap-2">
              <OutputCitation reference={question} open={openCitation} />
              {verdict === 'needs_review' && <>
                <button type="button" className={secondaryClass} disabled={Boolean(busy)}
                  onClick={() => void review(attempt, question.item_id, 'correct')}>{studio.practice.markCorrect}</button>
                <button type="button" className={secondaryClass} disabled={Boolean(busy)}
                  onClick={() => void review(attempt, question.item_id, 'incorrect')}>{studio.practice.markIncorrect}</button>
              </>}
            </div>
          </li>
        })}
      </ol>
      <div className="flex flex-wrap gap-2">
        {unsettled ? <button className={primaryClass} type="button" disabled={Boolean(busy)} onClick={() => {
          focusOnQuestion.current = true; setReading(undefined)
        }}>{copy('继续草稿', 'Continue draft')}</button> : <>
          {attempt.redo_items?.length > 0 && <button className={primaryClass} type="button" disabled={Boolean(busy)}
            onClick={() => begin(attempt.id)}>{copy('只重做错题', 'Redo incorrect answers')}</button>}
          <button className={secondaryClass} type="button" disabled={Boolean(busy)}
            onClick={() => begin()}>{copy('重新作答', 'Start a new attempt')}</button>
        </>}
      </div>
    </> : item ? <div className="space-y-3">
      {draft.redoOf && <p className="text-sm">{copy('重做错题', 'Redo incorrect answers')}</p>}
      <p role="status" className="text-xs tabular-nums text-[var(--muted-foreground)]">{studio.practice.counter(index + 1, questions.length)} · {copy(`已答 ${completed} 题`, `${completed} answered`)}</p>
      <h4 ref={prompt} tabIndex={-1} className="break-words font-semibold outline-none">{item.prompt}</h4>
      {item.kind === 'choice' || item.kind === 'truefalse' ?
        <fieldset className="space-y-2" disabled={Boolean(draft.intent || busy)}>
          <legend className="sr-only">{studio.practice.answerLabel}</legend>
          {(item.kind === 'truefalse' ? ['true', 'false'] : item.options ?? []).map((choice, number) =>
            <label className="flex min-h-11 cursor-pointer items-center gap-2 rounded-lg border border-[var(--border)] px-3 text-sm hover:bg-[var(--muted)]/60"
              key={`${choice}:${number}`}>
              <input type="radio" className="accent-[var(--studio-accent)]" name={inputId} checked={response === choice}
                value={choice} onChange={() => changeResponse(choice)} />
              {item.kind === 'truefalse' ? choice === 'true' ? copy('正确', 'True') : copy('错误', 'False') : choice}
            </label>)}
        </fieldset> :
        <PracticeAnswerInput aria-label={studio.practice.answerLabel} value={response} maxLength={1000}
          readOnly={Boolean(draft.intent || busy)} onChange={event => changeResponse(event.target.value)}
          onKeyDown={event => {
            if (!event.nativeEvent.isComposing && event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
              event.preventDefault()
              if (completed === questions.length) void submit()
              else if (index + 1 < questions.length) move(index + 1)
            }
          }} />}
      <PracticePager previous={index > 0 ? copy('上一题', 'Previous question') : undefined}
        next={index + 1 < questions.length ? copy('下一题', 'Next question') : undefined}
        onPrevious={() => move(index - 1)} onNext={() => move(index + 1)} highlightNext={Boolean(response.trim())}
        disabled={Boolean(busy)} />
      <button type="button" className={primaryClass} aria-busy={busy === 'submit'} disabled={Boolean(busy) || (!draft.intent && completed !== questions.length)}
        onClick={() => void submit()}>{busy === 'submit' ? studio.practice.submitting : draft.intent ? copy('重试提交', 'Retry submission') : copy('提交作答', 'Submit answers')}</button>
    </div> : <p role="status">{copy('这组错题已不可重做。可查看最新作答记录。', 'These answers are no longer available to redo. Check the latest attempt.')}</p>}
    {error && <div role="alert" className="space-y-2 text-sm text-[var(--destructive)]">
      <p>{error}</p><button type="button" className={secondaryClass} disabled={Boolean(busy)}
        onClick={() => void refreshAttempts()}>{copy('刷新作答记录', 'Refresh attempts')}</button>
      {rejected && <button type="button" className={secondaryClass} onClick={() => {
        updateDraft({ ...draft, intent: undefined }); setRejected(false); setError('')
      }}>{copy('修改作答', 'Edit answers')}</button>}
    </div>}
    {busy === 'review' && <p role="status" className="text-sm">{studio.practice.marking}</p>}
    {attempts.length > 0 && <details className="rounded-lg border border-[var(--border)] px-3">
      <summary className="min-h-11 cursor-pointer py-3 text-sm font-medium">{copy('作答记录', 'Attempt history')}</summary>
      <ul className="space-y-2 pb-3">
        {[...attempts].reverse().map(row => <li key={row.id}>
          <button type="button" className={`${secondaryClass} w-full flex-col items-start`} aria-pressed={reading === row.id}
            disabled={Boolean(busy)} onClick={() => openAttempt(row.id)}>
            {outputDate(row.submitted_at, language, copy('时间未知', 'Time unknown'))}
            {row.redo_of && <span className="text-xs text-[var(--muted-foreground)]">{copy('错题重做', 'Redo')}</span>}
            <Score attempt={row} />
          </button>
        </li>)}
      </ul>
    </details>}
  </div>
}

function Score({ attempt, announce }: { attempt: QuizAttempt; announce?: boolean }) {
  const { copy } = useSpaceCopy()
  const { correct = 0, incorrect = 0, needs_review: pending = 0 } = attempt.states ?? attempt.summary ?? {}
  return <span className="block text-sm" role={announce ? 'status' : undefined}>
    {copy(`正确 ${correct} · 错误 ${incorrect} · 待复核 ${pending}`, `${correct} correct · ${incorrect} incorrect · ${pending} to review`)}
  </span>
}

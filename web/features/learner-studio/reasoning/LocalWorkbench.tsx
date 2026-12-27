'use client'

import dynamic from 'next/dynamic'
import { useRouter } from 'next/navigation'
import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from 'react'
import { captureClientBoundary } from '@/lib/client-cache'
import { questionDraftHref } from '@/lib/learner-composer'
import { randomUuid } from '@/lib/random-uuid'
import {
  LabError, labFailure, runLabStep, type LabArtifact, type LabChange,
  type LabFailure, type LabInput, type LabRule, type LabStep,
} from '@/lib/reasoning-labs-api'
import { flushConversationDraft, studioConversationHref } from '@/lib/studio-conversation'
import type { StudyTarget } from '@/lib/workbench-entry'
import { courseSourceHref } from '@/lib/workbench-routes'
import { packs, type PackId } from '@/lib/reasoning-packs'
import { PackPicker } from './PackPicker'
import { entryCopy } from '../launch/entry-copy'
import { useSpaceCopy } from '../space-copy'
import { DecisionCard } from './DecisionCard'
import { MaskedLine, SourceStage, type Selection } from './SourceStage'
import { SplitLearnerWorkbench } from './SplitLearnerWorkbench'
import { labCopy, labDraft } from './copy'
import styles from './workbench.module.css'

export interface LocalProps {
  target: StudyTarget
  scan?: boolean
  filename?: string
  onClose: (originalPage?: number) => void
  onReload?: () => void
  onAccessDenied?: () => void
}

const TripClocks = dynamic(() => import('./widgets/TripClocks'))
const FrequencyGrid = dynamic(() => import('./widgets/FrequencyGrid'))
const LogicWitness = dynamic(() => import('./widgets/LogicWitness'))
const CounterexampleStage = dynamic(() => import('./CounterexampleStage'))

export function LabStage({ artifact, onChange, answer = '' }: {
  artifact: LabArtifact; onChange: (change: LabChange) => void; answer?: string
}) {
  const copy = labCopy[useSpaceCopy().language]
  const props = { copy, onChange }
  return <div className={styles.paper}>
    {artifact.kind === 'trip' && <TripClocks {...props} artifact={artifact} />}
    {artifact.kind === 'grid' && <FrequencyGrid {...props} artifact={artifact} />}
    {artifact.kind === 'logic' && <LogicWitness {...props} artifact={artifact} />}
    {artifact.kind !== 'cloze' && artifact.kind !== 'trip' && artifact.kind !== 'logic' && artifact.kind !== 'grid' &&
      <CounterexampleStage artifact={artifact} copy={copy} />}
    {artifact.kind === 'cloze' && <MaskedLine copy={copy} artifact={artifact} answer={answer} />}
  </div>
}

type RunProps = LocalProps & {
  select: (id: PackId) => void
  pickerTrigger: RefObject<HTMLButtonElement | null>
  initial: LabInput
  selection?: Selection
  choose: (next: boolean) => void
}

function Run({ initial, select, pickerTrigger, target, selection, choose, onClose, onReload, filename, onAccessDenied }: RunProps) {
  const router = useRouter()
  const { language } = useSpaceCopy()
  const t = labCopy[language]
  const title = target.kind === 'pack' ? entryCopy[language][target.id as PackId] : t.source
  const [runId] = useState(randomUuid)
  const revision = useRef(0)
  const statusRef = useRef<HTMLSpanElement>(null)
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  const [step, setStep] = useState<LabStep>({ input: initial })
  const [receipt, setReceipt] = useState<{ step: LabStep; artifact: LabArtifact }>()
  const [failure, setFailure] = useState<{ step: LabStep; reason: LabFailure }>()
  const [history, setHistory] = useState<LabStep[]>([])
  const [answer, setAnswer] = useState('')
  const [staging, setStaging] = useState(false)
  const [draftError, setDraftError] = useState(false)
  const error = failure?.step === step ? failure.reason : undefined
  const artifact = receipt?.step === step ? receipt.artifact : undefined
  const pending = !error && !artifact
  const last = error === 'offline' ? receipt?.artifact : undefined

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    const boundary = captureClientBoundary()
    const current = () => !signal.aborted && boundary.isCurrent()
    async function run() {
      // Strict Mode can dispose an opening before its first request starts.
      await Promise.resolve()
      if (!current()) return
      const a = await runLabStep(step, runId, language, () => ++revision.current, signal, current)
      if (a.kind === 'cloze' && (!selection || a.view.left !== selection.left || a.view.right !== selection.right ||
          (a.comparison && a.comparison.original !== selection.original))) throw new LabError('conflict')
      if (current()) setReceipt({ step, artifact: a })
    }
    void run().catch(e => {
      if (!current()) return
      const reason = labFailure(e)
      if (reason === 'gone' && selection) onAccessDenied?.()
      if (reason !== 'offline') setReceipt(undefined)
      if (reason === 'gone' || reason === 'conflict') { setAnswer(''); setHistory([]) }
      setFailure({ step, reason })
    })
    return () => controller.abort()
  }, [step, runId, language, selection, onAccessDenied])

  function revise(change: LabChange, rule: LabRule | null, rerun = false) {
    if (!artifact || staging) return
    setHistory(stack => [...stack.slice(-19), { input: step.input, rerun: !!artifact.comparison }])
    setStep({ input: { ...step.input, change, rule }, rerun })
    setAnswer('')
    setDraftError(false)
  }
  function undo() {
    const previous = history.at(-1)
    if (!previous) return
    setStep(previous)
    setHistory(history.slice(0, -1))
    setAnswer('')
  }

  async function ask(a: LabArtifact) {
    if (staging) return
    setStaging(true)
    setDraftError(false)
    const boundary = captureClientBoundary()
    const { workspace } = boundary
    const assertCurrent = () => {
      boundary.assertCurrent()
      if (!mounted.current) throw new DOMException('Closed', 'AbortError')
    }
    const href = target.kind === 'page'
      ? courseSourceHref({ ...target, page: selection!.origin.page }, workspace)
      : studioConversationHref({ workspace, scope: 'general', returnTo: '/studio' })
    try {
      await flushConversationDraft()
      assertCurrent()
      const url = await questionDraftHref(href, labDraft(a, t, filename ?? title, answer), workspace, assertCurrent)
      assertCurrent()
      router.replace(url)
    } catch {
      if (boundary.isCurrent()) { setStaging(false); setDraftError(true) }
    }
  }

  const status = error ? t[error] : pending ? (step.binding || step.rerun ? t.checking : t.preparing) :
    selection ? (artifact?.comparison ? t.verified : t.masked) : artifact?.comparison ? t.checked : t.ready
  // Preserve the same 100 book cells and SVG during a request, but retire the old answers.
  const preview = pending && receipt ? { ...receipt.artifact, change: step.input.change, comparison: undefined, prompt: t.pending } : null
  const visible = artifact ?? last ?? preview
  return <SplitLearnerWorkbench header={<>
    <h1>{title}{filename && ` · ${filename}`}</h1>
    {target.kind === 'pack' && <PackPicker current={target.id as PackId} select={select} trigger={pickerTrigger} disabled={staging} />}
  </>} onClose={() => onClose()}
    status={<span ref={statusRef} tabIndex={-1} role="status">{t.local} · {status}</span>}
    stage={visible ? <div aria-busy={pending} inert={!!last || staging}>
      {last && <h2 className={styles.last}>{t.last}</h2>}
      <LabStage artifact={visible} answer={answer} onChange={change => revise(change, step.input.rule)} />
    </div> : <div className={styles.paper} aria-busy={pending}>{status}</div>}
    right={<>
      {error && <p role="alert">{t[error]}</p>}
      {last && answer && <p>{t.predict} · {answer}</p>}
      {artifact && <div inert={staging}>
        <DecisionCard artifact={artifact} copy={t} answer={answer} setAnswer={setAnswer}
          pendingFocus={statusRef}
          reveal={() => setStep({ input: step.input, binding: artifact.binding_ref })}
          revise={rule => revise(step.input.change, rule, true)} />
      </div>}
      <div className={styles.actions}>
        {error === 'offline' && <button type="button" className={styles.primary} onClick={() => setStep({ ...step })}>{t.retry}</button>}
        {error === 'conflict' && <button type="button" onClick={() => {
          if (onReload) { onClose(); onReload() } else setStep({ input: initial })
        }}>{t.reload}</button>}
        {history.length > 0 && !pending && <button type="button" disabled={staging} onClick={undo}>{t.undo}</button>}
        {selection && !pending && error !== 'gone' && error !== 'conflict' && !staging && <>
          <button type="button" onClick={() => choose(false)}>{t.choose}</button>
          {selection.multiple && <button type="button" onClick={() => choose(true)}>{t.next}</button>}
          <button type="button" onClick={() => onClose(selection.origin.page)}>{t.show}</button>
        </>}
      </div>
      {artifact && <button type="button" className={styles.ask} disabled={staging} onClick={() => void ask(artifact)}>
        {staging ? t.draft : t.ask} <span aria-hidden>↗</span>
      </button>}
      {draftError && <p role="alert">{t.draftError}</p>}
    </>} />
}

export default function LocalWorkbench(props: LocalProps) {
  const { language } = useSpaceCopy()
  const [selection, setSelection] = useState<Selection>()
  const [index, setIndex] = useState(0)
  const [manual, setManual] = useState(false)
  const { scan, onClose, onReload } = props
  const [selected, select] = useState<PackId>()
  const pickerTrigger = useRef<HTMLButtonElement>(null)
  useLayoutEffect(() => {
    // Changing the keyed run removes the old trigger. Hand off once, before the request resolves.
    if (selected && document.activeElement === document.body) pickerTrigger.current?.focus({ preventScroll: true })
  }, [selected])
  const target = props.target.kind === 'pack' && selected
    ? { kind: 'pack' as const, id: selected, rev: 1 }
    : props.target
  function choose(next: boolean) {
    setManual(!next)
    if (next) setIndex(index + 1)
    setSelection(undefined)
  }
  if (target.kind === 'page' && !selection) return <SourceStage key={index} target={target} scan={!!scan} copy={labCopy[language]}
    index={index} manual={manual} onPick={setSelection} onNext={() => choose(true)}
    onClose={onClose} onAccessDenied={props.onAccessDenied} onReload={() => { onClose(); onReload?.() }} />
  const initial: LabInput = target.kind === 'pack'
    ? { origin: target, change: packs[target.id as PackId]?.changes[0], rule: null }
    : { origin: selection!.origin, change: 'cloze', rule: null }
  return <Run {...props} target={target} select={select} pickerTrigger={pickerTrigger}
    key={language + (target.id ?? "")} initial={initial} selection={selection} choose={choose} />
}

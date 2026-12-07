'use client'

import Link from 'next/link'
import { useRouter, useSearchParams } from 'next/navigation'
import { useEffect, useState, useSyncExternalStore } from 'react'
import { useTranslation } from 'react-i18next'
import { ArrowLeft, BookOpenCheck, Database, LibraryBig, NotebookPen, PenLine, Search, Sparkles } from 'lucide-react'
import { FeaturePage, PageHeader } from '@/components/layout/FeaturePage'
import { PRODUCT_NAME } from '@/lib/product-brand'
import { fetchAuthStatus } from '@/lib/auth'
import { recoveryPrincipal, RECOVERY_PRINCIPAL_CHANGED } from '@/lib/recovery-principal'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import { getManualAttempt, getManualSummary, listManualAttempts, type ManualAttempt, type ManualSummary } from '@/lib/manual-study-api'
import { useTaskBoard } from '@/lib/task-board-store'
import { listStudyDrafts, type DraftIdentity } from '@/lib/manual-study-drafts'
import { ManualPractice, RATING_LABELS } from './ManualPractice'
import { ManualNotes } from './ManualNotes'
import { DataTools } from './DataTools'
import { StudyLibrary, ExerciseDetail } from './StudyLibrary'
import { AttemptNoteAction } from './AttemptNoteAction'
import { StudyRelationsPanel } from './StudyLinks'
import { TodayCourses } from './TodayCourses'
import { TodayQuickAsk } from './TodayQuickAsk'
import { useTodayRoute, buttonClass, primaryClass, compactClass, panelClass, eyebrowClass, sectionTitleClass, StudyFailure, dateLabel } from './shared'

function subscribeIdentity(listener: () => void) {
  window.addEventListener(RECOVERY_PRINCIPAL_CHANGED, listener)
  return () => window.removeEventListener(RECOVERY_PRINCIPAL_CHANGED, listener)
}
export const TODAY_TABS = [
  { view: 'overview', label: 'Overview', icon: BookOpenCheck },
  { view: 'practice', label: 'Start practice', icon: PenLine },
  { view: 'note', label: 'Write a note', icon: NotebookPen },
  { view: 'library', label: 'Manual exercise library', icon: LibraryBig },
  { view: 'search', label: 'Find notes and exercises', icon: Search },
  { view: 'data', label: 'Data and browser drafts', icon: Database },
] as const

function TodayHeader({ view, navigate }: { view: string; navigate: (view?: string, values?: Record<string, string>) => void }) {
  const { t } = useTranslation()
  const activeView = view === 'history' || view === 'attempt' || view === 'exercise' ? 'practice' : view
  return <header className="min-w-0">
    {view !== 'overview' ? <div className="flex items-center justify-between gap-4">
      <div className="min-w-0">
        <p className={eyebrowClass}>{PRODUCT_NAME} · {t('Today')}</p>
        <h1 className="mt-1 break-words font-serif text-xl font-semibold tracking-[-0.01em] text-[var(--foreground)] sm:text-2xl">{t('Today’s learning')}</h1>
      </div>
      <button type="button" className="inline-flex min-h-10 shrink-0 items-center gap-1.5 rounded-xl px-3 text-xs font-medium text-[var(--muted-foreground)] transition-colors hover:bg-[var(--muted)]/60 hover:text-[var(--foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]" onClick={() => navigate()}>
        <ArrowLeft size={14} aria-hidden />{t('Back to today')}
      </button>
    </div> : <div className="max-w-3xl">
      <p className={eyebrowClass}>{PRODUCT_NAME} · {t('Today')}</p>
      <h1 className="mt-2 text-balance font-serif text-3xl font-semibold leading-tight tracking-[-0.02em] text-[var(--foreground)] sm:text-4xl">{t('Today’s learning')}</h1>
      <p className="mt-3 max-w-2xl text-sm leading-7 text-[var(--muted-foreground)] sm:text-base">{t('Practice, reflect, and keep your learning notes — in any subject.')}</p>
    </div>}
    <nav aria-label={t('Today’s learning')} className={`-mx-4 flex gap-1 overflow-x-auto border-b border-[var(--border)] px-4 [scrollbar-width:none] sm:mx-0 sm:px-0 [&::-webkit-scrollbar]:hidden ${view ? 'mt-3' : 'mt-6'}`}>
      {TODAY_TABS.map(tab => {
        const Icon = tab.icon
        const active = activeView === tab.view
        return <button key={tab.view || 'overview'} type="button" aria-current={active ? 'page' : undefined} onClick={() => navigate(tab.view)} className={`relative inline-flex min-h-11 shrink-0 items-center gap-2 border-b-2 px-2.5 text-[13px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--ring)] sm:px-3 ${active ? 'border-[var(--primary)] text-[var(--foreground)]' : 'border-transparent text-[var(--muted-foreground)] hover:text-[var(--foreground)]'}`}>
          <Icon size={15} strokeWidth={1.7} aria-hidden className={active ? 'text-[var(--primary)]' : ''} />
          {t(tab.label)}
        </button>
      })}
    </nav>
  </header>
}

export function TodayStudy() {
  const { t } = useTranslation()
  const query = useSearchParams()
  const router = useRouter()
  const hasView = Boolean(query.get('view'))
  const queryString = query.toString()
  const account = useSyncExternalStore(subscribeIdentity, recoveryPrincipal, () => null)
  const [authResolved, setAuthResolved] = useState(false)
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    if (!hasView && !new URLSearchParams(window.location.search).get('view')) {
      router.replace('/studio' + (queryString ? '?' + queryString : ''))
    }
  }, [hasView, queryString, router])
  useEffect(() => {
    if (!hasView) return
    let alive = true
    fetchAuthStatus().finally(() => { if (alive) setAuthResolved(true) })
    return () => { alive = false }
  }, [retry, hasView])
  const workspace = query.get('dt_workspace') ?? query.get('workspace') ?? activeWorkspaceId()
  if (!hasView) return null
  if (!account) return <FeaturePage><PageHeader title={t('Today’s learning')} /><p role="status">{authResolved ? t('Your account could not be verified. Drafts and learning records stay closed until it is available.') : t('Checking account…')}</p>{authResolved && <button className={`${buttonClass} mt-4`} onClick={() => { setAuthResolved(false); setRetry(n => n + 1) }}>{t('Retry')}</button>}</FeaturePage>
  // Account changes discard mounted private state even when the URL is unchanged.
  return <ScopedToday key={JSON.stringify([account, workspace])} identity={{ account, workspace, kind: 'attempt' }} />
}

function ScopedToday({ identity }: { identity: DraftIdentity }) {
  const query = useSearchParams()
  const navigate = useTodayRoute(identity.workspace)
  const view = query.get('view') || 'overview'
  const exercise = query.get('exercise') || undefined
  const notebook = query.get('notebook') || undefined
  const record = query.get('record') || undefined
  const fromAttempt = query.get('from_attempt') || undefined
  const fromNote = query.get('from_note') || undefined
  const fromNotebook = query.get('from_notebook') || undefined
  const relatedNote = fromNote && fromNotebook ? { notebook_id: fromNotebook, record_id: fromNote } : undefined
  let content
  if (view === 'practice') {
    const task = query.get('task')
    const draftId = query.get('draft')
    const onSaved = () => navigate('library', { status: 'all' })
    const onDone = () => navigate('overview')
    content = task ? <TaskPractice key={task} task={task} identity={identity} onSaved={onSaved} onDone={onDone} /> :
      <ManualPractice key={`practice:${exercise || fromNote || draftId || query.get('kind') || 'new'}`}
        identity={{ ...identity, entity: draftId ? 'mistake:' + draftId : query.get('kind') === 'mistake' ? 'mistake' : undefined }}
        exerciseId={exercise} relatedNote={relatedNote} mistake={query.get('kind') === 'mistake'} onSaved={onSaved} onDone={onDone} />
  }
  else if (view === 'note') content = <ManualNotes key={`note:${notebook || ''}:${record || ''}:${fromAttempt || ''}`} identity={identity} notebookId={notebook} recordId={record} fromAttempt={fromAttempt} onSelectNotebook={id => navigate('note', { ...(id ? { notebook: id } : {}), ...(fromAttempt ? { from_attempt: fromAttempt } : {}) })} onDone={() => navigate()} />
  else if (view === 'history') content = <AttemptHistory key={exercise || 'all'} identity={identity} exerciseId={exercise} navigate={navigate} />
  else if (view === 'attempt' && query.get('attempt')) content = <AttemptDetail key={query.get('attempt')} id={query.get('attempt')!} identity={identity} navigate={navigate} />
  else if (view === 'library') content = <StudyLibrary key={JSON.stringify([query.get('status'), query.get('tag')])} identity={identity} navigate={navigate} initialStatus={query.get('status') || 'all'} initialTag={query.get('tag') || ''} />
  else if (view === 'search') content = <StudyLibrary identity={identity} navigate={navigate} search />
  else if (view === 'exercise' && exercise) content = <ExerciseDetail key={exercise} id={exercise} identity={identity} navigate={navigate} />
  else if (view === 'data') content = <DataTools identity={identity} onDone={() => navigate()} />
  else content = <TodayOverview identity={identity} navigate={navigate} />
  return <FeaturePage>
    <TodayHeader view={view} navigate={navigate} />
    <div className="pt-7">{content}</div>
  </FeaturePage>
}

function TaskPractice({ task, identity, onSaved, onDone }: { task: string; identity: DraftIdentity; onSaved: () => void; onDone: () => void }) {
  const { t } = useTranslation()
  const { board, error } = useTaskBoard()
  if (!board && !error) return <p role="status">{t('Loading exercise…')}</p>
  const card = board?.cards.find(item => item.id === task && (item.workspace_id ?? '') === identity.workspace)
  if (!card) return <div role="alert"><p>{t('Task unavailable')}</p><button type="button" className={buttonClass} onClick={onDone}>{t('Back to today')}</button></div>
  const note = card.note.trim()
  const question = note.startsWith(card.title.trim()) ? note : [card.title, note].filter(Boolean).join('\n\n')
  return <ManualPractice identity={{ ...identity, entity: 'task:' + task }} question={question}
    mistake={card.kind === 'exam'} onSaved={onSaved} onDone={onDone} />
}

function TodayOverview({ identity, navigate }: { identity: DraftIdentity; navigate: (view?: string, values?: Record<string, string>) => void }) {
  const { t } = useTranslation()
  const [summary, setSummary] = useState<ManualSummary>()
  const [error, setError] = useState<unknown>(null)
  const [loading, setLoading] = useState(true)
  const [reload, setReload] = useState(0)
  const [drafts] = useState(() => listStudyDrafts(identity.account, identity.workspace))
  useEffect(() => {
    let alive = true
    const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone
    getManualSummary(timezone, identity.workspace).then(data => { if (alive) setSummary(data) })
      .catch(err => { if (alive) setError(err) }).finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [identity.workspace, reload])
  return <div className="space-y-7">
    <section aria-label={t('Ask')} className="relative overflow-hidden rounded-2xl border border-[var(--border)] bg-[var(--muted)]/25 p-5 sm:p-7">
      <div className="pointer-events-none absolute -right-10 -top-14 h-44 w-44 rounded-full bg-[var(--primary)]/10 blur-2xl" aria-hidden />
      <p className={`flex items-center gap-2 ${eyebrowClass}`}><Sparkles size={13} aria-hidden />{t('Ask')}</p>
      <div className="relative mt-3 max-w-3xl"><TodayQuickAsk /></div>
    </section>
    <TodayCourses />
    {drafts.length > 0 && <section className={panelClass}><h2 className="text-base font-semibold">{t('Continue a draft')}</h2><ul className="mt-3 divide-y divide-[var(--border)]">{drafts.map(draft => <li key={draft.key}><button className="flex min-h-12 w-full min-w-0 items-center justify-between gap-4 rounded-lg px-2 py-3 text-left transition-colors hover:bg-[var(--muted)]/45 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]" onClick={() => navigate(draft.identity.kind === 'attempt' ? 'practice' : 'note', draft.identity.kind === 'attempt' ? (draft.identity.entity?.startsWith('task:') ? { task: draft.identity.entity.slice(5) } : draft.identity.entity?.startsWith('mistake:') ? { kind: 'mistake', draft: draft.identity.entity.slice(8) } : draft.identity.entity === 'mistake' ? { kind: 'mistake' } : draft.identity.entity?.startsWith('note:') && draft.entry.data.relatedNotes?.[0] ? { from_notebook: draft.entry.data.relatedNotes[0].notebook_id, from_note: draft.entry.data.relatedNotes[0].record_id } : draft.identity.entity && draft.identity.entity !== 'new' ? { exercise: draft.identity.entity } : {}) : { ...(draft.identity.entity?.startsWith('attempt:') ? { from_attempt: draft.identity.entity.slice(8) } : {}), ...(draft.identity.notebook ? { notebook: draft.identity.notebook } : {}), ...(draft.identity.record && draft.identity.record !== 'new' ? { record: draft.identity.record } : {}) })}><span className="min-w-0 break-words text-sm font-medium">{draft.entry.data.title || draft.entry.data.question || t('Untitled draft')}</span><span className="shrink-0 rounded-full bg-[var(--muted)] px-2.5 py-1 text-[11px] text-[var(--muted-foreground)]">{draft.identity.kind === 'attempt' ? t('Practice') : t('Note')}</span></button></li>)}</ul></section>}
    {loading && <p role="status">{t('Loading today’s learning…')}</p>}
    {Boolean(error) && <div className="space-y-3"><StudyFailure error={error} /><button className={buttonClass} onClick={() => { setLoading(true); setError(null); setReload(n => n + 1) }}>{t('Retry')}</button></div>}
    {summary && <>
      {(summary.errors?.length || Object.values(summary.counts_complete || {}).some(value => !value)) ? <p role="alert" className="text-sm">{t('Some notebooks could not be read. Results and counts are incomplete.')}</p> : null}
      <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-2xl border border-[var(--border)] bg-[var(--border)] sm:grid-cols-4">{[
        ['Today’s records', summary.stats.today_count], ['Due for review', summary.stats.due_count],
        ['Practice attempts', summary.stats.attempt_count], ['Learning notes', summary.stats.notes_count],
      ].map(([label, value]) => <div className="min-w-0 bg-[var(--card)] px-5 py-5" key={label}><dt className="text-xs leading-5 text-[var(--muted-foreground)]">{t(String(label))}</dt><dd className="mt-2 font-serif text-3xl font-semibold leading-none tabular-nums">{value === null ? <span className="text-base font-sans font-medium">{t('Incomplete')}</span> : value}</dd></div>)}</dl>
      <div className="grid min-w-0 gap-6 lg:grid-cols-[1.08fr_0.92fr]">
        <section className={panelClass}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className={sectionTitleClass}>{t('Due for review')}</h2>
            <button className={`${compactClass} shrink-0`} onClick={() => navigate('library', { status: 'due' })}>{t('View all due exercises')}</button>
          </div>
          <p className="mt-2 text-xs leading-6 text-[var(--muted-foreground)]">{t('Review dates follow your self-assessment, not AI grading.')}</p>
          {summary.due.length ? <ul className="mt-3 divide-y divide-[var(--border)]">{summary.due.map(item => <li key={item.id} className="min-w-0 py-4">
            <p className="whitespace-pre-wrap break-words text-sm leading-6">{item.question}</p>
            {item.topic && <p className="mt-1.5 break-words text-xs text-[var(--muted-foreground)]">{item.topic}</p>}
            <div className="mt-3 flex flex-wrap gap-2"><button className={`${buttonClass} min-h-9 px-3 py-1.5 text-xs`} onClick={() => navigate('practice', { exercise: item.id })}>{t('Review now')}</button><button className={`${compactClass} shrink-0`} onClick={() => navigate('history', { exercise: item.id })}>{t('Answer history')}</button></div>
          </li>)}</ul> : <p className="mt-4 text-sm leading-6 text-[var(--muted-foreground)]">{t('Nothing is due. Start a practice to build your review schedule.')}</p>}
        </section>
        <section className={panelClass}>
          <div className="flex flex-wrap items-center justify-between gap-2"><h2 className={sectionTitleClass}>{t('Recent learning notes')}</h2>{summary.recent_notes.length > 0 && <Link className={`${compactClass} shrink-0`} href={scopedUrl('/notebooks', identity.workspace)}>{t('Open notebooks')}</Link>}</div>
          {summary.recent_notes.length ? <ul className="mt-3 divide-y divide-[var(--border)]">{summary.recent_notes.map(note => <li key={`${note.notebook_id}:${note.id}`} className="min-w-0"><button className="group flex w-full min-w-0 flex-col gap-1 rounded-lg px-2 py-3 text-left transition-colors hover:bg-[var(--muted)]/45 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]" onClick={() => navigate('note', { notebook: note.notebook_id, record: note.id })}><span className="break-words text-sm font-medium leading-6 group-hover:text-[var(--primary)]">{note.title}</span><span className="break-words text-xs text-[var(--muted-foreground)]">{note.notebook_name}</span></button></li>)}</ul> : <div className="mt-4"><p className="text-sm leading-6 text-[var(--muted-foreground)]">{t('No learning notes yet. Write down an idea, a reading, or a question.')}</p><Link className={`${buttonClass} mt-4 min-h-9 px-3 py-1.5 text-xs`} href={scopedUrl('/notebooks', identity.workspace)}>{t('Open notebooks')}</Link></div>}
        </section>
      </div>
      <section className={panelClass}>
        <div className="flex flex-wrap items-center justify-between gap-3"><h2 className={sectionTitleClass}>{t('Recent practice')}</h2><button className={compactClass} onClick={() => navigate('history')}>{t('All answer history')}</button></div>
        {summary.recent_attempts.length ? <div className="mt-3 grid gap-2 sm:grid-cols-2">{summary.recent_attempts.map(attempt => <div key={attempt.id} className="min-w-0 rounded-xl bg-[var(--muted)]/30 p-4"><p className="line-clamp-3 break-words text-sm leading-6">{attempt.question}</p><button className={`${compactClass} mt-2`} onClick={() => navigate('history', { exercise: attempt.exercise_id })}>{t('Answer history')}</button></div>)}</div> : <p className="mt-4 text-sm leading-6 text-[var(--muted-foreground)]">{t('No practice attempts yet. Begin with a question from any subject.')}</p>}
      </section>
    </>}
  </div>
}

export function AttemptSnapshot({ attempt, language, identity, navigate, open }: { attempt: ManualAttempt; language: string; identity?: DraftIdentity; navigate?: (view?: string, values?: Record<string, string>) => void; open?: boolean }) {
  const { t } = useTranslation()
  return <details open={open} className="min-w-0 py-3"><summary className="min-h-11 cursor-pointer break-words text-sm leading-6"><span className="whitespace-pre-wrap">{attempt.question}</span><span className="mt-1 block text-xs text-[var(--muted-foreground)]">{dateLabel(attempt.created_at, language)} · {t('Version {{version}}', { version: attempt.revision })}</span></summary><dl className="mt-3 space-y-3 rounded-lg bg-[var(--muted)]/40 p-3 text-sm leading-7">{[[t('Topic (optional)'), attempt.topic], [t('Your answer'), attempt.answer], [t('Reflection'), attempt.reflection], [t('Self-assessment for scheduling'), t(RATING_LABELS[attempt.rating])]].map(([label, value]) => <div key={label}><dt className="font-medium">{label}</dt><dd className="whitespace-pre-wrap break-words">{value || '—'}</dd></div>)}</dl>{identity && navigate && <AttemptNoteAction attempt={attempt} identity={identity} navigate={navigate} />}</details>
}
function AttemptDetail({ id, identity, navigate }: { id: string; identity: DraftIdentity; navigate: (view?: string, values?: Record<string, string>) => void }) {
  const { t, i18n } = useTranslation()
  const [attempt, setAttempt] = useState<ManualAttempt>()
  const [error, setError] = useState<unknown>(null)
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    let alive = true
    getManualAttempt(id, identity.workspace).then(data => { if (alive) setAttempt(data) }).catch(err => { if (alive) setError(err) })
    return () => { alive = false }
  }, [id, identity.workspace, retry])
  return <div className="space-y-4"><section className={panelClass}><h2 className="text-lg font-semibold">{t('Answer history')}</h2><StudyFailure error={error} />{Boolean(error) && <button type="button" className={buttonClass} onClick={() => { setError(null); setRetry(value => value + 1) }}>{t('Retry')}</button>}{attempt ? <AttemptSnapshot attempt={attempt} language={i18n.language} identity={identity} navigate={navigate} open /> : !error && <p role="status">{t('Loading…')}</p>}</section>{attempt && <StudyRelationsPanel kind="attempt" id={id} workspace={identity.workspace} />}</div>
}
function AttemptHistory({ identity, exerciseId, navigate }: { identity: DraftIdentity; exerciseId?: string; navigate: (view?: string, values?: Record<string, string>) => void }) {
  const { t, i18n } = useTranslation()
  const [items, setItems] = useState<ManualAttempt[]>([])
  const [total, setTotal] = useState(0)
  const [offset, setOffset] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<unknown>(null)
  const [reload, setReload] = useState(0)
  useEffect(() => {
    let alive = true
    listManualAttempts(exerciseId, identity.workspace, offset).then(data => { if (alive) { setItems(data.items); setTotal(data.total) } })
      .catch(err => { if (alive) setError(err) }).finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [exerciseId, identity.workspace, offset, reload])
  return <section className={panelClass}><h2 className="text-lg font-semibold">{t('Answer history')}</h2>{exerciseId && <details className="my-3"><summary className="min-h-11 cursor-pointer text-sm">{t('Related learning')}</summary><StudyRelationsPanel kind="exercise" id={exerciseId} workspace={identity.workspace} /></details>}<p className="mt-2 text-sm text-[var(--muted-foreground)]">{t('Each entry keeps the question, answer, and reflection as they were saved.')}</p>{loading ? <p className="mt-4" role="status">{t('Loading…')}</p> : error ? <div className="mt-4 space-y-3"><StudyFailure error={error} /><button className={buttonClass} onClick={() => { setLoading(true); setError(null); setReload(n => n + 1) }}>{t('Retry')}</button></div> : <><div className="mt-4 divide-y divide-[var(--border)]">{items.map(item => <AttemptSnapshot key={item.id} attempt={item} language={i18n.language} identity={identity} navigate={navigate} />)}</div>{!items.length && <p className="mt-4 text-sm">{t('No practice attempts yet. Begin with a question from any subject.')}</p>}<div className="mt-4 flex flex-wrap gap-2"><button className={buttonClass} disabled={offset === 0} onClick={() => { setLoading(true); setError(null); setOffset(value => Math.max(0, value - 20)) }}>{t('Previous')}</button><button className={buttonClass} disabled={offset + items.length >= total} onClick={() => { setLoading(true); setError(null); setOffset(value => value + 20) }}>{t('Next')}</button></div></>}</section>
}

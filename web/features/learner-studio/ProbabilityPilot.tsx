'use client'

import Link from 'next/link'
import { useCallback, useEffect, useRef, useState } from 'react'
import { BookOpen, Check, RotateCcw } from 'lucide-react'
import Modal from '@/components/common/Modal'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import {
  courseMaterialOriginalUrl,
  getMaterialPage,
} from '@/lib/course-materials-api'
import type { CourseCitation } from '@/lib/course-citations'
import {
  advanceProbabilityPilot,
  clearProbabilityPilot,
  disputeProbabilityPilot,
  getProbabilityPilotStatus,
  pilotDelayedLock,
  probabilityPilotEligible,
  resolveProbabilityPilotDispute,
  revealProbabilityPilot,
  startProbabilityPilot,
  submitProbabilityPilotAnswer,
  type PilotActive,
  type PilotAttempt,
  type PilotCitation,
  type PilotConceptSummary,
  type PilotExplanation,
  type PilotItem,
  type PilotPayload,
  type PilotRevealMode,
  type PilotStage,
  type PilotStatus,
} from '@/lib/probability-pilot-api'
import { clearCourseValues, courseRecoveryKey, readCourseValue, storeCourseValue } from '@/lib/course-recovery'
import { randomUuid } from '@/lib/random-uuid'
import { ApiError } from '@/shared/api/errors'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import { CourseCitationDialog } from './CourseCitationDialog'
import { MaterialOriginalPdfViewer } from './MaterialOriginalPdfViewer'
import { StudioCard, StudioPill } from './StudioUI'
import { fieldClass, primaryClass, secondaryClass } from './shared'
import { usePilotDraft } from './usePilotDraft'
import { useSpaceCopy } from './space-copy'

type Copy = (zh: string, en: string) => string
type Language = 'zh' | 'en'

const PENDING_STAGES: readonly PilotStage[] = ['diagnostic', 'followup', 'new', 'delayed']
const READABLE_STATUSES = new Set(['ready', 'partial'])
const STALE_RELOAD_CODES = new Set([
  'stale_version',
  'stale_item',
  'stale_round',
  'stale_state',
  'retired_round',
  'no_active_round',
  'source_deleted',
  'material_not_readable',
  'already_answered',
  'unknown_material',
  'unknown_course',
])
const UNCERTAIN = 'uncertain'

interface PilotErrorInfo {
  code: string
  unlockAt?: string | null
  remainingSeconds?: number | null
}

interface Envelope {
  answer: string
  id: string
}

const STAGE_NOTES_EN: Record<string, string> = {
  '先别急着下结论，确认题目给的条件范围。': 'Check the given condition before drawing a conclusion.',
  '先核对判断独立性的依据。': 'Check how you would decide if the events are independent.',
  '看过帮助或重做后，暂不能确定上次错误的原因。': 'After help or a retry, the reason for the earlier mistake is still unclear.',
  '请先核对已知条件限定了哪些对象。': 'Check which outcomes meet the given condition.',
  '请先核对独立性的定义。': 'Review the definition of independence.',
  '这次范围选对了，可以再核对计算和输入。': 'You chose the right group this time. Check the calculation and your entry.',
  '判据选对了，请再核对原题的事件和数值。': 'You chose the right test. Check the events and numbers in the original question.',
  '原独立完成已失效，这道题仅可订正。': 'The earlier independent result no longer counts. This is a correction only.',
  '这道新题已独立完成。本组复测题已见过，不能再计隔天完成。': 'You solved this new question independently. The re-check in this set has already been seen and earns no further credit.',
  '已暂停这次判分，请先处理异议。': 'Scoring is paused. Resolve the dispute first.',
  '本次证据不足，未计入独立完成。': 'There is insufficient evidence of independent completion.',
  '这道题已见过，本次仅作订正。': 'You have seen this question before. This is a correction only.',
  '这道题需要再看，先核对关键步骤。': 'Review the key steps before trying another question.',
  '这道计为未验证，先看关键点。': 'This answer is unverified. Review the key idea.',
  '答对了，跳过讲解，直接试一道新题。': 'Correct — skipping the explanation and moving straight to a new question.',
  '先看关键点，再独立试一道新题。': 'Look at the key idea, then try a new question independently.',
  '先别急着下结论：确认题目给的条件范围。': 'Hold off on a conclusion: confirm which group the question gives as the condition.',
  '条件范围没有选对：看已知条件怎样决定分母。': 'The condition range was missed: check how the given condition sets the denominator.',
  '条件范围选对了，问题更可能在计算或读数；核对分子分母。': 'The condition range was right; the slip is more likely calculation or reading. Check the numerator and denominator.',
  '还没确定卡在哪里，先看关键点。': 'Not sure yet where the slip happened; look at the key idea first.',
  '你已独立做对一道新题。下次再试一次。': 'You solved a new question independently. Try again next time.',
  '这次使用了提示或答案，记录为提示后完成；可以再做一道独立新题。': 'A hint or answer was used, so this counts as completed with help. Try another independent question.',
  '这道计为未验证；看完关键点再做一道独立新题。': 'This question is unverified. Read the key idea, then try another independent question.',
  '这道记为需要再看；保留本次错误，看完关键点再做一道新题。': 'This one needs another look; the mistake is kept. Read the key idea, then try a new question.',
  '隔天仍独立做对了不同题。': 'You solved a different question independently after a day.',
  '这次使用了提示或答案，记录为提示后完成。': 'A hint or answer was used, so this counts as completed with help.',
  '这道计为未验证；先看关键点。': 'This question is unverified. Look at the key idea first.',
  '这次错了，记为需要再看；保留之前独立做对的证据。': 'This try was wrong, so it needs another look; the earlier independent success is kept.',
  '已撤销该次判断，可以重新作答。': 'That verdict was revoked; you can answer again.',
}

// Browser focus scrolling does not account for the sticky course header or
// bottom navigation. Only move the page when the focused content is obscured.
function keepInView(element: HTMLElement) {
  const target = element.closest('label') ?? element
  const rect = target.getBoundingClientRect()
  if (!rect.height) return
  const center = rect.left + rect.width / 2
  const obscured = [rect.top + 1, rect.bottom - 1].some(y => {
    if (y < 0 || y >= window.innerHeight) return true
    const hit = document.elementFromPoint?.(center, y)
    return hit && !target.contains(hit)
  })
  if (!obscured) return
  // scrollIntoView can move the document as well as the course's scroller,
  // shifting both navigation bars. Keep all motion inside the course.
  const scroller = target.closest<HTMLElement>('.dt-page-surface')
  if (!scroller) return
  const viewport = scroller.getBoundingClientRect()
  scroller.scrollTop += rect.top - viewport.top + (rect.height - viewport.height) / 2
}

function isPendingStage(stage: PilotStage | null | undefined): boolean {
  return Boolean(stage && PENDING_STAGES.includes(stage))
}

function stageNoteText(note: string, language: Language): string {
  if (!note) return ''
  if (language === 'zh') return note
  return STAGE_NOTES_EN[note] ?? note
}

function statusText(status: PilotStatus, ux: Copy): string {
  switch (status) {
    case 'unverified':
      return ux('未验证', 'Unverified')
    case 'assisted_complete':
      return ux('提示后完成', 'Completed with hint or answer')
    case 'independent_complete':
      return ux('本次独立完成', 'Independent this time')
    case 'delayed_retained':
      return ux('隔天仍能完成', 'Retained on next-day re-check')
    case 'needs_review':
      return ux('需要再看', 'Needs another look')
    case 'disputed':
      return ux('有异议 · 暂停计分', 'Disputed · scoring paused')
    case 'correction':
      return ux('订正 · 不计独立完成', 'Correction · no independent credit')
    case 'revoked':
      return ux('已撤销', 'Revoked')
    case 'not_scored':
    default:
      return ux('不计分', 'Not scored')
  }
}

function roleText(role: string, ux: Copy): string {
  switch (role) {
    case 'diagnostic':
      return ux('诊断题', 'Diagnostic')
    case 'followup':
      return ux('追问', 'Follow-up')
    case 'new':
      return ux('新题', 'New question')
    case 'delayed':
      return ux('隔天复测', 'Next-day re-check')
    default:
      return ux('练习', 'Practice')
  }
}

function stageHeading(stage: PilotStage, ux: Copy): string {
  switch (stage) {
    case 'diagnostic':
      return ux('先试一道', 'Try one first')
    case 'followup':
      return ux('再确认一下条件范围', 'Confirm the condition range')
    case 'new':
      return ux('独立新题 · 先不看提示', 'Independent question · try without hints')
    case 'explain':
      return ux('看关键点', 'Key idea')
    case 'explain_review':
      return ux('需要再看', 'Needs another look')
    case 'waiting_delayed':
      return ux('本次独立完成', 'Independent this time')
    case 'done':
      return ux('本轮完成', 'Round finished')
    case 'exhausted':
      return ux('本组练习已结束', 'End of this set')
    case 'delayed':
      return ux('隔天复测', 'Next-day re-check')
  }
}

function causeText(cause: string | null, fallback: string | null, language: Language, ux: Copy): string {
  if (language === 'zh') {
    if (fallback) return fallback
  }
  switch (cause) {
    case 'concept':
      return ux('建议核对概念', 'Review the concept')
    case 'calculation':
      return ux('建议核对计算或输入', 'Check the calculation or entry')
    case 'check':
      return ux('核对事件与数值', 'Check the events and numbers')
    case 'unverified':
      return ux('未确定', 'Not sure yet')
    case 'incorrect':
      return ux('本次做错', 'Incorrect this time')
    case 'assistance':
      return ux('使用了提示或答案', 'Used a hint or answer')
    case 'other':
      return ux('其他', 'Other')
    default:
      return fallback ?? ''
  }
}

function verdictText(attempt: PilotAttempt, ux: Copy): string {
  if (attempt.disputed) return ux('等待核对', 'Pending review')
  if (attempt.retired) return ux('旧题暂不判定', 'Earlier question under review')
  if (attempt.verdict === 'correct') return ux('答对了', 'Correct')
  if (attempt.verdict === 'unverified') return ux('标记为不确定', 'Marked uncertain')
  return ux('这次没选对', 'Not this one yet')
}

function displayStatus(attempt: PilotAttempt): PilotStatus {
  // Diagnostic/follow-up rows carry no mastery status on the server, but an
  // explicit "not sure" answer is still an unverified attempt, not a scored one.
  if (attempt.status === 'not_scored' && attempt.verdict === 'unverified') {
    return 'unverified'
  }
  return attempt.status
}

function formatTime(value: string | null | undefined, language: Language): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  // Student-facing times stop at the minute: seconds/fractional digits read
  // like raw server timestamps and add no scheduling value.
  return date.toLocaleString(language === 'zh' ? 'zh-CN' : 'en-US', {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
}

function pageLabel(citation: PilotCitation, ux: Copy): string {
  if (!citation.page) return ''
  if (citation.page_kind === 'slide') return ux(`第 ${citation.page} 张`, `Slide ${citation.page}`)
  if (citation.page_kind === 'block') return ux(`第 ${citation.page} 块`, `Block ${citation.page}`)
  return ux(`第 ${citation.page} 页`, `Page ${citation.page}`)
}

function citationToDialog(citation: PilotCitation): CourseCitation | null {
  if (
    citation.status !== 'verified' ||
    !citation.point_id ||
    !citation.material_id ||
    !citation.version ||
    !citation.page
  ) {
    return null
  }
  return {
    pointId: citation.point_id,
    title: citation.title || citation.filename || '',
    pageKind: citation.page_kind || 'page',
    page: citation.page,
    materialId: citation.material_id,
    version: citation.version,
    ...(citation.quote ? { quote: citation.quote } : {}),
    ...(citation.filename ? { filename: citation.filename } : {}),
  }
}

function errorInfo(error: unknown): PilotErrorInfo {
  if (error instanceof ApiError) {
    const lock = pilotDelayedLock(error)
    return {
      code: error.code,
      unlockAt: lock?.unlock_at ?? null,
      remainingSeconds: lock?.remaining_seconds ?? null,
    }
  }
  return { code: 'network_error' }
}

function errorText(info: PilotErrorInfo, language: Language, ux: Copy): string {
  switch (info.code) {
    case 'delayed_locked':
      return info.unlockAt
        ? ux(
            `隔天复测尚未解锁，最早在 ${formatTime(info.unlockAt, language)} 开放（需满 24 小时）。`,
            `The next-day re-check unlocks at ${formatTime(info.unlockAt, language)} (24 hours after the independent answer).`,
          )
        : ux(
            '隔天复测尚未满 24 小时，暂不能计入「隔天仍能完成」。',
            'The next-day re-check is not unlocked yet; 24 hours are required.',
          )
    case 'stale_version':
      return ux('讲义版本已变化，已重新载入当前状态。', 'The handout version changed; the current state was reloaded.')
    case 'stale_item':
    case 'stale_round':
    case 'stale_state':
    case 'retired_round':
    case 'no_active_round':
      return ux('练习进度已更新，已重新载入当前状态。', 'The practice position changed; the current state was reloaded.')
    case 'source_deleted':
      return ux('原讲义已删除，不能继续引用旧原文。', 'The original handout was deleted and cannot be quoted as current evidence.')
    case 'material_not_readable':
    case 'no_readable_material':
      return ux('当前没有可读的讲义。', 'No readable handout is available right now.')
    case 'draft_conflict':
      return ux('其他窗口已更新这道题。请先核对已保存内容。', 'Another window updated this question. Check the saved work first.')
    case 'draft_too_long':
      return ux('草稿超过 2000 字，未保存。', 'The draft is over 2,000 characters and was not saved.')
    case 'already_answered':
      return ux('这道题已经提交过，已载入结果。', 'This question was already submitted; its result was loaded.')
    case 'idempotency_conflict':
      return ux('提交编号冲突，请重新载入后再试。', 'The submission id conflicted; reload and try again.')
    case 'dispute_closed':
      return ux('该异议已经处理完毕。', 'This dispute was already resolved.')
    case 'attempt_revoked':
      return ux('这次判分已经撤销。', 'This verdict was already revoked.')
    case 'not_disputed':
      return ux('这次作答没有待处理的异议。', 'This attempt has no open dispute.')
    case 'invalid_answer':
      return ux('请先选择一个选项，或点「不确定」。', 'Choose an option, or select Not sure.')
    case 'confirm_required':
      return ux('需要确认后才能清除记录。', 'Confirmation is required before clearing records.')
    case 'study_data_busy':
      return ux('本机学习空间正忙，请稍后再试。', 'The local study space is busy; try again shortly.')
    case 'network_error':
      return ux('无法连接服务，请检查后重试。', 'Could not reach the server; check the connection and retry.')
    default:
      return ux(`操作未完成（${info.code}）。`, `The action did not complete (${info.code}).`)
  }
}

function modeBadge(payload: PilotPayload, ux: Copy): string {
  return payload.mode === 'sample'
    ? ux('原创示例 · 无需模型 · 固定教学分支', 'Original example · no model · fixed teaching branch')
    : ux('我的资料 · 本地材料 · 确定性判分（不调用云端模型）', 'My material · local handout · deterministic grading (no cloud model)')
}

function modeDescription(payload: PilotPayload, ux: Copy): string {
  return payload.mode === 'sample'
    ? ux(
        '内置原创示例题与固定讲解，不调用任何模型；可随时返回自由探索。',
        'Built-in original questions and fixed explanations, with no model calls; return to free exploration at any time.',
      )
    : ux(
        '题目与讲解为原创固定内容；原页引用只按当前讲义版本在本机核对。',
        'Questions and explanations are fixed original content; source quotes are verified locally against this handout version only.',
      )
}

function questionStem(text: string) {
  const [prompt, ...rows] = text.split('\n')
  if (!rows.length || !rows.every(row => row.includes(' | '))) return text
  const [headers, ...values] = rows.map(row => row.split(' | '))
  return (
    <>
      {prompt}
      <table className="mt-2 w-full table-fixed text-center text-sm">
        <thead><tr>{headers.map(header => <th scope="col" key={header}>{header}</th>)}</tr></thead>
        <tbody>{values.map(([group, ...cells]) => (
          <tr key={group} className="border-t border-[var(--border)]">
            <th scope="row">{group}</th>
            {cells.map((value, index) => <td key={headers[index + 1]}>{value}</td>)}
          </tr>
        ))}</tbody>
      </table>
    </>
  )
}

function HistoryList({
  history,
  language,
  ux,
}: {
  history: PilotAttempt[]
  language: Language
  ux: Copy
}) {
  if (!history.length) return null
  return (
    <details className="rounded-xl border border-[var(--border)] px-3 py-2 text-xs">
      <summary className="cursor-pointer font-medium">
        {ux(`练习记录（${history.length}）`, `Practice records (${history.length})`)}
      </summary>
      <ul className="mt-2 space-y-2">
        {history.map((row) => (
          <li key={row.attempt_id} className="border-t border-[var(--border)] pt-2 first:border-0 first:pt-0">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span className="font-medium">{roleText(row.role, ux)}</span>
              <span>{statusText(displayStatus(row), ux)}</span>
              {row.assisted && <span>{ux('使用过提示/答案', 'Used hint/answer')}</span>}
              {row.dispute_resolution === 'accept' && !row.revoked && (
                <span>{ux('原判已确认', 'Original verdict kept')}</span>
              )}
              <time dateTime={row.recorded_at} className="text-[var(--muted-foreground)]">
                {formatTime(row.recorded_at, language)}
              </time>
            </div>
            {row.retired && <p>{ux('旧版题意或选项已修订，原作答保留，判定未核实。', 'The old question was revised. Your original answer is kept and its verdict is unverified.')}</p>}
            {row.answer && (
              <p className="mt-0.5 leading-5 text-[var(--muted-foreground)]">
                {ux('作答：', 'Answer: ')}
                {row.answer !== UNCERTAIN && `${row.answer} · `}
                {ux(row.answer_text, row.answer_text_en ?? row.answer_text) || row.answer}
              </p>
            )}
            {!row.answer_withheld && !row.retired && row.expected_answer && row.explanation && (
              <details className="mt-1">
                <summary className="cursor-pointer">{ux('查看当时的讲解', 'Review original explanation')}</summary>
                <p>{row.expected_answer} · {ux(row.expected_answer_text ?? '', row.expected_answer_text_en ?? row.expected_answer_text ?? '')}</p>
                <p className="leading-5">{ux(row.explanation, row.explanation_en ?? row.explanation)}</p>
              </details>
            )}
          </li>
        ))}
      </ul>
    </details>
  )
}

function PageCitationDialog({
  courseId,
  citation,
  workspace,
  onClose,
}: {
  courseId: string
  citation: PilotCitation
  workspace?: string
  onClose: (changed: boolean) => void
}) {
  const { copy: ux } = useSpaceCopy()
  const materialId = citation.material_id ?? ''
  const version = citation.version ?? ''
  const page = citation.page ?? 0
  const quote = citation.quote ?? ''
  const hasTarget = Boolean(materialId && version && page)
  const [request, setRequest] = useState(0)
  const [state, setState] = useState<{
    loading: boolean
    text: string
    visualText: string
    visualRead?: boolean
    errorCode: 'version' | 'quote' | 'read' | null
  }>({
    loading: hasTarget,
    text: '',
    visualText: '',
    errorCode: hasTarget ? null : 'read',
  })

  useEffect(() => {
    let active = true
    if (!materialId || !version || !page) return () => { active = false }
    void getMaterialPage(courseId, materialId, page)
      .then((payload) => {
        if (!active) return
        const text = [payload.page.text, payload.page.visual_text].filter(Boolean).join('\n\n')
        const normalized = text.replace(/\s+/g, ' ')
        const normalizedQuote = quote.replace(/\s+/g, ' ').trim()
        const errorCode: 'version' | 'quote' | null = payload.version !== version || payload.page.number !== page
          ? 'version'
          : payload.page.status !== 'available' || !normalizedQuote || !normalized.includes(normalizedQuote)
            ? 'quote'
            : null
        setState({
          loading: false,
          text,
          visualText: payload.page.visual_text ?? '',
          visualRead: payload.page.visual_read,
          errorCode,
        })
      })
      .catch(() => {
        if (active) setState({ loading: false, text: '', visualText: '', errorCode: 'read' })
      })
    return () => { active = false }
  }, [courseId, materialId, version, page, quote, request])

  const close = () => onClose(state.errorCode === 'version' || state.errorCode === 'quote')
  return (
    <Modal isOpen onClose={close} title={ux('查看讲义原页', 'View original page')} width="xl">
      <div className="space-y-3 p-4">
        <p className="break-words text-sm font-medium leading-6">
          {citation.filename || ux('课程讲义', 'Course handout')}
          {citation.page ? ` · ${pageLabel(citation, ux)}` : ''}
        </p>
        {state.loading && (
          <p role="status" className="text-sm text-[var(--muted-foreground)]">
            {ux('正在读取原页…', 'Reading the original page…')}
          </p>
        )}
        {state.errorCode && (
          <p role="alert" className="rounded-xl border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-sm leading-6">
            {state.errorCode === 'version'
              ? ux('资料版本或页码已变化，原引用未核实。', 'The version or page changed. The original reference is unverified.')
              : state.errorCode === 'quote'
                ? ux('引文未能在此页核对，请重新检查所选资料。', 'Could not verify this quote. Check the selected handout.')
                : ux('原页读取失败，请稍后重试。', 'Could not read the original page. Try again later.')}
          </p>
        )}
        {state.errorCode === 'version' && (
          <button type="button" className={secondaryClass} onClick={close}>
            {ux('重新核对资料', 'Refresh handout details')}
          </button>
        )}
        {state.errorCode && state.errorCode !== 'version' && hasTarget && (
          <button type="button" className={secondaryClass} onClick={() => {
            setState({ loading: true, text: '', visualText: '', errorCode: null })
            setRequest(value => value + 1)
          }}>{ux('重试读取原页', 'Retry original page')}</button>
        )}
        {!state.loading && !state.errorCode && materialId && version && page > 0 && (
          <>
            {quote && !state.errorCode && (
              <blockquote className="border-l-2 border-[var(--ring)] pl-3 text-sm leading-7">
                {quote}
              </blockquote>
            )}
            <MaterialOriginalPdfViewer
              courseId={courseId}
              workspace={workspace}
              materialId={materialId}
              version={version}
              filename={citation.filename ?? undefined}
              page={page}
              visualRead={state.visualRead}
            >
              <p
                data-testid="pilot-page-text"
                className="whitespace-pre-wrap break-words rounded-xl bg-[var(--muted)]/30 p-3 text-sm leading-7"
              >
                {state.text || ux('本页未提取到文本。', 'No extracted text is available on this page.')}
              </p>
            </MaterialOriginalPdfViewer>
            <a
              href={courseMaterialOriginalUrl(courseId, materialId, version, workspace, page)}
              target="_blank"
              rel="noreferrer"
              className="inline-flex min-h-9 items-center gap-1.5 rounded-full border border-[var(--border)] px-3 text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]"
            >
              {ux('下载原件', 'Download original file')}
            </a>
          </>
        )}
      </div>
    </Modal>
  )
}

export function ProbabilityPilot({
  courseId,
  materialId,
  materialVersion,
  onMaterialChanged,
  visible = true,
  subjectFamily,
  courseName,
  courseDescription,
  materialFilename,
  workspace,
  className,
}: {
  courseId: string
  materialId?: string
  materialVersion?: string
  onMaterialChanged?: () => void
  visible?: boolean
  subjectFamily?: string
  courseName?: string
  courseDescription?: string
  materialFilename?: string
  workspace?: string
  className?: string
}) {
  const { copy: ux, language } = useSpaceCopy()
  const eligible = probabilityPilotEligible({ subjectFamily, courseName, courseDescription, materialFilename })
  const [payload, setPayload] = useState<PilotPayload | null>(null)
  const payloadRef = useRef<PilotPayload | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<PilotErrorInfo | null>(null)
  const [hidden, setHidden] = useState(false)
  const [open, setOpen] = useState(false)
  const [selectedConcept, setSelectedConcept] = useState('conditional_denominator')
  const [pending, setPending] = useState<string | null>(null)
  const [error, setError] = useState<PilotErrorInfo | null>(null)
  const [notice, setNotice] = useState('')
  const [citationDialog, setCitationDialog] = useState<CourseCitation | null>(null)
  const [pageCitation, setPageCitation] = useState<PilotCitation | null>(null)
  const [clearOpen, setClearOpen] = useState(false)
  const [clearScope, setClearScope] = useState<'concept' | 'all'>('concept')
  const [clearBusy, setClearBusy] = useState(false)
  const [clearError, setClearError] = useState<PilotErrorInfo | null>(null)

  const mounted = useRef(true)
  const requestSeq = useRef(0)
  const pendingRef = useRef<string | null>(null)
  const autoOpened = useRef(false)
  const envelopesRef = useRef<Record<string, Envelope>>({})
  const focusRequestRef = useRef<'prompt' | 'outcome' | null>(null)
  const promptRef = useRef<HTMLDivElement | null>(null)
  const outcomeRef = useRef<HTMLDivElement | null>(null)
  const conceptKey = courseRecoveryKey(workspace ?? activeWorkspaceId(), courseId, 'concept', materialId ?? '')
  const active = payload?.active ?? null
  const { draft, selectedChoice, draftStatus, conflictingCopy, updateDraft, flushDraft, saveInBackground, discardDraft } =
    usePilotDraft(courseId, active)
  const busy = pending !== null || loading

  const loadStatus = useCallback(
    async (options: {
      conceptId?: string
      signal?: AbortSignal
      autoOpen?: boolean
      silent?: boolean
      keepError?: boolean
      beforeApply?: () => void
    } = {}) => {
      const ticket = ++requestSeq.current
      if (!options.silent) setLoading(true)
      setLoadError(null)
      try {
        let next = await getProbabilityPilotStatus(courseId, {
          materialId,
          conceptId: options.conceptId ?? payloadRef.current?.concept_id ?? readCourseValue(conceptKey) ?? undefined,
          signal: options.signal,
        })
        if (options.signal?.aborted || !mounted.current || ticket !== requestSeq.current) return
        if (next.material && materialId && (next.material.id !== materialId ||
          (materialVersion && next.material.version !== materialVersion))) {
          setHidden(true)
          onMaterialChanged?.()
          return
        }
        if (!next.material && materialVersion && next.active?.stale_reason === 'source_deleted') {
          onMaterialChanged?.()
        }
        // Opening the built-in course already expresses intent to try the
        // example. Resume instead of starting over on a duplicate mount.
        if (options.autoOpen && next.relevant && next.mode === 'sample' && !next.active &&
          next.available && !next.history.length && next.material && !autoOpened.current) {
          next = await startProbabilityPilot(courseId, {
            conceptId: next.concept_id, materialId: next.material.id, version: next.material.version, newRound: false,
          })
          if (options.signal?.aborted || !mounted.current || ticket !== requestSeq.current) return
        }
        options.beforeApply?.()
        setHidden(false)
        if (!options.keepError) setError(null)
        payloadRef.current = next
        setPayload(next)
        setSelectedConcept(next.active?.concept_id ?? next.concept_id ?? options.conceptId ?? 'conditional_denominator')
        if (options.autoOpen && !autoOpened.current) {
          autoOpened.current = true
          if (next.active) setOpen(true)
        }
      } catch (caught) {
        if (options.signal?.aborted || !mounted.current || ticket !== requestSeq.current) return
        if (
          caught instanceof ApiError &&
          (caught.status === 404 || caught.code === 'probability_pilot_disabled' ||
            caught.code === 'probability_pilot_not_eligible' ||
            (caught.code === 'source_deleted' && !payloadRef.current?.active))
        ) {
          setHidden(true)
          return
        }
        const info = errorInfo(caught)
        if (payloadRef.current) setError(info)
        else setLoadError(info)
      } finally {
        if (!options.signal?.aborted && mounted.current && ticket === requestSeq.current) {
          setLoading(false)
        }
      }
    },
    [courseId, materialId, materialVersion, conceptKey, onMaterialChanged],
  )

  useEffect(() => {
    mounted.current = true
    if (!eligible) {
      setHidden(true)
      setLoading(false)
      return
    }
    const controller = new AbortController()
    void loadStatus({ autoOpen: true, signal: controller.signal })
    return () => {
      controller.abort()
      mounted.current = false
    }
  }, [eligible, loadStatus])

  // The course keys this component by file, version and reading status.
  // Refresh after a tab switch as another window may have saved or submitted.
  useEffect(() => {
    const refresh = () => {
      if (!pendingRef.current && payloadRef.current) void loadStatus({ silent: true })
    }
    window.addEventListener('learner-studio:course-materials-changed', refresh)
    window.addEventListener('focus', refresh)
    window.addEventListener('pageshow', refresh)
    return () => {
      window.removeEventListener('learner-studio:course-materials-changed', refresh)
      window.removeEventListener('focus', refresh)
      window.removeEventListener('pageshow', refresh)
    }
  }, [loadStatus])

  // Use the server's remaining duration. Client wall-clock skew cannot open
  // the re-check, and a learner who leaves this page open gets an update.
  useEffect(() => {
    const delayed = payload?.delayed
    if (!delayed?.first_independent_at || delayed.remaining_seconds <= 0 || delayed.seen || delayed.passed || active?.stale) return
    const timer = window.setTimeout(() => {
      if (!pendingRef.current) void loadStatus({ silent: true })
    }, delayed.remaining_seconds * 1000)
    return () => window.clearTimeout(timer)
  }, [payload, loadStatus, active?.stale])

  useEffect(() => {
    const target = focusRequestRef.current
    if (!target || !payload || !open) return
    focusRequestRef.current = null
    const element = target === 'outcome' ? outcomeRef.current ?? promptRef.current : promptRef.current
    if (!element) return
    element.focus({ preventScroll: true })
    keepInView(element)
  }, [payload, open])

  function applyActionPayload(next: PilotPayload, focus?: 'prompt' | 'outcome') {
    payloadRef.current = next
    setPayload(next)
    setOpen(true)
    setSelectedConcept(next.active?.concept_id ?? next.concept_id ?? selectedConcept)
    if (focus) focusRequestRef.current = focus
  }

  function focusTargetFor(next: PilotPayload): 'prompt' | 'outcome' {
    return next.active?.item && isPendingStage(next.active.stage) ? 'prompt' : 'outcome'
  }

  function performAction<T>(
    name: string,
    task: () => Promise<T>,
    after: (result: T) => void,
  ) {
    if (pendingRef.current) return
    pendingRef.current = name
    setPending(name)
    setError(null)
    setNotice('')
    const ticket = ++requestSeq.current
    void (async () => {
      try {
        const result = await task()
        if (!mounted.current || ticket !== requestSeq.current) return
        after(result)
      } catch (caught) {
        if (!mounted.current || ticket !== requestSeq.current) return
        const info = errorInfo(caught)
        setError(info)
        if (STALE_RELOAD_CODES.has(info.code)) {
          void loadStatus({ silent: true, keepError: true })
        }
      } finally {
        if (mounted.current) {
          pendingRef.current = null
          setPending(null)
        }
      }
    })()
  }

  function startRound(conceptId: string, newRound: boolean, materialOverride?: string) {
    if (busy || pendingRef.current) return
    const targetConcept = conceptId || selectedConcept
    const targetMaterial = materialOverride ?? payloadRef.current?.material?.id ?? materialId
    performAction(
      'start',
      () => startProbabilityPilot(courseId, {
        conceptId: targetConcept,
        ...(targetMaterial ? { materialId: targetMaterial } : {}),
        ...(payloadRef.current?.material?.version ? { version: payloadRef.current.material.version } : {}),
        ...(newRound && active?.round_id ? { previousRoundId: active.round_id } : {}),
        newRound,
      }),
      (next) => {
        envelopesRef.current = {}
        applyActionPayload(next, next.active?.item ? 'prompt' : undefined)
      },
    )
  }

  function submitAnswer(answer: string) {
    const current = payloadRef.current?.active
    if (!current?.item || !current.can_answer || pendingRef.current || !answer) return
    if (answer !== UNCERTAIN && !current.item.choices.some((choice) => choice.label === answer)) {
      setError({ code: 'invalid_answer' })
      return
    }
    const envelopeKey = `${current.round_id}:${current.item.id}:${current.presentation_id}`
    let envelope = envelopesRef.current[envelopeKey]
    if (!envelope || envelope.answer !== answer) {
      envelope = { answer, id: randomUuid() }
    }
    envelopesRef.current[envelopeKey] = envelope
    const selectedEnvelope = envelope
    performAction(
      'answer',
      async () => {
        const draftRevision = await flushDraft()
        if (!mounted.current || current !== payloadRef.current?.active) throw new Error('Practice changed')
        return submitProbabilityPilotAnswer(courseId, {
          conceptId: current.concept_id,
          roundId: current.round_id,
          itemId: current.item!.id,
          presentationId: current.presentation_id,
          attemptId: selectedEnvelope.id,
          answer: selectedEnvelope.answer,
          optionId: current.item!.choices.find(choice => choice.label === answer)?.id,
          draftRevision,
          materialId: current.material_id,
          version: current.material_version,
        })
      },
      (next) => {
        delete envelopesRef.current[envelopeKey]
        if (next.replayed || next.attempt?.replayed) {
          setNotice(ux('已重放上次提交，未重复计分。', 'Replayed the earlier submission; not counted twice.'))
        }
        discardDraft()
        applyActionPayload(next, 'outcome')
      },
    )
  }

  function reveal(mode: PilotRevealMode) {
    const current = payloadRef.current?.active
    if (!current?.item || !current.can_answer || pendingRef.current) return
    performAction(
      `reveal-${mode}`,
      () => revealProbabilityPilot(courseId, {
        conceptId: current.concept_id,
        roundId: current.round_id,
        itemId: current.item!.id,
        mode,
        presentationId: current.presentation_id,
        materialId: current.material_id || payloadRef.current?.material?.id,
        version: current.material_version || payloadRef.current?.material?.version,
      }),
      (next) => {
        applyActionPayload(next, 'prompt')
      },
    )
  }

  function advance(action: Exclude<NonNullable<PilotActive['actions']>[number], 'next_round'>) {
    const current = payloadRef.current?.active
    if (!current || pendingRef.current) return
    performAction(
      `advance-${action}`,
      () => advanceProbabilityPilot(courseId, {
        conceptId: current.concept_id,
        roundId: current.round_id,
        presentationId: current.presentation_id,
        action,
        materialId: current.material_id,
        version: current.material_version,
      }),
      (next) => {
        envelopesRef.current = {}
        if (action === 'skip') discardDraft()
        applyActionPayload(next, focusTargetFor(next))
      },
    )
  }

  function nextRound() {
    const current = payloadRef.current?.active
    if (!current || pendingRef.current) return
    startRound(current.concept_id, true, payloadRef.current?.material?.id)
  }

  function openDispute(attempt: PilotAttempt) {
    const current = payloadRef.current?.active
    if (!current || pendingRef.current) return
    performAction(
      'dispute',
      () => disputeProbabilityPilot(courseId, {
        conceptId: current.concept_id,
        roundId: attempt.round_id,
        itemId: attempt.item_id,
        attemptId: attempt.attempt_id,
      }),
      (next) => {
        applyActionPayload(next)
      },
    )
  }

  function resolveDispute(attempt: PilotAttempt, action: 'accept' | 'revoke') {
    const current = payloadRef.current?.active
    if (!current || pendingRef.current) return
    performAction(
      `resolve-${action}`,
      () => resolveProbabilityPilotDispute(courseId, {
        conceptId: current.concept_id,
        roundId: attempt.round_id,
        itemId: attempt.item_id,
        attemptId: attempt.attempt_id,
        action,
      }),
      (next) => {
        if (action === 'revoke') {
          envelopesRef.current = {}
          setNotice(next.active?.item?.id === attempt.item_id
            ? ux('已撤销该次判分，可以重新作答。', 'That verdict was revoked. You can answer again.')
            : ux('已撤销该次判分。', 'That verdict was revoked.'))
          applyActionPayload(next, next.active?.item && isPendingStage(next.active.stage) ? 'prompt' : undefined)
        } else {
          setNotice(ux('已维持原判。', 'The original verdict was kept.'))
          applyActionPayload(next)
        }
      },
    )
  }

  function chooseConcept(conceptId: string) {
    if (busy || conceptId === selectedConcept) return
    saveInBackground()
    storeCourseValue(conceptKey, conceptId)
    setSelectedConcept(conceptId)
    setNotice('')
    setError(null)
    void loadStatus({ conceptId })
  }

  function handleExit() {
    saveInBackground()
    setNotice('')
    setOpen(false)
  }

  function openClearDialog() {
    setClearError(null)
    setClearScope('concept')
    setClearOpen(true)
  }

  async function confirmClear() {
    if (clearBusy) return
    setClearBusy(true)
    setClearError(null)
    try {
      const currentConcept = payloadRef.current?.concept_id ?? selectedConcept
      const receipt = await clearProbabilityPilot(courseId, {
        ...(clearScope === 'concept' ? { conceptId: currentConcept } : {}),
        confirm: true,
      })
      if (!mounted.current) return
      envelopesRef.current = {}
      discardDraft()
      clearCourseValues(workspace ?? activeWorkspaceId(), courseId, 'pilot', ...(clearScope === 'concept' ? [currentConcept] : []))
      storeCourseValue(conceptKey, '')
      setClearOpen(false)
      setOpen(false)
      setNotice(
        receipt.concepts.length > 0
          ? ux('已清除保存的概率练习记录。', 'Saved probability practice records were cleared.')
          : ux('没有需要清除的概率练习记录。', 'There were no probability practice records to clear.'),
      )
      await loadStatus({ conceptId: clearScope === 'concept' ? currentConcept : selectedConcept, silent: true })
    } catch (caught) {
      if (mounted.current) setClearError(errorInfo(caught))
    } finally {
      if (mounted.current) setClearBusy(false)
    }
  }

  function openCitation(citation: PilotCitation) {
    if (citation.status !== 'verified' || !citation.material_id || !citation.version || !citation.page) return
    const courseCitation = citationToDialog(citation)
    if (courseCitation) {
      setCitationDialog(courseCitation)
      return
    }
    // Page-level verified quote (no knowledge-point id): still open the real
    // page through the same material API rather than borrowing another source.
    setPageCitation(citation)
  }

  const conceptSummary = payload?.concepts.find((concept) => concept.concept_id === selectedConcept)
    ?? payload?.concepts[0]
  const activeConceptSummary = active
    ? payload?.concepts.find((concept) => concept.concept_id === active.concept_id)
    : undefined
  const delayedInfo = activeConceptSummary?.delayed ?? payload?.delayed
  const conceptTitle = (concept: PilotConceptSummary) => (language === 'zh' ? concept.title_zh : concept.title_en)
  const conceptSummaryText = (concept: PilotConceptSummary) => (language === 'zh' ? concept.summary_zh : concept.summary_en)
  const latestAttempt = payload?.history.length ? payload.history[payload.history.length - 1] : null
  const retryPrompt = selectedConcept === 'conditional_denominator' && payload?.history.some(
    row => !row.revoked && !row.disputed && !row.retired && !row.assisted && !row.correction &&
      row.role === 'followup' && row.cause === 'concept' && row.round_id !== active?.round_id,
  )
  const feedback = active?.feedback ?? null
  const showOutcome = Boolean(
    active &&
    !active.stale &&
    feedback &&
    !feedback.revoked &&
    (['followup', 'explain', 'explain_review', 'waiting_delayed', 'done', 'exhausted'].includes(active.stage) ||
      (active.stage === 'new' && feedback.role === 'diagnostic' && feedback.correct)),
  )
  const delayedLockedText = !active?.stale && !feedback?.disputed && delayedInfo?.first_independent_at &&
    !delayedInfo.seen && delayedInfo.remaining_seconds > 0 && !delayedInfo.passed && !delayedInfo.eligible
    ? ux(
        `隔天复测最早在 ${formatTime(delayedInfo.unlock_at, language)} 开放（距本次独立完成满 24 小时）。`,
        `Next-day re-check unlocks at ${formatTime(delayedInfo.unlock_at, language)} (24 hours after the independent answer).`,
      )
    : ''
  const delayedReadyText = active?.actions.includes('delayed') && delayedInfo?.first_independent_at && !delayedInfo.passed && delayedInfo.eligible
    ? ux('已满 24 小时，可以开始隔天复测。', '24 hours have passed; the next-day re-check is ready.')
    : ''

  if (hidden || !eligible || (payload?.relevant === false && !notice)) return null

  if (!payload) {
    if (loadError) {
      return (
        <StudioCard hidden={!visible} data-probability-pilot="" className={`min-w-0 p-4 [overflow-wrap:anywhere] [.theme-glass_&]:[--primary:#8732df] ${className ?? ''}`}>
          <div role="status" aria-live="polite" className="space-y-2 text-sm leading-6">
            <p className="flex items-start gap-2">
              <BookOpen size={16} className="mt-0.5 shrink-0" aria-hidden />
              {errorText(loadError, language, ux)}
            </p>
            <button
              type="button"
              className={secondaryClass}
              onClick={() => void loadStatus({ autoOpen: true })}
            >
              <RotateCcw size={14} aria-hidden />
              {ux('重试', 'Retry')}
            </button>
          </div>
        </StudioCard>
      )
    }
    return null
  }

  if (!payload.available && payload.history.length === 0 && !payload.active && !notice) return null

  const showSession = open && active !== null
  const canRestartAfterStale = Boolean(
    payload.material && READABLE_STATUSES.has(payload.material.status),
  )

  function renderCitation(citation: PilotCitation) {
    if (
      citation.status === 'verified' &&
      citation.material_id &&
      citation.version &&
      citation.page
    ) {
      return (
        <div className="space-y-1.5 pt-1">
          <p className="max-w-full text-xs leading-5 text-[var(--muted-foreground)] [overflow-wrap:anywhere]">
            {citation.scope === 'concept'
              ? ux('讲义仅核实了概念，例题为固定练习。', 'The handout supports the concept only. The exercise is built in.')
              : ux('讲义例题依据', 'Worked example in the handout')}
            <span className="block">{citation.filename || ux('课程讲义', 'Course handout')}</span>
            <span className="block">{pageLabel(citation, ux)}</span>
          </p>
          <button
            type="button"
            className={secondaryClass}
            onClick={() => openCitation(citation)}
          >
            <BookOpen size={14} aria-hidden />
            {ux('查看讲义原页', 'View original page')}
          </button>
        </div>
      )
    }
    if (citation.reason === 'answer_withheld') return null
    const message =
      citation.status === 'stale'
        ? ux(
            '原引用所在讲义版本已变化，不能作为当前原文依据。',
            'The cited handout version changed; this quote is not presented as current evidence.',
          )
        : citation.reason === 'source_deleted'
          ? ux(
              '原讲义已删除，无法核对或打开原页；学习记录仍保留。',
              'The original handout was deleted, so the page cannot be verified or opened; records are kept.',
            )
          : citation.reason === 'no_evidence'
            ? ux(
                '当前讲义中未找到对应原文，本讲解为固定教学补充，不冒充原页依据。',
                'No matching passage was found in the current handout; this explanation is a fixed teaching note, not presented as source evidence.',
              )
            : ux(
                '当前讲义不可读，无法打开原页依据。',
                'The current handout is not readable, so source evidence cannot be opened.',
              )
    return (
      <p className="pt-1 text-xs leading-5 text-[var(--muted-foreground)]">{message}</p>
    )
  }

  function renderExplanation(explanation: PilotExplanation) {
    return (
      <section className="space-y-2 rounded-xl border border-[var(--border)] px-3 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <h4 className="text-sm font-medium">{ux('讲解', 'Explanation')}</h4>
          <span className="rounded-full border border-[var(--border)] px-2 py-0.5 text-[11px] text-[var(--muted-foreground)]">
            {ux('固定教学说明（非模型补充）', 'Fixed teaching note (not model-generated)')}
          </span>
        </div>
        {explanation.cause && (
          <p className="text-xs leading-5 text-[var(--muted-foreground)]">
            {ux('本次卡点：', 'Focus: ')}
            {causeText(explanation.cause, explanation.cause_label, language, ux)}
          </p>
        )}
        <p className="text-sm leading-6">
          {ux('正确答案：', 'Correct answer: ')}
          <span className="font-medium">
            {explanation.expected_answer}
            {explanation.expected_answer_text ? ` · ${ux(explanation.expected_answer_text, explanation.expected_answer_text_en ?? explanation.expected_answer_text)}` : ''}
          </span>
        </p>
        <p className="whitespace-pre-wrap break-words text-sm leading-7">{ux(explanation.explanation, explanation.explanation_en ?? explanation.explanation)}</p>
        <p className="text-xs leading-5 text-[var(--muted-foreground)]">
          {ux('判分依据：', 'Grading basis: ')}
          {ux(explanation.grading_basis, explanation.grading_basis_en ?? explanation.grading_basis)}
        </p>
        {renderCitation(explanation.citation)}
      </section>
    )
  }

  function renderOpenDisputes(current: PilotActive) {
    if (!current.open_disputes.length) return null
    return (
      <div
        role="group"
        aria-label={ux('异议处理', 'Dispute resolution')}
        className="space-y-2"
      >
        {current.open_disputes.map((attempt) => (
          <div
            key={attempt.attempt_id}
            className="space-y-1.5 rounded-xl border border-amber-500/40 bg-amber-500/5 px-3 py-2.5 text-sm leading-6"
          >
            <p className="font-medium">{ux('有异议 · 已暂停计分', 'Disputed · scoring paused')}</p>
            {attempt.grading_basis && !attempt.answer_withheld && (
              <p className="text-xs leading-5">
                {ux('判分依据：', 'Grading basis: ')}
                {ux(attempt.grading_basis, attempt.grading_basis_en ?? attempt.grading_basis)}
              </p>
            )}
            {!attempt.answer_withheld && (
              <p className="text-xs leading-5">
                {ux('你的作答：', 'Your answer: ')}
                {ux(attempt.answer_text, attempt.answer_text_en ?? attempt.answer_text)}
                {attempt.expected_answer_text
                  ? ` · ${ux('参考答案：', 'Expected: ')}${ux(attempt.expected_answer_text, attempt.expected_answer_text_en ?? attempt.expected_answer_text)}`
                  : ''}
              </p>
            )}
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                className={secondaryClass}
                disabled={Boolean(pending)}
                aria-busy={pending === 'resolve-accept'}
                onClick={() => resolveDispute(attempt, 'accept')}
              >
                {pending === 'resolve-accept'
                  ? ux('处理中…', 'Working…')
                  : ux('维持判分', 'Keep the grade')}
              </button>
              <button
                type="button"
                className={secondaryClass}
                disabled={Boolean(pending)}
                aria-busy={pending === 'resolve-revoke'}
                onClick={() => resolveDispute(attempt, 'revoke')}
              >
                {pending === 'resolve-revoke'
                  ? ux('处理中…', 'Working…')
                  : ux('撤销该次判分并重新作答', 'Revoke and answer again')}
              </button>
            </div>
          </div>
        ))}
      </div>
    )
  }

  function renderPendingQuestion(current: PilotActive, question: PilotItem) {
    const hint = current.hint ?? question.hint ?? ''
    const hintText = ux(hint, question.hint_en ?? hint)
    const answerText = ux(question.answer_text ?? '', question.answer_text_en ?? question.answer_text ?? '')
    const revealedAnswer = question.answer_revealed
      ? `${question.answer ?? ''}${answerText ? ` · ${answerText}` : ''}`
      : ''
    const inputId = `pilot-draft-${current.round_id}-${question.id}`.replace(/[^a-zA-Z0-9_-]/g, '')
    return (
      <div className="space-y-3">
        <div className="space-y-1">
          <p className="text-xs font-medium text-[var(--muted-foreground)]">
            {roleText(question.role, ux)}
          </p>
          <div ref={promptRef} tabIndex={-1} className="whitespace-pre-wrap break-words text-sm leading-7 outline-none">
            {questionStem(ux(question.stem, question.stem_en ?? question.stem))}
          </div>
        </div>
        <fieldset disabled={busy || !current.can_answer} className="min-w-0 space-y-2">
          <legend className="sr-only">{ux('选择答案', 'Choose an answer')}</legend>
          {question.choices.map((choice) => {
            const selected = selectedChoice === choice.label
            return (
              <label
                key={choice.label}
                className={`flex cursor-pointer items-start gap-2.5 rounded-xl border px-3 py-2.5 text-sm leading-6 transition-colors focus-within:ring-2 focus-within:ring-[var(--ring)] ${
                  selected
                    ? 'border-[var(--primary)] bg-[var(--muted)]/50'
                    : 'border-[var(--border)] hover:bg-[var(--muted)]/30'
                } ${busy || !current.can_answer ? 'cursor-not-allowed opacity-70' : ''}`}
              >
                <input
                  type="radio"
                  name={`pilot-choice-${current.round_id}-${question.id}`}
                  value={choice.label}
                  checked={selected}
                  onChange={() => updateDraft({ selectedChoice: choice.label })}
                  disabled={busy || !current.can_answer}
                  className="mt-1.5 h-4 w-4 shrink-0 accent-[var(--primary)]"
                />
                <span className="min-w-0 break-words">
                  <span className="font-medium">{choice.label}.</span> {ux(choice.text, choice.text_en ?? choice.text)}
                </span>
              </label>
            )
          })}
        </fieldset>

        {hintText && (
          <div className="rounded-xl border border-[var(--border)] bg-[var(--muted)]/25 px-3 py-2.5 text-sm leading-6">
            <p className="text-xs font-medium">{ux('提示', 'Hint')}</p>
            <p className="mt-0.5 whitespace-pre-wrap break-words">{hintText}</p>
            {!revealedAnswer && (
              <p className="mt-1 text-xs leading-5 text-[var(--muted-foreground)]">
                {ux(
                  '已查看提示。尚未提交，本题不计独立完成。',
                  'Hint viewed. Nothing has been submitted. This question cannot count as independent.',
                )}
              </p>
            )}
          </div>
        )}

        {revealedAnswer && (
          <div className="rounded-xl border border-amber-500/30 bg-amber-500/5 px-3 py-2.5 text-sm leading-6">
            <div className="flex flex-wrap items-center gap-2">
              <p className="text-xs font-medium">{ux('已显示答案', 'Answer shown')}</p>
              <span className="rounded-full border border-[var(--border)] px-2 py-0.5 text-[11px] text-[var(--muted-foreground)]">
                {ux('未验证（尚未提交）', 'Unverified (not submitted yet)')}
              </span>
            </div>
            <p className="mt-0.5 break-words font-medium">{revealedAnswer}</p>
            {question.explanation && (
              <p className="mt-1 whitespace-pre-wrap break-words text-sm leading-7">{ux(question.explanation, question.explanation_en ?? question.explanation)}</p>
            )}
            <p className="mt-1 text-xs leading-5 text-[var(--muted-foreground)]">
              {ux(
                '看过答案后仍可练习，本题不计独立完成。',
                'You can still practise after seeing the answer. This question cannot count as independent.',
              )}
            </p>
          </div>
        )}

        {revealedAnswer && renderCitation(current.citation)}
        {current.can_answer && (
          <div className="space-y-1">
            <label htmlFor={inputId} className="text-xs font-medium">
              {ux('计算或草稿（只保存在本机学习空间）', 'Calculation or scratchpad (saved in the local study space)')}
            </label>
            <textarea
              id={inputId}
              value={draft}
              maxLength={2000}
              rows={2}
              disabled={busy}
              onChange={(event) => updateDraft({ draft: event.target.value })}
              onBlur={() => { if (draftStatus === 'saving') saveInBackground() }}
              className={`${fieldClass} resize-y`}
            />
            <p role="status" aria-live="polite" className="text-[11px] leading-4 text-[var(--muted-foreground)]">
              {draftStatus === 'saving'
                ? ux('草稿保存中…', 'Saving draft…')
                : draftStatus === 'saved'
                  ? ux('草稿已保存', 'Draft saved')
                  : draftStatus === 'conflict'
                    ? ux('另一处已更新这道题。请先复制想保留的内容，再读取最新进度。', 'This question changed elsewhere. Copy anything you want to keep before loading the latest work.')
                    : draftStatus === 'error'
                      ? ux('草稿未保存，请重试', 'Draft not saved. Try again.')
                      : ''}
            </p>
            {draftStatus === 'error' && (
              <button type="button" className={secondaryClass} disabled={busy} onClick={saveInBackground}>
                {ux('重试保存草稿', 'Retry saving draft')}
              </button>
            )}
            {conflictingCopy && (
              <details className="text-xs leading-5">
                <summary className="cursor-pointer">
                  {ux('查看未同步的本机副本', 'View the unsynced local copy')}
                </summary>
                <p className="whitespace-pre-wrap">
                  {conflictingCopy.selectedChoice && `${conflictingCopy.selectedChoice} · `}{conflictingCopy.draft}
                </p>
              </details>
            )}
            {draftStatus === 'conflict' && (
              <button type="button" className={secondaryClass} disabled={busy} onClick={() => {
                void loadStatus({ beforeApply: discardDraft })
              }}>{ux('读取最新进度', 'Load latest work')}</button>
            )}
          </div>
        )}

        {current.can_answer && (
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              className={primaryClass}
              disabled={busy || draftStatus === 'conflict' || !selectedChoice}
              aria-busy={pending === 'answer'}
              onClick={() => selectedChoice && submitAnswer(selectedChoice)}
            >
              {pending === 'answer'
                ? ux('提交中…', 'Submitting…')
                : ux('提交答案', 'Submit answer')}
            </button>
            {!revealedAnswer && current.hint_mode !== 'hint' && (
              <button
                type="button"
                className={secondaryClass}
                disabled={busy}
                aria-busy={pending === 'reveal-hint'}
                onClick={() => reveal('hint')}
              >
                {pending === 'reveal-hint'
                  ? ux('读取提示…', 'Loading hint…')
                  : ux('查看提示', 'View hint')}
              </button>
            )}
            <button
              type="button"
              className="inline-flex min-h-11 items-center rounded-lg px-2 text-xs underline underline-offset-2 disabled:opacity-50"
              disabled={busy || draftStatus === 'conflict'}
              aria-busy={pending === 'answer'}
              onClick={() => submitAnswer(UNCERTAIN)}
            >
              {ux('不确定', 'Not sure')}
            </button>
            {!revealedAnswer && (
              <button
                type="button"
                className="inline-flex min-h-11 items-center rounded-lg px-2 text-xs underline underline-offset-2 disabled:opacity-50"
                disabled={busy}
                aria-busy={pending === 'reveal-answer'}
                onClick={() => reveal('answer')}
              >
                {pending === 'reveal-answer'
                  ? ux('读取答案…', 'Loading answer…')
                  : current.stage === 'diagnostic' ? ux('直接讲解并显示答案', 'Explain now and show answer') : ux('显示答案', 'Show answer')}
              </button>
            )}
            <button type="button" className={secondaryClass} disabled={busy}
              aria-busy={pending === 'advance-skip'} onClick={() => advance('skip')}>
              {ux('跳过，不记作答', 'Skip without recording an answer')}
            </button>
          </div>
        )}
      </div>
    )
  }

  function renderStageActions(current: PilotActive) {
    const actions = current.actions
    const labels = {
      explain_done: ux('继续：做一道新题', 'Continue: try a new question'),
      retry_new: ux('再做一道独立新题', 'Try another independent question'),
      delayed: ux('开始隔天复测', 'Start next-day re-check'),
      next_round: ux('换一组题', 'Try another set'),
      skip: ux('跳过，不记作答', 'Skip without recording an answer'),
    }
    if (!actions.length && !current.exhausted) return null
    return (
      <div className="space-y-2">
        {current.exhausted && (
          <p role="status" className="text-sm leading-6">
            {current.all_exhausted
              ? ux('这个概念的练习题都已见过。可以结束练习，或退出后换个概念。', 'You have seen every practice question for this concept. Finish here or choose another concept after exiting.')
              : ux('本组没有未见的新题了。可以结束练习或换一组。', 'No unseen practice questions remain in this set. Finish here or try another set.')}
          </p>
        )}
        <div className="flex flex-wrap items-center gap-2">
          {actions.filter(action => !(action === 'next_round' && current.all_exhausted)).map((action, index) => {
            const waiting = pending === (action === 'next_round' ? 'start' : `advance-${action}`)
            return (
              <button key={action} type="button" className={index ? secondaryClass : primaryClass}
                disabled={busy} aria-busy={waiting} onClick={() => action === 'next_round' ? nextRound() : advance(action)}>
                {waiting ? ux('载入中…', 'Loading…') : labels[action]}
              </button>
            )
          })}
          {current.exhausted && (
            <button type="button" className={secondaryClass} disabled={busy} onClick={handleExit}>
              {ux('结束练习', 'Finish practice')}
            </button>
          )}
        </div>
      </div>
    )
  }

  function heading(current: PilotActive) {
    if (current.stale) return ux('进度待核实', 'Progress needs verification')
    if (current.feedback?.disputed) return ux('等待处理异议', 'Resolve the dispute')
    if (current.correction && current.item) return ux('订正已见题 · 不计独立完成', 'Correction only · no independent credit')
    if (current.stage === 'waiting_delayed' && current.feedback?.status !== 'independent_complete') {
      return statusText(current.feedback?.status ?? 'unverified', ux)
    }
    if (current.stage === 'followup' && current.concept_id === 'independence_mutually_exclusive') {
      return ux('再核对一下判断依据', 'Check your reasoning')
    }
    if (current.hint_mode && (current.stage === 'new' || current.stage === 'delayed')) return ux('借助提示或讲解练习', 'Practice with help')
    return stageHeading(current.stage, ux)
  }

  const sourceName = payload.mode === 'material' && payload.material && (
    <p className="max-w-full text-xs leading-5 text-[var(--muted-foreground)] [overflow-wrap:anywhere]">
      {ux('当前资料', 'Selected handout')} · {payload.material.filename}
    </p>
  )

  const card = (
    <StudioCard hidden={!visible} data-probability-pilot="" className={`min-w-0 p-4 [overflow-wrap:anywhere] [.theme-glass_&]:[--primary:#8732df] ${className ?? ''}`}>
      {showSession && active ? (
        <div className="space-y-3" onFocusCapture={event => {
          if (event.target.matches(':focus-visible') && event.target.tabIndex >= 0) keepInView(event.target)
        }}>
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="font-serif text-base font-semibold">
                  {ux('概率练习', 'Probability practice')}
                </h2>
                <span className="rounded-full border border-[var(--border)] px-2 py-0.5 text-[11px] leading-4 text-[var(--muted-foreground)]">
                  {modeBadge(payload, ux)}
                </span>
              </div>
              <p className="mt-1 text-xs leading-5 text-[var(--muted-foreground)]">
                {activeConceptSummary ? conceptTitle(activeConceptSummary) : active.concept_id}
              </p>
              {sourceName}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {payload.mode === 'sample' && (
                <Link
                  href={scopedUrl('/studio')}
                  onClick={saveInBackground}
                  className="inline-flex min-h-9 items-center text-xs underline underline-offset-2 text-[var(--muted-foreground)] hover:text-[var(--foreground)]"
                >
                  {ux('返回自由探索', 'Back to free exploration')}
                </Link>
              )}
              <button
                type="button"
                className={secondaryClass}
                disabled={Boolean(pending)}
                onClick={handleExit}
              >
                {ux('退出，稍后继续', 'Exit for now')}
              </button>
            </div>
          </div>

          {retryPrompt && (
            <p className="text-sm leading-6">
              {ux('上次容易选错分母，再试一道？', 'Last time the denominator was easy to mix up — try another one?')}
            </p>
          )}

          <div className="flex flex-wrap items-center gap-2">
            <h3 className="font-serif text-base font-semibold">
              {heading(active)}
            </h3>
            {isPendingStage(active.stage) && active.stage !== 'diagnostic' && (
              <span className="rounded-full border border-[var(--border)] px-2 py-0.5 text-[11px] text-[var(--muted-foreground)]">
                {roleText(active.stage, ux)}
              </span>
            )}
          </div>

          {!active.stale && active.stage_note && (
            <p role="note" className="rounded-xl bg-[var(--muted)]/35 px-3 py-2 text-sm leading-6">
              {stageNoteText(active.stage_note, language)}
            </p>
          )}

          {notice && (
            <p role="status" aria-live="polite" className="flex items-start gap-2 rounded-xl border border-[var(--border)] px-3 py-2 text-xs leading-5">
              <Check size={14} className="mt-0.5 shrink-0" aria-hidden />
              {notice}
            </p>
          )}

          {error && (
            <p role="alert" className="rounded-xl border border-red-500/30 bg-red-500/5 px-3 py-2 text-sm leading-6 text-red-700 dark:text-red-300">
              {errorText(error, language, ux)}
            </p>
          )}

          {active.stale ? (
            <div className="space-y-3">
              <p role="alert" className="rounded-xl border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-sm leading-6">
                {active.stale_reason === 'question_changed'
                  ? ux('旧版题目已修订。保留原作答，旧判分未核实，请换题练习。', 'This question was revised. Your original answer is kept. Its verdict is unverified. Try another question.')
                  : active.stale_reason === 'material_not_readable'
                    ? ux('资料尚不可读，已暂停练习和原页引用。', 'This handout is not readable yet. Practice and references are paused.')
                  : active.stale_reason === 'source_deleted'
                  ? ux(
                      '原讲义已删除，无法继续引用旧原文；已有学习记录仍保留。',
                      'The original handout was deleted, so old quotes cannot be used; your records are kept.',
                    )
                  : ux(
                      '讲义版本已变化，上次进度引用的是旧版本；旧引文不会冒充当前原文。',
                      'The handout version changed; this saved position cites an older version, and its quote is not presented as current evidence.',
                    )}
              </p>
              {active.stale_reason === 'question_changed' && active.draft && (
                <div className="rounded-xl bg-[var(--muted)]/40 p-3 text-sm leading-6">
                  <p>{ux('旧题草稿，请在重新开始前复制需要保留的内容。', 'Earlier draft. Copy anything you need before starting again.')}</p>
                  <p className="whitespace-pre-wrap break-words">{active.draft}</p>
                </div>
              )}
              <div className="flex flex-wrap items-center gap-2">
                {canRestartAfterStale && (active.stale_reason === 'material_changed' || active.stale_reason === 'question_changed') && (
                  <button
                    type="button"
                    className={primaryClass}
                    disabled={busy}
                    aria-busy={pending === 'start'}
                    onClick={() => startRound(active.concept_id, true, payload.material?.id)}
                  >
                    {pending === 'start'
                      ? ux('载入中…', 'Loading…')
                      : ux('用当前版本重新开始', 'Start again on the current version')}
                  </button>
                )}
                <button
                  type="button"
                  className={secondaryClass}
                  disabled={busy}
                  onClick={openClearDialog}
                >
                  {ux('清除记录', 'Clear records')}
                </button>
              </div>
              {renderOpenDisputes(active)}
            </div>
          ) : (
            <>
              {showOutcome && feedback && (
                <div className="space-y-2">
                  <div
                    ref={outcomeRef}
                    tabIndex={-1}
                    role="status"
                    aria-live="polite"
                    className="space-y-1 rounded-xl border border-[var(--border)] bg-[var(--muted)]/20 px-3 py-2.5 text-sm leading-6"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{verdictText(feedback, ux)}</span>
                      <span className="rounded-full border border-[var(--border)] px-2 py-0.5 text-xs">
                        {statusText(displayStatus(feedback), ux)}
                      </span>
                    </div>
                    {feedback.assisted && (
                      <p className="text-xs leading-5 text-[var(--muted-foreground)]">
                        {feedback.status !== 'assisted_complete'
                          ? ux('本题用过提示或看过答案，不计独立完成。', 'You used help on this question. It earns no independent credit.')
                          : feedback.assistance === 'answer'
                          ? ux('查看答案后提交：记为提示后完成，不计为独立完成。', 'Submitted after viewing the answer: completed with help, not independent.')
                          : ux('查看提示后提交：记为提示后完成，不计为独立完成。', 'Submitted after viewing a hint: completed with help, not independent.')}
                      </p>
                    )}
                    {feedback.choice_feedback && (
                      <p className="text-sm leading-6">{ux(feedback.choice_feedback, feedback.choice_feedback_en ?? feedback.choice_feedback)}</p>
                    )}
                    {feedback.replayed && (
                      <p className="text-xs leading-5 text-[var(--muted-foreground)]">
                        {ux('已重放上次提交，未重复计分。', 'Replayed the earlier submission; not counted twice.')}
                      </p>
                    )}
                  </div>
                  {active.explanation && !feedback.disputed && renderExplanation(active.explanation)}
                  {!feedback.revoked && !feedback.disputed && !feedback.dispute_resolution && (
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        className={secondaryClass}
                        disabled={Boolean(pending)}
                        aria-busy={pending === 'dispute'}
                        onClick={() => openDispute(feedback)}
                      >
                        {pending === 'dispute'
                          ? ux('提交异议…', 'Opening dispute…')
                          : ux('我有异议', 'I disagree')}
                      </button>
                    </div>
                  )}
                </div>
              )}

              {isPendingStage(active.stage) && active.item ? (
                renderPendingQuestion(active, active.item)
              ) : (
                <div className="space-y-2">
                  {delayedInfo?.first_independent_at && !delayedInfo.passed && (delayedLockedText || delayedReadyText) && (
                    <p className="rounded-xl bg-[var(--muted)]/30 px-3 py-2 text-xs leading-5 text-[var(--muted-foreground)]">
                      {delayedLockedText ? (
                        <>
                          {ux('隔天复测最早在 ', 'Next-day re-check unlocks at ')}
                          <time dateTime={delayedInfo.unlock_at ?? undefined}>
                            {formatTime(delayedInfo.unlock_at, language)}
                          </time>
                          {ux(' 开放（距本次独立完成满 24 小时）。', ' (24 hours after the independent answer).')}
                        </>
                      ) : (
                        delayedReadyText
                      )}
                    </p>
                  )}
                  {renderStageActions(active)}
                </div>
              )}

              {renderOpenDisputes(active)}
            </>
          )}

          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <HistoryList history={payload.history} language={language} ux={ux} />
            <button
              type="button"
              className="inline-flex min-h-9 items-center gap-1 text-xs underline underline-offset-2 text-[var(--muted-foreground)] hover:text-[var(--foreground)] disabled:opacity-50"
              disabled={busy}
              onClick={openClearDialog}
            >
              {ux('清除记录', 'Clear records')}
            </button>
          </div>
        </div>
      ) : (
        <div className="space-y-3">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="font-serif text-base font-semibold">
                  {ux('概率论 · 本地试点', 'Probability · local pilot')}
                </h2>
                <span className="rounded-full border border-[var(--border)] px-2 py-0.5 text-[11px] leading-4 text-[var(--muted-foreground)]">
                  {modeBadge(payload, ux)}
                </span>
              </div>
              <p className="mt-1 text-xs leading-5 text-[var(--muted-foreground)]">
                {modeDescription(payload, ux)}
              </p>
              {sourceName}
            </div>
            {payload.mode === 'sample' && (
              <Link
                href={scopedUrl('/studio')}
                onClick={saveInBackground}
                className="inline-flex min-h-9 items-center text-xs underline underline-offset-2 text-[var(--muted-foreground)] hover:text-[var(--foreground)]"
              >
                {ux('返回自由探索', 'Back to free exploration')}
              </Link>
            )}
          </div>

          {payload.concepts.length > 0 && (
            <>
              <div
                role="group"
                aria-label={ux('选择概率概念', 'Choose a probability concept')}
                className="flex flex-wrap gap-2"
              >
                {payload.concepts.map((concept) => (
                  <StudioPill
                    key={concept.concept_id}
                    active={concept.concept_id === selectedConcept}
                    disabled={busy}
                    onClick={() => chooseConcept(concept.concept_id)}
                  >
                    {conceptTitle(concept)}
                    {concept.has_active ? ` · ${ux('有进度', 'in progress')}` : ''}
                  </StudioPill>
                ))}
              </div>
              {conceptSummary && (
                <p className="text-xs leading-5 text-[var(--muted-foreground)]">
                  {conceptSummaryText(conceptSummary)}
                </p>
              )}
            </>
          )}

          {notice && (
            <p role="status" aria-live="polite" className="flex items-start gap-2 rounded-xl border border-[var(--border)] px-3 py-2 text-xs leading-5">
              <Check size={14} className="mt-0.5 shrink-0" aria-hidden />
              {notice}
            </p>
          )}

          {error && (
            <p role="alert" className="rounded-xl border border-red-500/30 bg-red-500/5 px-3 py-2 text-sm leading-6 text-red-700 dark:text-red-300">
              {errorText(error, language, ux)}
            </p>
          )}

          {retryPrompt && (
            <p className="text-sm leading-6">
              {ux('上次容易选错分母，再试一道？', 'Last time the denominator was easy to mix up — try another one?')}
            </p>
          )}

          {!payload.available && (
            <p role="status" className="rounded-xl border border-[var(--border)] px-3 py-2 text-sm leading-6">
              {ux('当前没有可读讲义，无法开始新练习；已有记录仍保留。', 'No readable handout is ready, so a new practice cannot start; existing records are kept.')}
            </p>
          )}

          {latestAttempt && (
            <p className="text-xs leading-5 text-[var(--muted-foreground)]">
              {ux('上次记录：', 'Last record: ')}
              {roleText(latestAttempt.role, ux)} · {statusText(latestAttempt.status, ux)}
            </p>
          )}

          {delayedInfo?.first_independent_at && !delayedInfo.passed && (delayedLockedText || delayedReadyText) && (
            <p className="text-xs leading-5 text-[var(--muted-foreground)]">
              {delayedLockedText ? (
                <>
                  {ux('隔天复测最早在 ', 'Next-day re-check unlocks at ')}
                  <time dateTime={delayedInfo.unlock_at ?? undefined}>
                    {formatTime(delayedInfo.unlock_at, language)}
                  </time>
                  {ux(' 开放（距本次独立完成满 24 小时）。', ' (24 hours after the independent answer).')}
                </>
              ) : (
                delayedReadyText
              )}
            </p>
          )}

          <div className="flex flex-wrap items-center gap-2">
            {payload.active && (
              <button
                type="button"
                className={primaryClass}
                disabled={busy}
                aria-busy={pending === 'start'}
                onClick={() => payload.active?.stale ? setOpen(true) : startRound(payload.active!.concept_id, false)}
              >
                {pending === 'start'
                  ? ux('载入中…', 'Loading…')
                  : ux('继续上次练习', 'Continue where you left off')}
              </button>
            )}
            {payload.available && !payload.active?.stale && !payload.active?.all_exhausted && (
              <button
                type="button"
                className={payload.active ? secondaryClass : primaryClass}
                disabled={busy}
                aria-busy={pending === 'start'}
                onClick={() => startRound(selectedConcept, true)}
              >
                {pending === 'start'
                  ? ux('载入中…', 'Loading…')
                  : retryPrompt
                    ? ux('再试一道', 'Try another one')
                    : payload.history.length
                      ? ux('再练一轮', 'Practise another round')
                      : payload.mode === 'sample'
                        ? ux('开始一轮示范', 'Start a demo round')
                        : ux('开始练习', 'Start practice')}
              </button>
            )}
            {(payload.history.length > 0 || payload.active) && (
              <button
                type="button"
                className="inline-flex min-h-9 items-center text-xs underline underline-offset-2 text-[var(--muted-foreground)] hover:text-[var(--foreground)] disabled:opacity-50"
                disabled={busy}
                onClick={openClearDialog}
              >
                {ux('清除记录', 'Clear records')}
              </button>
            )}
          </div>

          <HistoryList history={payload.history} language={language} ux={ux} />
        </div>
      )}
    </StudioCard>
  )

  return (
    <>
      {card}
      <ConfirmDialog
        open={clearOpen}
        title={ux('清除概率练习记录？', 'Clear probability practice records?')}
        confirmLabel={ux('确认清除', 'Clear')}
        busyLabel={ux('正在清除…', 'Clearing…')}
        tone="danger"
        busy={clearBusy}
        onCancel={() => {
          if (!clearBusy) setClearOpen(false)
        }}
        onConfirm={() => void confirmClear()}
      >
        <div className="space-y-2">
          <p>
            {ux(
              '清除后无法恢复；其他课程、其他工作空间与讲义文件不受影响。',
              'Cleared records cannot be restored; other courses, other workspaces and handout files are not affected.',
            )}
          </p>
          <label className="flex items-center gap-2">
            <input
              type="radio"
              name="pilot-clear-scope"
              checked={clearScope === 'concept'}
              disabled={clearBusy}
              onChange={() => setClearScope('concept')}
            />
            {ux('仅当前概念', 'Current concept only')}
          </label>
          <label className="flex items-center gap-2">
            <input
              type="radio"
              name="pilot-clear-scope"
              checked={clearScope === 'all'}
              disabled={clearBusy}
              onChange={() => setClearScope('all')}
            />
            {ux('本课程全部概率概念', 'All probability concepts in this course')}
          </label>
          {clearError && (
            <p role="alert" className="text-sm leading-6 text-red-700 dark:text-red-300">
              {errorText(clearError, language, ux)}
            </p>
          )}
        </div>
      </ConfirmDialog>
      <CourseCitationDialog
        course={courseId}
        citation={citationDialog}
        exactLocation
        workspace={workspace}
        onClose={() => setCitationDialog(null)}
      />
      {pageCitation && (
        <PageCitationDialog
          key={`${pageCitation.material_id ?? ''}:${pageCitation.version ?? ''}:${pageCitation.page ?? 0}:${pageCitation.quote ?? ''}`}
          courseId={courseId}
          citation={pageCitation}
          workspace={workspace}
          onClose={changed => {
            setPageCitation(null)
            if (changed) onMaterialChanged?.()
          }}
        />
      )}
    </>
  )
}

export default ProbabilityPilot

'use client'

import { useLocalCalendarDay } from '@/hooks/useLocalCalendarDay'
import { StudyWorkflowLinks } from './StudyWorkflowLinks'

import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { scopedUrl } from '@/lib/workspace-scope'
import {
  adoptStudySuggestion,
  getRetrospective,
  phrasedStudySuggestion,
  tagStudyMistake,
  type LocalLanguage,
  type MistakeReason,
  type MistakeTag,
  type ReflectionSuggestion,
  type Retrospective,
} from '@/lib/study-reflection-api'

import { StudioCard, StudioHero, StudioPill, StudioSectionHeading } from './StudioUI'
import { mistakeReasons, reflectionCopy } from './reflection-copy'
import { useAccountEpoch } from './shared'
import { stepCalendarDay } from './study-calendar'

const muted = 'text-sm leading-6 text-[var(--studio-muted)]'
const field =
  'rounded-lg border border-[var(--studio-border)] bg-[var(--studio-surface)] px-3 py-2 text-sm'

function MistakeRow({
  row,
  language,
  onSave,
}: {
  row: MistakeTag
  language: LocalLanguage
  onSave: (reason: MistakeReason) => Promise<void>
}) {
  const { t, reason } = reflectionCopy(language)
  const [choice, setChoice] = useState<MistakeReason | ''>(row.reason ?? '')
  const [saving, setSaving] = useState(false)
  const [failed, setFailed] = useState(false)
  async function save() {
    if (!choice || saving) return
    setSaving(true)
    setFailed(false)
    try {
      await onSave(choice)
    } catch {
      setFailed(true)
    } finally {
      setSaving(false)
    }
  }
  return (
    <li className="border-t border-[var(--studio-border)] py-3">
      <p className="text-sm font-semibold">
        {row.course_name}{' '}
        <span className="ml-1 font-normal text-[var(--studio-muted)]">{row.date}</span>
      </p>
      {row.answer ? (
        <p className="mt-1 break-words text-xs">
          {t('我的作答', 'My answer')} · {row.answer}
        </p>
      ) : null}
      {row.expected ? (
        <p className="mt-1 break-words text-xs text-[var(--studio-muted)]">
          {t('记录中的参考', 'Recorded reference')} · {row.expected}
        </p>
      ) : null}
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <select
          className={field}
          value={choice}
          disabled={saving}
          aria-label={`${row.course_name} ${t('错因', 'mistake reason')}`}
          onChange={event => setChoice(event.target.value as MistakeReason)}
        >
          <option value="" disabled>
            {t('标记错因', 'Tag a mistake')}
          </option>
          {mistakeReasons.map(key => (
            <option key={key} value={key}>
              {reason[key]}
            </option>
          ))}
        </select>
        <StudioPill
          disabled={!choice || saving || choice === row.reason}
          onClick={() => void save()}
        >
          {t('保存错因', 'Save reason')}
        </StudioPill>
      </div>
      {failed ? (
        <p className="mt-1 text-sm" role="alert">
          {t('未能保存，请重试。', 'Couldn’t save. Try again.')}
        </p>
      ) : null}
    </li>
  )
}

function AdviceRow({
  row,
  report,
  language,
  workspaceId,
}: {
  row: ReflectionSuggestion
  report: Retrospective
  language: LocalLanguage
  workspaceId: string
}) {
  const { t, family, reason } = reflectionCopy(language)
  const [text, setText] = useState(row.text[language])
  const [editing, setEditing] = useState(false)
  const [source, setSource] = useState<'local' | 'ai'>('local')
  const [busy, setBusy] = useState<'phrase' | 'save' | null>(null)
  const [state, setState] = useState<'saved' | 'dismissed' | 'failed' | 'original' | null>(null)
  async function phrase() {
    setBusy('phrase')
    setState(null)
    try {
      const result = await phrasedStudySuggestion(row.id, report, language, workspaceId)
      setText(result.text)
      setSource(result.source)
      if (result.source === 'local') setState('original')
    } catch {
      setState('original')
    } finally {
      setBusy(null)
    }
  }
  async function save() {
    setBusy('save')
    setState(null)
    try {
      await adoptStudySuggestion(row.id, text.trim(), report, language, workspaceId)
      setState('saved')
    } catch {
      setState('failed')
    } finally {
      setBusy(null)
    }
  }
  if (state === 'dismissed') return null
  return (
    <article className="rounded-xl border border-[var(--studio-border)] p-3.5">
      <p className="text-xs font-medium text-[var(--studio-muted)]">
        {family[row.subject_family]} · {reason[row.reason]} ·{' '}
        {t(`${row.count} 次记录`, `${row.count} recorded`)}
      </p>
      {editing && state !== 'saved' ? (
        <textarea
          className={`${field} mt-2 w-full`}
          rows={2}
          maxLength={240}
          value={text}
          disabled={!!busy}
          onChange={event => setText(event.target.value)}
          aria-label={t('学法内容', 'Method text')}
        />
      ) : (
        <p className="mt-2 break-words text-sm font-medium leading-6">{text}</p>
      )}
      <p className="mt-1 text-xs text-[var(--studio-muted)]">
        {source === 'ai'
          ? t('表述经 AI 润色', 'Wording refined with AI')
          : t('本机建议', 'Local suggestion')}
      </p>
      {state === 'saved' ? (
        <p className="mt-2 text-sm" role="status">
          {t('已写进我的学法。', 'Saved to your methods.')}{' '}
          <Link className="underline" href={scopedUrl('/studio/methods', workspaceId)}>
            {t('打开学法', 'Open methods')}
          </Link>
        </p>
      ) : (
        <div className="mt-2 space-y-2">
          <div className="flex flex-wrap gap-2">
            {editing ? (
              <>
                <StudioPill active disabled={!!busy || !text.trim()} onClick={() => void save()}>
                  {t('确认写入学法', 'Confirm saving method')}
                </StudioPill>
                <StudioPill disabled={!!busy} onClick={() => setEditing(false)}>
                  {t('取消', 'Cancel')}
                </StudioPill>
              </>
            ) : (
              <>
                <StudioPill active disabled={!!busy} onClick={() => setEditing(true)}>
                  {t('写进我的学法', 'Add to my methods')}
                </StudioPill>
                <StudioPill disabled={!!busy} onClick={() => setState('dismissed')}>
                  {t('不需要', 'Dismiss')}
                </StudioPill>
              </>
            )}
            <StudioPill disabled={!!busy} onClick={() => void phrase()}>
              {busy === 'phrase' ? t('正在润色…', 'Refining…') : t('用 AI 润色', 'Refine with AI')}
            </StudioPill>
          </div>
          <p className="text-xs text-[var(--studio-muted)]">
            {t(
              '润色会发送这条建议和汇总次数给模型，可能产生模型费用。',
              'Refining sends this suggestion and its aggregate count to your model and may incur a model charge.'
            )}
          </p>
        </div>
      )}
      {state === 'failed' ? (
        <p className="mt-2 text-sm" role="alert">
          {t('未能保存。请刷新本周复盘并重试。', 'Couldn’t save. Refresh this week and try again.')}
        </p>
      ) : null}
      {state === 'original' ? (
        <p className="mt-2 text-sm" role="status">
          {t('保留本机生成的原建议。', 'Kept the original local wording.')}
        </p>
      ) : null}
    </article>
  )
}

function retrospectiveHasData(report: Retrospective): boolean {
  return (
    report.activity_dates.length > 0 ||
    report.days.some(row => row.answers > 0 || row.reviews > 0) ||
    report.independent_attempts > 0 ||
    report.assisted_attempts > 0 ||
    report.unknown_conditions > 0 ||
    report.review_count > 0 ||
    report.completed_plan_items > 0 ||
    report.coverage.some(course => course.covered > 0) ||
    report.reasons.length > 0 ||
    report.untagged_mistakes > 0 ||
    report.mistakes.length > 0 ||
    report.suggestions.length > 0
  )
}

export default function StudioRetrospective() {
  const { i18n } = useTranslation()
  const language: LocalLanguage = i18n.resolvedLanguage?.startsWith('zh') ? 'zh' : 'en'
  const { t, reason } = reflectionCopy(language)
  const params = useSearchParams()
  const accountEpoch = useAccountEpoch()
  const workspaceId = params.get('dt_workspace') ?? params.get('workspace') ?? ''
  const [week, setWeek] = useState<string | null>(null)
  const [revision, setRevision] = useState(0)
  const requestKey = JSON.stringify([accountEpoch, workspaceId, week, revision])
  const [snapshot, setSnapshot] = useState<{ key: string; report: Retrospective | null } | null>(
    null
  )
  useEffect(() => {
    const controller = new AbortController()
    void getRetrospective(week, controller.signal, workspaceId)
      .then(report => {
        if (!controller.signal.aborted) setSnapshot({ key: requestKey, report })
      })
      .catch(() => {
        if (!controller.signal.aborted) setSnapshot({ key: requestKey, report: null })
      })
    return () => controller.abort()
  }, [requestKey, week, workspaceId])

  const ready = snapshot?.key === requestKey
  const report = ready ? snapshot.report : null
  const hasData = report ? retrospectiveHasData(report) : false
  const answers = report?.days.reduce((total, row) => total + row.answers, 0) ?? 0
  const max = Math.max(1, ...(report?.days.map(row => Math.max(row.answers, row.reviews)) ?? []))
  const currentDate = useLocalCalendarDay()
  const dayLabel = new Intl.DateTimeFormat(language, { weekday: 'short', timeZone: 'UTC' })

  return (
    <main className="studio-page space-y-4">
      <StudyWorkflowLinks active="review" />
      <StudioHero
        title={t('回看这一周', 'Review your week')}
        description={
          report && hasData
            ? t(
                `作答 ${answers} 次，复习 ${report.review_count} 次。`,
                `${answers} answers and ${report.review_count} reviews recorded.`
              )
            : report
              ? t('还没有真实学习记录。', 'There are no real study records yet.')
              : t('根据当前空间的本机记录回顾学习。', 'Review the local records for this workspace.')
        }
        actions={
          report ? (
            <nav
              aria-label={t('选择周', 'Select week')}
              className="flex flex-wrap items-center gap-1.5 text-sm"
            >
              <StudioPill
                aria-label={t('上一周', 'Previous week')}
                onClick={() => setWeek(stepCalendarDay(report.week_start, -7))}
              >
                <ChevronLeft size={16} aria-hidden="true" />
              </StudioPill>
              <span className="px-1 text-xs tabular-nums">
                {report.week_start} – {report.week_end}
              </span>
              <StudioPill
                aria-label={t('下一周', 'Next week')}
                disabled={!currentDate || report.week_end >= currentDate}
                onClick={() => setWeek(stepCalendarDay(report.week_start, 7))}
              >
                <ChevronRight size={16} aria-hidden="true" />
              </StudioPill>
              {week ? (
                <StudioPill onClick={() => setWeek(null)}>{t('本周', 'This week')}</StudioPill>
              ) : null}
            </nav>
          ) : null
        }
      >
        {report && hasData ? (
          <>
            <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {[
                [t('学习天数', 'Active days'), report.activity_dates.length],
                [
                  t('独立答对／独立作答', 'Independent correct / attempts'),
                  report.independent_attempts
                    ? `${report.independent_cleared}/${report.independent_attempts}`
                    : '—',
                ],
                [t('辅助作答', 'Assisted attempts'), report.assisted_attempts],
                [
                  t('已完成／当前到期复习任务', 'Done / currently due review tasks'),
                  report.due_plan_items
                    ? `${report.completed_plan_items}/${report.due_plan_items}`
                    : '—',
                ],
              ].map(([label, value]) => (
                <div key={label}>
                  <dt className="text-xs text-[var(--studio-muted)]">{label}</dt>
                  <dd className="mt-1 font-serif text-2xl tabular-nums">{value}</dd>
                </div>
              ))}
            </dl>
          </>
        ) : null}
      </StudioHero>
      {!ready ? (
        <StudioCard>
          <p role="status" className={muted}>
            {t('正在读取本机学习记录…', 'Reading your study history…')}
          </p>
        </StudioCard>
      ) : null}
      {ready && !report ? (
        <StudioCard>
          <p role="alert" className={muted}>
            {t('无法读取复盘。', 'Couldn’t load the review.')}
          </p>
          <StudioPill onClick={() => setRevision(value => value + 1)}>
            {t('重试', 'Retry')}
          </StudioPill>
        </StudioCard>
      ) : null}
      {report && !hasData ? (
        <StudioCard className="space-y-3">
          <StudioSectionHeading title={t('还没有可复盘的学习记录', 'No study records to review yet')} />
          <p className={muted}>
            {t(
              '完成一次学习计划或任务后，这里会显示真实的作答、复习和完成情况。',
              'Finish a study plan or task and this page will show your real answers, reviews and completion here.'
            )}
          </p>
          <Link className="studio-pill inline-flex items-center" href={scopedUrl('/studio/plan', workspaceId)}>
            {t('先完成一次学习计划或任务', 'Finish a study plan or task first')}
          </Link>
        </StudioCard>
      ) : null}
      {report && hasData ? (
        <>
          <div className="grid gap-4 xl:grid-cols-2">
            <StudioCard>
              <StudioSectionHeading title={t('每天的作答与复习', 'Daily answers and reviews')} />
              <p className={`${muted} mt-2`}>
                {t(
                  '按本地日期汇总。复核不重复记成一次作答。',
                  'Counted by local date. Reviewing an answer does not count as another submission.'
                )}
              </p>
              {answers + report.review_count > 0 ? (
                <>
                  <div className="mt-4 flex flex-wrap gap-3 text-xs text-[var(--studio-muted)]">
                    <span className="inline-flex items-center gap-1.5">
                      <span
                        className="size-2.5 rounded-sm bg-[var(--studio-accent)]"
                        aria-hidden="true"
                      />
                      {t('作答', 'Answers')}
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <span
                        className="size-2.5 rounded-sm border border-[var(--studio-accent)] bg-[var(--studio-accent-wash)]"
                        aria-hidden="true"
                      />
                      {t('复习', 'Reviews')}
                    </span>
                  </div>
                  <ol
                    className="mt-4 grid grid-cols-7 gap-1.5 text-center text-xs sm:gap-2"
                    aria-label={t('作答和复习日统计', 'Daily counts')}
                  >
                    {report.days.map(row => (
                      <li
                        key={row.date}
                        aria-label={`${row.date} · ${row.answers} ${t('作答', 'answers')} · ${row.reviews} ${t('复习', 'reviews')}`}
                      >
                        <div
                          className="flex h-20 items-end justify-center gap-1"
                          aria-hidden="true"
                        >
                          <span
                            className="w-2.5 rounded-t-sm bg-[var(--studio-accent)] sm:w-3.5"
                            style={{ height: `${(row.answers / max) * 100}%` }}
                          />
                          <span
                            className="w-2.5 rounded-t-sm border border-[var(--studio-accent)] bg-[var(--studio-accent-wash)] sm:w-3.5"
                            style={{
                              height: `${(row.reviews / max) * 100}%`,
                              borderWidth: row.reviews ? 1 : 0,
                            }}
                          />
                        </div>
                        <div className="mt-2 text-[var(--studio-muted)]">
                          {dayLabel.format(new Date(`${row.date}T00:00:00Z`))}
                        </div>
                        <div className="mt-1 tabular-nums">
                          {row.answers} · {row.reviews}
                        </div>
                      </li>
                    ))}
                  </ol>
                </>
              ) : (
                <p className={`${muted} mt-4`}>
                  {t(
                    '这一周还没有作答或复习记录。',
                    'There are no answers or reviews recorded this week.'
                  )}
                </p>
              )}
              {report.unknown_conditions > 0 ? (
                <p className={`${muted} mt-3`}>
                  {t(
                    `有 ${report.unknown_conditions} 次自评、未判分或历史作答缺少明确的独立条件。`,
                    `${report.unknown_conditions} self-assessed, ungraded or historical answers have unknown independence.`
                  )}
                </p>
              ) : null}
            </StudioCard>
            <StudioCard>
              <StudioSectionHeading title={t('考纲覆盖', 'Syllabus coverage')} />
              {report.coverage.length ? (
                <ul className="mt-3 space-y-3">
                  {report.coverage.map(course => (
                    <li key={course.course_id}>
                      <div className="mb-1 flex justify-between gap-2 text-sm">
                        <Link
                          className="underline underline-offset-4"
                          href={scopedUrl(
                            `/courses/${encodeURIComponent(course.course_id)}`,
                            workspaceId
                          )}
                        >
                          {course.course_name}
                        </Link>
                        <span className="shrink-0 tabular-nums">
                          {course.covered}/{course.total}
                        </span>
                      </div>
                      <progress
                        className="h-2 w-full accent-[var(--studio-accent)]"
                        aria-label={course.course_name}
                        value={course.covered}
                        max={course.total}
                      />
                    </li>
                  ))}
                </ul>
              ) : (
                <p className={`${muted} mt-4`}>
                  {t(
                    '还没有考纲覆盖记录。添加考纲后，可以逐项确认进度。',
                    'There is no syllabus coverage to report. Add an outline and check off units as you go.'
                  )}
                </p>
              )}
            </StudioCard>
            <StudioCard>
              <StudioSectionHeading title={t('常见错因', 'Common mistakes')} />
              {report.reasons.length ? (
                <dl className="mt-3 space-y-2">
                  {report.reasons.map(row => (
                    <div key={row.reason} className="flex justify-between gap-3 text-sm">
                      <dt>{reason[row.reason]}</dt>
                      <dd className="tabular-nums">{row.count}</dd>
                    </div>
                  ))}
                </dl>
              ) : null}
              {report.untagged_mistakes > 0 ? (
                <p className={`${muted} mt-3`}>
                  {t(
                    `${report.untagged_mistakes} 次错误尚未标记错因。`,
                    `${report.untagged_mistakes} incorrect answers are untagged.`
                  )}
                </p>
              ) : null}
              {report.mistakes.length ? (
                <details className="mt-3">
                  <summary className="cursor-pointer text-sm font-medium">
                    {t('查看作答并标记错因', 'Review answers and tag mistakes')}
                  </summary>
                  <ol className="mt-2">
                    {report.mistakes.map(row => (
                      <MistakeRow
                        key={`${row.attempt_key}:${row.reason}`}
                        row={row}
                        language={language}
                        onSave={async value => {
                          await tagStudyMistake(row.attempt_key, value, report, workspaceId)
                          setRevision(current => current + 1)
                        }}
                      />
                    ))}
                  </ol>
                </details>
              ) : (
                <p className={`${muted} mt-3`}>
                  {t('这一周没有已判为错误的作答。', 'No answer was graded incorrect this week.')}
                </p>
              )}
            </StudioCard>
            <StudioCard>
              <StudioSectionHeading title={t('给你的建议', 'Suggestions for you')} />
              {report.suggestions.length ? (
                <div className="mt-3 space-y-3">
                  {report.suggestions.map(row => (
                    <AdviceRow
                      key={`${language}:${row.id}`}
                      row={row}
                      report={report}
                      language={language}
                      workspaceId={workspaceId}
                    />
                  ))}
                </div>
              ) : (
                <p className={`${muted} mt-4`}>
                  {t(
                    '标记错因后，这里会根据记录给出可尝试的学法。',
                    'Tag a mistake to get a study suggestion tied to your records.'
                  )}
                </p>
              )}
            </StudioCard>
          </div>
          <Link
            href={scopedUrl('/learning/practice', workspaceId)}
            className="inline-flex min-h-10 items-center text-sm font-medium underline underline-offset-4"
          >
            {t('打开复习队列', 'Open review queue')}
          </Link>
        </>
      ) : null}
    </main>
  )
}

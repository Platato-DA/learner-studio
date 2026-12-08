'use client'

import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  confirmStudyPlan,
  getStudyPlan,
  studyPlanCalendarUrl,
  type PlanItem,
  type StudyPlan,
} from '@/lib/study-plan-api'
import { panelClass } from '@/components/manual-study/shared'
import { activeWorkspaceId } from '@/lib/workspace-scope'

/**
 * What to study first, and why that.
 *
 * The rank is only shown with the inputs it came from: a syllabus weight the
 * student typed, or the honest admission that mastery has not been measured.
 * Adding items to Today is the one write, and it is the student's click — the
 * plan itself never creates work.
 */
export function CourseStudyPlan({
  courseId,
  workspaceId = activeWorkspaceId(),
}: {
  courseId: string
  workspaceId?: string
}) {
  const { t, i18n } = useTranslation()
  const [plan, setPlan] = useState<StudyPlan | null>(null)
  const [failed, setFailed] = useState(false)
  const [retrying, setRetrying] = useState(0)
  const [writeError, setWriteError] = useState(false)
  const [added, setAdded] = useState(0)
  const [changed, setChanged] = useState(false)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    let alive = true
    setPlan(null)
    setAdded(0)
    getStudyPlan(courseId, undefined, workspaceId)
      .then(value => {
        if (alive) setPlan(value)
      })
      .catch(() => {
        if (alive) setFailed(true)
      })
    return () => {
      alive = false
    }
  }, [courseId, retrying, workspaceId])

  const addToToday = useCallback(async () => {
    if (!plan || saving) return
    setSaving(true)
    setWriteError(false)
    setChanged(false)
    try {
      const result = await confirmStudyPlan(courseId, {
        expected_plan_version: plan.plan_version,
        limit: 3,
        workspace_id: workspaceId,
        tz: plan.timezone,
      })
      setAdded(result.created_card_ids.length + result.existing_card_ids.length)
    } catch (error) {
      // A 409 means the course moved since this plan was read: the new plan
      // wins, so fetch it and let the student review before confirming again.
      const status = (error as { status?: number }).status
      if (status === 409) {
        try {
          const fresh = await getStudyPlan(courseId, undefined, workspaceId)
          setPlan(fresh)
          setChanged(true)
        } catch {
          setWriteError(true)
        }
      } else {
        setWriteError(true)
      }
    } finally {
      setSaving(false)
    }
  }, [courseId, plan, saving, workspaceId])

  // A plan the student never asked for should not shout: a quiet line and a
  // way to try again, without stealing the alert channel from their own actions.
  if (failed)
    return (
      <section className={panelClass}>
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-base font-semibold">{t('Study plan')}</h2>
          <button
            type="button"
            onClick={() => {
              setFailed(false)
              setRetrying(n => n + 1)
            }}
            className="min-h-9 text-xs font-medium text-[var(--muted-foreground)] underline underline-offset-4"
          >
            {t('Try again')}
          </button>
        </div>
        <p className="mt-1 text-xs text-[var(--muted-foreground)]">
          {t('The plan could not be built.')}
        </p>
      </section>
    )
  if (!plan) return null

  const day = new Intl.DateTimeFormat(i18n.language || 'en', { month: 'short', day: 'numeric' })
  const reason = (item: PlanItem): string => {
    if (item.mastery !== null && item.weight !== null) {
      return t('Syllabus weight {{weight}}%, measured mastery {{mastery}}%.', {
        weight: Math.round(item.weight),
        mastery: Math.round(item.mastery * 100),
      })
    }
    if (item.weight !== null) {
      return item.diagnosis === 'claimed'
        ? t('Weight {{weight}}% — confirmed, but nothing has measured it yet.', {
            weight: Math.round(item.weight),
          })
        : t('Weight {{weight}}% — diagnose it first.', { weight: Math.round(item.weight) })
    }
    return item.diagnosis === 'claimed'
      ? t('No syllabus weight — confirmed, not measured.')
      : t('No syllabus weight — diagnose it first.')
  }

  return (
    <section className={panelClass}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-base font-semibold">{t('Study plan')}</h2>
        <span className="flex items-baseline gap-3">
          {plan.items.length > 0 && (
            <a
              href={studyPlanCalendarUrl(courseId, workspaceId)}
              download="study-plan.ics"
              className="text-xs font-medium text-[var(--muted-foreground)] underline underline-offset-4 hover:text-[var(--foreground)]"
            >
              {t('Export to calendar')}
            </a>
          )}
          {plan.items.length > 0 &&
            (added > 0 ? (
              <span className="text-xs text-[var(--muted-foreground)]">
                {t('{{count}} tasks in Today', { count: added })}
              </span>
            ) : (
              <button
                type="button"
                onClick={() => void addToToday()}
                disabled={saving}
                aria-busy={saving}
                className="min-h-9 rounded-lg border border-[var(--border)] px-3 text-xs font-medium transition-colors hover:border-[var(--foreground)]/25 disabled:opacity-60"
              >
                {saving ? t('Adding…') : t('Add the first three to Today')}
              </button>
            ))}
        </span>
      </div>

      {plan.exam ? (
        <p className="mt-1 text-xs text-[var(--muted-foreground)]">
          {t('{{title}} · {{date}}', {
            title: plan.exam.title,
            date: day.format(new Date(`${plan.exam.date}T00:00:00`)),
          })}
          <span className="ml-2 tabular-nums">
            {new Intl.RelativeTimeFormat(i18n.language || 'en', { numeric: 'auto' }).format(
              plan.exam.days,
              'day'
            )}
          </span>
        </p>
      ) : null}

      {plan.items.length === 0 ? (
        <p className="mt-2 text-xs text-[var(--muted-foreground)]">
          {plan.notes[0] ?? t('Nothing to plan yet.')}
        </p>
      ) : (
        <ol className="mt-3 divide-y divide-[var(--border)]">
          {plan.items.map(item => (
            <li key={item.point_id} className="min-w-0 py-2.5">
              <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                <span className="min-w-0 break-words text-sm font-medium">{item.title}</span>
                <span className="text-[11px] tabular-nums text-[var(--muted-foreground)]">
                  {day.format(new Date(`${item.due}T00:00:00`))} · {item.minutes}′
                </span>
              </div>
              <p className="mt-0.5 text-[11.5px] text-[var(--muted-foreground)]">{reason(item)}</p>
            </li>
          ))}
        </ol>
      )}

      {writeError ? (
        <p role="alert" className="mt-2 text-[11px] text-[var(--destructive)]">
          {t('Those tasks could not be added.')}
        </p>
      ) : null}

      {changed ? (
        <p role="status" className="mt-2 text-[11px] text-[var(--muted-foreground)]">
          {t('The plan changed. Review the new one.')}
        </p>
      ) : null}

      {plan.items.length > 0 && plan.notes.length > 0 ? (
        <ul className="mt-2 space-y-0.5 text-[11px] text-[var(--muted-foreground)]">
          {plan.notes.map(note => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      ) : null}
    </section>
  )
}

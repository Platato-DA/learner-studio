'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { courseHref, getTodayAgenda, type TodayAgenda } from '@/lib/today-api'
import { panelClass } from './shared'

/**
 * The cross-course part of today: what is due, what is coming, and how much
 * courseware the student has actually checked. A course with no dates or no
 * parsed pages shows only what exists.
 */
export function TodayCourses() {
  const { t, i18n } = useTranslation()
  const [agenda, setAgenda] = useState<TodayAgenda | null>(null)
  const [failed, setFailed] = useState(false)
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    let alive = true
    getTodayAgenda()
      .then(value => { if (alive) setAgenda(value) })
      .catch(() => { if (alive) setFailed(true) })
    return () => { alive = false }
  }, [revision])
  if (failed) return <section className={panelClass}>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-base font-semibold">{t('Courses today')}</h2>
      <button type="button" className="min-h-10 text-xs underline underline-offset-4" onClick={() => { setFailed(false); setRevision(n => n + 1) }}>{t('Retry')}</button>
    </div>
  </section>
  if (!agenda || !agenda.courses.length) return null
  const language = i18n.language || 'en'
  const day = new Intl.DateTimeFormat(language, { month: 'short', day: 'numeric' })
  const relative = new Intl.RelativeTimeFormat(language, { numeric: 'auto' })
  return <section className={panelClass}>
    <h2 className="text-base font-semibold">{t('Courses today')}</h2>
    <ul className="mt-3 divide-y divide-[var(--border)]">
      {agenda.courses.map(course => <li key={course.course_id} className="min-w-0 py-3">
        <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
          <Link href={courseHref(course.course_id)} className="min-w-0 break-words text-sm font-medium hover:text-[var(--primary)]">{course.name}</Link>
          {course.points && <span className="text-xs tabular-nums text-[var(--muted-foreground)]">{t('{{done}} of {{total}} points checked', { done: course.points.confirmed, total: course.points.total })}</span>}
        </div>
        {course.exam && <p className="mt-1 text-xs text-[var(--muted-foreground)]">{t('{{title}} · exam {{when}}', { title: course.exam.title, when: day.format(new Date(`${course.exam.date}T00:00:00`)) })}<span className="ml-2 tabular-nums">{relative.format(course.exam.days, 'day')}</span></p>}
        {course.due.length > 0 && <ul className="mt-2 space-y-1">
          {course.due.slice(0, 2).map(item => <li key={`${item.title}:${item.due_at}`} className="flex flex-wrap items-baseline gap-2 text-xs">
            <span className={item.overdue ? 'text-[var(--destructive)]' : 'text-[var(--muted-foreground)]'}>{day.format(new Date(`${item.due_at}T00:00:00`))}</span>
            <span className="min-w-0 break-words">{item.title}</span>
          </li>)}
        </ul>}
      </li>)}
    </ul>
  </section>
}

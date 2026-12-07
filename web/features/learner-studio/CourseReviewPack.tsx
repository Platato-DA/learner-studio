'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { panelClass } from '@/components/manual-study/shared'
import { courseHref } from '@/lib/today-api'
import { apiUrl, requestJson } from '@/shared/api/client'

interface SprintPoint {
  point_id: string
  title: string
  unit_title?: string
  weight: number
  mastery?: number | null
  priority?: number
}

interface SprintUnit {
  unit_id: string
  title: string
  weight: number | null
  exam_date?: string
}

interface PackPreview {
  course_id: string
  course_name: string
  counts: {
    materials: number
    points: number
    attempts: number
    mistakes: number
    stale_points: number
    /** Attempts cut from a file version that has since moved; kept out of mistakes. */
    dropped_stale_attempts?: number
    uncovered_units?: number
    weak_points?: number
    diagnosis_points?: number
  }
  materials: { filename: string; page_count: number; coverage: string }[]
  sprint?: {
    uncovered_units: SprintUnit[]
    weak_points: SprintPoint[]
    diagnosis_points: SprintPoint[]
    today_practice: (SprintPoint & { reason: 'weak' | 'diagnose' })[]
    unweighted_points: number
  }
  formats: string[]
}

/**
 * The review pack, with its range shown before it leaves the account.
 *
 * Two plain files: one to read, one to sort. The counts come from the same
 * records the course page shows, so what is listed here is what the file holds.
 */
export function CourseReviewPack({ courseId }: { courseId: string }) {
  const { t } = useTranslation()
  const [result, setResult] = useState<{ url: string; preview: PackPreview } | null>(null)
  const [failedUrl, setFailedUrl] = useState<string | null>(null)
  const [retrying, setRetrying] = useState(0)
  const packPath = `/api/learner/review-pack/${encodeURIComponent(courseId)}`
  const previewUrl = apiUrl(packPath)

  useEffect(() => {
    let alive = true
    requestJson<PackPreview>(previewUrl, { cache: 'no-store', skipAuthRedirect: true })
      .then(preview => { if (alive) setResult({ url: previewUrl, preview }) })
      .catch(() => { if (alive) setFailedUrl(previewUrl) })
    return () => { alive = false }
  }, [previewUrl, retrying])

  if (failedUrl === previewUrl) return <section className={panelClass}>
    <div className="flex items-center justify-between gap-2">
      <h2 className="text-base font-semibold">{t('Review pack')}</h2>
      <button type="button" onClick={() => { setFailedUrl(null); setRetrying(n => n + 1) }}
        className="min-h-9 text-xs font-medium text-[var(--muted-foreground)] underline underline-offset-4">
        {t('Try again')}
      </button>
    </div>
    <p className="mt-1 text-xs text-[var(--muted-foreground)]">{t('The review pack could not be prepared.')}</p>
  </section>
  const preview = result?.url === previewUrl ? result.preview : null
  if (!preview) return null

  const { counts } = preview
  return <section className={panelClass}>
    <h2 className="text-base font-semibold">{t('Review pack')}</h2>
    <p className="mt-1 text-xs text-[var(--muted-foreground)]">
      {t('{{points}} points · {{attempts}} attempts · {{mistakes}} mistakes', {
        points: counts.points,
        attempts: counts.attempts,
        mistakes: counts.mistakes,
      })}
      {counts.stale_points > 0 ? ` · ${t('{{count}} need a re-check', { count: counts.stale_points })}` : ''}
      {(counts.dropped_stale_attempts ?? 0) > 0
        ? ` · ${t('{{count}} attempts from an older version', { count: counts.dropped_stale_attempts })}`
        : ''}
    </p>

    {preview.materials.length > 0 ? <ul className="mt-2 space-y-0.5 text-[11.5px] text-[var(--muted-foreground)]">
      {preview.materials.map(material => <li key={material.filename} className="truncate">
        {material.filename} · {material.page_count} · {material.coverage}
      </li>)}
    </ul> : null}

    {preview.sprint && <div className="mt-4 space-y-3 border-t border-[var(--border)] pt-3">
      <h3 className="text-sm font-medium">{t('Exam sprint')}</h3>

      <div>
        <p className="text-xs font-semibold">{t('Uncovered syllabus units')}</p>
        {preview.sprint.uncovered_units.length
          ? <ul className="mt-1 list-disc pl-5 text-xs leading-6 text-[var(--muted-foreground)]">
              {preview.sprint.uncovered_units.map(unit => <li key={unit.unit_id}>
                {unit.title} · {typeof unit.weight === 'number' ? t('{{weight}}% weight', { weight: unit.weight }) : t('weight unknown')}
              </li>)}
            </ul>
          : <p className="mt-1 text-xs leading-6 text-[var(--muted-foreground)]">{t('No uncovered confirmed unit.')}</p>}
      </div>

      <div>
        <p className="text-xs font-semibold">{t('High-priority weak points')}</p>
        {preview.sprint.weak_points.length
          ? <ul className="mt-1 list-disc pl-5 text-xs leading-6 text-[var(--muted-foreground)]">
              {preview.sprint.weak_points.map(point => <li key={point.point_id}>
                {point.title} · {t('{{weight}}% weight · {{mastery}}% mastery', {
                  weight: point.weight,
                  mastery: Math.round(Number(point.mastery ?? 0) * 100),
                })}
              </li>)}
            </ul>
          : <p className="mt-1 text-xs leading-6 text-[var(--muted-foreground)]">{t('No measured weak point yet.')}</p>}
      </div>

      <div>
        <p className="text-xs font-semibold">{t('Not measured yet — diagnose first')}</p>
        {preview.sprint.diagnosis_points.length
          ? <ul className="mt-1 list-disc pl-5 text-xs leading-6 text-[var(--muted-foreground)]">
              {preview.sprint.diagnosis_points.map(point => <li key={point.point_id}>
                {point.title} · {t('{{weight}}% weight · not measured', { weight: point.weight })}
              </li>)}
            </ul>
          : <p className="mt-1 text-xs leading-6 text-[var(--muted-foreground)]">{t('Answer a practice card to measure mastery.')}</p>}
      </div>

      <div>
        <p className="text-xs font-semibold">{t('Today’s practice')}</p>
        {preview.sprint.today_practice.length
          ? <ul className="mt-1 list-disc pl-5 text-xs leading-6 text-[var(--muted-foreground)]">
              {preview.sprint.today_practice.map(point => <li key={point.point_id}>{point.title}</li>)}
            </ul>
          : <p className="mt-1 text-xs leading-6 text-[var(--muted-foreground)]">{t('No practice candidate yet.')}</p>}
        <Link href={courseHref(courseId)} className="mt-2 inline-flex min-h-9 items-center text-xs font-medium underline underline-offset-4">{t('Open course practice')}</Link>
      </div>

      {preview.sprint.unweighted_points > 0 && <p className="text-xs leading-6 text-[var(--muted-foreground)]">
        {t('unweightedSprint', { count: preview.sprint.unweighted_points })}
      </p>}
    </div>}

    <div className="mt-3 flex flex-wrap gap-2">
      {(['md', 'csv'] as const).map(format => {
        const label = format === 'md' ? t('Download Markdown') : t('Download CSV')
        // Let the browser download the pack from the same workspace as the preview.
        const href = apiUrl(`${packPath}/download?format=${format}`)
        return counts.points === 0
          ? <span key={format} aria-disabled="true"
              className="inline-flex min-h-9 items-center rounded-lg border border-[var(--border)] px-3 text-xs font-medium opacity-40">
              {label}
            </span>
          : <a key={format} href={href} download
              className="inline-flex min-h-9 items-center rounded-lg border border-[var(--border)] px-3 text-xs font-medium transition-colors hover:border-[var(--foreground)]/25">
              {label}
            </a>
      })}
    </div>
  </section>
}

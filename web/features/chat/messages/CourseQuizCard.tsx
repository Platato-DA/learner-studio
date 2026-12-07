'use client'

import { useCloseOnNavigation } from "@/hooks/useCloseOnNavigation"
import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, FileText, X } from 'lucide-react'
import {
  listCourseMaterials,
  type PageKind,
} from '@/lib/course-materials-api'
import { CoursePractice } from '@/features/learner-studio/CoursePractice'
import { useStudioCopy } from '@/features/learner-studio/copy'

type PointChoice = {
  pointId: string
  materialId: string
  filename: string
  title: string
  summary: string
  pageKind: PageKind
  page: number
}

/**
 * The "test me" card: a self-contained practice surface for one course, opened
 * straight from chat rather than as another question in the thread. The
 * student picks a knowledge point first — a card about "this" needs to know
 * what "this" is — then the practice flow takes over exactly as it does from
 * the materials page. A point the stored file has already moved past is not
 * offered, matching what the answering path would cite.
 */
export function CourseQuizCard({
  courseId,
  pointId,
  materialId,
  onClose,
}: {
  courseId: string
  pointId?: string
  materialId?: string
  onClose: () => void
}) {
  useCloseOnNavigation(true, onClose)
  const { copy } = useStudioCopy()
  const [phase, setPhase] = useState<'loading' | 'ready' | 'failed'>(
    pointId ? 'ready' : 'loading',
  )
  const [points, setPoints] = useState<PointChoice[]>([])
  const [sourceOpen, setSourceOpen] = useState(false)
  const [selected, setSelected] = useState<PointChoice | null>(
    pointId
      ? {
          pointId,
          materialId: materialId ?? '',
          filename: '',
          title: '',
          summary: '',
          pageKind: 'page',
          page: 0,
        }
      : null,
  )

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const payload = await listCourseMaterials(courseId)
      if (signal?.aborted) return
      const choices: PointChoice[] = []
      for (const material of payload.materials) {
        for (const point of material.knowledge_points ?? []) {
          if (point.status === 'stale') continue
          choices.push({
            pointId: point.id,
            materialId: material.id,
            filename: material.filename,
            title: point.title,
            summary: point.summary,
            pageKind: material.page_kind || 'page',
            page: point.page,
          })
        }
      }
      setPoints(choices)
      setPhase('ready')
    } catch {
      if (signal?.aborted) return
      setPhase('failed')
    }
  }, [courseId])

  useEffect(() => {
    if (pointId) return
    const controller = new AbortController()
    const started = window.setTimeout(() => void load(controller.signal), 0)
    return () => {
      window.clearTimeout(started)
      controller.abort()
    }
  }, [load, pointId])

  useEffect(() => {
    if (sourceOpen) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose, sourceOpen])

  return (
    <div
      className='fixed inset-0 z-50 flex items-end justify-center bg-black/40 sm:items-center sm:p-6'
      role='dialog'
      aria-modal={!sourceOpen || undefined}
      aria-hidden={sourceOpen || undefined}
      inert={sourceOpen}
      aria-label={copy.practice.open}
    >
      <div className='flex max-h-[85vh] w-full max-w-xl flex-col rounded-t-2xl bg-[var(--card)] p-5 text-[var(--foreground)] shadow-xl sm:rounded-2xl'>
        <div className='mb-3 flex items-center justify-between gap-3'>
          <p className='min-w-0 truncate text-sm font-medium'>
            {selected?.title || copy.practice.open}
          </p>
          <div className='flex shrink-0 items-center gap-2'>
            {selected && !pointId ? (
              <button
                type='button'
                onClick={() => setSelected(null)}
                className='inline-flex min-h-8 items-center rounded-full border border-[var(--border)] px-2.5 text-xs text-[var(--muted-foreground)] transition-colors hover:border-[var(--ring)] hover:text-[var(--foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]'
              >
                {copy.practice.changePoint}
              </button>
            ) : null}
            <button
              type='button'
              onClick={onClose}
              aria-label={copy.practice.close}
              className='inline-flex h-8 w-8 items-center justify-center rounded-full text-[var(--muted-foreground)] transition-colors hover:bg-[var(--muted)] hover:text-[var(--foreground)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]'
            >
              <X className='h-4 w-4' aria-hidden />
            </button>
          </div>
        </div>

        {selected ? (
          <CoursePractice
            courseId={courseId}
            pointId={selected.pointId}
            materialId={selected.materialId}
            onSourceOpenChange={setSourceOpen}
          />
        ) : (
          <div className='min-h-0 flex-1 overflow-y-auto'>
            {phase === 'loading' ? (
              <p role='status' className='py-2 text-sm text-[var(--muted-foreground)]'>
                {copy.practice.loading}
              </p>
            ) : null}

            {phase === 'failed' ? (
              <div className='space-y-3'>
                <p
                  role='alert'
                  className='flex items-start gap-2 rounded-xl border border-red-500/30 bg-red-500/5 px-3 py-2 text-sm leading-6 text-red-700 dark:text-red-300'
                >
                  <AlertTriangle className='mt-0.5 h-4 w-4 shrink-0' aria-hidden />
                  {copy.practice.loadFailure}
                </p>
                <button
                  type='button'
                  onClick={() => {
                    setPhase('loading')
                    void load()
                  }}
                  className='inline-flex min-h-9 items-center rounded-full border border-[var(--border)] px-3 py-1.5 text-xs transition-colors hover:border-[var(--ring)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]'
                >
                  {copy.practice.retry}
                </button>
              </div>
            ) : null}

            {phase === 'ready' ? (
              points.length ? (
                <>
                  <p className='mb-2 text-xs text-[var(--muted-foreground)]'>
                    {copy.practice.pickPoint}
                  </p>
                  <ul className='grid gap-2'>
                    {points.map(point => (
                      <li key={`${point.materialId}:${point.pointId}`}>
                        <button
                          type='button'
                          onClick={() => setSelected(point)}
                          className='w-full rounded-xl border border-[var(--border)] p-3 text-left transition-colors hover:border-[var(--ring)] hover:bg-[var(--muted)]/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--ring)]'
                        >
                          <span className='flex items-center gap-1.5 text-sm font-medium leading-6'>
                            <FileText className='h-3.5 w-3.5 shrink-0' aria-hidden />
                            <span className='min-w-0 truncate'>{point.title}</span>
                          </span>
                          <span className='mt-0.5 block truncate text-xs text-[var(--muted-foreground)]'>
                            {point.filename}
                            {point.page ? ` · ${copy.courseware.pageRef(point.pageKind, point.page)}` : ''}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </>
              ) : (
                <p className='py-2 text-sm leading-7 text-[var(--muted-foreground)]'>
                  {copy.courseware.noPoints}
                </p>
              )
            ) : null}
          </div>
        )}
      </div>
    </div>
  )
}

export default CourseQuizCard

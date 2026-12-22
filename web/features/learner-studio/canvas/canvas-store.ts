'use client'

import { useCallback, useMemo } from 'react'
import { useRetriableRead } from '@/hooks/useRetriableRead'
import { listDoubts, type LearnerDoubt } from '@/lib/learner-doubts-api'
import { getPracticeSummary, type PracticeSummary } from '@/lib/practice-api'
import { getManualSummary } from '@/lib/manual-study-api'
import { listSampleSpaces, type SampleSpace } from '@/lib/sample-spaces-api'
import { refreshTaskBoard, useTaskBoard } from '@/lib/task-board-store'
import { setCanvasPosition, type CanvasPos, type TaskBoard, type TaskCard } from '@/lib/task-board-api'

export type CanvasEntity = 'idea' | 'task' | 'doubt' | 'review' | 'sample'

export interface CanvasItem {
  ref: string
  entity: CanvasEntity
  title: string
  body?: string
  pos?: CanvasPos | null
  /** Only task cards can display a legacy coordinate outside the canvas store. */
  savedCanvasPos?: CanvasPos | null
  createdAt: string
  href?: string
  payload: unknown
}

function scopedPosition(positions: Record<string, CanvasPos>, scope: string, ref: string) {
  if (!scope) return positions[ref] ?? null
  return positions[`workspace:${scope}:${ref}`] ?? (ref.startsWith('doubt:') ? positions[ref] ?? null : null)
}

type MergeBoard = Partial<Omit<TaskBoard, 'cards' | 'canvas_positions'>> & {
  cards: TaskCard[]
  canvas_positions?: Record<string, CanvasPos>
}

export function mergeItems(
  board: MergeBoard,
  doubts: LearnerDoubt[],
  summary: Pick<PracticeSummary, 'due'>,
  scope: string,
  samples: SampleSpace[] = [],
  manualDue = 0,
): CanvasItem[] {
  const positions = board.canvas_positions ?? {}
  const items: CanvasItem[] = []
  for (const card of board.cards) {
    if (card.archived || (card.workspace_id ?? '') !== scope) continue
    const ref = `task:${card.id}`
    const savedCanvasPos = scopedPosition(positions, scope, ref)
    items.push({
      ref,
      entity: card.kind === 'idea' ? 'idea' : 'task',
      title: card.title,
      body: card.note || undefined,
      pos: savedCanvasPos ?? card.pos ?? positions[ref] ?? null,
      savedCanvasPos,
      createdAt: card.created_at,
      href: `/tasks/${card.id}`,
      payload: card,
    })
  }
  for (const doubt of doubts) {
    if (doubt.resolved) continue
    const ref = `doubt:${doubt.id}`
    items.push({
      ref,
      entity: 'doubt',
      title: doubt.text,
      pos: scopedPosition(positions, scope, ref),
      createdAt: new Date(doubt.created_at).toISOString(),
      payload: doubt,
    })
  }
  for (const [due, ref, source] of [
    [summary.due, 'review:due', 'native'],
    [manualDue, 'review:manual', 'manual'],
  ] as const) {
    if (due <= 0) continue
    items.push({
      ref,
      entity: 'review',
      title: String(due),
      pos: scopedPosition(positions, scope, ref),
      // Fixed timestamp: a per-merge Date.now() would churn layoutKey on every
      // board revision, re-scattering unpinned cards around it.
      createdAt: '9999-01-01T00:00:00.000Z',
      href: source === 'native' ? '/learning/practice?source=native&view=due' : '/learning/today?view=library&status=due',
      payload: { due, source },
    })
  }
  for (const sample of samples) {
    const ref = `sample:${sample.key}`
    items.push({
      ref,
      entity: 'sample',
      title: sample.title.en,
      body: sample.description.en,
      pos: scopedPosition(positions, scope, ref),
      // Same fixed-timestamp rule as the review card: samples keep a stable
      // layout slot instead of re-scattering on every board revision.
      createdAt: '9999-01-01T00:00:00.000Z',
      payload: sample,
    })
  }
  return items
}

/**
 * Which example cards stay on the home canvas.
 *
 * Opening one example creates that course. Only that opened card leaves the
 * shelf: a sibling example that was never opened remains useful. The whole
 * shelf retires once the learner has their own non-example course, after every
 * example was opened, or after they explicitly cleared the example spaces.
 */
export function sampleShelfState(
  samples: SampleSpace[],
  ownedCourseIds: Iterable<string>,
  collapsed = false,
): { show: boolean; openedKeys: Set<SampleSpace['key']>; unopenedKeys: SampleSpace['key'][] } {
  const sampleCourseIds = new Set(
    samples.map(sample => sample.course_id).filter((id): id is string => Boolean(id)),
  )
  const hasOwnCourse = [...ownedCourseIds].some(id => Boolean(id) && !sampleCourseIds.has(id))
  const openedKeys = new Set(samples.filter(sample => sample.course_id).map(sample => sample.key))
  const unopenedKeys = samples.filter(sample => !sample.course_id).map(sample => sample.key)
  return {
    // Before the sample list arrives there may still be an unopened example;
    // keep the sample read active so the canvas waits for it instead of
    // scattering tasks into the slots those cards are about to take.
    show: !collapsed && !hasOwnCourse && (samples.length === 0 || unopenedKeys.length > 0),
    openedKeys,
    unopenedKeys,
  }
}

export function moveItem(item: CanvasItem, pos: CanvasPos | null, scope = ''): Promise<TaskBoard> {
  const expected = item.savedCanvasPos === undefined ? item.pos ?? null : item.savedCanvasPos
  return setCanvasPosition(item.ref, pos, scope, expected)
}

/**
 * Refs whose transient drag position may be released: the board now echoes the
 * drop, or no move is in flight so the authoritative position should win.
 */
export function releasedDrags(
  drags: Record<string, { x: number; y: number; r: number }>,
  items: CanvasItem[],
  pending: ReadonlySet<string>,
): string[] {
  const positions = new Map(items.map(item => [item.ref, item.pos]))
  return Object.keys(drags).filter(ref => {
    const pos = positions.get(ref)
    if (!pos) return false
    const transient = drags[ref]
    const same =
      Math.round(pos.x) === Math.round(transient.x) &&
      Math.round(pos.y) === Math.round(transient.y) &&
      Math.round(pos.r) === Math.round(transient.r)
    return same || !pending.has(ref)
  })
}

const readPractice = (scope: string) => getPracticeSummary('', scope)
const readManualReview = (scope: string) =>
  getManualSummary(Intl.DateTimeFormat().resolvedOptions().timeZone, scope)

export function useCanvasItems(scope: string) {
  const { board, error: boardError } = useTaskBoard()
  const doubts = useRetriableRead(listDoubts, scope)
  const practice = useRetriableRead(readPractice, scope)
  const manualReview = useRetriableRead(readManualReview, scope)
  const samples = useRetriableRead(listSampleSpaces, scope)
  const items = useMemo(
    () => mergeItems(
      board ?? { cards: [], canvas_positions: {} }, doubts.data ?? [],
      practice.data ?? { due: 0 }, scope, samples.data, manualReview.data?.stats.due_count,
    ),
    [board, doubts.data, practice.data, scope, samples.data, manualReview.data],
  )

  const move = useCallback(async (item: CanvasItem, pos: CanvasPos | null) => {
    try {
      await moveItem(item, pos, scope)
      return true
    } catch {
      // A conflicting write loses to the authoritative board snapshot.
      await refreshTaskBoard().catch(() => {})
      return false
    }
  }, [scope])

  return { items, board, boardError, doubts, practice, manualReview, samples, move }
}

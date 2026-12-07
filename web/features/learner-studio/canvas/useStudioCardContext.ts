'use client'

import { useEffect, useState } from 'react'
import { getDoubt, type LearnerDoubt } from '@/lib/learner-doubts-api'
import { scopedCourseId } from '@/lib/studio-conversation'
import type { TaskBoard } from '@/lib/task-board-api'

export function useStudioCardContext(ref: string | null, scope: string, workspace: string, board: TaskBoard | null, epoch: number) {
  const courseId = scopedCourseId(scope)
  const [loaded, setLoaded] = useState<{ key: string; doubt: LearnerDoubt | null } | null>(null)
  const loadKey = JSON.stringify([ref, courseId, workspace, epoch])
  const doubtId = ref?.startsWith('doubt:') ? ref.slice(6) : ''

  useEffect(() => {
    if (!doubtId || !courseId) return
    let current = true
    void getDoubt(doubtId, courseId, workspace).then(doubt => {
      if (current) setLoaded({ key: loadKey, doubt: doubt.id === doubtId && doubt.course_id === courseId ? doubt : null })
    }).catch(() => {
      if (current) setLoaded({ key: loadKey, doubt: null })
    })
    return () => { current = false }
  }, [courseId, doubtId, loadKey, workspace])

  if (!ref) return { title: '', loading: false, unavailable: false }
  if (doubtId && courseId) {
    const doubt = loaded?.key === loadKey ? loaded.doubt : null
    return {
      title: doubt?.text ?? '',
      source: doubt?.matches[0],
      loading: loaded?.key !== loadKey,
      unavailable: loaded?.key === loadKey && !doubt,
    }
  }
  const candidates = board?.cards.filter(row => !row.archived
    && (row.workspace_id ?? '') === workspace && (row.course_id ?? '') === courseId)
  const card = ref.startsWith('task:') ? candidates?.find(row => row.id === ref.slice(5)) : undefined
  const duplicate = card && candidates?.some(row => row.id !== card.id && row.title === card.title)
  return {
    title: card?.title ?? '',
    detail: duplicate ? [card.note, '#' + card.id.slice(-6)].filter(Boolean).join(' · ') : '',
    loading: !board,
    unavailable: Boolean(board && !card),
  }
}

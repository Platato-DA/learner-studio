'use client'

import Link from 'next/link'
import { useEffect, useMemo, useState } from 'react'
import { useAuthStatus } from '@/hooks/useAuthStatus'
import { useTaskBoard, startTaskBoardSync } from '@/lib/task-board-store'
import { getTaskSuggestions } from '@/lib/task-board-api'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import { orderedLearnerTasks } from '@/lib/learner-studio'
import { useStudioCopy } from './copy'
import { secondaryClass, TaskLoadState, TaskSummary, useAccountEpoch } from './shared'
import { useSpaceCopy } from './space-copy'
import { StudioCard, StudioSectionHeading } from './StudioUI'

export function CourseTasks(props: { courseId: string; courseName: string }) {
  const auth = useAuthStatus()
  const epoch = useAccountEpoch()
  const workspace = activeWorkspaceId()
  if (auth.loading || auth.learningPolicy !== null) return null
  return <CourseTaskContent key={JSON.stringify([epoch, workspace, props.courseId])} workspace={workspace} {...props} />
}

function CourseTaskContent({ courseId, courseName, workspace }: { courseId: string; courseName: string; workspace: string }) {
  useEffect(startTaskBoardSync, [])
  const { copy } = useStudioCopy()
  const { copy: ux } = useSpaceCopy()
  const { board, error } = useTaskBoard()
  const tasks = useMemo(() => orderedLearnerTasks(board?.cards ?? []).filter(
    (task) => task.course_id === courseId && (task.workspace_id ?? '') === workspace,
  ), [board, courseId, workspace])
  const openTasks = useMemo(() => tasks.filter((task) => task.status !== 'done'), [tasks])
  const pendingKey = useMemo(
    () => openTasks.map((task) => `${task.id}:${task.updated_at}`).join('|'),
    [openTasks],
  )
  const [pendingResult, setPendingResult] = useState<{
    key: string
    value: { ids: string[]; incomplete: boolean }
  } | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    if (!openTasks.length) return () => controller.abort()
    async function load() {
      const ids: string[] = []
      let incomplete = false
      // Read the existing confirmation records only while this board is open.
      // Batch requests so a large board doesn't tie up every browser socket.
      for (let start = 0; start < openTasks.length && !controller.signal.aborted; start += 5) {
        const group = await Promise.allSettled(openTasks.slice(start, start + 5).map(async (task) => {
          const { items } = await getTaskSuggestions(task.id, controller.signal)
          return items.some((item) => item.task_id === task.id && !item.applied_updated_at &&
            item.expected_updated_at === task.updated_at) ? task.id : ''
        }))
        for (const result of group) {
          if (result.status === 'rejected') incomplete = true
          else if (result.value) ids.push(result.value)
        }
      }
      if (!controller.signal.aborted) {
        setPendingResult({ key: pendingKey, value: { ids, incomplete } })
      }
    }
    void load()
    return () => controller.abort()
  }, [openTasks, pendingKey])

  const pending = pendingResult?.key === pendingKey ? pendingResult.value : null
  const pendingIds = new Set(pending?.ids ?? [])
  const columns = [
    { key: 'todo', label: copy.statuses.todo, items: tasks.filter((task) => task.status === 'todo' && !pendingIds.has(task.id)) },
    { key: 'doing', label: copy.statuses.doing, items: tasks.filter((task) => task.status === 'doing' && !pendingIds.has(task.id)) },
    { key: 'confirm', label: ux('待确认', 'Awaiting confirmation'), items: tasks.filter((task) => pendingIds.has(task.id)) },
    { key: 'done', label: copy.statuses.done, items: tasks.filter((task) => task.status === 'done') },
  ]
  const checking = pending === null && tasks.some((task) => task.status !== 'done')

  return <section className="space-y-4">
    <StudioSectionHeading title={copy.tasks} actions={
      <Link href={scopedUrl(`/tasks?course=${encodeURIComponent(courseId)}`, workspace)} className={secondaryClass}>{copy.newTask}</Link>
    } />
    <TaskLoadState loading={!board} error={error} copy={copy} />
    {board && <div className="grid gap-3 sm:grid-cols-2">
      {columns.map((column) => <StudioCard key={column.key} className="min-w-0 p-4">
        <h3 className="font-semibold">{column.label}</h3>
        {column.items.length ? column.items.map((task) => <TaskSummary key={task.id} card={task} courseName={courseName} />)
          : <p className="mt-2 text-sm text-[var(--studio-muted)]">
            {column.key === 'confirm' && checking ? ux('正在检查提案…', 'Checking proposals…')
              : column.key === 'confirm' && pending?.incomplete ? ux('有些提案暂时无法读取。', 'Some proposals are unavailable.')
                : ux('暂无任务', 'No tasks')}
          </p>}
      </StudioCard>)}
    </div>}
  </section>
}

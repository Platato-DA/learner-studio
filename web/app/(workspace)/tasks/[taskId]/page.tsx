'use client'

import { useParams } from 'next/navigation'
import { TaskDetail } from '@/features/learner-studio/TaskDetail'

export default function TaskPage() {
  const { taskId } = useParams<{ taskId: string }>()
  return <TaskDetail key={taskId} taskId={taskId} />
}

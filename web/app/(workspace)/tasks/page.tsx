import { Suspense } from 'react'
import { TaskList } from '@/features/learner-studio/TaskList'

export default function TasksPage() {
  return <Suspense><TaskList /></Suspense>
}

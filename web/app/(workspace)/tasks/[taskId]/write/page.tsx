'use client'

import dynamic from 'next/dynamic'
import { useParams } from 'next/navigation'

const WritingWorkbench = dynamic(
  () => import('@/features/writing-workbench/WritingWorkbench').then(module => module.WritingWorkbench),
  { ssr: false },
)

export default function WriteWorkbenchPage() {
  const { taskId } = useParams<{ taskId: string }>()
  return <WritingWorkbench key={taskId} taskId={taskId} />
}

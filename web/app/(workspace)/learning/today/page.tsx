import { Suspense } from 'react'
import { TodayStudy } from '@/components/manual-study/TodayStudy'

export default function TodayPage() {
  return <Suspense><TodayStudy /></Suspense>
}

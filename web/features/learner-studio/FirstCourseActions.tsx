'use client'

import Link from 'next/link'
import { useState } from 'react'
import { createSampleCourse } from '@/lib/courses-api'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import { useStudioCopy } from './copy'
import { primaryClass, secondaryClass } from './shared'
import { useSpaceCopy } from './space-copy'
import { materialDropHandlers } from '@/lib/course-material-batch'
import { ImportPrivacy } from '@/features/learner-studio/ImportPrivacy'
import { useFileFirstCourseImport } from './StudioQuickAsk'

/**
 * What a learner can do before any course exists.
 *
 * The sample course makes the surface real without asking for material first.
 * "Import" is file-first: choosing a readable file creates its course with
 * defaults and uploads it immediately, while a refused file stops before any
 * course write. Manual course and goal creation remain available as separate
 * paths for learners who intentionally want an empty space.
 */
export function FirstCourseActions({ onCreate, createHref, openCoursesHref, className }: {
  onCreate?: () => void
  createHref?: string
  openCoursesHref?: string
  className?: string
}) {
  const { copy } = useStudioCopy()
  const { copy: ux } = useSpaceCopy()
  const scope = activeWorkspaceId()
  const [state, setState] = useState<'idle' | 'working' | 'failed'>('idle')
  const fileImport = useFileFirstCourseImport({
    scope,
    navigate: href => window.location.assign(href),
  })
  const working = state === 'working'

  async function startSample() {
    if (working) return
    setState('working')
    try {
      const created = await createSampleCourse()
      // The course page reads its own aggregate, so a second shelf request here
      // would only add a way for the hand-off to fail after the course exists.
      window.location.assign(scopedUrl(`/courses/${created.course.id}`, scope))
    } catch {
      setState('failed')
    }
  }

  return <div {...materialDropHandlers(fileImport.chooseFiles, fileImport.busy)} className={['flex flex-wrap items-center gap-2', className].filter(Boolean).join(' ')}>
    {fileImport.input}
    <button
      type="button"
      onClick={() => void startSample()}
      disabled={working || fileImport.busy}
      aria-busy={working}
      className={primaryClass}
    >
      {working ? copy.firstCourse.working : copy.firstCourse.sample}
    </button>
    <button
      type="button"
      onClick={fileImport.openFilePicker}
      disabled={working || fileImport.busy}
      aria-busy={fileImport.busy}
      className={secondaryClass}
    >
      {fileImport.busy ? ux('正在导入…', 'Importing…') : copy.firstCourse.import}
    </button>
    {onCreate ? (
      <button type="button" onClick={onCreate} className={secondaryClass} disabled={working || fileImport.busy}>{copy.firstCourse.create}</button>
    ) : createHref ? (
      <Link href={createHref} className={secondaryClass}>{copy.firstCourse.create}</Link>
    ) : null}
    {openCoursesHref ? <Link href={openCoursesHref} className={secondaryClass}>{copy.firstCourse.openCourses}</Link> : null}
    <ImportPrivacy workspace={scope} />
    {state === 'failed' ? <p role="alert" className="basis-full text-xs leading-6 text-[var(--destructive)]">{copy.firstCourse.failure}</p> : null}
    {fileImport.failure ? (
      <p role="alert" className="basis-full text-xs leading-6 text-[var(--destructive)]">
        {fileImport.failure.message}
        {fileImport.failure.retryable ? (
          <button type="button" onClick={fileImport.retry} className="ml-2 underline underline-offset-4">
            {ux('重试上传', 'Retry upload')}
          </button>
        ) : null}
      </p>
    ) : null}
  </div>
}

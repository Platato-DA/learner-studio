'use client'

import Link from 'next/link'
import { redirect, useSearchParams } from 'next/navigation'
import { useTranslation } from 'react-i18next'
import { PracticePage } from '@/components/learning/practice/PracticePage'
import { RequireCapability } from '@/components/access/RequireCapability'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import { FeaturePage, PageHeader } from '@/components/layout/FeaturePage'
import { TaskSectionTabs } from '@/features/learner-studio/TaskSectionTabs'
import { buttonClass, primaryClass } from './shared'
import { useEffect, useState } from 'react'
import { fetchAuthStatus } from '@/lib/auth'
import { useRecoveryPrincipal } from '@/features/learner-studio/shared'
import { StudyLibrary } from './StudyLibrary'
import { useTodayRoute } from './shared'

/** The un-gated wrapper exposes manual review only; native features retain their gate. */
export function ManualReviewEntry() {
  const { t } = useTranslation()
  const query = useSearchParams()
  const workspace = query.get('dt_workspace') ?? query.get('workspace') ?? activeWorkspaceId()
  if (query.get('source') === 'manual') redirect(scopedUrl('/learning/today?view=library&status=due', workspace))
  if (query.get('source') === 'native' || query.has('course') || query.has('question') || query.has('view') || query.has('create')) {
    return <RequireCapability capability="llm"><PracticePage /></RequireCapability>
  }
  return (
    <FeaturePage>
      <TaskSectionTabs active="practice" className="mb-5" />
      <PageHeader title={t('Practice')} />
      <div className="mb-5 flex flex-wrap gap-3">
        <Link className={primaryClass} href={scopedUrl('/learning/today?view=practice&kind=mistake', workspace)}>{t('Record a missed question')}</Link>
        <Link className={buttonClass} href={scopedUrl('/learning/today?view=library&status=due', workspace)}>{t('All due manual exercises')}</Link>
        <Link className={buttonClass} href={scopedUrl('/learning/practice?source=native', workspace)}>{t('Question bank')}</Link>
      </div>
      <ReviewLibrary key={workspace} workspace={workspace} />
    </FeaturePage>
  )
}


function ReviewLibrary({ workspace }: { workspace: string }) {
  const { t } = useTranslation()
  const account = useRecoveryPrincipal()
  const navigate = useTodayRoute(workspace)
  const [checked, setChecked] = useState(false)
  useEffect(() => {
    let active = true
    fetchAuthStatus().finally(() => { if (active) setChecked(true) })
    return () => { active = false }
  }, [])
  if (!account) return <p role="status">{checked ? t('Your account could not be verified. Drafts and learning records stay closed until it is available.') : t('Checking account…')}
    {checked && <button className={buttonClass} onClick={() => void fetchAuthStatus()}>{t('Retry')}</button>}</p>
  return <StudyLibrary key={account} identity={{ workspace }} navigate={navigate} />
}

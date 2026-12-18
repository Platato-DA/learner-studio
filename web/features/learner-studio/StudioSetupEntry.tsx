'use client'

import Link from 'next/link'
import { useRouter, useSearchParams } from 'next/navigation'
import { useEffect, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'

import { useAuthStatus } from '@/hooks/useAuthStatus'
import { listCourses } from '@/lib/courses-api'
import { getStudioSetup, modelSetupV1Enabled } from '@/lib/studio-setup-api'
import { activeWorkspaceId } from '@/lib/workspace-scope'

import { setupCopy } from './setup-copy'

export function StudioSetupEntry({ children }: { children: ReactNode }) {
  const auth = useAuthStatus()
  const params = useSearchParams()
  const router = useRouter()
  const { i18n } = useTranslation()
  const [checked, setChecked] = useState(false)
  // Model setup v1: the student lands on the existing canvas and connects only
  // when AI is first needed. The old automatic redirect stays behind the flag.
  const modelSetupV1 = modelSetupV1Enabled()
  // Imported/alternate workspaces or auth-managed accounts already have their
  // own context. Only an empty primary workspace gets the automatic guide.
  const eligible =
    auth.statusAvailable && !auth.enabled && !activeWorkspaceId() && !params.get('setup')

  useEffect(() => {
    if (modelSetupV1 || !eligible || checked) return
    const controller = new AbortController()
    const timeout = setTimeout(() => {
      controller.abort()
      setChecked(true)
    }, 1200)
    void getStudioSetup(controller.signal)
      .then(async state => {
        if (!state.completed && !state.configured) {
          const courses = await listCourses()
          if (!controller.signal.aborted && courses.length === 0) {
            router.replace('/studio/setup')
            return
          }
        }
        if (!controller.signal.aborted) setChecked(true)
      })
      .catch(() => {
        if (!controller.signal.aborted) setChecked(true)
      })
      .finally(() => clearTimeout(timeout))
    return () => {
      controller.abort()
      clearTimeout(timeout)
    }
  }, [checked, eligible, modelSetupV1, router])

  if (modelSetupV1) return children
  if (!params.get('setup') && (auth.loading || (eligible && !checked))) {
    const locale = i18n.resolvedLanguage?.startsWith('zh') ? 'zh' : 'en'
    const copy = setupCopy[locale]
    return (
      <div className="mx-auto flex w-full max-w-5xl flex-wrap items-center justify-between gap-3 px-5 py-8 text-sm text-[var(--muted-foreground)]">
        <p role="status">{copy.loading}</p>
        <Link href="/studio?setup=skip" className="underline underline-offset-4">
          {copy.today}
        </Link>
      </div>
    )
  }
  return children
}

'use client'

import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import type { SchemaGateMissingReason } from '@/contracts/generated/api'
import type { WritingWorkbenchError } from './api'

type Translate = (key: string, values?: Record<string, unknown>) => string

export function writingErrorText(t: Translate, error: WritingWorkbenchError): string {
  switch (error.reason) {
    case 'stale_project_version': return t('ww.errors.staleProjectVersion')
    case 'invalid_expected_updated_at': return t('ww.errors.staleProjectVersion')
    case 'project_not_found': return t('ww.errors.projectNotFound')
    case 'task_not_found': return t('ww.errors.taskNotFound')
    case 'task_archived': return t('ww.errors.taskArchived')
    case 'task_workspace_mismatch': return t('ww.errors.workspaceMismatch')
    case 'workspace_archived': return t('ww.errors.workspaceArchived')
    case 'library_not_found': return t('ww.errors.libraryNotFound')
    case 'invalid_phase': return t('ww.errors.invalidPhase')
    case 'confirmation_required': return t('ww.errors.confirmationRequired')
    case 'model_access_denied': return t('ww.errors.modelAccessDenied')
    case 'model_not_configured': return t('ww.errors.modelNotConfigured')
    case 'model_timeout': return t('ww.errors.modelTimeout')
    case 'model_response_invalid': return t('ww.errors.modelResponseInvalid')
    case 'model_upstream_failed': return t('ww.errors.modelUpstreamFailed')
    case 'network_error': return t('ww.errors.network')
    case 'request_aborted': return t('ww.errors.requestAborted')
    case 'invalid_response': return t('ww.errors.invalidResponse')
    default:
      if (error.status >= 500) return t('ww.errors.internal')
      if (error.status === 0) return t('ww.errors.network')
      return t('ww.errors.generic')
  }
}

export function writingMissingReasonText(t: Translate, reason: SchemaGateMissingReason): string {
  const key = `ww.missingReasons.${reason.code}`
  const translated = t(key)
  if (translated !== key) return translated
  return t('ww.missingReasons.generic', { field: reason.field || reason.code })
}

export function WritingErrorNotice({ error, action }: {
  error: WritingWorkbenchError
  action?: ReactNode
}) {
  return <div role="alert" className="rounded-2xl border border-[var(--destructive)] bg-[var(--destructive)]/10 p-3 text-sm">
    <div className="flex flex-wrap items-start justify-between gap-2">
      <div className="min-w-0 flex-1">
        <ErrorText error={error} />
        {error.missing_reasons && error.missing_reasons.length > 0 && <MissingReasonList reasons={error.missing_reasons} />}
      </div>
      {action}
    </div>
  </div>
}

function ErrorText({ error }: { error: WritingWorkbenchError }) {
  const { t } = useTranslation()
  return <p className="break-words">{writingErrorText(t, error)}</p>
}

export function MissingReasonList({ reasons }: { reasons: readonly SchemaGateMissingReason[] }) {
  const { t } = useTranslation()
  return <ul className="mt-2 list-disc space-y-1 pl-5">
    {reasons.map((reason, index) => <li key={`${reason.code}:${reason.field}:${index}`}>{writingMissingReasonText(t, reason)}</li>)}
  </ul>
}

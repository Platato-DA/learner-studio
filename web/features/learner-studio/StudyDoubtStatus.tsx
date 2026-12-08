'use client'

import { useCallback, useEffect, useState } from 'react'
import { Check } from 'lucide-react'
import {
  getDoubt,
  LearnerDoubtError,
  setDoubtResolved,
  type LearnerDoubt,
} from '@/lib/learner-doubts-api'
import { recoveryPrincipalEpoch } from '@/lib/recovery-principal'
import { activeWorkspaceId } from '@/lib/workspace-scope'
import { secondaryClass, useAccountEpoch } from './shared'

interface StudyDoubtStatusProps {
  courseId: string
  doubtId: string
  locale: 'zh' | 'en'
  workspace: string
  disabled?: boolean
}

export function StudyDoubtStatus(props: StudyDoubtStatusProps) {
  const epoch = useAccountEpoch()
  return (
    <DoubtStatus
      key={JSON.stringify([epoch, props.workspace, props.courseId, props.doubtId])}
      {...props}
      epoch={epoch}
    />
  )
}

function DoubtStatus({
  courseId,
  doubtId,
  locale,
  workspace,
  epoch,
  disabled,
}: StudyDoubtStatusProps & { epoch: number }) {
  const [record, setRecord] = useState<LearnerDoubt | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [readError, setReadError] = useState(false)
  const [writeError, setWriteError] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const t = (zh: string, en: string) => (locale === 'zh' ? zh : en)
  const current = useCallback(
    () => epoch === recoveryPrincipalEpoch() && workspace === activeWorkspaceId(),
    [workspace, epoch]
  )

  useEffect(() => {
    let subscribed = true
    setLoading(true)
    setReadError(false)
    void getDoubt(doubtId, courseId, workspace)
      .then(result => {
        if (subscribed && current()) setRecord(result)
      })
      .catch(() => {
        if (subscribed && current()) setReadError(true)
      })
      .finally(() => {
        if (subscribed && current()) setLoading(false)
      })
    return () => {
      subscribed = false
    }
  }, [attempt, courseId, current, doubtId, workspace])

  async function markResolved() {
    if (disabled || loading || saving || !record || record.resolved || !current()) return
    setSaving(true)
    setWriteError(false)
    try {
      const result = await setDoubtResolved(record, true, workspace)
      if (current()) setRecord(result)
    } catch (error) {
      if (!current()) return
      setWriteError(true)
      if (error instanceof LearnerDoubtError && error.status === 409) {
        setRecord(null)
        setLoading(true)
        setAttempt(value => value + 1)
      }
    } finally {
      if (current()) setSaving(false)
    }
  }

  if (loading) {
    return (
      <p role="status" className="text-sm text-[var(--studio-muted)]">
        {t('正在读取疑问状态…', 'Loading question status…')}
      </p>
    )
  }
  if (readError) {
    return (
      <div className="flex flex-wrap items-center gap-2">
        <p role="alert" className="text-sm text-[var(--destructive)]">
          {t('暂时无法读取疑问状态。', 'Could not read the question status.')}
        </p>
        <button
          className={secondaryClass}
          type="button"
          onClick={() => setAttempt(value => value + 1)}
        >
          {t('重试读取', 'Reload question status')}
        </button>
      </div>
    )
  }
  if (!record) return null
  if (record.resolved) {
    return (
      <p
        role="status"
        className="inline-flex items-center gap-2 text-sm font-medium text-[var(--studio-ink)]"
      >
        <Check size={15} aria-hidden />
        {t('疑问已解决', 'Question resolved')}
      </p>
    )
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <button
        className={secondaryClass}
        disabled={disabled || saving}
        type="button"
        onClick={() => void markResolved()}
      >
        <Check size={15} aria-hidden />
        {saving ? t('正在保存…', 'Saving…') : t('将疑问标为已解决', 'Mark question resolved')}
      </button>
      {writeError && (
        <p role="alert" className="text-sm text-[var(--destructive)]">
          {t('状态没有更新，请重试。', 'The status could not be updated. Try again.')}
        </p>
      )}
    </div>
  )
}

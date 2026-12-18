'use client'

import Link from 'next/link'
import { useRef, useState } from 'react'
import { ListTree, Sparkles } from 'lucide-react'
import { confirmCourseRoadmap, proposeCourseRoadmap, type RoadmapProposal } from '@/lib/courses-api'
import { recoveryPrincipalEpoch } from '@/lib/recovery-principal'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import { isApiError } from '@/shared/api/errors'
import { fieldClass, primaryClass, secondaryClass } from './shared'
import { useSpaceCopy } from './space-copy'
import { StudioCard, StudioEvidenceBadge } from './StudioUI'

export function GoalRoadmap({
  courseId,
  hasRoadmap,
  onConfirmed,
}: {
  courseId: string
  hasRoadmap: boolean
  onConfirmed: () => Promise<void>
}) {
  const { copy, language } = useSpaceCopy()
  const [proposal, setProposal] = useState<{
    revision: RoadmapProposal['revision']
    units: { title: string; topicsText: string }[]
  } | null>(null)
  const [status, setStatus] = useState<'idle' | 'proposing' | 'confirming' | 'saved'>('idle')
  const [error, setError] = useState('')
  const [needsModel, setNeedsModel] = useState(false)
  const [forbidden, setForbidden] = useState(false)
  const busy = status === 'proposing' || status === 'confirming'
  const request = useRef(0)

  async function propose() {
    const epoch = recoveryPrincipalEpoch()
    const scope = activeWorkspaceId()
    const id = ++request.current
    setStatus('proposing')
    setError('')
    setNeedsModel(false)
    setForbidden(false)
    try {
      const next = await proposeCourseRoadmap(courseId, language)
      if (
        request.current === id &&
        epoch === recoveryPrincipalEpoch() &&
        scope === activeWorkspaceId()
      )
        setProposal({
          revision: next.revision,
          units: next.units.map(unit => ({
            title: unit.title,
            topicsText: unit.topics.join(', '),
          })),
        })
    } catch (reason) {
      const status = isApiError(reason) ? reason.status : undefined
      setNeedsModel(status === 503)
      setForbidden(status === 403)
      setError(
        status === 403
          ? copy(
              '当前账号无权调用模型。请联系管理员检查账号的模型权限后重试；你也可以手动编辑或导入考纲。',
              'This account cannot use a model for roadmap suggestions. Ask an administrator to check model access, then retry; you can edit the roadmap yourself or import a syllabus.'
            )
          : copy(
              '未能生成路线。你可以重试、手动编辑或导入考纲。',
              'Could not suggest a roadmap. Try again, add it yourself, or import a syllabus.'
            )
      )
    } finally {
      setStatus('idle')
    }
  }

  async function save() {
    if (!proposal || proposal.units.some(unit => !unit.title.trim())) return
    const epoch = recoveryPrincipalEpoch()
    const scope = activeWorkspaceId()
    setStatus('confirming')
    setError('')
    try {
      await confirmCourseRoadmap(
        courseId,
        proposal.revision,
        proposal.units.map(unit => ({
          title: unit.title.trim(),
          topics: unit.topicsText
            .split(/[,，]/)
            .map(topic => topic.trim())
            .filter(Boolean),
        }))
      )
      if (epoch !== recoveryPrincipalEpoch() || scope !== activeWorkspaceId()) return
      setProposal(null)
      setStatus('saved')
      await onConfirmed()
    } catch (reason) {
      setStatus('idle')
      if (isApiError(reason) && reason.status === 409) {
        setProposal(null)
        setError(
          copy(
            '已保存的路线有变动。请重新生成提案并核对。',
            'The saved roadmap has changed. Request a new proposal before confirming.'
          )
        )
      } else {
        setError(
          copy(
            '未能保存路线。提案仍在这里。',
            'Could not save the roadmap. Your proposal is still here.'
          )
        )
      }
    }
  }

  return (
    <StudioCard className="space-y-3 p-4 sm:p-5">
      <div className="flex flex-wrap items-center gap-3">
        <ListTree size={17} className="text-[var(--studio-accent)]" aria-hidden />
        <h2 className="font-serif text-xl font-semibold">{copy('路线提案', 'Roadmap proposal')}</h2>
        {!proposal && (
          <button
            type="button"
            className={secondaryClass}
            onClick={() => void propose()}
            disabled={busy}
          >
            <Sparkles size={15} aria-hidden />
            {status === 'proposing'
              ? copy('正在生成…', 'Suggesting…')
              : copy('请 AI 提一份路线', 'Ask AI for a roadmap')}
          </button>
        )}
      </div>
      {!proposal && status !== 'saved' && (
        <p className="text-sm text-[var(--studio-muted)]">
          {copy(
            '用已配置的模型给出学习顺序。你可以调整，确认后才保存。',
            'Use your configured model to suggest what to study in order. Edit the draft, then confirm to save it.'
          )}
        </p>
      )}
      {error && (
        <p role="alert" className="text-sm text-[var(--destructive)]">
          {error}
        </p>
      )}
      {needsModel && (
        <Link
          href={scopedUrl('/studio/setup')}
          className="text-sm font-medium underline underline-offset-4"
        >
          {copy('配置模型', 'Set up a model')}
        </Link>
      )}
      {forbidden && (
        <p role="note" data-model-forbidden="" className="text-sm text-[var(--studio-muted)]">
          {copy(
            '这是账号权限限制，不是缺少 API 密钥；重新填写密钥不能解决。',
            'This is an account permission limit, not a missing API key; re-entering a key will not fix it.'
          )}
        </p>
      )}
      {status === 'saved' && (
        <p role="status" className="text-sm">
          {copy('路线已确认并保存。', 'Roadmap confirmed and saved.')}
        </p>
      )}
      {proposal && (
        <>
          <StudioEvidenceBadge level="generated">
            {copy('AI 建议，待你确认', 'AI suggestion · awaiting confirmation')}
          </StudioEvidenceBadge>
          <ol className="space-y-2">
            {proposal.units.map((unit, index) => (
              <li
                key={index}
                className="grid gap-2 rounded-xl border border-[var(--studio-border)] p-3 sm:grid-cols-2"
              >
                <label className="text-xs font-medium">
                  {copy(`第 ${index + 1} 单元`, `Unit ${index + 1}`)}
                  <input
                    value={unit.title}
                    disabled={busy}
                    maxLength={120}
                    className={`${fieldClass} mt-1`}
                    onChange={event =>
                      setProposal({
                        ...proposal,
                        units: proposal.units.map((row, at) =>
                          at === index ? { ...row, title: event.target.value } : row
                        ),
                      })
                    }
                  />
                </label>
                <label className="text-xs font-medium">
                  {copy('主题（逗号分隔）', 'Topics (comma separated)')}
                  <input
                    value={unit.topicsText}
                    disabled={busy}
                    className={`${fieldClass} mt-1`}
                    onChange={event =>
                      setProposal({
                        ...proposal,
                        units: proposal.units.map((row, at) =>
                          at === index ? { ...row, topicsText: event.target.value } : row
                        ),
                      })
                    }
                  />
                </label>
              </li>
            ))}
          </ol>
          {hasRoadmap && (
            <p className="text-sm text-[var(--studio-muted)]">
              {copy('确认后将替换当前路线。', 'Confirming replaces the saved roadmap.')}
            </p>
          )}
          <div className="flex flex-wrap justify-end gap-2">
            <button
              type="button"
              className={secondaryClass}
              disabled={busy}
              onClick={() => {
                setProposal(null)
                setError('')
              }}
            >
              {copy('放弃提案', 'Discard proposal')}
            </button>
            <button
              type="button"
              className={primaryClass}
              disabled={
                busy || !proposal.units.length || proposal.units.some(unit => !unit.title.trim())
              }
              onClick={() => void save()}
            >
              {busy ? copy('正在保存…', 'Saving…') : copy('确认路线', 'Confirm roadmap')}
            </button>
          </div>
        </>
      )}
    </StudioCard>
  )
}

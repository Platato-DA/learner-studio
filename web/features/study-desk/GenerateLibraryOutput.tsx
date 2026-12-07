'use client'

import { useEffect, useRef, useState } from 'react'
import type { CourseMaterial, KnowledgePoint } from '@/lib/course-materials-api'
import { useSpaceCopy } from '@/features/learner-studio/space-copy'
import { fieldClass, primaryClass, secondaryClass } from '@/features/learner-studio/shared'
import { libraryMaterialPath, studyLibraryApi, StudyRequestError, studyRequest, type LibrarySource } from './api'
import Link from 'next/link'
import { scopedUrl } from '@/lib/workspace-scope'
import { outputFailure } from './output-feedback'
import { studySelection, type OutputReceipt, type OutputSection } from './output-api'

export function GenerateLibraryOutput({ library, workspace, section, selected, onGenerated, refreshSources, refreshing }: {
  library: string
  workspace: string
  section: OutputSection
  selected: LibrarySource[]
  onGenerated: (row: OutputReceipt & { id: string }) => void
  refreshSources: () => Promise<void>
  refreshing: boolean
}) {
  const { copy, language } = useSpaceCopy()
  const [count, setCount] = useState(5)
  const [difficulty, setDifficulty] = useState('')
  const [range, setRange] = useState<'sources' | 'point'>('sources')
  const [sourceKey, setSourceKey] = useState('')
  const [pointId, setPointId] = useState('')
  const [pointRead, setPointRead] = useState<{ key: string; version: string; points: KnowledgePoint[] } | null>(null)
  const [pointsError, setPointsError] = useState('')
  const [pointsRetry, setPointsRetry] = useState(0)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<{ code?: string } | null>(null)
  const [receipt, setReceipt] = useState<{ output: OutputReceipt; requested: LibrarySource[] } | null>(null)
  const pending = useRef(false)
  const quiz = section === 'quizzes'
  const pointSources = selected.filter(source => source.ref.material_id && source.ref.version)
  const source = pointSources.find(row => row.key === sourceKey)
  const materialId = source?.ref.material_id
  const version = source?.ref.version
  const points = pointRead && pointRead.key === sourceKey && pointRead.version === version ? pointRead.points : null

  useEffect(() => {
    if (!quiz || range !== 'point' || !materialId || !version) return
    const controller = new AbortController()
    setPointRead(null)
    setPointsError('')
    setPointId('')
    void studyRequest<{ material: CourseMaterial }>(libraryMaterialPath(library, materialId, sourceKey, version),
      workspace, undefined, controller.signal).then(({ material }) => {
      if (controller.signal.aborted) return
      if (material.version !== version) {
        setPointsError('stale_version')
        return
      }
      setPointRead({ key: sourceKey, version: material.version, points: material.knowledge_points.filter(point => point.status !== 'stale' && point.evidence.length > 0) })
    }).catch(error => {
      if (!controller.signal.aborted) setPointsError(error instanceof StudyRequestError && error.status === 409 ? 'stale_version' : error.message)
    })
    return () => controller.abort()
  }, [library, materialId, pointsRetry, quiz, range, sourceKey, version, workspace])

  const pointReady = source && points?.some(point => point.id === pointId)
  async function generate() {
    if (pending.current || refreshing || (quiz && range === 'point' && !pointReady)) return
    const requested = [...selected]
    const select = quiz && range === 'point' && source
      ? [{ ...studySelection(source), point_id: pointId }]
      : requested.map(studySelection)
    pending.current = true
    setBusy(true)
    setFailure(null)
    setReceipt(null)
    try {
      const next = await studyRequest<OutputReceipt>(`${studyLibraryApi(library)}/${section}`, workspace, {
        select, language, ...(quiz ? { count, difficulty } : {}),
      })
      setReceipt({ output: next, requested })
      if (next.status === 'ready' && next.id) onGenerated({ ...next, id: next.id })
    } catch (error) {
      setFailure({ code: error instanceof StudyRequestError ? error.code : undefined })
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  const output = receipt?.output
  const excluded = [...(output?.scope?.excluded ?? []), ...(output?.skipped ?? [])]
    .filter(issue => !['deselected', 'opt_in'].includes(issue.reason))
  const issues = [...new Map(excluded.map(issue => [`${issue.key}:${issue.reason}`, issue])).values()]
  const failureLine = !receipt?.requested.length && output?.status === 'no_evidence'
    ? copy('当前没有选中资料。勾选资料后可再生成。', 'No sources are selected. Select sources and generate again.')
    : outputFailure(output?.reason_code || output?.status, copy)
  const stale = pointsError === 'stale_version' || issues.some(issue => issue.reason === 'stale_version')
  const label = quiz ? copy('生成测验', 'Generate quiz') : copy('生成思维导图', 'Generate mind map')

  return <form className="space-y-2" onSubmit={event => { event.preventDefault(); void generate() }}>
    <p className="text-xs text-[var(--muted-foreground)]">{copy(`已选 ${selected.length} 项资料`, `${selected.length} sources selected`)}</p>
    {quiz && <details className="rounded-lg border border-[var(--border)] px-3">
      <summary className="flex min-h-11 cursor-pointer items-center text-sm">{copy('测验设置', 'Quiz settings')}</summary>
      <fieldset className="space-y-3 pb-3" disabled={busy}>
        <label className="block text-sm">{copy('题量', 'Number of questions')}
          <select aria-label={copy('题量', 'Number of questions')} className={`${fieldClass} mt-1`} value={count} onChange={event => setCount(Number(event.target.value))}>
            {Array.from({ length: 10 }, (_, index) => <option key={index + 1}>{index + 1}</option>)}
          </select>
        </label>
        <label className="block text-sm">{copy('难度', 'Difficulty')}
          <select aria-label={copy('难度', 'Difficulty')} className={`${fieldClass} mt-1`} value={difficulty} onChange={event => setDifficulty(event.target.value)}>
            <option value="">{copy('标准', 'Standard')}</option>
            <option value="easy">{copy('基础', 'Basic')}</option>
            <option value="hard">{copy('进阶', 'Advanced')}</option>
          </select>
        </label>
        <label className="block text-sm">{copy('范围', 'Scope')}
          <select aria-label={copy('范围', 'Scope')} className={`${fieldClass} mt-1`} value={range}
            onChange={event => {
              const next = event.target.value === 'point' ? 'point' : 'sources'
              setRange(next)
              if (next === 'point' && pointSources.length === 1) setSourceKey(pointSources[0].key)
            }}>
            <option value="sources">{copy('当前选中的资料', 'Selected sources')}</option>
            <option value="point" disabled={!pointSources.length}>{copy('一个知识点', 'One knowledge point')}</option>
          </select>
        </label>
        {range === 'point' && <>
          <label className="block text-sm">{copy('课件', 'Course material')}
            <select aria-label={copy('课件', 'Course material')} className={`${fieldClass} mt-1`} value={source?.key ?? ''} onChange={event => setSourceKey(event.target.value)}>
              <option value="">{copy('从已选课件中选择', 'Choose a selected material')}</option>
              {pointSources.map(row => <option key={row.key} value={row.key}>{[row.label, row.detail?.owner?.name, row.ref.version?.slice(0, 8)].filter(Boolean).join(' · ')}</option>)}
            </select>
          </label>
          {source && <label className="block text-sm">{copy('知识点', 'Knowledge point')}
            <select aria-label={copy('知识点', 'Knowledge point')} className={`${fieldClass} mt-1`} value={pointId} onChange={event => setPointId(event.target.value)} disabled={!points?.length}>
              <option value="">{points ? points.length ? copy('选择一个知识点', 'Choose a point') : copy('没有可核实的知识点', 'No verifiable points')
                : pointsError ? copy('知识点不可用', 'Points unavailable') : copy('正在读取…', 'Loading…')}</option>
              {points?.map(point => <option key={point.id} value={point.id}>{point.title}</option>)}
            </select>
          </label>}
          {pointsError && pointsError !== 'stale_version' && <div role="alert" className="space-y-1 text-xs">
            <p>{pointsError}</p><button type="button" className={secondaryClass} onClick={() => setPointsRetry(value => value + 1)}>{copy('重试读取知识点', 'Retry loading points')}</button>
          </div>}
        </>}
      </fieldset>
    </details>}
    <button type="submit" className={primaryClass} aria-busy={busy} disabled={busy || refreshing || (quiz && range === 'point' && !pointReady)}>
      {busy ? copy('正在生成…', 'Generating…') : failure || (output && output.status !== 'ready') ? copy('重试生成', 'Try generating again') : label}
    </button>
    {failure && <p role="alert" className="break-words text-sm text-[var(--destructive)]">{failure.code ? outputFailure(failure.code, copy)
      : copy('请求未完成，请检查连接后重试。', 'The request did not finish. Check the connection and retry.')}</p>}
    {output && <p role={output.status === 'ready' ? 'status' : 'alert'} className="text-sm">{output.status === 'ready'
      ? copy('已生成，可在下方打开。', 'Generated. Open it below.') : failureLine}</p>}
    {(failure?.code === 'model_unavailable' || output?.reason_code === 'model_unavailable') &&
      <Link className="text-sm underline" href={scopedUrl('/settings/llm', workspace)}>{copy('连接模型', 'Connect a model')}</Link>}
    {issues.length > 0 && <ul className="space-y-1 text-xs text-[var(--muted-foreground)]">
      {issues.map(issue => <li key={`${issue.key}:${issue.reason}`} className="break-words">
        {[issue.label ?? receipt?.requested.find(row => row.key === issue.key)?.label,
          issue.reason === 'stale_version' ? copy('资料版本已更新', 'Source version changed')
            : issue.reason.startsWith('point_') ? copy('知识点无法核实', 'Point could not be verified')
              : copy('未能用作本次生成的依据', 'Unavailable as evidence for this generation')].filter(Boolean).join(' · ')}
      </li>)}
    </ul>}
    {stale && <button type="button" className={secondaryClass} disabled={busy || refreshing} onClick={() => void refreshSources()}>
      {copy('刷新资料', 'Refresh sources')}
    </button>}
  </form>
}

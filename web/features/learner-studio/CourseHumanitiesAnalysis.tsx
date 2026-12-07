'use client'

import Link from 'next/link'
import { useEffect, useRef, useState } from 'react'
import { BookOpen } from 'lucide-react'
import { courseMaterialOriginalUrl, type CourseMaterial } from '@/lib/course-materials-api'
import {
  analyzeSource, HumanitiesRequestError, readHumanitiesReference, readSourcePage,
  type AnalysisMode, type AnalysisReference, type SourceAnalysis, type SourcePage,
} from '@/lib/course-humanities-api'
import { scopedUrl } from '@/lib/workspace-scope'
import { SourceConversationAction } from './SourceConversationAction'
import { useSpaceCopy } from './space-copy'
import { fieldClass, primaryClass, secondaryClass } from './shared'

const fields: Record<string, [string, string]> = {
  claim: ['论点', 'Claim'], evidence: ['论据', 'Evidence'],
  reasoning: ['推理', 'Reasoning'], rebuttal: ['反驳', 'Rebuttal'],
  facts: ['事实', 'Facts'], issue: ['争点', 'Issue'], rule: ['规则', 'Rule'],
  application: ['应用', 'Application'], conclusion: ['结论', 'Conclusion'],
  background: ['背景', 'Background'], problem: ['问题', 'Problem'],
  framework: ['框架', 'Framework'], options: ['方案', 'Options'], risk: ['风险', 'Risks'],
  definition: ['定义', 'Definition'], distinction: ['区别', 'Distinction'],
}

export function StudyFromSource({ courseId, materialId, version, workspace, page, point }: {
  courseId: string; materialId: string; version: string; workspace: string; page?: number; point?: string
}) {
  const { copy } = useSpaceCopy()
  const query = new URLSearchParams({ course: courseId, material: materialId, version })
  if (point) query.set('point', point)
  else if (page) query.set('page', String(page))
  const back = new URLSearchParams(query)
  back.delete('course')
  query.set('return', `/courses/${encodeURIComponent(courseId)}?${back}#${point ? 'points' : 'materials'}`)
  return <Link className={secondaryClass} href={scopedUrl(`/studio/study?${query}`, workspace)}>
    <BookOpen size={14} aria-hidden />{point ? copy('学习这个知识点', 'Study this topic') : copy('学习这一页', 'Study this page')}
  </Link>
}

function SourceReference({ courseId, reference, workspace }: {
  courseId: string; reference: AnalysisReference; workspace: string
}) {
  const { copy } = useSpaceCopy()
  const [quote, setQuote] = useState<string | null>(null)
  const request = useRef<AbortController | null>(null)
  useEffect(() => () => request.current?.abort(), [])

  async function reveal() {
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    setQuote(null)
    try {
      const reading = await readHumanitiesReference(courseId, reference, workspace, controller.signal)
      if (!controller.signal.aborted) setQuote(reading.reason === 'ok' && !reading.stale ? reading.quote : '')
    } catch {
      if (!controller.signal.aborted) setQuote('')
    }
  }

  return <details onToggle={event => {
    if (event.currentTarget.open) void reveal()
    else { request.current?.abort(); setQuote(null) }
  }} className="text-sm">
    <summary className="cursor-pointer break-words text-[var(--muted-foreground)]">
      {reference.filename} · {reference.page_kind === 'page'
        ? copy(`第 ${reference.page} 页`, `Page ${reference.page}`)
        : reference.page_kind === 'slide'
          ? copy(`第 ${reference.page} 张`, `Slide ${reference.page}`)
          : copy(`第 ${reference.page} 段`, `Block ${reference.page}`)}
    </summary>
    {quote === null ? <p role="status">{copy('正在核对原文…', 'Checking the original…')}</p>
      : quote ? <blockquote className="my-2 whitespace-pre-wrap border-l-2 border-[var(--ring)] pl-3 leading-6">{quote}</blockquote>
        : <p role="status">{copy('当前版本无法核对此引文。', 'This quote could not be verified against the current version.')}</p>}
  </details>
}

function AnalysisCell({ field, courseId, workspace }: {
  field: SourceAnalysis['fields'][number] | undefined; courseId: string; workspace: string
}) {
  const { copy } = useSpaceCopy()
  return <div className="space-y-2 break-words text-sm leading-6">
    <p>{field?.text ?? copy('这段原文没有足够证据。', 'This excerpt provides insufficient evidence.')}</p>
    {field?.references.map(reference => <SourceReference key={reference.point_id} courseId={courseId}
      reference={reference} workspace={workspace} />)}
  </div>
}

export function CourseHumanitiesAnalysis({ courseId, material, workspace, active, initialPage = 1 }: {
  courseId: string; material: CourseMaterial; workspace: string; active: boolean; initialPage?: number
}) {
  const { copy, language } = useSpaceCopy()
  const [locator, setLocator] = useState({ page: initialPage, offset: 0 })
  const [pageInput, setPageInput] = useState(String(initialPage))
  const [source, setSource] = useState<SourcePage | null>(null)
  const [readError, setReadError] = useState(false)
  const [mode, setMode] = useState<AnalysisMode>('argument')
  const [focus, setFocus] = useState('')
  const [conceptInput, setConceptInput] = useState('')
  const [analysis, setAnalysis] = useState<SourceAnalysis | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const analysisRequest = useRef<AbortController | null>(null)
  const concepts = conceptInput.split(/[,，]/).map(value => value.trim()).filter(Boolean)
  const validConcepts = concepts.length >= 2 && concepts.length <= 3 &&
    new Set(concepts.map(value => value.toLowerCase())).size === concepts.length &&
    concepts.every(value => value.length <= 100)
  const longConcepts = concepts.filter(value => value.length > 100)
  const duplicateConcepts = new Set(concepts.map(value => value.toLowerCase())).size !== concepts.length
  const conceptError = mode !== 'compare' ? '' : concepts.length < 2
    ? copy('请输入至少 2 个不同的概念。', 'Enter at least two distinct concepts.')
    : concepts.length > 3
      ? copy('最多输入 3 个概念。', 'Enter at most three concepts.')
      : duplicateConcepts
        ? copy('概念不能重复。', 'Concepts must be distinct.')
        : longConcepts.length > 0
          ? copy('每个概念最多 100 个字符。', 'Each concept may use at most 100 characters.')
          : ''
  const chapter = material.chapters.find(item => item.start_page <= locator.page && item.end_page >= locator.page)
  const location = new URLSearchParams({ material: material.id, version: material.version, page: String(locator.page) })
  const ready = source?.page === locator.page && source.offset === locator.offset && Boolean(source.text)

  useEffect(() => {
    if (!active) return
    const controller = new AbortController()
    void readSourcePage(courseId, material.id, material.version, locator.page, locator.offset, workspace, controller.signal)
      .then(result => { if (!controller.signal.aborted) setSource(result) })
      .catch(() => { if (!controller.signal.aborted) setReadError(true) })
    return () => controller.abort()
  }, [active, courseId, locator, material.id, material.version, workspace])
  useEffect(() => () => analysisRequest.current?.abort(), [])

  function clearAnalysis() {
    analysisRequest.current?.abort()
    setAnalysis(null)
    setError('')
    setBusy(false)
  }

  function go(page: number, offset = 0) {
    if (!Number.isInteger(page) || page < 1 || page > material.page_count) return
    clearAnalysis()
    setReadError(false)
    setSource(null)
    setPageInput(String(page))
    setLocator({ page, offset })
  }

  async function analyze() {
    if (!ready || busy || (mode === 'compare' && !validConcepts)) return
    clearAnalysis()
    const controller = new AbortController()
    analysisRequest.current = controller
    setBusy(true)
    try {
      const result = await analyzeSource(courseId, {
        material_id: material.id, version: material.version, ...locator,
        mode, focus, concepts: mode === 'compare' ? concepts : [], language,
      }, workspace, controller.signal)
      if (!controller.signal.aborted) setAnalysis(result)
    } catch (error) {
      if (controller.signal.aborted) return
      const status = error instanceof HumanitiesRequestError ? error.status : 0
      setError(status === 409
        ? copy('材料已更新。刷新材料后重试。', 'The file changed. Refresh materials and retry.')
        : status === 403 || status === 503
          ? copy('当前账户没有可用的学习模型。', 'No study model is available for this account.')
          : copy('暂时无法分析，请稍后重试。', 'Analysis is unavailable. Try again shortly.'))
    } finally {
      if (!controller.signal.aborted) setBusy(false)
    }
  }

  return <section className="min-w-0 space-y-4 rounded-xl border border-[var(--border)] p-3 sm:p-4" aria-label={copy('原文研读', 'Source reading')}>
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="font-medium">{copy('原文研读', 'Source reading')}</h3>
      <a className={secondaryClass} href={courseMaterialOriginalUrl(courseId, material.id, material.version, workspace)}>
        {copy('下载原件', 'Download original')}
      </a>
    </div>
    <div className="flex flex-wrap items-end gap-3">
      {material.chapters.length > 0 && <label className="min-w-0 flex-[2_1_12rem] space-y-1 text-sm">
        <span>{copy('章节', 'Chapter or section')}</span>
        <select className={fieldClass} value={chapter?.id ?? ''}
          onChange={event => {
            const selected = material.chapters.find(item => item.id === event.target.value)
            if (selected) go(selected.start_page)
          }}>
          <option value="" disabled>{copy('选择章节', 'Select a section')}</option>
          {material.chapters.map(item => <option key={item.id} value={item.id}>{item.title} · {item.start_page}–{item.end_page}</option>)}
        </select>
      </label>}
      <form onSubmit={event => { event.preventDefault(); go(Number(pageInput)) }} className="flex items-end gap-2">
        <label className="space-y-1 text-sm">
          <span>{material.page_kind === 'block' ? copy('段落', 'Block') : material.page_kind === 'slide' ? copy('幻灯片', 'Slide') : copy('页码', 'Page')} / {material.page_count}</span>
          <input type="number" min={1} max={material.page_count} value={pageInput} required
            onChange={event => setPageInput(event.target.value)} className={`${fieldClass} max-w-24`} />
        </label>
        <button type="submit" className={secondaryClass}>{copy('前往', 'Go')}</button>
      </form>
    </div>
    <div aria-live="polite" className="overflow-auto rounded-xl bg-[var(--muted)]/35 p-3 sm:p-4">
      {readError ? <div className="space-y-2"><p>{copy('暂时无法读取此处，请刷新材料或重试。', 'This location is unavailable. Refresh materials or retry.')}</p>
        <button type="button" onClick={() => go(locator.page, locator.offset)} className={secondaryClass}>{copy('重试', 'Retry')}</button></div>
        : source ? <div className="space-y-2">
          <p className="max-h-96 overflow-auto whitespace-pre-wrap break-words text-sm leading-7" tabIndex={0}>
            {source.text || copy('此处没有可核对的原文文字。', 'No verifiable text was found here.')}
          </p>
          {source.text && <p className="text-xs text-[var(--muted-foreground)]">
            {copy(`字符 ${source.offset + 1}–${source.offset + source.text.length} / ${source.characters}`,
              `Characters ${source.offset + 1}–${source.offset + source.text.length} of ${source.characters}`)}
          </p>}
          {source.parsed_limit && <p className="text-sm">{copy('文字提取触及长度上限，请下载原件查看余下内容。', 'Text extraction reached its limit. Download the original to read the rest.')}</p>}
        </div> : <p role="status" className="text-sm">{copy('正在读取原文…', 'Reading the original…')}</p>}
    </div>
    <div className="flex flex-wrap gap-2">
      <button type="button" className={secondaryClass} disabled={locator.page <= 1}
        onClick={() => go(locator.page - 1)}>{copy('上一处', 'Previous page')}</button>
      <button type="button" className={secondaryClass} disabled={locator.page >= material.page_count}
        onClick={() => go(locator.page + 1)}>{copy('下一处', 'Next page')}</button>
      {locator.offset > 0 && <button type="button" className={secondaryClass}
        onClick={() => go(locator.page)}>{copy('返回本页开头', 'Back to page start')}</button>}
      {source && source.next_offset !== null && <button type="button" className={secondaryClass}
        onClick={() => go(locator.page, source.next_offset ?? 0)}>{copy('继续本页', 'Continue this page')}</button>}
      {ready && <>
        <StudyFromSource courseId={courseId} materialId={material.id} version={material.version} workspace={workspace} page={locator.page} />
        <SourceConversationAction courseId={courseId} workspace={workspace}
          returnTo={`/courses/${encodeURIComponent(courseId)}?${location}#materials`}
          label={copy('就这段提问', 'Ask about this excerpt')}
          prompt={copy(`请用讲义「${material.filename}」第 ${locator.page} 处的这段原文解释：`, `Explain this excerpt from “${material.filename}”, location ${locator.page}:`) + '\n\n' + source.text.slice(0, 1000)} />
      </>}
    </div>
    {ready && <details className="border-t border-[var(--border)] pt-3">
      <summary className="cursor-pointer text-sm font-medium">{copy('分析这段', 'Analyze this excerpt')}</summary>
      <div className="mt-3 space-y-3">
        <label className="block space-y-1 text-sm"><span>{copy('分析方式', 'Analysis format')}</span>
          <select className={fieldClass} value={mode} onChange={event => { clearAnalysis(); setMode(event.target.value as AnalysisMode) }}>
            <option value="argument">{copy('论点与论证', 'Argument map')}</option>
            <option value="legal_case">{copy('法律案例', 'Legal case brief')}</option>
            <option value="business_case">{copy('商业案例', 'Business case analysis')}</option>
            <option value="compare">{copy('概念对照', 'Concept comparison')}</option>
          </select>
        </label>
        {mode === 'compare' && <label className="block space-y-1 text-sm">
          <span>{copy('输入 2–3 个概念，以逗号分隔', 'Enter 2–3 concepts separated by commas')}</span>
          <input className={fieldClass} maxLength={305} value={conceptInput}
            aria-invalid={Boolean(conceptError)} aria-describedby={conceptError ? 'compare-concepts-error' : undefined}
            onChange={event => { clearAnalysis(); setConceptInput(event.target.value) }} />
        </label>}
        {mode === 'compare' && conceptError && <p id="compare-concepts-error" className="text-sm text-[var(--destructive)]">{conceptError}</p>}
        <label className="block space-y-1 text-sm"><span>{copy('要关注的问题（选填）', 'Question to focus on (optional)')}</span>
          <input className={fieldClass} value={focus} maxLength={500}
            onChange={event => { clearAnalysis(); setFocus(event.target.value) }} />
        </label>
        <button type="button" className={primaryClass} disabled={busy || (mode === 'compare' && !validConcepts)}
          onClick={() => void analyze()}>{busy ? copy('正在分析…', 'Analyzing…') : copy('生成分析', 'Generate analysis')}</button>
        {error && <p role="alert" className="text-sm">{error}</p>}
        {analysis && <div className="space-y-3" aria-live="polite">
          {analysis.concepts.length > 0 ? <div className="overflow-x-auto rounded-xl border border-[var(--border)]" tabIndex={0}
            aria-label={copy('概念对照表', 'Concept comparison table')}>
            <table className="w-full table-fixed text-left">
              <thead className="bg-[var(--muted)]/35"><tr>
                <td className="w-20 px-3 py-2 text-sm">{copy('维度', 'Aspect')}</td>
                {analysis.concepts.map(concept => <th key={concept} scope="col" className="min-w-28 px-3 py-2 text-sm font-medium break-words">{concept}</th>)}
              </tr></thead>
              <tbody>{['definition', 'distinction', 'application'].map(name => <tr key={name} className="border-t border-[var(--border)] align-top">
                <th scope="row" className="px-3 py-2 text-sm font-medium">{copy(...fields[name])}</th>
                {analysis.concepts.map((concept, index) => <td key={concept} className="px-3 py-2">
                  <AnalysisCell field={analysis.fields.find(field => field.key === `${name}_${index + 1}`)} courseId={courseId} workspace={workspace} />
                </td>)}
              </tr>)}</tbody>
            </table>
          </div> : <dl className="grid gap-2 sm:grid-cols-2">
            {analysis.fields.map(field => {
              const name = field.key
              const title = fields[name] ? copy(...fields[name]) : name
              return <div key={field.key} className="min-w-0 rounded-xl border border-[var(--border)] p-3">
                <dt className="break-words text-sm font-medium">{title}</dt>
                <dd className="mt-1"><AnalysisCell field={field} courseId={courseId} workspace={workspace} /></dd>
              </div>
            })}
          </dl>}
          {analysis.next && <button type="button" className={secondaryClass}
            onClick={() => analysis.next && go(analysis.next.page, analysis.next.offset)}>{copy('阅读余下片段', 'Read the next excerpt')}</button>}
          <p className="text-xs text-[var(--muted-foreground)]">{copy('仅分析已显示的原文片段。外部文献未经验证。', 'Analysis covers the displayed excerpt. External literature is unverified.')}</p>
        </div>}
      </div>
    </details>}
  </section>
}

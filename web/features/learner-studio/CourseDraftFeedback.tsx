'use client'

import { useEffect, useRef, useState } from 'react'
import { HumanitiesRequestError, requestDraftFeedback, type DraftFeedback } from '@/lib/course-humanities-api'
import type { CourseWorkDraftSection } from '@/lib/course-work-api'
import { fieldClass, primaryClass } from './shared'
import { useSpaceCopy } from './space-copy'

export function CourseDraftFeedback({ courseId, taskId, workspace, revision, sections, dirty, disabled, onFindExcerpt }: {
  courseId: string; taskId: string; workspace: string; revision: string
  sections: CourseWorkDraftSection[]; dirty: boolean; disabled: boolean
  onFindExcerpt: (excerpt: string) => void
}) {
  const { copy, language } = useSpaceCopy()
  const [rubric, setRubric] = useState('')
  const [section, setSection] = useState('')
  const [result, setResult] = useState<DraftFeedback | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [validationVisible, setValidationVisible] = useState(false)
  const [rubricTouched, setRubricTouched] = useState(false)
  const request = useRef<AbortController | null>(null)
  const rubricLines = rubric
    .split(/\r?\n/)
    .map((value, index) => ({ text: value.trim(), line: index + 1 }))
    .filter(row => row.text)
  const criteria = rubricLines.map(row => row.text)
  const tooLong = rubricLines.filter(row => row.text.length > 300)
  const rubricError = criteria.length === 0
    ? copy('至少填写一条评分要求。', 'Add at least one rubric criterion.')
    : criteria.length > 12
      ? copy(`评分要求最多 12 条，当前有 ${criteria.length} 条。`, `Use at most 12 criteria; there are currently ${criteria.length}.`)
      : tooLong.length > 0
        ? copy(
          `第 ${tooLong.map(row => row.line).join('、')} 条超过 300 个字符。`,
          `Criterion line${tooLong.length === 1 ? '' : 's'} ${tooLong.map(row => row.line).join(', ')} exceed${tooLong.length === 1 ? 's' : ''} 300 characters.`,
        )
        : ''
  const valid = !rubricError
  const showRubricError = Boolean(rubricError && (validationVisible || rubricTouched))
  const savedSection = sections.some(item => item.id === section) ? section : ''
  const numberFormat = new Intl.NumberFormat(language === 'zh' ? 'zh-CN' : 'en', { maximumFractionDigits: 2 })
  const points = (value: number) => numberFormat.format(value)
  const percent = (value: number) => `${Math.round(value * 100)}%`

  useEffect(() => () => request.current?.abort(), [])
  useEffect(() => {
    if (dirty) reset()
  }, [dirty])
  useEffect(() => { reset() }, [revision])

  function reset() {
    request.current?.abort()
    setResult(null)
    setError('')
    setBusy(false)
  }

  async function review() {
    if (disabled || dirty || busy) return
    if (!valid) {
      setValidationVisible(true)
      return
    }
    reset()
    setValidationVisible(false)
    const controller = new AbortController()
    request.current = controller
    setBusy(true)
    try {
      const feedback = await requestDraftFeedback(courseId, taskId, {
        revision, section_id: savedSection, rubric: criteria, language,
      }, workspace, controller.signal)
      if (!controller.signal.aborted && feedback.revision === revision) setResult(feedback)
    } catch (error) {
      if (controller.signal.aborted) return
      const status = error instanceof HumanitiesRequestError ? error.status : 0
      setError(status === 409
        ? copy('草稿版本已更新。打开最新保存版本后重试。', 'The draft changed. Open the latest saved version and try again.')
        : status === 403 || status === 503
          ? copy('当前账户没有可用的学习模型。', 'No study model is available for this account.')
          : status === 422
            ? copy('当前草稿没有足够的可审阅文字，篇幅过长，或模型反馈格式不完整。请保存一段正文后重试。', 'The draft is too short or too long to review, or the model feedback was incomplete. Save some prose and try again.')
            : copy('暂时无法获取反馈，请重试。', 'Feedback is unavailable. Try again.'))
    } finally {
      if (!controller.signal.aborted) setBusy(false)
    }
  }

  return <section id="course-draft-feedback" className="space-y-3 rounded-xl border border-[var(--border)] p-3">
    <h3 className="text-sm font-medium">{copy('按评分要求检查', 'Check against a rubric')}</h3>
    <label className="block space-y-1 text-sm">
      <span>{copy('粘贴评分要求，每行一条（最多 12 条）', 'Paste up to 12 rubric criteria, one per line')}</span>
      <textarea className={fieldClass} rows={4} maxLength={3620} value={rubric}
        aria-invalid={showRubricError} aria-describedby={showRubricError ? 'rubric-validation-error' : undefined}
        onBlur={() => setRubricTouched(true)}
        onChange={event => { reset(); setRubric(event.target.value) }} />
    </label>
    {showRubricError && <p id="rubric-validation-error" aria-live="polite" className="text-sm text-[var(--destructive)]">{rubricError}</p>}
    {sections.length > 0 && <label className="block space-y-1 text-sm">
      <span>{copy('审阅范围', 'Review scope')}</span>
      <select className={fieldClass} value={savedSection}
        onChange={event => { reset(); setSection(event.target.value) }}>
        <option value="">{copy('已保存的草稿', 'Saved draft')}</option>
        {sections.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
      </select>
    </label>}
    <p className="text-xs leading-6 text-[var(--muted-foreground)]">{dirty
      ? copy('保存本次编辑后即可请求反馈。', 'Save your edits to request feedback.')
      : copy('学习模型会读取所选草稿和评分要求，并给出逐条修改建议与形成性分数。', 'Your study model uses the selected draft text and rubric to suggest revisions and formative scores.')}</p>
    <button type="button" className={primaryClass} disabled={disabled || dirty || busy}
      onClick={() => void review()}>{busy ? copy('正在审阅…', 'Reviewing…') : copy('按要求生成反馈', 'Get rubric feedback')}</button>
    {error && <p role="alert" className="text-sm">{error}</p>}
    {!dirty && result?.revision === revision && result.summary && <div data-testid="rubric-feedback-summary"
      className="space-y-1 rounded-xl border border-[var(--border)] p-3 text-sm leading-6" aria-live="polite">
      <p className="font-medium">
        {copy(
          `总分 ${percent(result.summary.normalized_score)}（${points(result.summary.score)}/${points(result.summary.max_score)}）`,
          `Total ${percent(result.summary.normalized_score)} (${points(result.summary.score)}/${points(result.summary.max_score)})`,
        )}
      </p>
      {result.summary.weaknesses.length > 0
        ? <p>{copy('薄弱项：', 'Needs work: ')}{result.summary.weaknesses.map(item => (
          `${item.criterion_index}. ${item.criterion} (${percent(item.score)})`
        )).join(copy('；', '; '))}</p>
        : <p>{copy('当前没有低于 60% 的评分项。', 'No criterion is currently below 60%.')}</p>}
    </div>}
    {!dirty && result?.revision === revision && <ul className="space-y-2" aria-live="polite">
      {result.feedback.map((row, index) => {
        const score = row.score ?? (row.observation && row.next_step ? 0.5 : 0)
        const weight = row.weight ?? 1
        const basis = row.score_basis ?? (row.score === undefined
          ? (row.observation && row.next_step ? 'fallback_partial' : 'insufficient_evidence')
          : 'model')
        const basisNote = basis === 'fallback_partial'
          ? copy('（未显式评分，按部分满足计入）', ' (no explicit score; counted as partial)')
          : basis === 'insufficient_evidence'
            ? copy('（证据不足，按 0 计入）', ' (insufficient evidence; counted as 0)')
            : ''
        return <li key={index} className="space-y-2 rounded-xl bg-[var(--muted)]/35 p-3 text-sm leading-6">
          <p className="font-medium">{row.criterion}</p>
          <p className="text-xs text-[var(--muted-foreground)]">
            {copy(`得分 ${percent(score)} · 权重 ${points(weight)}`, `Score ${percent(score)} · weight ${points(weight)}`)}{basisNote}
          </p>
          {row.excerpt && <figure className="space-y-1">
            <blockquote className="whitespace-pre-wrap border-l-2 border-[var(--ring)] pl-3">{row.excerpt}</blockquote>
            <button type="button" disabled={disabled} className="text-xs underline underline-offset-4"
              onClick={() => row.excerpt && onFindExcerpt(row.excerpt)}>{copy('在草稿中定位', 'Find in draft')}</button>
          </figure>}
          {row.observation
            ? <p>{row.observation}</p>
            : <p>{copy('没有足够信息反馈这一项。', 'There is insufficient information to review this criterion.')}</p>}
          {row.next_step && <p><span className="font-medium">{copy('修改建议', 'Suggested revision')} </span>{row.next_step}</p>}
        </li>
      })}
    </ul>}
  </section>
}

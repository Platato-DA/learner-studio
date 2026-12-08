'use client'

import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import MarkdownRenderer from '@/components/common/MarkdownRenderer'
import { compactClass, compactActiveClass, inputClass, StudyField } from './shared'

export function StudyMarkdownEditor({ label, value, onChange, required, maxLength = 80000, rows = 10 }: {
  label: string; value: string; onChange: (value: string) => void; required?: boolean; maxLength?: number; rows?: number
}) {
  const { t } = useTranslation()
  const [preview, setPreview] = useState(false)
  const input = useRef<HTMLTextAreaElement>(null)
  function insert(prefix: string, suffix = '') {
    const start = input.current?.selectionStart ?? value.length
    const end = input.current?.selectionEnd ?? start
    const next = value.slice(0, start) + prefix + value.slice(start, end) + suffix + value.slice(end)
    if (next.length > maxLength) return
    onChange(next)
    requestAnimationFrame(() => { input.current?.focus(); input.current?.setSelectionRange(start + prefix.length, end + prefix.length) })
  }
  return <div className="min-w-0 space-y-2">
    <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 rounded-xl border border-[var(--border)] bg-[var(--muted)]/25 p-1" role="group" aria-label={t('Markdown editor controls')}>
      <div className="flex shrink-0 items-center gap-0.5">
        <button type="button" className={preview ? compactClass : compactActiveClass} aria-pressed={!preview} onClick={() => setPreview(false)}>{t('Edit')}</button>
        <button type="button" className={preview ? compactActiveClass : compactClass} aria-pressed={preview} onClick={() => setPreview(true)}>{t('Preview')}</button>
      </div>
      {!preview && <><span aria-hidden className="h-4 w-px shrink-0 bg-[var(--border)]" />{[['Heading', '## ', ''], ['List', '- ', ''], ['Quote', '> ', ''], ['Code', '\n```\n', '\n```\n'], ['Formula', '$$', '$$'], ['Table', '\n| Column | Column |\n| --- | --- |\n|  |  |\n', '']].map(([title, prefix, suffix]) => <button type="button" key={title} className={`${compactClass} shrink-0`} onClick={() => insert(prefix, suffix)}>{t(title)}</button>)}</>}
    </div>
    {preview ? <section className="max-h-[65vh] min-w-0 overflow-auto rounded-xl border border-[var(--border)] bg-[var(--card)] p-4 [overflow-wrap:anywhere] [&_pre]:max-w-full [&_pre]:overflow-x-auto [&_table]:block [&_table]:max-w-full [&_table]:overflow-x-auto" aria-label={`${label} — ${t('Preview')}`}>
      {value ? <MarkdownRenderer enableMath enableMermaid={false} content={value} variant="prose" enableImages={false} allowHtml={false} /> : <p>{t('Nothing to preview yet.')}</p>}
    </section> : <StudyField label={label}><textarea ref={input} className={inputClass} required={required} rows={rows} maxLength={maxLength} value={value} onChange={event => onChange(event.target.value)} /></StudyField>}
  </div>
}

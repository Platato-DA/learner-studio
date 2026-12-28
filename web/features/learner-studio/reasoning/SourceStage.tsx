import { useEffect, useRef, useState, type ReactNode } from 'react'
import { captureClientBoundary } from '@/lib/client-cache'
import { getMaterialPage, listMaterialPages, type PageRow } from '@/lib/course-materials-api'
import { codePointRange, LabError, labFailure, quoteDigest, utf16Range, type LabArtifact, type LabFailure, type PageOrigin } from '@/lib/reasoning-labs-api'
import type { StudyTarget } from '@/lib/workbench-entry'
import type { LabCopy } from './copy'
import { SplitLearnerWorkbench } from './SplitLearnerWorkbench'
import styles from './workbench.module.css'

type Target = Extract<StudyTarget, { kind: 'page' }>
type Line = { page: number; raw: string; offset: number; text: string; mask?: { start: number; end: number } }
export interface Selection {
  origin: PageOrigin
  original: string
  left: string
  right: string
  index: number
  multiple: boolean
}

function readable(row: PageRow) {
  return row.status !== 'unavailable' && !['ocr_low_confidence', 'formula_text_incomplete', 'image_only'].includes(row.reason)
    && (!row.ocr || (row.ocr_confidence ?? -1) >= 0.6)
}

const qualifier = /假定|仅当|只有|除外|\b(?:only(?:\s+(?:if|after))?|unless)\b/iu
const quantity = /(?:\d+(?:\.\d+)?|[零一二两三四五六七八九十百千万]+)\s*(?:[a-z]+\b|分钟|小时|千米|公里|毫升|千克|公斤|[秒时天米升克件张页次个]|[%％])/iu
const filler = /^(?:there|these|those|their|which|where|while|about|because|would|could|should)$/i
// Match binding.cloze_issue against the whole sentence. A selected prefix
// can overlap the n in "shouldn't" without containing the full contraction.
const negation = /不|无|并非|非(?!常|洲)|没|未(?!来)|勿|禁止|\b(?:not|no|never|neither|nor|without|cannot|none|nothing|nobody|nowhere)\b|n['’]t\b/gi

function overlappingNegation(text: string, start: number, end: number) {
  for (const match of text.matchAll(negation)) {
    if (match.index < end && match.index + match[0].length > start) return match
  }
}

function lines(raw: string, page: number) {
  const result: Line[] = []
  let offset = 0
  for (const stop of raw.matchAll(/[。！？!?\r\n]|\.(?=\s|$)|$/gu)) {
    const end = stop.index + stop[0].length
    const text = raw.slice(offset, end)
    const line: Line = { raw, page, offset, text }
    offset = end
    if (!text.trim() || Array.from(text).length > 280) continue
    // Questions and incomplete excerpts stay available for manual selection.
    if (/[。！!.]$/.test(text) && !/…|⋯|\.{3}/u.test(text)) {
      const preferred = qualifier.exec(text) ?? quantity.exec(text)
      for (const match of preferred ? [preferred] : text.matchAll(/\b[a-z]{5,}\b|\p{Script=Han}{2,4}/giu)) {
        const start = match.index
        const clause = text.slice(start).match(/^(?:假定|仅当|只有)[^，,。！？]{1,28}(?=[，,])/u)?.[0]
        // Keep a Chinese clause up to its negation. Never split an English word.
        const phrase = clause ?? match[0]
        const negative = overlappingNegation(text, start, start + phrase.length)
        if (filler.test(phrase) || (negative && !/^\p{Script=Han}/u.test(phrase))) continue
        const word = (negative ? text.slice(start, negative.index) : phrase).trimEnd()
        const rest = text.slice(0, start) + text.slice(start + word.length)
        if (word && /[\p{L}\p{N}]/u.test(rest) && !rest.toLowerCase().includes(word.toLowerCase())) {
          line.mask = { start, end: start + word.length }
          break
        }
      }
    }
    result.push(line)
  }
  return result
}

async function readLines(target: Target, scan: boolean, current: () => boolean) {
  const { courseId, materialId, version } = target
  const list = await listMaterialPages(courseId, materialId)
  if (version !== list.version) throw new LabError('conflict')
  const rows = list.pages.filter(row => (scan || row.number === target.page) && readable(row)).slice(0, 3)
  const options: Line[] = []
  for (const row of rows) {
    if (!current()) return []
    const payload = await getMaterialPage(courseId, materialId, row.number)
    if (payload.version !== version || payload.page.number !== row.number) throw new LabError('conflict')
    const page = { ...row, ...payload.page }
    if (!readable(page)) continue
    // Exclude speaker notes before splitting, ranking or offering manual choices.
    const limit = page.body_chars
    if (limit !== undefined && (!Number.isSafeInteger(limit) || limit <= 0)) continue
    const body = limit === undefined ? page.text : Array.from(page.text).slice(0, limit).join('')
    options.push(...lines(body, row.number))
  }
  const seen = new Set<string>()
  const duplicate = new Set<string>()
  for (const line of options) {
    const text = line.text.trim()
    if (seen.has(text)) duplicate.add(text)
    seen.add(text)
  }
  const rank = (line: Line) => !line.mask ? 2 : qualifier.test(line.text) ? 0 : 1
  return options.filter(line => !duplicate.has(line.text.trim())).sort((a, b) => rank(a) - rank(b))
}

async function select(target: Target, line: Line, index: number, multiple: boolean, start: number, end: number): Promise<Selection> {
  const range = codePointRange(line.raw, line.offset + start, line.offset + end)
  const offsets = utf16Range(line.raw, range.start, range.end)
  const original = line.raw.slice(offsets.start, offsets.end)
  if (!original.trim() || /[。！？!?\r\n]|\.(?=\s|$)/u.test(original)) throw new LabError('invalid')
  if (overlappingNegation(line.text, start, end)) throw new LabError('needs_binding')
  return {
    origin: {
      kind: 'page', course_id: target.courseId, material_id: target.materialId,
      version: target.version, page: line.page, ...range, quote_digest: await quoteDigest(original),
    },
    original, left: line.text.slice(0, start), right: line.text.slice(end), index, multiple,
  }
}

interface SourceProps {
  target: Target
  scan: boolean
  copy: LabCopy
  index: number
  manual: boolean
  onPick: (selection: Selection) => void
  onClose: (page?: number) => void
  onReload: () => void
  onNext: () => void
  onAccessDenied?: () => void
}

export function SourceStage({ target, scan, copy: t, index, manual, onPick, onClose, onReload, onNext, onAccessDenied }: SourceProps) {
  const [options, setOptions] = useState<Line[]>([])
  const [error, setError] = useState<LabFailure>()
  const [attempt, setAttempt] = useState(0)
  const field = useRef<HTMLTextAreaElement>(null)
  const line = options.length ? options[index % options.length] : undefined
  useEffect(() => {
    let mounted = true
    const boundary = captureClientBoundary()
    const current = () => mounted && boundary.isCurrent()
    async function start() {
      const choices = await readLines(target, scan, current)
      if (!current()) return
      if (!choices.length) throw new LabError('source_only')
      const line = choices[index % choices.length]
      if (manual || !line.mask) { setOptions(choices); return }
      const selection = await select(target, line, index, choices.length > 1, line.mask.start, line.mask.end)
      if (current()) onPick(selection)
    }
    void start().catch(e => {
      if (!current()) return
      const reason = labFailure(e)
      if (reason === 'gone') onAccessDenied?.()
      setError(reason)
    })
    return () => { mounted = false }
  }, [attempt, target, index, manual, onPick, scan, onAccessDenied])

  async function mask() {
    const area = field.current
    if (!area || !line) return
    const boundary = captureClientBoundary()
    try {
      const selection = await select(target, line, index, options.length > 1, area.selectionStart, area.selectionEnd)
      if (area === field.current && boundary.isCurrent()) onPick(selection)
    } catch (e) {
      if (area === field.current && boundary.isCurrent()) setError(labFailure(e))
    }
  }

  return <SplitLearnerWorkbench onClose={() => onClose()} header={<h1>{t.source}</h1>}
    stage={<div className={styles.paper}>
      {line && <label>{t.selectHint}
        <textarea readOnly ref={field} rows={6} value={line.text} />
      </label>}
      {error ? <p role="alert">{t[error]}</p> : !line && <p role="status">{t.reading}</p>}
    </div>}
    status={<span>{t.self}</span>}
    right={<div className={styles.actions}>
      {line && <button type="button" className={styles.primary} onClick={() => void mask()}>{t.hide}</button>}
      {options.length > 1 && <button type="button" onClick={onNext}>{t.next}</button>}
      {error === 'offline' && <button type="button" onClick={() => { setError(undefined); setAttempt(attempt + 1) }}>{t.retry}</button>}
      {error === 'conflict' && <button type="button" onClick={onReload}>{t.reload}</button>}
      {error !== 'gone' && error !== 'conflict' && <button type="button" onClick={() => onClose(line?.page ?? target.page)}>{t.show}</button>}
    </div>} />
}

// Align literal characters, including insertions, without assigning a score or judging meaning.
function differences(original: string, answer: string) {
  const a = Array.from(original)
  const b = Array.from(answer)
  const lengths = Array.from({ length: a.length + 1 }, () => new Uint16Array(b.length + 1))
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      lengths[i][j] = a[i] === b[j] ? lengths[i + 1][j + 1] + 1 : Math.max(lengths[i + 1][j], lengths[i][j + 1])
    }
  }
  const left: ReactNode[] = [], right: ReactNode[] = []
  let i = 0, j = 0
  while (i < a.length || j < b.length) {
    if (a[i] === b[j]) { left.push(a[i++]); right.push(b[j++]) }
    else if (i < a.length && (j === b.length || lengths[i + 1][j] >= lengths[i][j + 1])) left.push(<mark key={i}>{a[i++]}</mark>)
    else right.push(<mark key={j}>{b[j++]}</mark>)
  }
  return [left, right]
}

export function MaskedLine({ artifact: a, answer, copy: t }: {
  artifact: Extract<LabArtifact, { kind: 'cloze' }>; answer: string; copy: LabCopy
}) {
  const { left, right, page, page_kind } = a.view
  const original = a.comparison?.original
  const suffix = right.match(/^[。，、！？；：）”’」』】…]+/u)?.[0] ?? ''
  const diff = original && answer && original !== answer ? differences(original, answer) : null
  return <>
    <p>{t[page_kind].replace('{n}', String(page))} · {t.self}</p>
    <blockquote>{left}{original ? <><b>{diff?.[0] ?? original}</b>{right}</> :
      <><span className={styles.blankEnd}><span className={styles.blank} role="img" aria-label={t.blank} />{suffix}</span>{right.slice(suffix.length)}</>}</blockquote>
    {diff && <><p>{t.yours} · {diff[1]}</p><p>{t.differing}</p></>}
  </>
}

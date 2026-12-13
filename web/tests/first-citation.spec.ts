import { describe, expect, it } from 'vitest'
import { pickFirstCitation } from '@/features/learner-studio/first-citation'
import type { CourseMaterial, KnowledgePoint, MaterialEvidence } from '@/lib/course-materials-api'

const evidence = (quote: string): MaterialEvidence => ({
  page: 1,
  start: 0,
  end: quote.length,
  quote,
  quote_hash: `hash-${quote}`,
  ocr: false,
})

const point = (id: string, page: number, quotes: string[], changes: Partial<KnowledgePoint> = {}): KnowledgePoint => ({
  id,
  chapter_id: 'chapter-1',
  title: id,
  summary: '',
  page,
  evidence: quotes.map(evidence),
  syllabus_matches: [],
  status: 'confirmed',
  confirmed_at: 0,
  terms: [],
  ...changes,
})

const material = (points: KnowledgePoint[], changes: Partial<CourseMaterial> = {}): CourseMaterial => ({
  id: 'material-1',
  course_id: 'course-1',
  filename: 'probability.pdf',
  version: 'v1',
  size_bytes: 10,
  page_count: 4,
  page_kind: 'page',
  parser: 'text',
  parser_signature: 'sig',
  status: 'ready',
  reason: '',
  created_at: 0,
  updated_at: 0,
  task_id: '',
  counts: { available: 4, partial: 0, unavailable: 0, ocr: 0 },
  chapters: [],
  knowledge_points: points,
  units: [],
  alignment_version: '',
  alignment_source: '',
  alignment_updated_at: 0,
  resource_id: '',
  ...changes,
})

describe('pickFirstCitation', () => {
  const points = [
    point('kp-en', 1, ['Conditional probability means updating uncertainty.']),
    point('kp-zh', 3, ['条件概率是在已知一个事件发生后重新度量不确定性。']),
  ]

  it('prefers the first Chinese citation in a Chinese interface', () => {
    const picked = pickFirstCitation([material(points)], 'zh-CN')
    expect(picked?.point.id).toBe('kp-zh')
    expect(picked?.point.page).toBe(3)
  })

  it('prefers the first Latin-script citation in an English interface', () => {
    const picked = pickFirstCitation([material(points)], 'en')
    expect(picked?.point.id).toBe('kp-en')
    expect(picked?.point.page).toBe(1)
  })

  it('falls back to the first valid citation when no quote matches the interface script', () => {
    const picked = pickFirstCitation([material([point('kp-zh', 3, ['条件概率是在已知一个事件发生后重新度量不确定性。'])])], 'en')
    expect(picked?.point.id).toBe('kp-zh')
  })

  it('skips stale, out-of-range, and quoteless points', () => {
    const picked = pickFirstCitation([material([
      point('kp-stale', 1, ['Stale quote.'], { status: 'stale' }),
      point('kp-out-of-range', 9, ['Out of range quote.']),
      point('kp-empty', 2, ['   ']),
      point('kp-valid', 2, ['A valid quote.']),
    ])], 'en')
    expect(picked?.point.id).toBe('kp-valid')
  })

  it('prefers a citation from the selected material while it has one', () => {
    const first = material([point('kp-first', 1, ['First material quote.'])], { id: 'material-1' })
    const second = material([point('kp-second', 2, ['Second material quote.'])], { id: 'material-2' })
    const picked = pickFirstCitation([first, second], 'en', 'material-2')
    expect(picked?.material.id).toBe('material-2')
    expect(picked?.point.id).toBe('kp-second')
  })

  it('falls back to other readable materials when the selected one has no citation', () => {
    const first = material([point('kp-first', 1, ['First material quote.'])], { id: 'material-1' })
    const empty = material([point('kp-stale', 1, ['Stale quote.'], { status: 'stale' })], { id: 'material-2' })
    const picked = pickFirstCitation([first, empty], 'en', 'material-2')
    expect(picked?.material.id).toBe('material-1')
    expect(picked?.point.id).toBe('kp-first')
  })

  it('ignores a selection that is not among the materials', () => {
    const first = material([point('kp-first', 1, ['First material quote.'])], { id: 'material-1' })
    const second = material([point('kp-second', 2, ['Second material quote.'])], { id: 'material-2' })
    const picked = pickFirstCitation([first, second], 'en', 'material-gone')
    expect(picked?.material.id).toBe('material-1')
  })
})

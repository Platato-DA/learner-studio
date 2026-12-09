import type { CourseMaterial, KnowledgePoint, MaterialEvidence } from '@/lib/course-materials-api'

export type FirstCitation = {
  material: CourseMaterial
  point: KnowledgePoint
  quote: string
  evidence: MaterialEvidence
}

export function pickFirstCitation(materials: readonly CourseMaterial[], locale: string): FirstCitation | null {
  for (const material of materials) {
    let first: FirstCitation | undefined
    for (const point of material.knowledge_points) {
      if (point.status === 'stale' || point.page < 1 || point.page > material.page_count) continue
      const evidence = point.evidence.find(item => item.quote.trim())
      const quote = evidence?.quote.trim()
      if (!evidence || !quote) continue
      const citation = { material, point, quote, evidence }
      first ??= citation
      const hasHan = /\p{Script=Han}/u.test(quote)
      if (locale.startsWith('zh') ? hasHan : !hasHan && /[A-Za-z]/.test(quote)) return citation
    }
    if (first) return first
  }
  return null
}

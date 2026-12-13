import type { CourseMaterial, KnowledgePoint, MaterialEvidence } from '@/lib/course-materials-api'

export type FirstCitation = {
  material: CourseMaterial
  point: KnowledgePoint
  quote: string
  evidence: MaterialEvidence
}

export function pickFirstCitation(
  materials: readonly CourseMaterial[],
  locale: string,
  preferredMaterialId?: string,
): FirstCitation | null {
  // The citation card speaks for the material the student is looking at. When
  // that one has nothing quotable, the rest still answer in their own order.
  const ordered = preferredMaterialId
    ? [...materials].sort((a, b) => (a.id === preferredMaterialId ? -1 : b.id === preferredMaterialId ? 1 : 0))
    : materials
  for (const material of ordered) {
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

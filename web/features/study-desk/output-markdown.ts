import type { LibraryCitation, LibraryNote } from './api'
import type { MapNode, OpenOutput } from './output-api'
import { englishEvidenceLabels, labelAnswerSegments, readAnswerSegments, savedCourseCitationGroups, type EvidenceLabels } from '@/lib/course-citations'

export function citationMarkdown(citation: LibraryCitation): string {
  const location = citation.locator
  const reference = [
    citation.id, citation.title, location?.page ? `p. ${location.page}` : location?.label,
    citation.material_id, citation.version, citation.point_id, citation.url || location?.url,
    citation.file || location?.file, citation.record_id || location?.record_id, citation.revision,
  ].filter(Boolean).join(' · ')
  return [reference, citation.quote].filter(Boolean).join('\n\n')
}

export function noteEvidenceText(note: LibraryNote, labels: EvidenceLabels): string {
  return labelAnswerSegments(note.output || note.summary || '', readAnswerSegments(note.metadata?.answer_segments), labels)
}

export function noteMarkdown(note: LibraryNote, labels: EvidenceLabels = englishEvidenceLabels): string {
  const parts = [`# ${note.title}`, noteEvidenceText(note, labels)]
  for (const citation of note.citations) parts.push(citationMarkdown(citation))
  for (const value of [note.metadata?.course_citations, note.metadata?.original_answer_course_citations]) {
    for (const [course, refs] of savedCourseCitationGroups(value)) {
      for (const ref of refs) parts.push([[ref.title, course, ref.page ? `p. ${ref.page}` : '', ref.materialId, ref.version, ref.pointId].filter(Boolean).join(' · '), ref.quote].filter(Boolean).join('\n\n'))
    }
  }
  return parts.join('\n\n')
}

export function outputMarkdown(output: OpenOutput): string {
  if (output.kind === 'quiz') {
    return output.quiz.items.map((item, i) => [
      `## ${i + 1}. ${item.prompt}`, ...(item.options ?? []).map(option => `- ${option}`),
      item.answer, item.explanation, item.citation ? citationMarkdown(item.citation) : '',
    ].filter(Boolean).join('\n\n')).join('\n\n')
  }
  const lines: string[] = []
  function visit(node: MapNode, depth: number) {
    lines.push(`${'  '.repeat(depth)}- ${node.title}`)
    if (node.question) lines.push(node.question)
    if (node.citation) lines.push(citationMarkdown(node.citation))
    node.children?.forEach(child => visit(child, depth + 1))
  }
  visit(output.map.tree, 0)
  return lines.join('\n\n')
}

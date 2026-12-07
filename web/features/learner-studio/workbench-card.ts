import { settledCourseEvidence } from '@/lib/course-citations'
import type { MessageItem } from '@/features/chat/ChatStateAdapter'
import type { StreamEvent } from '@/features/chat/model/protocol'
import { plainTextPreview } from '@/lib/chat-outline'
import { buildVisiblePath } from '@/lib/message-branches'

export function selectLearningCard(
  messages: MessageItem[],
  selectedBranches: Record<string, number>,
  courseId: string,
) {
  const { messages: visible } = buildVisiblePath(messages, selectedBranches)
  const answer = visible.at(-1)
  if (!answer || answer.role !== 'assistant' || !answer.content.trim()) return null

  const events = (answer.events ?? []).filter(event => event.type === 'result')
  const evidence = settledCourseEvidence(events)
  if (!evidence) return null

  const question = visible.findLast(message => message.role === 'user')
  const answerCourse = evidence.courseId || question?.requestSnapshot?.courseId
  if (answerCourse && answerCourse !== courseId) return null

  return {
    answer,
    question,
    title: plainTextPreview(question?.content ?? '', 108),
    evidence,
    events,
    // Page spans point to original text without a stored practice point.
    primaryPoint: evidence.citations.find(source => source.materialId && !source.pointId.startsWith('span_')),
    mathChecks: collectMathChecks(answer.events ?? []),
  }
}

export type LearningCard = NonNullable<ReturnType<typeof selectLearningCard>>

const operations = ['simplify', 'differentiate', 'integrate', 'solve', 'substitute', 'convert', 'compare', 'invalid'] as const
const scopes = ['real_common_domain', 'where_real_differentiable', 'unit_conversion', 'numeric_comparison', 'antiderivative_on_common_domain', 'real_polynomial_solutions'] as const

export type MathOperation = typeof operations[number]
export type MathScope = typeof scopes[number]

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
}

function boundedText(value: unknown, limit = 3000) {
  return typeof value === 'string' && value.length <= limit ? value.trim() : ''
}

export function collectMathChecks(events: StreamEvent[]) {
  const inputs = new Map<string, string>()
  for (const event of events) {
    const meta = record(event.metadata)
    if (event.type === 'tool_call' && meta.tool_name === 'math_check' && !meta.tool_source && typeof meta.call_id === 'string') {
      inputs.set(meta.call_id, boundedText(record(meta.args).expression, 192))
    }
  }
  return events.flatMap(event => {
    const meta = record(event.metadata)
    if (event.type !== 'tool_result' || meta.tool !== 'math_check' || meta.tool_source) return []
    const check = record(record(meta.tool_metadata).math_check)
    const operation = operations.find(value => value === check.operation)
    const status = check.status
    if (!operation || (status !== 'verified' && status !== 'unverified')) return []
    if (operation === 'invalid' && status !== 'unverified') return []
    return [{
      operation,
      status,
      input: typeof meta.call_id === 'string' ? inputs.get(meta.call_id) ?? '' : '',
      result: boundedText(check.result),
      latex: boundedText(check.latex),
      unit: boundedText(check.unit, 40),
      scope: scopes.find(value => value === check.scope),
      equivalent: typeof check.equivalent === 'boolean' ? check.equivalent : undefined,
    }]
  }).slice(-8)
}

export function derivationSteps(markdown: string) {
  const steps: { number: number; text: string }[] = []
  let fence: string | null = null
  let mathBlock = false
  let active: typeof steps[number] | undefined
  for (const line of markdown.slice(0, 20_000).split('\n')) {
    const marker = line.match(/^\s*(`{3,}|~{3,})/)
    if (marker) {
      if (!fence) fence = marker[1][0]
      else if (fence === marker[1][0]) fence = null
      active = undefined
      continue
    }
    if (fence) continue
    const step = !mathBlock && line.match(/^ {0,3}(\d{1,2})(?:[.)]\s+|、\s*)(\S.*)/)
    if (step) {
      if (steps.length === 8) break
      active = { number: Number(step[1]), text: step[2] }
      steps.push(active)
    } else if (active && (mathBlock || /^\s+\S|^\s*\$\$/.test(line))) {
      active.text += '\n' + line.trim()
    } else {
      active = undefined
    }
    if ((line.match(/\$\$/g)?.length ?? 0) % 2 === 1) mathBlock = !mathBlock
  }
  return steps.length < 2 ? [] : steps.map(step => ({ ...step, text: step.text.slice(0, 700) }))
}

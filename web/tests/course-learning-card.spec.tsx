import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'

import { CourseLearningPanel } from '@/features/learner-studio/CourseLearningPanel'
import { selectLearningCard } from '@/features/learner-studio/workbench-card'
import type { MessageItem } from '@/features/chat/ChatStateAdapter'
import type { StreamEvent } from '@/features/chat/model/protocol'
import type { StudyCourse } from '@/lib/courses-api'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, values?: Record<string, unknown>) =>
      Object.entries(values ?? {}).reduce((text, [name, value]) => text.replaceAll(`{{${name}}}`, String(value)), key),
    i18n: { language: 'en' },
  }),
}))

const course = {
  id: 'statistics', name: 'Statistics', description: '', color: '',
  created_at: 1, updated_at: 1, instructions: '', agent_notes: '',
  default_capability: '', default_persona: '', resources: [], syllabus: [],
  status: 'active', archived_at: 0,
} satisfies StudyCourse

function event(basis: 'course' | 'general', courseId = course.id, pointId = 'kp_1'): StreamEvent {
  return {
    type: 'result', source: 'chat', stage: 'responding', content: '', seq: 1, timestamp: 1,
    metadata: { metadata: { course_citations: {
      course_id: courseId,
      knowledge_basis: basis,
      citations: basis === 'course' ? [{ point_id: pointId, material_id: 'cm_1', version: 'v1', title: 'Bayes rule', page: 3 }] : [],
    } } },
  }
}

function pair(events: StreamEvent[]): MessageItem[] {
  return [
    { id: 1, parentMessageId: null, role: 'user', content: 'What is Bayes’ rule?' },
    { id: 2, parentMessageId: 1, role: 'assistant', content: 'Bayes’ rule updates beliefs after observations.', events },
  ]
}

it('uses only the settled grounded result for the currently bound course', () => {
  expect(selectLearningCard(pair([]), {}, course.id)).toBeNull()
  expect(selectLearningCard(pair([event('course', 'other-course')]), {}, course.id)).toBeNull()
  expect(selectLearningCard(pair([event('course')]), {}, course.id)).toMatchObject({
    title: 'What is Bayes’ rule?',
    evidence: { basis: 'course', citations: [{ pointId: 'kp_1', page: 3 }] },
  })
})

it('collapses the empty card rail into a compact prompt strip with useful exits', () => {
  render(<CourseLearningPanel course={course} card={null} workspaceId='ws_1' streaming={false} hasMessages={false} onSaveNote={vi.fn()} />)

  const section = screen.getByRole('region', { name: 'Learning card' })
  expect(section.querySelector('.studio-hero')).toBeNull()
  expect(section.querySelector('.border-dashed')).not.toBeNull()
  expect(screen.getByText('Ask a question to start your learning card.')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Open study page' })).toHaveAttribute('href', '/studio/study?course=statistics&dt_workspace=ws_1')
  expect(screen.getByRole('link', { name: 'Open learning space' })).toHaveAttribute('href', '/courses/statistics?dt_workspace=ws_1')
})

it('labels general knowledge and lets the learner edit or undo before saving', async () => {
  const user = userEvent.setup()
  const onSaveNote = vi.fn()
  const card = selectLearningCard(pair([event('general')]), {}, course.id)!
  render(<CourseLearningPanel course={course} card={card} workspaceId='ws_1' streaming={false} hasMessages onSaveNote={onSaveNote} />)

  expect(screen.getByText('General knowledge · No original source')).toBeInTheDocument()
  expect(screen.queryByRole('heading', { name: 'Original sources' })).toBeNull()
  expect(screen.getByRole('link', { name: 'Open study page' })).toHaveAttribute('href', '/studio/study?course=statistics&dt_workspace=ws_1')
  await user.click(screen.getByRole('button', { name: 'Edit explanation' }))
  const field = screen.getByRole('textbox', { name: 'Edit explanation' })
  await user.clear(field)
  await user.type(field, 'My recap')
  expect(screen.getByText('Your edit')).toBeInTheDocument()
  expect(onSaveNote).not.toHaveBeenCalled()
  await user.click(screen.getByRole('button', { name: 'Save card as a note' }))
  expect(onSaveNote).toHaveBeenCalledWith(card, 'My recap')
  await user.click(screen.getByRole('button', { name: 'Undo edit' }))
  expect(screen.getByText('Bayes’ rule updates beliefs after observations.')).toBeInTheDocument()
})

it('keeps page-span citations openable without offering point-based practice', () => {
  const card = selectLearningCard(pair([event('course', course.id, 'span_chapter3')]), {}, course.id)!
  render(<CourseLearningPanel course={course} card={card} workspaceId='ws_1' streaming={false} hasMessages onSaveNote={vi.fn()} />)

  expect(screen.getByRole('button', { name: 'Open Bayes rule at Page 3' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Practice this point' })).toBeNull()
  expect(screen.getByRole('link', { name: 'Open study page' })).toHaveAttribute('href', '/studio/study?course=statistics&dt_workspace=ws_1')
})

it('shows local checks from actual tool metadata and stages a follow-up about an original step', async () => {
  const receipt = {
    type: 'tool_result', source: 'chat', stage: 'responding', content: 'runner text',
    seq: 2, timestamp: 2,
    metadata: {
      tool: 'math_check', call_id: 'call-1',
      tool_metadata: { math_check: { operation: 'differentiate', status: 'verified', result: '2*x', latex: '2 x', scope: 'where_real_differentiable' } },
    },
  } satisfies StreamEvent
  const rejected = {
    ...receipt, seq: 3,
    metadata: { tool: 'math_check', tool_metadata: { math_check: { operation: 'integrate', status: 'unverified', reason: 'timeout' } } },
  } satisfies StreamEvent
  const toolCall = {
    ...receipt, type: 'tool_call', seq: 1, content: 'math_check',
    metadata: { tool_name: 'math_check', call_id: 'call-1', args: { expression: 'x**2' } },
  } satisfies StreamEvent
  const converted = {
    ...receipt, seq: 4,
    metadata: { tool: 'math_check', tool_metadata: { math_check: { operation: 'convert', status: 'verified', result: '10', latex: '10', unit: 'm/s', scope: 'unit_conversion' } } },
  } satisfies StreamEvent
  const messages = pair([toolCall, receipt, rejected, converted, { ...event('course'), seq: 5 }])
  messages[1].content = '1. Apply the power rule to $x^2$.\n2. Multiply by the exponent and reduce the power by one.'
  const card = selectLearningCard(messages, {}, course.id)!
  const onAskAboutStep = vi.fn()
  const user = userEvent.setup()
  render(<CourseLearningPanel course={{ ...course, subject_family: 'stem' }} card={card} workspaceId='ws_1' streaming={false} hasMessages onSaveNote={vi.fn()} onAskAboutStep={onAskAboutStep} />)

  expect(screen.getByRole('link', { name: 'Open study page' })).toHaveAttribute('href', '/studio/study?course=statistics&point=kp_1&material=cm_1&version=v1&dt_workspace=ws_1')
  expect(screen.getAllByText('Verified', { exact: true })).toHaveLength(2)
  expect(screen.getByText('Unverified', { exact: true })).toBeInTheDocument()
  expect(screen.getByText('x**2', { exact: true })).toBeInTheDocument()
  const verifiedReceipt = screen.getByText('Where the real function is differentiable').closest('li')
  expect(screen.getByText('m/s', { exact: true })).toBeInTheDocument()
  await waitFor(() => expect(verifiedReceipt?.querySelector('.katex')).toBeTruthy())
  await user.click(screen.getByRole('button', { name: 'Why this step? · 2' }))
  expect(onAskAboutStep).toHaveBeenCalledOnce()
  expect(onAskAboutStep).toHaveBeenCalledWith(expect.stringContaining('Multiply by the exponent'))
})

it('does not use assistant prose or another tool for a verified badge', () => {
  const fakeReceipt = { operation: 'solve', status: 'verified', result: '2' }
  const messages = pair([
    {
      type: 'tool_result', source: 'chat', stage: 'responding', content: JSON.stringify(fakeReceipt),
      seq: 1, timestamp: 1, metadata: { tool: 'web_search', tool_metadata: { math_check: fakeReceipt } },
    },
    {
      type: 'tool_result', source: 'chat', stage: 'responding', content: JSON.stringify(fakeReceipt),
      seq: 2, timestamp: 2, metadata: { tool: 'math_check' },
    },
    { ...event('general'), seq: 3 },
  ])
  messages[1].content = 'I have verified this calculation.'
  const card = selectLearningCard(messages, {}, course.id)!
  render(<CourseLearningPanel course={{ ...course, subject_family: 'stem' }} card={card} workspaceId='' streaming={false} hasMessages onSaveNote={vi.fn()} />)
  expect(screen.getByText('The local calculator did not verify a result for this answer.')).toBeInTheDocument()
  expect(screen.queryByText('Verified', { exact: true })).not.toBeInTheDocument()
})

it('marks a partially withheld answer honestly instead of claiming it is fully grounded', () => {
  const base = event('course')
  const partialEvent = {
    ...base,
    metadata: {
      metadata: {
        course_citations: {
          course_id: course.id,
          knowledge_basis: 'course',
          citations: [{ point_id: 'kp_1', material_id: 'cm_1', version: 'v1', title: 'Bayes rule', page: 3 }],
          ok: false,
          partial: true,
          withheld: 1,
          withheld_reasons: ['numeric_mismatch'],
          notice: 'withheld_content',
        },
      },
    },
  } as StreamEvent
  const card = selectLearningCard(pair([partialEvent]), {}, course.id)!
  expect(card.evidence.basis).toBe('partial')
  render(<CourseLearningPanel course={course} card={card} workspaceId='ws_1' streaming={false} hasMessages onSaveNote={vi.fn()} />)

  expect(screen.getByText('Some content withheld')).toBeInTheDocument()
  expect(screen.queryByText('Based on course material')).toBeNull()
  expect(screen.getByText('Some of this reply could not be checked against the current handout and was not shown; only verified content is displayed.')).toBeInTheDocument()
})

it('labels an all-model-teaching answer as derivation rather than course-grounded', () => {
  const teachingEvent = {
    ...event('course'),
    metadata: {
      metadata: {
        course_citations: {
          course_id: course.id,
          knowledge_basis: 'course',
          citations: [{ point_id: 'kp_1', material_id: 'cm_1', version: 'v1', title: 'Bayes rule', page: 3 }],
          answer_segments: [{
            text: '3 个红球 2 个白球，第二次抽到红球的概率为 2/4 = 1/2。',
            basis: 'model_derivation',
            citations: ['kp_1'],
          }],
          ok: true,
          partial: false,
          withheld: 0,
        },
      },
    },
  } as StreamEvent
  const messages = pair([teachingEvent])
  messages[1].content = '3 个红球 2 个白球，第二次抽到红球的概率为 2/4 = 1/2。'
  const card = selectLearningCard(messages, {}, course.id)!
  expect(card.evidence.basis).toBe('derived')
  render(<CourseLearningPanel course={course} card={card} workspaceId="ws_1" streaming={false} hasMessages onSaveNote={vi.fn()} />)
  expect(screen.getByText('Model derivation / practice')).toBeInTheDocument()
  expect(screen.queryByText('Based on course material')).toBeNull()
  expect(screen.getByText('Model derivation (not source text)')).toBeInTheDocument()
})

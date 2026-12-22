import { render, screen, within } from '@testing-library/react'
import fc from 'fast-check'
import { afterEach, expect, it, vi } from 'vitest'
import AssistantResponse from '@/components/common/AssistantResponse'
import { libraryAnswer, LibraryConversation } from '@/features/study-desk/LibraryConversation'
import type { StreamEvent } from '@/features/chat/model/protocol'
import { answerEvidenceLayout, collectCourseGrounding, labelAnswerSegments, settledCourseEvidence, courseAnswerSegments, englishEvidenceLabels as labels, type AnswerSegment } from '@/lib/course-citations'
import { answerMarkdown, studyExportMarkdown } from '@/lib/chat-export'
import { noteMarkdown } from '@/features/study-desk/output-markdown'

const state = vi.hoisted(() => ({
  messages: [] as object[], load: vi.fn(async () => []), cached: vi.fn(() => false), active: vi.fn(), query: new URLSearchParams(),
  locale: 'en',
  zh: {
    'Source excerpt': '原文摘录',
    'Model explanation': '模型讲解',
    'Model derivation (not source text)': '模型演算（基于讲义展开，非原文）',
    'Practice exercise (model-written)': '补充练习（模型自拟）',
    'Some of this reply could not be checked against the current handout and was not shown; only verified content is displayed.': '部分回答因无法与当前讲义核对而未展示，仅显示已核对的内容。',
  } as Record<string, string>,
  material: null as Record<string, unknown> | null,
}))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => state.locale === 'zh' ? state.zh[key] ?? key : key,
    i18n: { language: state.locale, resolvedLanguage: state.locale },
  }),
}))
vi.mock('next/navigation', () => ({ useSearchParams: () => state.query }))
vi.mock('@/context/ReadingContext', () => ({ useReading: () => ({ material: state.material }) }))
vi.mock('@/context/AppShellContext', () => ({ useAppShell: () => ({ setActiveSessionId: state.active }) }))
vi.mock('@/components/access/CapabilityAccessContext', () => ({ useCapabilityAccess: () => ({ has: () => true }) }))
vi.mock('@/features/chat/ChatStateAdapter', () => ({
  useChatStateAdapter: () => ({ state: { sessionId: 'session', workspaceId: null, messages: state.messages, selectedBranches: {} }, loadSession: state.load, showCachedSession: state.cached }),
}))
vi.mock('@/lib/workspace-drafts', () => ({ readWorkspaceDraft: async () => null, saveWorkspaceDraft: async () => undefined }))

const rows: AnswerSegment[] = [
  { text: 'Friction slows motion.', basis: 'verbatim', citations: ['ev1'] },
  { text: 'The rougher surface can shorten the stopping distance.', basis: 'model_interpretation', citations: ['ev1'] },
]
const body = rows.map(row => row.text).join('\n\n')
function event(type: StreamEvent['type'], metadata: Record<string, unknown>, source = 'chat'): StreamEvent {
  return { type, metadata, source, content: '', timestamp: 1, stage: 'responding' } as StreamEvent
}
const course = [event('result', { metadata: { course_citations: { answer_segments: rows } } })]
const library = 'course:physics'
const desk = [event('result', { library_id: library, status: 'ok', answer_segments: rows }, 'study_library')]

afterEach(() => {
  state.locale = 'en'
  state.messages = []
  state.material = null
})

it('never paints generated evidence labels as raw Markdown, in English or Chinese', async () => {
  const listRows: AnswerSegment[] = [
    { text: 'Original friction wording', basis: 'verbatim', citations: ['ev1'] },
    { text: 'Inference about friction', basis: 'model_interpretation', citations: ['ev1'] },
  ]
  const listContent = listRows.map(row => `- ${row.text}`).join('\n')
  const listEvents = [event('result', { metadata: { course_citations: { answer_segments: listRows } } })]

  for (const locale of ['en', 'zh']) {
    state.locale = locale
    const expected = locale === 'zh'
      ? { source: '原文摘录', model: '模型讲解' }
      : labels
    const plainUI = render(<AssistantResponse content={body} events={course} />)
    const structuredUI = render(<AssistantResponse content={listContent} events={listEvents} />)

    // The first paint is part of the contract too: a lazy renderer must never
    // use the Markdown source of these generated labels as its placeholder.
    for (const root of [plainUI.container, structuredUI.container]) {
      expect(root.textContent).not.toContain(`**${expected.source}**`)
      expect(root.textContent).not.toContain(`**${expected.model}**`)
    }

    const plain = within(plainUI.container)
    expect((await plain.findByText(expected.source)).tagName).toBe('STRONG')
    expect((await plain.findByText(expected.model)).tagName).toBe('STRONG')
    expect(plainUI.container.textContent).not.toContain(`**${expected.source}**`)
    expect(plainUI.container.textContent).not.toContain(`**${expected.model}**`)

    // A structured answer renders once as Markdown; it never repeats its
    // already-rendered prose in a raw <code> evidence list.
    expect(structuredUI.container.querySelectorAll('code')).toHaveLength(0)
    expect(structuredUI.container.textContent).not.toContain('**')
    expect(structuredUI.container.textContent).not.toContain('>')
    expect(await within(structuredUI.container).findAllByRole('listitem')).toHaveLength(2)
    expect(structuredUI.container.textContent).toContain('Original friction wording')
    expect(structuredUI.container.textContent).toContain('Inference about friction')
    plainUI.unmount()
    structuredUI.unmount()
  }
})

it('labels model derivations and model-written practice distinctly from source excerpts', async () => {
  const teaching: AnswerSegment[] = [
    { text: '3 个红球 2 个白球，第二次也抽到红球的概率为 2/4 = 1/2。', basis: 'model_derivation', citations: ['ev1'] },
    { text: '随堂测验：1. 抛两枚硬币都为正面的概率是多少？答案：1/4。', basis: 'practice_exercise', citations: ['ev2'] },
  ]
  const content = teaching.map(row => row.text).join('\n\n')
  const events = [event('result', { metadata: { course_citations: { answer_segments: teaching } } })]
  state.locale = 'zh'
  const ui = render(<AssistantResponse content={content} events={events} />)

  expect((await within(ui.container).findByText('模型演算（基于讲义展开，非原文）')).tagName).toBe('STRONG')
  expect((await within(ui.container).findByText('补充练习（模型自拟）')).tagName).toBe('STRONG')
  expect(ui.container.textContent).toContain('2/4 = 1/2')
  expect(ui.container.textContent).toContain('答案：1/4')
  const exported = answerMarkdown(content, events, {
    source: '原文摘录', model: '模型讲解',
    derivation: '模型演算（基于讲义展开，非原文）', practice: '补充练习（模型自拟）',
  })
  expect(exported).toContain('**模型演算（基于讲义展开，非原文）**')
  expect(exported).toContain('**补充练习（模型自拟）**')
})

it('marks a partially withheld answer as partial and announces the withheld content', () => {
  const record = {
    course_id: 'course:physics',
    citations: [{ point_id: 'ev1', material_id: 'cm_1', version: 'v1', title: 'Friction', page: 1 }],
    answer_segments: rows,
    ok: false,
    partial: true,
    withheld: 1,
    withheld_reasons: ['uncited_claim'],
    notice: 'withheld_content',
    gap: '',
  }
  const events = [event('result', { metadata: { course_citations: record } })]
  expect(settledCourseEvidence(events)?.basis).toBe('partial')
  expect(collectCourseGrounding(events)).toMatchObject({ withheld: 1, notice: 'withheld_content' })
  const ui = render(<AssistantResponse content={body} events={events} />)
  expect(ui.container.textContent).not.toContain('课内有据')
})

it('keeps evidence labels attached when media timestamps become links', async () => {
  state.material = { unit: 'segment', material_id: 'media-material', revision: 1, unit_count: 1 }
  const mediaRows: AnswerSegment[] = [
    { text: 'Friction slows motion [01:12].', basis: 'verbatim', citations: ['ev1'] },
  ]
  const mediaEvents = [event('result', { metadata: { course_citations: { answer_segments: mediaRows } } })]
  const ui = render(<AssistantResponse content={mediaRows[0].text} events={mediaEvents} />)

  expect((await within(ui.container).findByText(labels.source)).tagName).toBe('STRONG')
  const timestamp = await within(ui.container).findByRole('link', { name: '01:12' })
  expect(timestamp).toHaveAttribute('href', '#dt-media-time-72')
})

it('shows each kind of evidence next to the corresponding course and library paragraph', async () => {
  state.messages = [{ role: 'assistant', id: 1, content: body, events: desk }]
  const courseUI = render(<AssistantResponse content={body} events={course} />)
  const libraryUI = render(<LibraryConversation library={library} session="session" workspace="" deviceKey="demo"
    selected={[]} refreshing={false} openCitation={() => {}} onSave={() => {}} />)
  await screen.findAllByText(rows[1].text)
  for (const root of [courseUI.container, libraryUI.container]) {
    const ui = within(root)
    const source = await ui.findByText(labels.source)
    const first = ui.getByText(rows[0].text)
    const model = ui.getByText(labels.model)
    const last = ui.getByText(rows[1].text)
    for (const [before, after] of [[source, first], [first, model], [model, last]]) {
      expect(before.compareDocumentPosition(after) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    }
  }
})

it('keeps document-scoped Markdown references in one rendered document', async () => {
  const referenced = `${rows[0].text}\n\n${rows[1].text} [ref]\n\n[ref]: https://example.test/source`
  const layout = answerEvidenceLayout(referenced, rows, labels)
  expect(layout.kind).toBe('summary')

  const ui = render(<AssistantResponse content={referenced} events={course} />)
  expect((await within(ui.container).findByRole('link', { name: 'ref' }))).toHaveAttribute('href', 'https://example.test/source')
  // The document renders once; its evidence list is not duplicated as raw code.
  expect(within(ui.container).queryByText(labels.source)).toBeNull()
  expect(ui.container.querySelectorAll('code')).toHaveLength(0)
  expect(ui.container.textContent).not.toContain('**')

  // Export still uses the inline labels because one Markdown document keeps
  // its reference definitions intact there.
  expect(labelAnswerSegments(referenced, rows, labels)).toContain('**' + labels.source + '**\n\n' + rows[0].text)
})

it('prefers settlement over provisional segments, preserves older checks and confines library streams to their library', () => {
  const preview = event('content', { course_grounding: 'verified', answer_segments: rows })
  expect(courseAnswerSegments([preview])).toEqual(rows)
  expect(courseAnswerSegments([preview, event('result', { course_citations: { answer_segments: [] } })])).toEqual([])
  expect(courseAnswerSegments([event('result', { course_citations: { checks: rows.map(row => ({
    kind: 'grounded', text: row.text, reason: row.basis === 'verbatim' ? '' : row.basis, citations: row.citations,
  })) } })])).toEqual(rows)
  const deskPreview = event('content', { library_id: library, answer_segments: rows }, 'study_library')
  expect(libraryAnswer([deskPreview], library).segments).toEqual(rows)
  expect(libraryAnswer([deskPreview], 'other').segments).toEqual([])
  expect(libraryAnswer([deskPreview, event('result', { library_id: library, status: 'unverified_answer', answer_segments: [] })], library).segments).toEqual([])
})

it('P2/P9 retain Markdown structure and provenance when a rich block contains both kinds of claim', () => {
  const word = fc.stringMatching(/^[a-z][a-z0-9]{1,12}$/)
  fc.assert(fc.property(word, word, fc.constantFrom('list','table','code'), (first, last, layout) => {
    const a = 'Original ' + first, b = 'Inference ' + last
    const content = layout === 'list' ? '- ' + a + '\n- ' + b : layout === 'table'
      ? '| Claim |\n| --- |\n| ' + a + ' |\n| ' + b + ' |' : '```text\n' + a + '\n' + b + '\n```'
    const segments = [{ ...rows[0], text: a }, { ...rows[1], text: b }]
    const shown = labelAnswerSegments(content, segments, labels)
    expect(shown.startsWith(content + '\n\n')).toBe(true)
    expect(shown).toContain('**' + labels.model + '**')
    expect(shown).toContain('**' + labels.source + '**')
    const note = noteMarkdown({ id: 'n', title: 'Notes', output: content, citations: [], metadata: { answer_segments: segments } })
    expect(note).toBe('# Notes\n\n' + shown)
    const exported = answerMarkdown(content, [event('result', { course_citations: { answer_segments: segments } })])
    expect(exported).toBe(shown)
    const record = { body: content, answer_segments: segments }
    const footer = studyExportMarkdown(exported, record).trimEnd().split('\n').at(-1)!
    expect(JSON.parse(footer.slice('<!-- learner-studio-export-v1 '.length, -4))).toEqual(record)
  }))
})

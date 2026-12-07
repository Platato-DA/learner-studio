import { beforeEach, expect, it, vi } from 'vitest'
import fc from 'fast-check'
import { canonicalSessionScope, composerScope, courseScope, studioStateScope } from '@/lib/studio-conversation'
import { questionDraftHref, questionDraftSlot } from '@/lib/learner-composer'
import { saveWorkspaceDraft, type WorkspaceDraft } from '@/lib/workspace-drafts'
import { learnerTaskChatHref } from '@/lib/learner-studio'
import type { TaskCard } from '@/lib/task-board-api'
import { courseHasInterpretations, notebookCourseCitations } from '@/lib/course-citations'
import { answerMarkdown, studyExportMarkdown } from '@/lib/chat-export'
import { citationMarkdown, noteMarkdown, outputMarkdown } from '@/features/study-desk/output-markdown'
import { outputFailure } from '@/features/study-desk/output-feedback'
import type { MapNode } from '@/features/study-desk/output-api'
import { studyOutcome } from '@/lib/chat-outcome'

vi.mock('@/lib/workspace-drafts', () => ({ saveWorkspaceDraft: vi.fn() }))
beforeEach(() => vi.clearAllMocks())

const text = fc.array(fc.constantFrom('A', ' ', '\n', '!', '#', '中', 'é', '🌿', '<', '[', ']', '-->', '<!--', '---', '\r', '\u0000'), { minLength: 1, maxLength: 48 }).map(chars => chars.join(''))
const id = fc.uuid()

it('P7 restores only the explicit user question after any sequence of course handoffs, refreshes, and revisits', async () => {
  await fc.assert(fc.asyncProperty(id, fc.array(fc.record({ question: text, taskText: text, course: id }), { minLength: 2, maxLength: 12 }), async (workspace, steps) => {
    const drafts = new Map<string, WorkspaceDraft>()
    vi.mocked(saveWorkspaceDraft).mockImplementation(async (draft, scope, slot, options) => {
      expect(scope).toBe(workspace)
      options?.assertCurrent?.()
      expect(drafts.has(slot!)).toBe(false)
      drafts.set(slot!, draft)
    })
    const previous: { slot: string; question: string }[] = []
    for (const step of steps) {
      const href = learnerTaskChatHref({ id: 'active', workspace_id: workspace, course_id: step.course, title: step.taskText, note: step.taskText, artifact: step.taskText } as TaskCard)
      const target = new URL(await questionDraftHref(href, step.question, workspace, () => {}), location.origin)
      expect([...target.searchParams.keys()].sort()).toEqual(['capability', 'course', 'draft', 'dt_workspace', 'task'])
      const slot = questionDraftSlot(target.searchParams.get('draft'))!
      expect(slot).toBeTruthy()
      previous.push({ slot, question: step.question })
      for (const old of previous) expect(drafts.get(old.slot)).toEqual({ text: old.question, attachments: [] })
    }
  }), { numRuns: 60 })
})

it('P7 shows the course in the URL until that exact session is selected, then uses its persisted binding', () => {
  fc.assert(fc.property(id, id, id, fc.array(fc.record({ received: fc.boolean(), currentCourse: fc.oneof(id, fc.constant('')), agenda: fc.boolean() }), { minLength: 1 }), (course, oldSession, newSession, transitions) => {
    fc.pre(oldSession !== newSession)
    for (const step of transitions) {
      const scope = composerScope({ requested: courseScope(course), task: false, route: newSession, selected: step.received ? newSession : oldSession,
        course: step.currentCourse, agenda: step.agenda })
      expect(scope).toBe(step.received ? studioStateScope(step.currentCourse, step.agenda) : courseScope(course))
    }
  }))
})

it('P8 preserves note text, answer anchors and every generated question or branch in Markdown', () => {
  const source = fc.record({ id, material_id: id, version: id, point_id: id, title: text, quote: text, locator: fc.record({ kind: fc.constant('page'), page: fc.integer({ min: 1, max: 5000 }) }) })
  fc.assert(fc.property(text, text, fc.array(source, { minLength: 1, maxLength: 8 }), (title, body, raw) => {
    const citations = raw.map(c => ({ ...c, kind: 'material' }))
    const note = noteMarkdown({ id: 'note', title, output: body, citations })
    expect(note).toBe([`# ${title}`, body, ...citations.map(citationMarkdown)].join('\n\n'))
    const rows = citations.map(c => ({ item_id: c.id, kind: 'free' as const, prompt: title, answer: body, explanation: c.quote, citation: c }))
    const quiz = outputMarkdown({ kind: 'quiz', quiz: { id: 'quiz', status: 'ready', items: rows }, attempts: [] })
    expect(quiz).toContain(body)
    const tree: MapNode = { title, children: citations.map(c => ({ title: c.title, question: body, citation: c })) }
    const map = outputMarkdown({ kind: 'mindmap', map: { id: 'map', status: 'ready', tree } })
    const events = [{ type: 'result', metadata: { course_citations: { course_id: 'course', checks: [{ reason: 'model_interpretation' }], citations: raw.map(c => ({ ...c, page: c.locator.page, page_kind: 'page' })) } } }]
    const course = answerMarkdown(body, events)
    expect(courseHasInterpretations(events)).toBe(true)
    expect(courseHasInterpretations([{ type: 'content', metadata: events[0].metadata }])).toBe(false)
    for (const [markdown, record] of [
      [note, { kind: 'note', body, title, citations }], [quiz, { kind: 'quiz', items: rows }],
      [map, { kind: 'mindmap', tree }], [course, { kind: 'answer', body, citations: notebookCourseCitations(events) }],
    ] as const) {
      const file = studyExportMarkdown(markdown, record)
      const footer = file.trimEnd().split('\n').at(-1)!
      expect(file.startsWith(markdown)).toBe(true)
      expect(JSON.parse(footer.slice('<!-- learner-studio-export-v1 '.length, -4))).toEqual(record)
    }
    for (const c of citations) {
      for (const document of [note, quiz, map]) for (const field of [c.material_id, c.point_id, c.version, c.quote, `p. ${c.locator.page}`]) expect(document).toContain(field)
      expect(course).toContain(c.material_id); expect(course).toContain(c.version); expect(course).toContain(c.quote)
    }
  }))
})

it('P2/P8 preserve refusal and recovery reasons through live and nested replay envelopes', () => {
  const outcome = fc.constantFrom('no_evidence', 'material_unreadable', 'unverified_answer', 'model_error', 'needs_scope')
  fc.assert(fc.property(outcome, fc.boolean(), fc.array(text, { maxLength: 12 }), (kind, nested, fragments) => {
    const metadata = { outcome_kind: kind, completed: false }
    const events = [...fragments.map(line => ({ type: 'content', metadata: { line } })), { type: 'result', metadata: nested ? { metadata } : metadata }]
    expect(studyOutcome(events)).toBe(kind)
    if (kind !== 'needs_scope') expect(outputFailure(kind, zh => zh)).not.toBe(outputFailure(undefined, zh => zh))
  }))
})

it('canonically fills an absent session scope once, preserving unrelated query and history state', () => {
  const id = fc.stringMatching(/^[a-z0-9]{1,12}$/)
  fc.assert(fc.property(id, id, fc.string({ maxLength: 35 }), fc.boolean(), fc.boolean(), (session, course, note, embedded, ordinary) => {
    const url = new URL(embedded ? 'https://unit.test/studio' : 'https://unit.test/chat/' + session)
    if (embedded) url.searchParams.set('conversation', session)
    url.searchParams.set('return', note)
    url.searchParams.set('dt_workspace', course)
    url.hash = 'note'
    const scope = ordinary ? 'general' : courseScope(course)
    const repaired = canonicalSessionScope(String(url), session, scope)
    expect(repaired).not.toBeNull()
    const result = new URL(repaired!, url)
    expect(result.searchParams.get('scope')).toBe(scope)
    expect(result.searchParams.get('return')).toBe(note)
    expect(result.searchParams.get('dt_workspace')).toBe(course)
    expect(result.hash).toBe('#note')
    expect(canonicalSessionScope(result.href, session, scope)).toBeNull()
    expect(canonicalSessionScope(url.href, session + '-else', scope)).toBeNull()
  }), { numRuns: 80 })
})

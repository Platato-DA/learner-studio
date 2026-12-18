import { createRef, type ComponentProps } from 'react'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MessageSquare } from 'lucide-react'
import fc from 'fast-check'
import { expect, it, vi } from 'vitest'
import ChatComposer from '@/components/chat/home/ChatComposer'
import StudyPageWorkspace from '@/features/learner-studio/StudyPageWorkspace'
import { updateRecoveryPrincipal } from '@/lib/recovery-principal'
import { studySections, type StudyPage, type StudySection } from '@/lib/studio-study-api'

const api = vi.hoisted(() => ({
  create: vi.fn(), generate: vi.fn(), cancel: vi.fn(), replace: vi.fn(),
  query: new URLSearchParams('course=course-a&doubt=doubt-1&dt_workspace=study'),
}))
vi.mock("@/lib/studio-setup-api", async original => ({
  ...await original<typeof import("@/lib/studio-setup-api")>(),
  getModelSetup: async () => ({ status: "verified" }),
}));
vi.mock('next/navigation', () => ({ useSearchParams: () => api.query, useRouter: () => ({ replace: api.replace }) }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (text: string) => text, i18n: { language: 'en' } }) }))
vi.mock('@/lib/workspace-drafts', () => ({ readWorkspaceDraft: async () => null, saveWorkspaceDraft: async () => {} }))
vi.mock('@/lib/studio-study-api', async load => ({ ...(await load<typeof import('@/lib/studio-study-api')>()),
  createStudyPage: api.create, generateStudyPageSection: api.generate, cancelStudyPageSection: api.cancel }))

function streamingComposer(overrides: Partial<ComponentProps<typeof ChatComposer>> = {}) {
  const onSend = vi.fn();
  const onRequestConfigConfirm = vi.fn();
  const noop = () => undefined;
  const props: ComponentProps<typeof ChatComposer> = {
    composerRef: createRef(), capMenuRef: createRef(), capBtnRef: createRef(),
    spaceMenuRef: createRef(), spaceBtnRef: createRef(), dragCounter: { current: 0 },
    dragging: false, capMenuOpen: false, spaceMenuOpen: false, hasMessages: true,
    attachments: [], attachmentError: null,
    activeCap: { value: "", label: "Chat", description: "Chat", icon: MessageSquare,
      allowedTools: [] },
    knowledgeBases: [], llmOptions: [], activeLLMDefault: null, llmSelection: null,
    llmOptionsLoading: false, llmOptionsError: false,
    selectedNotebookRecords: [], selectedBookReferences: [], selectedHistorySessions: [],
    selectedAgentSessions: [], selectedQuestionEntries: [], notebookReferenceGroups: [],
    selectedPersona: null, selectedMemoryFiles: [], selectedKnowledgeBases: [],
    isStreaming: true, isVisualizeMode: false, capabilityNeedsConfig: false,
    capabilityConfigConfirmed: false, onRequestConfigConfirm, capabilities: [],
    onSetCapMenuOpen: noop, onSetSpaceMenuOpen: noop, onToggleKB: noop,
    onSelectLLM: noop, onSelectNotebookPicker: noop, onSelectBookPicker: noop,
    onSelectHistoryPicker: noop, onSelectAgentsPicker: noop, onSelectQuestionBankPicker: noop,
    onSelectPersonaPicker: noop, onSelectMemoryPicker: noop, onClearPersona: noop,
    onToggleMemoryFile: noop, onSend, onRemoveAttachment: noop, onRemoveHistory: noop,
    onRemoveAgent: noop, onRemoveBookReference: noop, onRemoveNotebook: noop,
    onRemoveQuestion: noop, onDragEnter: noop, onDragLeave: noop, onDragOver: noop,
    onDrop: noop, onPaste: noop, onAddFiles: noop, onSelectCapability: noop,
    onCancelStreaming: noop,
    ...overrides,
  };
  render(<ChatComposer {...props} />)
  return { input: screen.getByRole('textbox'), onSend }
}

it('P1-09 ordinary streaming Enter preserves the generated draft and exposes a status, while Shift+Enter stays available', async () => {
  const question = fc.array(fc.constantFrom('a', '你', 'é', '1', ' '), { minLength: 1, maxLength: 25 }).map(parts => 'Q' + parts.join(''))
  await fc.assert(fc.asyncProperty(question, fc.array(fc.boolean(), { minLength: 1, maxLength: 5 }), async (text, shiftKeys) => {
    try {
      const { input, onSend } = streamingComposer()
      await act(async () => {})
      fireEvent.change(input, { target: { value: text } })
      let attemptedSend = false
      for (const shiftKey of shiftKeys) {
        fireEvent.keyDown(input, { key: 'Enter', shiftKey })
        attemptedSend ||= !shiftKey
        expect(input).toHaveValue(text)
        expect(onSend).not.toHaveBeenCalled()
        expect(Boolean(screen.queryByText('Still replying. Wait a moment, or stop the current answer first.'))).toBe(attemptedSend)
      }
    } finally { cleanup() }
  }), { numRuns: 17 })
})

function pendingLesson(): StudyPage {
  const pending = () => ({ status: 'pending' as const, attempt: 0 })
  return {
    id: 'lesson-1', session_id: 's', course_id: 'course-a', revision: 1, title: 'A lesson',
    source: { kind: 'doubt', doubt_id: 'doubt-1' }, knowledge_basis: 'grounded', estimated_model_calls: 4,
    blocks: { explanation: pending(), sources: pending(), example: pending(), self_test: pending(), recall: pending() },
  }
}

it('P1-18 admits one study page and one section at a time across rapid clicks and arbitrary queued cancellations', async () => {
  await fc.assert(fc.asyncProperty(fc.integer({ min: 1, max: 6 }), fc.uniqueArray(fc.integer({ min: 1, max: 4 }), { maxLength: 4 }),
    async (clicks, cancelled) => {
      const lesson = pendingLesson()
      api.create.mockClear().mockResolvedValue(lesson)
      api.cancel.mockClear()
      const calls: StudySection[] = []
      const releases: Array<() => void> = []
      let active = 0
      api.generate.mockReset().mockImplementation(async (_id: string, section: StudySection) => {
        calls.push(section)
        active += 1
        expect(active).toBe(1)
        await new Promise<void>(resolve => releases.push(resolve))
        active -= 1
        return lesson
      })
      updateRecoveryPrincipal({ enabled: false, authenticated: false })
      try {
        const view = render(<StudyPageWorkspace />)
        const start = screen.getByRole('button', { name: 'Generate study page' })
        for (let index = 0; index < clicks; index++) fireEvent.click(start)
        await act(async () => {})
        expect(api.create).toHaveBeenCalledTimes(1)
        const articles = view.container.querySelectorAll('article')
        for (const index of cancelled) {
          fireEvent.click(within(articles[index]).getByRole('button', { name: 'Cancel' }))
          expect(articles[index]).toHaveTextContent('Generation cancelled.')
        }
        const accepted = studySections.filter((_section, index) => !cancelled.includes(index))
        for (let index = 0; index < accepted.length; index++) {
          expect(calls).toEqual(accepted.slice(0, index + 1))
          expect(active).toBe(1)
          await act(async () => { releases[index]() })
        }
        expect(calls).toEqual(accepted)
        expect(active).toBe(0)
        expect(api.cancel).not.toHaveBeenCalled()
      } finally { cleanup() }
    }), { numRuns: 18 })
})

it('reflows the empty desktop composer after a height-only resize and still grows for a multiline draft', async () => {
  const previousHeight = window.innerHeight
  const resize = (height: number) => {
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: height })
    window.dispatchEvent(new Event('resize'))
  }
  try {
    resize(800)
    const { input } = streamingComposer({ hasMessages: false, isStreaming: false })
    await act(async () => {})
    expect(input.style.height).toBe('64px')
    act(() => resize(450))
    expect(input.style.height).toBe('36px')
    Object.defineProperty(input, 'scrollHeight', { configurable: true, value: 90 })
    fireEvent.change(input, { target: { value: 'First line\nSecond line\nThird line' } })
    expect(input.style.height).toBe('90px')
  } finally {
    cleanup()
    resize(previousHeight)
  }
})

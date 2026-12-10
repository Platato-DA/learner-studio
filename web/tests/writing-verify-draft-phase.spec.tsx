import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ComponentProps } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { VerifyDraftPhase } from '@/features/writing-workbench/phases/VerifyDraftPhase'
import type {
  SchemaFootnoteEntry,
  SchemaVerificationChecklistItem,
  SchemaWritingProject,
} from '@/features/writing-workbench/types'

type Controller = ComponentProps<typeof VerifyDraftPhase>['controller']

const fixture = vi.hoisted(() => ({
  autoVerifyWritingChecklist: vi.fn(),
  updateWritingChecklistItem: vi.fn(),
  generateWritingSectionDrafts: vi.fn(),
  updateWritingSectionDraft: vi.fn(),
  lockWritingGate2: vi.fn(),
  unlockWritingGate2: vi.fn(),
}))

vi.mock('@/features/writing-workbench/api', () => ({
  autoVerifyWritingChecklist: fixture.autoVerifyWritingChecklist,
  updateWritingChecklistItem: fixture.updateWritingChecklistItem,
  generateWritingSectionDrafts: fixture.generateWritingSectionDrafts,
  updateWritingSectionDraft: fixture.updateWritingSectionDraft,
  lockWritingGate2: fixture.lockWritingGate2,
  unlockWritingGate2: fixture.unlockWritingGate2,
}))

const copy: Record<string, string> = {
  'ww.verifyDraft.state.needs_human_check': 'Needs human check',
  'ww.verifyDraft.state.verified_primary': 'Verified primary',
  'ww.verifyDraft.state.secondary_cited': 'Transparent secondary cited',
  'ww.verifyDraft.stateDescription.needs_human_check': 'Not verified yet. Web candidates, when present, are leads only.',
  'ww.verifyDraft.stateDescription.verified_primary': 'Backed by primary evidence.',
  'ww.verifyDraft.stateDescription.secondary_cited': 'Explicit secondary citation.',
  'ww.verifyDraft.filter.all': 'All · {{count}}',
  'ww.verifyDraft.allowWebCandidates': 'Include web-search candidates',
  'ww.verifyDraft.autoVerify': 'Auto-verify local evidence',
  'ww.verifyDraft.autoResult': 'Auto-verification returned {{count}} item(s).',
  'ww.verifyDraft.webCandidateNotVerified': 'Candidate only — not verified evidence.',
  'ww.verifyDraft.webCandidatesTitle': 'Web-search candidates for human checking',
  'ww.verifyDraft.targetState': 'Target state',
  'ww.verifyDraft.locator': 'Locator',
  'ww.verifyDraft.field.locator': 'Locator',
  'ww.verifyDraft.verifiedExcerpt': 'Verified excerpt',
  'ww.verifyDraft.field.statuteVersion': 'Statute version',
  'ww.verifyDraft.field.verbatimExcerpt': 'Verbatim excerpt',
  'ww.verifyDraft.field.originalPageNumbers': 'Original page numbers',
  'ww.verifyDraft.saveItem': 'Save verification item',
  'ww.verifyDraft.secondarySourceNote': 'Secondary source note',
  'ww.verifyDraft.secondaryConfirm': 'I confirm this is transparent secondary citation, not primary-source verification.',
  'ww.verifyDraft.markdown': 'Section markdown',
  'ww.verifyDraft.saveSection': 'Save section draft',
  'ww.verifyDraft.generateAll': 'Generate/rewrite all sections',
  'ww.verifyDraft.generateSelected': 'Generate/rewrite selected ({{count}})',
  'ww.verifyDraft.generateBlockedAll': 'Rewrite all is disabled because unsaved edits would be replaced in: {{sections}}.',
  'ww.verifyDraft.footnotes.orderDetail': 'In “{{section}}”, anchor order is {{label}}, but the footnote list order is {{detail}}. Reorder anchors or footnotes.',
  'ww.verifyDraft.gate.confirmLock': 'I confirm the verification evidence, drafts, and footnotes are ready to lock as the Gate 2 snapshot.',
  'ww.verifyDraft.gate.lock': 'Lock Gate 2',
  'ww.verifyDraft.gate.snapshotNote': 'Locking writes the confirmed draft snapshot into this task version history automatically.',
  'ww.verifyDraft.checklistItemReference': '核验清单「{{item}}」',
  'ww.verifyDraft.checklistItemFieldReference': '核验清单「{{item}}」· {{detail}}',
  'ww.checklistElements.current_statute_version': '现行法规版本',
}

function translate(key: string, values?: Record<string, unknown>): string {
  const template = copy[key] ?? key
  return Object.entries(values ?? {}).reduce(
    (text, [name, value]) => text.replaceAll(`{{${name}}}`, String(value)),
    template,
  )
}

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: translate,
    i18n: { language: 'en', resolvedLanguage: 'en' },
  }),
}))

const UPDATED_AT = '2026-12-06T12:00:00+00:00'

function checklistItem(overrides: Partial<SchemaVerificationChecklistItem> = {}): SchemaVerificationChecklistItem {
  return {
    id: 'item-1',
    owning_section_id: 's1',
    source_type: 'statute',
    element: 'Statute claim',
    state: 'needs_human_check',
    oral_defense_notes: '',
    source_ids: [],
    candidate_excerpt: 'Candidate excerpt',
    web_candidates: [],
    ...overrides,
  }
}

function footnote(overrides: Partial<SchemaFootnoteEntry> = {}): SchemaFootnoteEntry {
  return {
    id: 'f1',
    number: 1,
    text: 'Manual note',
    checklist_item_id: null,
    citation_kind: 'primary',
    ...overrides,
  }
}

function project(overrides: Partial<SchemaWritingProject> = {}): SchemaWritingProject {
  return {
    schema_version: 1,
    task_id: 'task-1',
    workspace_id: 'workspace-1',
    library_id: 'course:law',
    phase: 'phase_34_verify_draft',
    discipline_preset: 'law_case_analysis',
    target_pages: 4,
    assignment_prompt: 'Write a case analysis.',
    selected_sources: [],
    samples: [],
    digest: null,
    brainstorm_cards: [],
    budget: {
      target_pages: 4,
      per_page_capacity_min: 100,
      per_page_capacity_max: 200,
      tail_page_safety_margin_ratio_min: 0.1,
      tail_page_safety_margin_ratio_max: 0.2,
      total_min_chars: 100,
      total_max_chars: 200,
      sections: [
        { id: 's1', kind: 'body', title: 'Argument', min_chars: 10, max_chars: 1000 },
      ],
      manual_adjustments: [],
      estimated_min_pages: 1,
      estimated_max_pages: 1,
      cross_page_warnings: [],
    },
    checklist: [checklistItem()],
    section_drafts: [],
    footnotes: [],
    polish_run: null,
    docx_export: null,
    layout_measurement: null,
    revision_proposals: [],
    revision_history: [],
    created_at: '2026-12-06T10:00:00+00:00',
    updated_at: UPDATED_AT,
    gates: {
      gate1: { id: 'gate1', state: 'locked', locked_at: UPDATED_AT, downstream_state: 'current', missing_reasons: [] },
      gate2: { id: 'gate2', state: 'unlocked', downstream_state: 'current', missing_reasons: [] },
      gate3: { id: 'gate3', state: 'unlocked', downstream_state: 'current', missing_reasons: [] },
    },
    ...overrides,
  }
}

function createController(initialProject: SchemaWritingProject) {
  let current = initialProject
  const mutate = vi.fn(
    async (
      _key: string,
      action: (expectedUpdatedAt: string) => Promise<{ readonly project: SchemaWritingProject }>,
    ) => {
      const result = await action(current.updated_at ?? '')
      current = result.project
      return result
    },
  )
  const controller = {
    taskId: current.task_id,
    get project() {
      return current
    },
    loading: false,
    missing: false,
    error: null,
    conflict: false,
    busyKey: null,
    reload: vi.fn(async () => current),
    initialize: vi.fn(async () => true),
    run: vi.fn(async (_key: string, action: () => Promise<unknown>) => action()),
    mutate,
    clearError: vi.fn(),
  } as unknown as Controller
  return { controller, mutate }
}

describe('VerifyDraftPhase', () => {
  beforeEach(() => {
    Object.values(fixture).forEach(mock => mock.mockReset())
  })

  it('groups the transparent ledger by state, filters it, and labels web candidates as unverified leads', async () => {
    const initial = project({
      checklist: [
        checklistItem({
          id: 'needs-1',
          element: 'Needs checking',
          web_candidates: [{ id: 'w1', title: 'Candidate title', url: 'https://example.test/source', snippet: 'Candidate snippet' }],
        }),
        checklistItem({ id: 'primary-1', element: 'Primary verified claim', state: 'verified_primary' }),
        checklistItem({ id: 'secondary-1', element: 'Secondary cited claim', state: 'secondary_cited' }),
      ],
    })
    const { controller } = createController(initial)
    const user = userEvent.setup()
    render(<VerifyDraftPhase controller={controller} />)

    expect(screen.getByRole('heading', { name: /Needs human check/ })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: /Verified primary/ })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: /Transparent secondary cited/ })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Needs checking/ }))
    expect(screen.getByText('Candidate only — not verified evidence.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Candidate title' })).toHaveAttribute('href', 'https://example.test/source')

    await user.click(screen.getByRole('button', { name: /Verified primary · 1/ }))
    expect(screen.getByText('Primary verified claim')).toBeInTheDocument()
    expect(screen.queryByText('Needs checking')).not.toBeInTheDocument()
  })

  it('auto-verifies with web candidates off by default and reports exact coverage', async () => {
    const initial = project()
    const { controller } = createController(initial)
    const coverage = {
      complete: true,
      segment_limit: 20,
      segment_character_limit: 3000,
      total_segment_count: 4,
      included_segment_count: 4,
      omitted_segment_count: 0,
      truncated_segment_count: 0,
      items_excluded_by_segment_limit: 0,
      items_partially_covered_by_segment_limit: 0,
      items_without_source_segments: 0,
    }
    fixture.autoVerifyWritingChecklist.mockResolvedValue({
      project: initial,
      items: initial.checklist,
      coverage,
    })
    render(<VerifyDraftPhase controller={controller} />)

    await userEvent.setup().click(screen.getByRole('button', { name: 'Auto-verify local evidence' }))

    expect(fixture.autoVerifyWritingChecklist).toHaveBeenCalledWith(
      'task-1',
      { allow_web_search: false, item_ids: null },
      UPDATED_AT,
    )
    expect(await screen.findByText('Auto-verification returned 1 item(s).')).toBeInTheDocument()
  })

  it('saves a law statute item with exact primary-verification payload fields', async () => {
    const initial = project()
    const { controller } = createController(initial)
    fixture.updateWritingChecklistItem.mockResolvedValue({
      project: initial,
      item: initial.checklist?.[0],
    })
    const user = userEvent.setup()
    render(<VerifyDraftPhase controller={controller} />)

    await user.click(screen.getByRole('button', { name: /Statute claim/ }))
    await user.selectOptions(screen.getByLabelText('Target state'), 'verified_primary')
    await user.type(screen.getByLabelText('Locator'), 'Statute book, art. 5')
    await user.type(screen.getByLabelText('Verified excerpt'), 'Exact verified excerpt')
    await user.type(screen.getByLabelText('Statute version'), '2026 revised version')
    await user.type(screen.getByLabelText('Verbatim excerpt'), 'Verbatim statute text')
    await user.type(screen.getByLabelText('Original page numbers'), 'pp. 10-11')
    await user.click(screen.getByRole('button', { name: 'Save verification item' }))

    expect(fixture.updateWritingChecklistItem).toHaveBeenCalledWith(
      'task-1',
      'item-1',
      expect.objectContaining({
        target_state: 'verified_primary',
        locator: 'Statute book, art. 5',
        verified_excerpt: 'Exact verified excerpt',
        verification_method: 'human_primary',
        secondary_confirmed: false,
        primary_details: expect.objectContaining({
          statute_version: '2026 revised version',
          verbatim_excerpt: 'Verbatim statute text',
          original_page_numbers: 'pp. 10-11',
        }),
      }),
      UPDATED_AT,
    )
  })

  it('requires explicit transparent-secondary confirmation and omits primary evidence from the payload', async () => {
    const initial = project()
    const { controller } = createController(initial)
    fixture.updateWritingChecklistItem.mockResolvedValue({
      project: initial,
      item: initial.checklist?.[0],
    })
    const user = userEvent.setup()
    render(<VerifyDraftPhase controller={controller} />)

    await user.click(screen.getByRole('button', { name: /Statute claim/ }))
    await user.selectOptions(screen.getByLabelText('Target state'), 'secondary_cited')
    await user.type(screen.getByLabelText('Secondary source note'), 'Quoted through a secondary textbook, original not checked')

    const save = screen.getByRole('button', { name: 'Save verification item' })
    expect(save).toBeDisabled()
    await user.click(screen.getByLabelText(/I confirm this is transparent secondary citation/))
    expect(save).toBeEnabled()
    await user.click(save)

    expect(fixture.updateWritingChecklistItem).toHaveBeenCalledWith(
      'task-1',
      'item-1',
      {
        target_state: 'secondary_cited',
        secondary_source_note: 'Quoted through a secondary textbook, original not checked',
        secondary_confirmed: true,
      },
      UPDATED_AT,
    )
  })

  it('blocks generation while a section is dirty, reports footnote order precisely, and saves exact replacement footnotes', async () => {
    const draftProject = project({
      section_drafts: [{
        section_id: 's1',
        title: 'Argument',
        markdown: 'First [^2] then [^1].',
        char_count: 22,
        budget_min_chars: 10,
        budget_max_chars: 1000,
        budget_status: 'within',
        footnote_ids: ['f1', 'f2'],
        updated_at: UPDATED_AT,
      }],
      footnotes: [
        footnote(),
        footnote({ id: 'f2', number: 2, text: 'Second note' }),
      ],
    })
    const { controller } = createController(draftProject)
    fixture.updateWritingSectionDraft.mockResolvedValue({
      project: draftProject,
      draft: draftProject.section_drafts?.[0],
      footnote_report: {
        orphan_anchors: [],
        unused_footnotes: [],
        empty_footnotes: [],
        duplicate_footnotes: [],
        per_section_distribution: { s1: 2 },
        valid: true,
      },
    })
    const user = userEvent.setup()
    render(<VerifyDraftPhase controller={controller} />)

    expect(screen.getByText(/anchor order is \[\^2\] \[\^1\]/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Argument/ }))
    const editor = screen.getByLabelText('Section markdown')
    fireEvent.change(editor, { target: { value: 'First [^2] then [^1]. Local edit.' } })

    expect(screen.getByRole('button', { name: 'Generate/rewrite all sections' })).toBeDisabled()
    expect(screen.getByText(/unsaved edits would be replaced/)).toBeInTheDocument()
    expect(fixture.generateWritingSectionDrafts).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'Save section draft' }))
    expect(fixture.updateWritingSectionDraft).toHaveBeenCalledWith(
      'task-1',
      's1',
      {
        markdown: 'First [^2] then [^1]. Local edit.',
        footnotes: [
          { id: 'f1', number: 1, text: 'Manual note', checklist_item_id: null, citation_kind: 'primary' },
          { id: 'f2', number: 2, text: 'Second note', checklist_item_id: null, citation_kind: 'primary' },
        ],
      },
      UPDATED_AT,
    )
  })

  it('requires explicit confirmation before locking Gate 2 and uses the current project version', async () => {
    const initial = project()
    const { controller } = createController(initial)
    fixture.lockWritingGate2.mockResolvedValue({
      project: initial,
      gate: initial.gates?.gate2,
      locked: true,
      missing_reasons: [],
    })
    const user = userEvent.setup()
    render(<VerifyDraftPhase controller={controller} />)

    const lock = screen.getByRole('button', { name: 'Lock Gate 2' })
    expect(lock).toBeDisabled()
    await user.click(screen.getByLabelText(/I confirm the verification evidence/))
    expect(lock).toBeEnabled()
    await user.click(lock)

    expect(fixture.lockWritingGate2).toHaveBeenCalledWith(
      'task-1',
      { confirmed: true },
      UPDATED_AT,
    )
    expect(screen.getByText(/version history/)).toBeInTheDocument()
  })

  it('renders localized checklist labels instead of internal element or item id keys', () => {
    const initial = project({
      checklist: [checklistItem({
        id: 'check-current_statute_version',
        element: 'current_statute_version',
        state: 'verified_primary',
      })],
    })
    const { controller } = createController(initial)
    render(<VerifyDraftPhase controller={controller} />)

    expect(screen.getByText('现行法规版本')).toBeInTheDocument()
    expect(screen.getAllByText(/核验清单「现行法规版本」/).length).toBeGreaterThan(0)
    expect(screen.getAllByText('核验清单「现行法规版本」· Locator').length).toBeGreaterThan(0)
    expect(document.body.textContent).not.toContain('current_statute_version')
    expect(document.body.textContent).not.toContain('check-current_statute_version')
  })

})

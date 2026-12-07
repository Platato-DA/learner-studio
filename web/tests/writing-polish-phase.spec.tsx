import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ComponentProps } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { PolishPhase } from '@/features/writing-workbench/phases/PolishPhase'
import type { WritingWorkbenchError } from '@/features/writing-workbench/api'
import type {
  SchemaPolishedParagraph,
  SchemaStyleScanFinding,
  SchemaVoiceClarityPolishRun,
  SchemaWritingProject,
} from '@/features/writing-workbench/types'

type Controller = ComponentProps<typeof PolishPhase>['controller']

const fixture = vi.hoisted(() => ({
  scanWritingDraftStyle: vi.fn(),
  runWritingVoicePolish: vi.fn(),
  applyWritingPolishDecisions: vi.fn(),
}))

vi.mock('@/features/writing-workbench/api', () => ({
  scanWritingDraftStyle: fixture.scanWritingDraftStyle,
  runWritingVoicePolish: fixture.runWritingVoicePolish,
  applyWritingPolishDecisions: fixture.applyWritingPolishDecisions,
}))

const copy: Record<string, string> = {
  'ww.errors.staleProjectVersion': 'This writing project changed elsewhere. Reload before continuing.',
  'ww.missingReasons.generic': 'Missing required field: {{field}}',
  'ww.polish.title': 'Voice & Clarity Polish',
  'ww.polish.scan.action': 'Scan draft style',
  'ww.polish.scan.running': 'Scanning…',
  'ww.polish.scan.category.metaNarration': 'Meta-narration',
  'ww.polish.scan.category.symmetricCliche': 'Symmetric template',
  'ww.polish.scan.category.colloquialRedline': 'Colloquial redline',
  'ww.polish.scan.location': '{{section}} · paragraph {{index}}',
  'ww.polish.scan.excerpt': 'Matched excerpt',
  'ww.polish.run.action': 'Run polish',
  'ww.polish.run.rerun': 'Rerun polish',
  'ww.polish.classAMissing.title': 'No usable class-A handwritten sample',
  'ww.polish.classAMissing.body': 'You can continue; polishing will stay conservative.',
  'ww.polish.review.accept': 'Accept',
  'ww.polish.review.reject': 'Reject',
  'ww.polish.review.edit': 'Edit',
  'ww.polish.review.clear': 'Clear',
  'ww.polish.review.original': 'Original',
  'ww.polish.review.polished': 'Polished',
  'ww.polish.review.editLabel': 'Edited paragraph text',
  'ww.polish.review.paragraphTitle': '{{section}} · paragraph {{index}}',
  'ww.polish.review.status.pending': 'Pending review',
  'ww.polish.review.status.accept': 'Accepted',
  'ww.polish.review.status.reject': 'Rejected',
  'ww.polish.review.status.edit': 'Edited',
  'ww.polish.review.exactDiff': 'Exact backend unified diff',
  'ww.polish.review.noDiff': 'No text difference.',
  'ww.polish.apply.action_one': 'Apply {{count}} decision',
  'ww.polish.apply.action_other': 'Apply {{count}} decisions',
  'ww.polish.apply.running': 'Applying…',
  'ww.polish.apply.advance': 'Advance to layout after applying',
  'ww.polish.apply.validation.editRequired': 'An edit decision needs non-empty edited text.',
  'ww.polish.apply.validation.separator': 'Edited text must stay within one paragraph; remove blank-line paragraph separators.',
  'ww.polish.run.staleTitle': 'This polish run is stale.',
  'ww.polish.run.staleReason.classAChanged': 'Class-A handwritten samples changed. Run voice polish again before applying decisions.',
  'ww.polish.run.staleReason.gate2Unlocked': 'Gate 2 was unlocked. Run voice polish again before applying decisions.',
  'ww.polish.run.staleReason.generic': 'The draft, samples, or gates changed after this run. Run voice polish again before applying decisions.',
  'ww.polish.runChanged': 'The polish review changed. Unsubmitted local decisions were cleared rather than overwritten.',
}

function translate(key: string, values?: Record<string, unknown>): string {
  let template = copy[key] ?? key
  if (values && typeof values.count === 'number') {
    template = copy[`${key}_${values.count === 1 ? 'one' : 'other'}`] ?? template
  }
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

function paragraph(overrides: Partial<SchemaPolishedParagraph> = {}): SchemaPolishedParagraph {
  return {
    section_id: 's1',
    paragraph_index: 0,
    original_text: 'Original paragraph.',
    polished_text: 'Polished paragraph.',
    diff_text: '--- original\n+++ polished\n@@ -1 +1 @@\n-Original paragraph.\n+Polished paragraph.',
    decision: 'pending',
    drift_warnings: [],
    ...overrides,
  }
}

function polishRun(overrides: Partial<SchemaVoiceClarityPolishRun> = {}): SchemaVoiceClarityPolishRun {
  return {
    created_at: '2026-12-06T12:10:00+00:00',
    anchored_to_class_a: true,
    findings: [],
    paragraphs: [paragraph()],
    stale: false,
    ...overrides,
  }
}

function project(overrides: Partial<SchemaWritingProject> = {}): SchemaWritingProject {
  return {
    task_id: 'task-1',
    workspace_id: 'workspace-1',
    schema_version: 1,
    assignment_prompt: 'Write the assignment.',
    discipline_preset: 'general_academic',
    target_pages: 10,
    phase: 'phase_5_polish',
    created_at: '2026-12-06T10:00:00+00:00',
    updated_at: UPDATED_AT,
    gates: { gate2: { id: 'gate2', state: 'locked', downstream_state: 'current' } },
    samples: [],
    section_drafts: [
      {
        section_id: 's1',
        title: 'Argument',
        markdown: 'Original paragraph.',
        char_count: 19,
        budget_min_chars: 1,
        budget_max_chars: 1000,
        budget_status: 'within',
        footnote_ids: [],
        updated_at: UPDATED_AT,
      },
    ],
    polish_run: null,
    ...overrides,
  }
}

function createController(initialProject: SchemaWritingProject) {
  let current = initialProject
  const run = vi.fn(async (_key: string, action: () => Promise<unknown>) => action())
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
    run,
    mutate,
    clearError: vi.fn(),
  } as unknown as Controller
  return { controller, run, mutate }
}

function finding(overrides: Partial<SchemaStyleScanFinding> = {}): SchemaStyleScanFinding {
  return {
    section_id: 's1',
    paragraph_index: 0,
    category: 'meta_narration',
    pattern: '本文将',
    matched_text: '本文将讨论',
    suggestion: '删除或改写元叙述，直接陈述论点。',
    ...overrides,
  }
}

describe('PolishPhase', () => {
  beforeEach(() => {
    fixture.scanWritingDraftStyle.mockReset()
    fixture.runWritingVoicePolish.mockReset()
    fixture.applyWritingPolishDecisions.mockReset()
  })

  it('runs the zero-model scan through controller.run and groups excerpt evidence by backend category', async () => {
    const initial = project()
    const { controller, run } = createController(initial)
    fixture.scanWritingDraftStyle.mockResolvedValue({
      findings: [
        finding(),
        finding({
          category: 'symmetric_cliche',
          pattern: '一方面，另一方面',
          matched_text: '一方面，另一方面地看问题',
          suggestion: '拆掉对称套话，按论证关系直接展开。',
        }),
      ],
    })

    render(<PolishPhase controller={controller} />)
    await userEvent.setup().click(screen.getByRole('button', { name: 'Scan draft style' }))

    expect(run).toHaveBeenCalledWith('writing.phase5.scan', expect.any(Function))
    expect(fixture.scanWritingDraftStyle).toHaveBeenCalledWith('task-1')
    expect(await screen.findByText('Meta-narration')).toBeInTheDocument()
    expect(screen.getByText('Symmetric template')).toBeInTheDocument()
    expect(screen.getByText('本文将讨论')).toBeInTheDocument()
    expect(screen.getByText('一方面，另一方面地看问题')).toBeInTheDocument()
  })

  it('shows the class-A warning but still allows the polish mutation with exact version input', async () => {
    const initial = project()
    const { controller, mutate } = createController(initial)
    const nextProject = project({ polish_run: polishRun(), updated_at: '2026-12-06T12:20:00+00:00' })
    fixture.runWritingVoicePolish.mockResolvedValue({
      project: nextProject,
      polish_run: nextProject.polish_run,
    })

    render(<PolishPhase controller={controller} />)
    expect(screen.getByText('No usable class-A handwritten sample')).toBeInTheDocument()
    const action = screen.getByRole('button', { name: 'Run polish' })
    expect(action).toBeEnabled()
    await userEvent.setup().click(action)

    expect(mutate).toHaveBeenCalledWith('writing.phase5.polish', expect.any(Function))
    expect(fixture.runWritingVoicePolish).toHaveBeenCalledWith('task-1', {}, UPDATED_AT)
  })

  it('keeps an edit across rerender and applies the exact edit decision payload', async () => {
    const runWithWarning = polishRun({
      paragraphs: [
        paragraph({
          drift_warnings: [
            {
              category: 'fact_drift',
              message: 'A numeric fact changed during polishing.',
              expected: '2024',
              actual: '2025',
            },
          ],
        }),
      ],
    })
    const initial = project({ polish_run: runWithWarning })
    const { controller } = createController(initial)
    const nextProject = project({
      polish_run: polishRun({
        paragraphs: [paragraph({ decision: 'edit', edited_text: 'Edited paragraph' })],
      }),
      updated_at: '2026-12-06T12:30:00+00:00',
    })
    fixture.applyWritingPolishDecisions.mockResolvedValue({
      project: nextProject,
      polish_run: nextProject.polish_run,
    })
    const user = userEvent.setup()

    const view = render(<PolishPhase controller={controller} />)
    expect(screen.getByRole('button', { name: 'Apply 0 decisions' })).toBeDisabled()
    expect(screen.getByText('Exact backend unified diff')).toBeInTheDocument()
    expect(screen.getByText(/@@ -1 \+1 @@/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Accept' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Edit' }))
    const editor = await screen.findByLabelText('Edited paragraph text')
    await user.clear(editor)
    await user.type(editor, 'Edited paragraph')

    view.rerender(<PolishPhase controller={controller} />)
    expect(screen.getByLabelText('Edited paragraph text')).toHaveValue('Edited paragraph')

    await user.click(screen.getByRole('checkbox', { name: /Advance to layout/ }))
    await user.click(screen.getByRole('button', { name: 'Apply 1 decision' }))
    expect(fixture.applyWritingPolishDecisions).toHaveBeenCalledWith(
      'task-1',
      {
        decisions: [
          {
            section_id: 's1',
            paragraph_index: 0,
            decision: 'edit',
            edited_text: 'Edited paragraph',
          },
        ],
        advance_to_layout: true,
      },
      UPDATED_AT,
    )
  })

  it('renders localized controller errors and missing reasons instead of raw backend copy', () => {
    const { controller } = createController(project())
    controller.error = {
      status: 409,
      reason: 'stale_project_version',
      message: 'raw backend machine copy',
      missing_reasons: [
        { code: 'missing_section_drafts', field: 'section_drafts', message: 'raw missing reason' },
      ],
      details: { machine: 'copy' },
    } as unknown as WritingWorkbenchError

    render(<PolishPhase controller={controller} />)

    expect(screen.getByText('This writing project changed elsewhere. Reload before continuing.')).toBeInTheDocument()
    expect(screen.getByText('Missing required field: section_drafts')).toBeInTheDocument()
    expect(screen.queryByText('raw backend machine copy')).not.toBeInTheDocument()
    expect(screen.queryByText('raw missing reason')).not.toBeInTheDocument()
    expect(screen.queryByText('Server validation details')).not.toBeInTheDocument()
  })

  it('shows stale polish honestly and disables decision controls instead of overwriting', () => {
    const staleRun = polishRun({
      stale: true,
      stale_reason: 'Class-A handwritten samples changed; rerun Phase 5 voice polish.',
    })
    render(<PolishPhase controller={createController(project({ polish_run: staleRun })).controller} />)

    expect(screen.getByText('This polish run is stale.')).toBeInTheDocument()
    expect(
      screen.getByText('Class-A handwritten samples changed. Run voice polish again before applying decisions.'),
    ).toBeInTheDocument()
    expect(
      screen.queryByText('Class-A handwritten samples changed; rerun Phase 5 voice polish.'),
    ).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Reject' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Edit' })).toBeDisabled()
  })
})

import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type {
  SchemaLayoutMeasurementRecord,
  SchemaRevisionSnapshot,
  SchemaSectionDraft,
  SchemaWritingProject,
} from '@/contracts/generated/api'
import { LayoutRevisionPhase } from '@/features/writing-workbench/phases/LayoutRevisionPhase'
import type { WritingWorkbenchController } from '@/features/writing-workbench/state'

const fixture = vi.hoisted(() => {
  const copy: Record<string, string> = {
    'ww.layoutRevision.measurement.pagesValue': '{{actual}} actual / {{target}} target (delta {{delta}})',
    'ww.layoutRevision.measurement.tailRatioValue': '{{ratio}} actual; target {{min}}–{{max}}; {{status}}',
    'ww.layoutRevision.revision.form.occurrenceCount': '{{count}} exact matches in this paragraph.',
    'ww.layoutRevision.revision.form.paragraphOption': 'Paragraph {{index}} — {{excerpt}}',
    'ww.layoutRevision.revision.proposals.item': '{{section}} · paragraph {{index}}',
    'ww.layoutRevision.revision.proposals.meta': '{{when}} · {{excerpt}}',
    'ww.layoutRevision.revision.proposal.toleranceValue': '±{{tolerance}} chars; {{state}}',
    'ww.layoutRevision.history.item': '{{section}} · paragraph {{index}}',
    'ww.layoutRevision.history.confirmBody': 'Roll back the revision in {{section}}, paragraph {{index}}?',
    'ww.layoutRevision.gate3.unlockedAt': 'Unlocked at {{when}}',
    'ww.layoutRevision.preview.imageAlt': 'Page {{page}} layout preview',
    'ww.layoutRevision.preview.pageCount': '{{count}} pages',
    'ww.layoutRevision.preview.of': 'of {{total}}',
    'ww.layoutRevision.wordPdf.selected': 'Selected: {{name}} ({{size}} MiB)',
  }
  const t = (key: string, values?: Record<string, unknown>) =>
    Object.entries(values ?? {}).reduce(
      (text, [name, value]) => text.replaceAll(`{{${name}}}`, String(value)),
      copy[key] ?? key,
    )
  return {
    t,
    api: {
      applyWritingRevision: vi.fn(),
      buildWritingDocx: vi.fn(),
      lockWritingGate3: vi.fn(),
      measureWritingLayout: vi.fn(),
      measureWritingWordPdf: vi.fn(),
      proposeWritingRevision: vi.fn(),
      rollbackWritingRevision: vi.fn(),
      unlockWritingGate3: vi.fn(),
      writingArtifactUrl: vi.fn((taskId: string, kind: string) => `/artifacts/${taskId}.${kind}`),
      writingPreviewUrl: vi.fn((taskId: string, page: number) => `/previews/${taskId}/${page}.png`),
    },
  }
})

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: fixture.t,
    i18n: { language: 'en', resolvedLanguage: 'en' },
  }),
}))

vi.mock('@/features/writing-workbench/api', () => fixture.api)

const TASK_ID = 'task-1'
const UPDATED_AT = '2026-12-06T10:00:00+00:00'
const MAX_WORD_PDF_BYTES = 60 * 1024 * 1024

function section(markdown = 'alpha repeat beta repeat\n\nsecond paragraph'): SchemaSectionDraft {
  return {
    section_id: 'sec-1',
    title: 'Introduction',
    markdown,
    char_count: markdown.length,
    budget_min_chars: 10,
    budget_max_chars: 500,
    budget_status: 'within',
    footnote_ids: [],
    updated_at: UPDATED_AT,
  }
}

function measurement(overrides: Partial<SchemaLayoutMeasurementRecord> = {}): SchemaLayoutMeasurementRecord {
  return {
    actual_pages: 3,
    target_pages: 4,
    page_delta: -1,
    content_fingerprint: 'content-sha',
    font_substitution_warning: null,
    measured_at: UPDATED_AT,
    measured_pdf_sha256: 'measured-pdf-sha',
    mode: 'libreoffice_measured',
    stale: false,
    stale_reason: null,
    tail_page_margin_ratio: 0.15,
    tail_page_margin_status: 'within_target',
    target_font_matched: true,
    unavailable_reason: null,
    ...overrides,
  }
}

function project(overrides: Partial<SchemaWritingProject> = {}): SchemaWritingProject {
  const markdown = 'alpha repeat beta repeat\n\nsecond paragraph'
  return {
    assignment_prompt: '',
    created_at: UPDATED_AT,
    discipline_preset: 'general_academic',
    docx_export: {
      built_at: UPDATED_AT,
      content_fingerprint: 'content-sha',
      docx_sha256: 'docx-sha',
      polish_applied: true,
      stale: false,
      stale_reason: null,
    },
    gates: {
      gate2: { downstream_state: 'current', id: 'gate2', state: 'locked', locked_at: UPDATED_AT },
      gate3: { downstream_state: 'current', id: 'gate3', state: 'unlocked' },
    },
    layout: {
      chars_per_page_max: 1000,
      chars_per_page_min: 850,
      chinese_font_family: '宋体',
      fixed_line_spacing_pt: 20,
      font_size_pt: 12,
      page_height_mm: 297,
      page_width_mm: 210,
      tail_page_safety_margin_ratio_max: 0.2,
      tail_page_safety_margin_ratio_min: 0.1,
      western_font_family: 'Times New Roman',
    },
    layout_measurement: measurement(),
    phase: 'phase_65_revision',
    revision_history: [],
    revision_proposals: [],
    schema_version: 1,
    section_drafts: [section(markdown)],
    target_pages: 4,
    task_id: TASK_ID,
    updated_at: UPDATED_AT,
    workspace_id: 'workspace-1',
    ...overrides,
  } as SchemaWritingProject
}

function snapshot(afterMarkdown: string, overrides: Partial<SchemaRevisionSnapshot> = {}): SchemaRevisionSnapshot {
  return {
    after_markdown: afterMarkdown,
    after_markdown_sha256: 'after-sha',
    before_markdown: 'before',
    before_markdown_sha256: 'before-sha',
    created_at: UPDATED_AT,
    paragraph_index: 0,
    proposal_id: 'proposal-1',
    rolled_back_at: null,
    section_id: 'sec-1',
    snapshot_id: 'snapshot-1',
    ...overrides,
  }
}

function controllerFor(
  value: SchemaWritingProject,
  overrides: Partial<WritingWorkbenchController> = {},
): WritingWorkbenchController {
  const controller = {
    taskId: TASK_ID,
    project: value,
    loading: false,
    missing: false,
    error: null,
    conflict: false,
    busyKey: null,
    reload: vi.fn(async () => value),
    initialize: vi.fn(async () => true),
    run: vi.fn(async (_key: string, action: () => Promise<unknown>) => action()),
    mutate: vi.fn(async (_key: string, action: (expectedUpdatedAt: string) => Promise<unknown>) =>
      action(UPDATED_AT),
    ),
    clearError: vi.fn(),
  } as unknown as WritingWorkbenchController
  return { ...controller, ...overrides }
}

function renderPhase(value = project(), overrides: Partial<WritingWorkbenchController> = {}) {
  return render(<LayoutRevisionPhase controller={controllerFor(value, overrides)} />)
}

beforeEach(() => {
  fixture.api.applyWritingRevision.mockReset()
  fixture.api.buildWritingDocx.mockReset()
  fixture.api.lockWritingGate3.mockReset()
  fixture.api.measureWritingLayout.mockReset()
  fixture.api.measureWritingWordPdf.mockReset()
  fixture.api.proposeWritingRevision.mockReset()
  fixture.api.rollbackWritingRevision.mockReset()
  fixture.api.unlockWritingGate3.mockReset()
  fixture.api.writingArtifactUrl.mockClear()
  fixture.api.writingPreviewUrl.mockClear()
})

describe('LayoutRevisionPhase', () => {
  it('builds the DOCX with immediate measurement enabled by default', async () => {
    const user = userEvent.setup()
    const value = project()
    fixture.api.buildWritingDocx.mockResolvedValue({ project: value, docx_export: value.docx_export, measurement: null })
    renderPhase(value)

    await user.click(screen.getByRole('button', { name: 'ww.layoutRevision.export.rebuild' }))

    expect(fixture.api.buildWritingDocx).toHaveBeenCalledWith(
      TASK_ID,
      { measure_after_build: true },
      UPDATED_AT,
    )
  })

  it('rejects non-PDF and oversized files before upload and accepts exactly 60 MiB', async () => {
    const user = userEvent.setup()
    const value = project()
    fixture.api.measureWritingWordPdf.mockResolvedValue({ project: value, measurement: measurement() })
    renderPhase(value)
    const input = screen.getByLabelText('ww.layoutRevision.wordPdf.choose') as HTMLInputElement

    fireEvent.change(input, { target: { files: [new File(['docx'], 'word-export.docx')] } })
    expect(screen.getByRole('alert')).toHaveTextContent('ww.layoutRevision.wordPdf.errors.onlyPdf')
    expect(screen.getByRole('button', { name: 'ww.layoutRevision.wordPdf.upload' })).toBeDisabled()

    fireEvent.change(input, { target: { files: [new File([new Uint8Array(MAX_WORD_PDF_BYTES + 1)], 'too-big.pdf')] } })
    expect(screen.getByRole('alert')).toHaveTextContent('ww.layoutRevision.wordPdf.errors.tooLarge')
    expect(fixture.api.measureWritingWordPdf).not.toHaveBeenCalled()

    const boundary = new File([new Uint8Array(MAX_WORD_PDF_BYTES)], 'word-export.pdf', { type: 'application/pdf' })
    fireEvent.change(input, { target: { files: [boundary] } })
    expect(screen.queryByText('ww.layoutRevision.wordPdf.errors.tooLarge')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'ww.layoutRevision.wordPdf.upload' }))

    expect(fixture.api.measureWritingWordPdf).toHaveBeenCalledWith(TASK_ID, boundary, UPDATED_AT)
  })

  it('shows measured pagination honestly and clamps the preview page input', () => {
    renderPhase()

    expect(screen.getAllByText('ww.layoutRevision.measurement.mode.libreoffice').length).toBeGreaterThan(0)
    expect(screen.getByText('3 actual / 4 target (delta -1)')).toBeInTheDocument()
    expect(screen.getByText(/15\.0% actual; target 10\.0%–20\.0%/)).toBeInTheDocument()

    const input = screen.getByLabelText('ww.layoutRevision.preview.pageInputAria') as HTMLInputElement
    fireEvent.change(input, { target: { value: '99' } })
    expect(input.value).toBe('3')
    expect(screen.getByAltText('Page 3 layout preview')).toHaveAttribute('src', `/previews/${TASK_ID}/3.png`)
    expect(screen.getByRole('button', { name: 'ww.layoutRevision.preview.nextAria' })).toBeDisabled()
  })

  it('sends exact revision targets with zero-based occurrence and backend-default tolerance', async () => {
    const user = userEvent.setup()
    const value = project()
    fixture.api.proposeWritingRevision.mockResolvedValue({
      project: value,
      proposal: {
        proposal_id: 'proposal-1',
        section_id: 'sec-1',
        paragraph_index: 0,
        target_excerpt: 'repeat',
        occurrence_index: 1,
        instruction: 'Tighten this sentence',
        revised_text: 'shorter',
        original_chars: 6,
        revised_chars: 7,
        char_delta: 1,
        char_tolerance: 5,
        within_tolerance: true,
        footnote_drift: [],
        colloquial_warnings: [],
        source_content_fingerprint: 'content-sha',
        created_at: UPDATED_AT,
      },
    })
    renderPhase(value)

    await user.type(screen.getByLabelText('ww.layoutRevision.revision.form.excerpt'), 'repeat')
    expect(screen.getByText('2 exact matches in this paragraph.')).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('ww.layoutRevision.revision.form.occurrence'), '2')
    await user.type(screen.getByLabelText('ww.layoutRevision.revision.form.instruction'), 'Tighten this sentence')
    await user.click(screen.getByRole('button', { name: 'ww.layoutRevision.revision.form.generate' }))

    expect(fixture.api.proposeWritingRevision).toHaveBeenCalledWith(
      TASK_ID,
      expect.objectContaining({
        section_id: 'sec-1',
        paragraph_index: 0,
        target_excerpt: 'repeat',
        occurrence_index: 1,
        instruction: 'Tighten this sentence',
        char_tolerance: undefined,
      }),
      UPDATED_AT,
    )
  })

  it('rolls back an exact snapshot only after confirmation and passes the snapshot id in the path position', async () => {
    const user = userEvent.setup()
    const markdown = 'alpha repeat beta repeat\n\nsecond paragraph'
    const value = project({
      section_drafts: [section(markdown)],
      revision_history: [snapshot(markdown)],
    })
    fixture.api.rollbackWritingRevision.mockResolvedValue({
      project: value,
      snapshot: snapshot(markdown, { rolled_back_at: UPDATED_AT }),
    })
    renderPhase(value)

    await user.click(screen.getByRole('button', { name: 'ww.layoutRevision.history.rollback' }))
    expect(screen.getByRole('alertdialog')).toHaveTextContent('ww.layoutRevision.history.exactOnly')
    await user.click(screen.getByRole('button', { name: 'ww.layoutRevision.history.confirmAction' }))

    expect(fixture.api.rollbackWritingRevision).toHaveBeenCalledWith(TASK_ID, 'snapshot-1', {}, UPDATED_AT)
  })

  it('does not lock Gate 3 until the learner explicitly confirms signoff', async () => {
    const user = userEvent.setup()
    const value = project()
    fixture.api.lockWritingGate3.mockResolvedValue({
      project: value,
      gate: value.gates?.gate3,
      locked: true,
      missing_reasons: [],
    })
    renderPhase(value)

    const lockButton = screen.getByRole('button', { name: 'ww.layoutRevision.gate3.lock' })
    expect(lockButton).toBeDisabled()
    await user.click(screen.getByRole('checkbox', { name: /ww\.layoutRevision\.gate3\.confirm/ }))
    expect(lockButton).toBeEnabled()
    await user.click(lockButton)

    expect(fixture.api.lockWritingGate3).toHaveBeenCalledWith(TASK_ID, { confirmed: true }, UPDATED_AT)
  })

  it('maps unreadable PDF glyphs to the precise localized error', () => {
    const error = Object.assign(new Error('unreadable'), {
      status: 422,
      reason: 'pdf_glyphs_unreadable',
    })
    renderPhase(project(), { error: error as WritingWorkbenchController['error'] })

    expect(screen.getByRole('alert')).toHaveTextContent('ww.layoutRevision.errors.pdfGlyphsUnreadable')
  })

  it('maps Gate 3 missing reasons to localized actionable keys instead of raw machine codes', () => {
    const error = Object.assign(new Error('rejected'), {
      status: 409,
      reason: 'gate3_lock_rejected',
      missing_reasons: [
        { code: 'stale_docx_export', field: 'docx_export', message: 'raw server copy' },
        { code: 'confirmation_required', field: 'confirmed', message: 'raw server copy' },
      ],
    })
    renderPhase(project(), { error: error as WritingWorkbenchController['error'] })

    const alerts = screen.getAllByRole('alert')
    const gateAlert = alerts.find(alert => alert.textContent?.includes('ww.layoutRevision.gate3.missingTitle'))
    expect(gateAlert).toHaveTextContent('ww.layoutRevision.gate3.missing.staleDocxExport')
    expect(gateAlert).toHaveTextContent('ww.layoutRevision.gate3.missing.confirmationRequired')
    expect(gateAlert).not.toHaveTextContent('stale_docx_export')
    expect(gateAlert).not.toHaveTextContent('confirmation_required')
  })
})

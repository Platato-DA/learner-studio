import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { SchemaVerificationChecklistItem, SchemaWritingProject } from '@/contracts/generated/api'
import { DigestPhase } from '@/features/writing-workbench/phases/DigestPhase'
import { BlueprintPhase } from '@/features/writing-workbench/phases/BlueprintPhase'
import type { WritingWorkbenchController } from '@/features/writing-workbench/state'

const fixture = vi.hoisted(() => ({
  api: {
    lockWritingGate1: vi.fn(),
    runWritingDigest: vi.fn(),
    unlockWritingGate1: vi.fn(),
    runWritingBrainstorm: vi.fn(),
    saveWritingBrainstormDecisions: vi.fn(),
    patchWritingProjectConfig: vi.fn(),
    uploadWritingSample: vi.fn(),
    deleteWritingSample: vi.fn(),
  },
}))

vi.mock('@/features/writing-workbench/api', () => fixture.api)

const copy: Record<string, string> = {
  'ww.digest.samples.classATitle': 'A 类：本人手写旧作',
  'ww.digest.samples.classBTitle': 'B 类：格式范本',
  'ww.digest.samples.uploadLabel': '上传样本',
  'ww.digest.samples.rejectSize': '样本不能超过 10 MiB。',
  'ww.digest.run.action': '运行课程消化',
  'ww.digest.run.missingClassAHint': '未上传 A 类样本，可先消化课程，建议润色前补传。',
  'ww.gate1.lockAction': '锁定闸门 1',
  'ww.gate1.confirmLock': '我确认脑暴决策、字数预算与核对清单已经就绪。',
  'ww.gate1.unlocked': '未锁定',
  'ww.actions.cancel': '取消',
  'ww.checklistElements.original_journal_page_numbers': '原刊页码',
  'ww.checklistElements.standards': '标准版本与条款',
  'ww.checklistElements.data_checks': '数据表、单位与计算核验',
}

function translate(key: string, values?: Record<string, unknown>): string {
  return Object.entries(values ?? {}).reduce(
    (text, [name, value]) => text.replaceAll(`{{${name}}}`, String(value)),
    copy[key] ?? key,
  )
}

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: translate,
    i18n: { language: 'zh', resolvedLanguage: 'zh' },
  }),
}))

const UPDATED_AT = '2026-12-06T12:00:00+00:00'

function project(overrides: Partial<SchemaWritingProject> = {}): SchemaWritingProject {
  return {
    task_id: 'task-1',
    workspace_id: 'workspace-1',
    schema_version: 1,
    assignment_prompt: '分析合同案例',
    discipline_preset: 'general_academic',
    target_pages: 10,
    phase: 'phase_01_digest',
    created_at: UPDATED_AT,
    updated_at: UPDATED_AT,
    gates: {
      gate1: { id: 'gate1', state: 'unlocked', downstream_state: 'current', missing_reasons: [] },
      gate2: { id: 'gate2', state: 'unlocked', downstream_state: 'current' },
      gate3: { id: 'gate3', state: 'unlocked', downstream_state: 'current' },
    },
    samples: [],
    selected_sources: [],
    supplementary_materials: [],
    ...overrides,
  } as SchemaWritingProject
}

function controllerFor(current: SchemaWritingProject): WritingWorkbenchController {
  return {
    taskId: current.task_id,
    project: current,
    loading: false,
    missing: false,
    error: null,
    conflict: false,
    busyKey: null,
    reload: vi.fn(async () => current),
    initialize: vi.fn(async () => true),
    run: vi.fn(async (_key, action) => action()),
    mutate: vi.fn(async (_key, action) => action(current.updated_at)),
    clearError: vi.fn(),
  }
}

describe('DigestPhase', () => {
  beforeEach(() => vi.clearAllMocks())

  it('shows A/B sample slots, the missing-A hint, and sends digest mutations with the current version', async () => {
    const current = project()
    fixture.api.runWritingDigest.mockResolvedValue({ project: current })
    const controller = controllerFor(current)
    render(<DigestPhase controller={controller} />)

    expect(screen.getByText('A 类：本人手写旧作')).toBeInTheDocument()
    expect(screen.getByText('B 类：格式范本')).toBeInTheDocument()
    expect(screen.getByText('未上传 A 类样本，可先消化课程，建议润色前补传。')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: '运行课程消化' }))
    await waitFor(() => expect(fixture.api.runWritingDigest).toHaveBeenCalledWith(
      'task-1',
      { supplementary_materials: [] },
      UPDATED_AT,
    ))
    expect(controller.mutate).toHaveBeenCalledWith('digest:run', expect.any(Function))
  })

  it('rejects an oversized sample in the browser before upload', () => {
    const current = project()
    const controller = controllerFor(current)
    render(<DigestPhase controller={controller} />)
    const input = screen.getAllByLabelText('上传样本')[0]
    const file = new File(['x'], 'voice.pdf', { type: 'application/pdf' })
    Object.defineProperty(file, 'size', { value: 10 * 1024 * 1024 + 1 })

    fireEvent.change(input, { target: { files: [file] } })

    expect(screen.getByText('样本不能超过 10 MiB。')).toBeInTheDocument()
    expect(fixture.api.uploadWritingSample).not.toHaveBeenCalled()
    expect(controller.mutate).not.toHaveBeenCalled()
  })
})

describe('BlueprintPhase Gate 1', () => {
  beforeEach(() => vi.clearAllMocks())

  it('requires explicit confirmation before locking Gate 1', async () => {
    const current = project({
      phase: 'phase_2_blueprint',
      brainstorm_cards: [],
      blueprint_decisions: [],
      character_budget: null,
      checklist: [],
    } as Partial<SchemaWritingProject>)
    fixture.api.lockWritingGate1.mockResolvedValue({ project: current, missing_reasons: [] })
    const controller = controllerFor(current)
    render(<BlueprintPhase controller={controller} />)

    const lock = screen.getByRole('button', { name: '锁定闸门 1' })
    expect(lock).toBeDisabled()
    await userEvent.click(screen.getByLabelText('我确认脑暴决策、字数预算与核对清单已经就绪。'))
    expect(lock).toBeEnabled()
    await userEvent.click(lock)

    await waitFor(() => expect(fixture.api.lockWritingGate1).toHaveBeenCalledWith(
      'task-1',
      { confirmed: true },
      UPDATED_AT,
    ))
    expect(controller.mutate).toHaveBeenCalledWith('gate1:lock', expect.any(Function))
  })

  it('renders natural Chinese checklist labels rather than internal element keys', () => {
    const item = (
      element: string,
      sourceType: SchemaVerificationChecklistItem['source_type'],
    ): SchemaVerificationChecklistItem => ({
      id: `check-${element}`,
      owning_section_id: 's1',
      source_type: sourceType,
      element,
      state: 'needs_human_check',
      oral_defense_notes: '',
      candidate_excerpt: '',
      source_ids: [],
      web_candidates: [],
    })
    const current = project({
      phase: 'phase_2_blueprint',
      checklist: [
        item('original_journal_page_numbers', 'journal_article'),
        item('standards', 'standard'),
        item('data_checks', 'dataset'),
      ],
    } as Partial<SchemaWritingProject>)
    render(<BlueprintPhase controller={controllerFor(current)} />)

    expect(screen.getByText('原刊页码')).toBeInTheDocument()
    expect(screen.getByText('标准版本与条款')).toBeInTheDocument()
    expect(screen.getByText('数据表、单位与计算核验')).toBeInTheDocument()
    expect(document.body.textContent).not.toContain('original_journal_page_numbers')
    expect(document.body.textContent).not.toContain('standards')
    expect(document.body.textContent).not.toContain('data_checks')
  })

})

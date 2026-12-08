import { act, render, renderHook, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { SchemaWritingProject } from '@/contracts/generated/api'
import { WritingWorkbenchError } from '@/features/writing-workbench/api'
import { useWritingWorkbenchController } from '@/features/writing-workbench/state'
import { WritingWorkbench } from '@/features/writing-workbench/WritingWorkbench'

const fixture = vi.hoisted(() => ({
  api: {
    initWritingProject: vi.fn(),
    readWritingProject: vi.fn(),
  },
}))

vi.mock('@/features/writing-workbench/api', async importOriginal => {
  const actual = await importOriginal<typeof import('@/features/writing-workbench/api')>()
  return {
    ...actual,
    initWritingProject: fixture.api.initWritingProject,
    readWritingProject: fixture.api.readWritingProject,
  }
})

vi.mock('@/features/writing-workbench/phases/DigestPhase', () => ({
  DigestPhase: () => <div>digest phase marker</div>,
}))
vi.mock('@/features/writing-workbench/phases/BlueprintPhase', () => ({
  BlueprintPhase: () => <div>blueprint phase marker</div>,
}))
vi.mock('@/features/writing-workbench/phases/VerifyDraftPhase', () => ({
  VerifyDraftPhase: () => <div>verify draft phase marker</div>,
}))
vi.mock('@/features/writing-workbench/phases/PolishPhase', () => ({
  PolishPhase: () => <div>polish phase marker</div>,
}))
vi.mock('@/features/writing-workbench/phases/LayoutRevisionPhase', () => ({
  LayoutRevisionPhase: () => <div>layout phase marker</div>,
}))

const copy: Record<string, string> = {
  'ww.shell.back': '返回任务',
  'ww.shell.untitled': '写作项目',
  'ww.shell.targetPages': '{{count}} 页',
  'ww.shell.busy': '处理中…',
  'ww.shell.loading': '正在载入写作项目…',
  'ww.shell.refresh': '刷新',
  'ww.shell.conflict': '项目已在别处更新。请先查看最新状态，再继续操作。',
  'ww.shell.reviewingEarlier': '正在回看较早阶段；修改后续工作前请回到当前阶段。',
  'ww.init.title': '开始 6 阶段写作工作台',
  'ww.init.prompt': '作业要求',
  'ww.init.preset': '学科预设',
  'ww.init.targetPages': '目标页数',
  'ww.init.validation': '请填写作业要求，并将目标页数设为 1 到 200。',
  'ww.init.create': '创建写作项目',
  'ww.init.creating': '正在创建…',
  'ww.presets.general_academic': '通用学术报告/课程论文',
  'ww.presets.law_case_analysis': '法学案例与法条分析',
  'ww.presets.social_business_report': '社科/商科报告',
  'ww.presets.custom': '自定义版式',
  'ww.stepper.label': '写作阶段',
  'ww.stepper.needsRefresh': '待刷新',
  'ww.stepper.locked': '已锁定',
  'ww.stepper.phases.phase_01_digest': '0–1 原料消化',
  'ww.stepper.phases.phase_2_blueprint': '2 脑暴 · 闸门 1',
  'ww.stepper.phases.phase_34_verify_draft': '3–4 核验 · 闸门 2',
  'ww.stepper.phases.phase_5_polish': '5 文风润色',
  'ww.stepper.phases.phase_6_layout': '6 版面实测',
  'ww.stepper.phases.phase_65_revision': '6.5 返修 · 闸门 3',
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
      gate1: { id: 'gate1', state: 'unlocked', downstream_state: 'current' },
      gate2: { id: 'gate2', state: 'unlocked', downstream_state: 'current' },
      gate3: { id: 'gate3', state: 'unlocked', downstream_state: 'current' },
    },
    samples: [],
    selected_sources: [],
    supplementary_materials: [],
    ...overrides,
  } as SchemaWritingProject
}

function missingProjectError() {
  return new WritingWorkbenchError({
    status: 404,
    reason: 'project_not_found',
    message: 'missing',
  })
}

describe('WritingWorkbench shell', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('renders the stepper and current phase for an initialized project', async () => {
    const initialized = project({ phase: 'phase_2_blueprint' })
    fixture.api.readWritingProject.mockResolvedValue({ project: initialized })

    render(<WritingWorkbench taskId="task-1" />)

    expect(await screen.findByRole('heading', { name: '分析合同案例' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /2 脑暴 · 闸门 1/ })).toHaveAttribute('aria-current', 'step')
    expect(screen.getByText('blueprint phase marker')).toBeInTheDocument()
    expect(screen.getByText('通用学术报告/课程论文')).toBeInTheDocument()
  })

  it('initializes a missing project with the selected preset and target pages', async () => {
    const initialized = project()
    fixture.api.readWritingProject.mockRejectedValue(missingProjectError())
    fixture.api.initWritingProject.mockResolvedValue({ project: initialized })

    render(<WritingWorkbench taskId="task-1" />)

    expect(await screen.findByRole('heading', { name: '开始 6 阶段写作工作台' })).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('作业要求'), '  分析校园打印订单合同案例  ')
    await userEvent.selectOptions(screen.getByLabelText('学科预设'), 'law_case_analysis')
    const pages = screen.getByLabelText('目标页数')
    await userEvent.clear(pages)
    await userEvent.type(pages, '12')
    await userEvent.click(screen.getByRole('button', { name: '创建写作项目' }))

    await waitFor(() => expect(fixture.api.initWritingProject).toHaveBeenCalledWith('task-1', {
      assignment_prompt: '分析校园打印订单合同案例',
      discipline_preset: 'law_case_analysis',
      target_pages: 12,
    }))
    expect(await screen.findByText('digest phase marker')).toBeInTheDocument()
  })
})

describe('useWritingWorkbenchController', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('marks a stale mutation as a refreshable conflict and refreshes project state', async () => {
    const initial = project({ updated_at: '2026-12-06T12:00:00+00:00' })
    const latest = project({ updated_at: '2026-12-06T12:05:00+00:00' })
    fixture.api.readWritingProject
      .mockResolvedValueOnce({ project: initial })
      .mockResolvedValueOnce({ project: latest })

    const view = renderHook(() => useWritingWorkbenchController('task-1'))
    await waitFor(() => expect(view.result.current.project?.updated_at).toBe(initial.updated_at))

    let result: unknown = undefined
    await act(async () => {
      result = await view.result.current.mutate('test.mutation', async expectedUpdatedAt => {
        expect(expectedUpdatedAt).toBe(initial.updated_at)
        throw new WritingWorkbenchError({
          status: 409,
          reason: 'stale_project_version',
          message: 'stale',
        })
      })
    })

    expect(result).toBeNull()
    expect(view.result.current.conflict).toBe(true)
    await waitFor(() => expect(view.result.current.project?.updated_at).toBe(latest.updated_at))
    expect(view.result.current.error?.reason).toBe('stale_project_version')
  })
})

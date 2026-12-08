import { beforeEach, expect, it, vi } from 'vitest'
import {
  applyWritingPolishDecisions,
  applyWritingRevision,
  autoVerifyWritingChecklist,
  buildWritingDocx,
  createWritingProjectFromLibrary,
  deleteWritingSample,
  fetchWritingArtifact,
  generateWritingSectionDrafts,
  initWritingProject,
  listLibraryWritingProjects,
  listWritingPresets,
  lockWritingGate1,
  lockWritingGate2,
  lockWritingGate3,
  measureWritingLayout,
  measureWritingWordPdf,
  patchWritingProjectConfig,
  proposeWritingRevision,
  readWritingProject,
  rollbackWritingRevision,
  runWritingBrainstorm,
  runWritingDigest,
  runWritingVoicePolish,
  saveWritingBrainstormDecisions,
  scanWritingDraftStyle,
  unlockWritingGate1,
  unlockWritingGate2,
  unlockWritingGate3,
  updateWritingChecklistItem,
  updateWritingSectionDraft,
  uploadWritingSample,
  WritingWorkbenchError,
  writingArtifactUrl,
  writingPreviewUrl,
} from '@/features/writing-workbench/api'
import type {
  PatchWritingProjectConfigInput,
  WritingArtifactKind,
} from '@/features/writing-workbench/types'

const fixture = vi.hoisted(() => ({ fetch: vi.fn() }))
vi.mock('@/shared/api/client', () => ({ apiFetch: fixture.fetch, apiUrl: (path: string) => path }))

function jsonResponse(value: unknown, status = 200): Response {
  return new Response(JSON.stringify(value), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function okProjectResponse(): Response {
  return jsonResponse({ project: { task_id: 'task-1', updated_at: '2026-01-01T00:00:00Z' } })
}

function lastCall(): [string, RequestInit] {
  const call = fixture.fetch.mock.calls.at(-1)
  expect(call).toBeTruthy()
  return call as [string, RequestInit]
}

beforeEach(() => {
  vi.clearAllMocks()
  window.history.replaceState({}, '', '/')
})

it('injects only expected_updated_at into JSON mutation bodies and strips client identity', async () => {
  fixture.fetch.mockResolvedValue(okProjectResponse())
  const input = {
    assignment_prompt: 'Write the paper',
    workspace_id: 'client-controlled',
    task_id: 'client-controlled',
  } as unknown as PatchWritingProjectConfigInput

  await patchWritingProjectConfig('task/1', input, '2026-01-01T00:00:00Z')

  const [url, init] = lastCall()
  expect(url).toBe('/api/writing-workbench/projects/task%2F1/config')
  expect(init.method).toBe('PATCH')
  expect(init.headers).toEqual({ 'Content-Type': 'application/json' })
  expect(JSON.parse(String(init.body))).toEqual({
    assignment_prompt: 'Write the paper',
    expected_updated_at: '2026-01-01T00:00:00Z',
  })
})

it('keeps library creation fields while stripping workspace identity', async () => {
  fixture.fetch.mockResolvedValue(jsonResponse({ created: true, project: { task_id: 'task-1' } }))
  const input = {
    library_id: 'library-1',
    assignment_prompt: 'Prompt',
    workspace_id: 'client-controlled',
  } as unknown as Parameters<typeof createWritingProjectFromLibrary>[0]

  await createWritingProjectFromLibrary(input)

  const [url, init] = lastCall()
  expect(url).toBe('/api/writing-workbench/projects/from-library')
  expect(JSON.parse(String(init.body))).toEqual({
    library_id: 'library-1',
    assignment_prompt: 'Prompt',
  })
})

it('sends sample uploads with exact multipart keys and no manual content type', async () => {
  fixture.fetch.mockResolvedValue(okProjectResponse())
  const file = new File(['sample'], 'voice.md', { type: 'text/markdown' })

  await uploadWritingSample('task-1', { classification: 'class_a_handwritten', file }, 'v1')

  const [url, init] = lastCall()
  expect(url).toBe('/api/writing-workbench/projects/task-1/samples')
  expect(init.method).toBe('POST')
  expect(init.headers).toBeUndefined()
  const form = init.body as FormData
  expect([...form.keys()].sort()).toEqual(['classification', 'expected_updated_at', 'file'])
  expect(form.get('classification')).toBe('class_a_handwritten')
  expect(form.get('expected_updated_at')).toBe('v1')
  expect(form.get('file')).toBeInstanceOf(File)
})

it('sends Word measurement PDFs with exact multipart keys', async () => {
  fixture.fetch.mockResolvedValue(jsonResponse({ project: {}, measurement: {} }))
  const file = new File(['%PDF-1.4'], 'word.pdf', { type: 'application/pdf' })

  await measureWritingWordPdf('task-1', file, 'v2')

  const [url, init] = lastCall()
  expect(url).toBe('/api/writing-workbench/projects/task-1/phase6/measure-word-pdf')
  expect(init.headers).toBeUndefined()
  const form = init.body as FormData
  expect([...form.keys()].sort()).toEqual(['expected_updated_at', 'file'])
  expect(form.get('expected_updated_at')).toBe('v2')
  expect(form.get('file')).toBeInstanceOf(File)
})

it('deletes samples through the expected_updated_at query parameter', async () => {
  fixture.fetch.mockResolvedValue(okProjectResponse())

  await deleteWritingSample('task-1', 'sample/1', '2026-01-01T00:00:00+00:00')

  const [url, init] = lastCall()
  expect(url).toBe(
    '/api/writing-workbench/projects/task-1/samples/sample%2F1?expected_updated_at=2026-01-01T00%3A00%3A00%2B00%3A00',
  )
  expect(init.method).toBe('DELETE')
  expect(init.body).toBeUndefined()
})

it('posts scan without a body', async () => {
  fixture.fetch.mockResolvedValue(jsonResponse({ findings: [] }))

  await scanWritingDraftStyle('task-1')

  const [url, init] = lastCall()
  expect(url).toBe('/api/writing-workbench/projects/task-1/phase5/scan')
  expect(init).toEqual({ method: 'POST' })
})

it('encodes nested checklist, section, and snapshot path parameters', async () => {
  fixture.fetch.mockResolvedValue(jsonResponse({ project: {}, item: {} }))
  await updateWritingChecklistItem('task-1', 'item/1', { target_state: 'needs_human_check', secondary_confirmed: false }, 'v1')
  expect(lastCall()[0]).toBe('/api/writing-workbench/projects/task-1/phase34/checklist/item%2F1')

  fixture.fetch.mockResolvedValue(jsonResponse({ project: {}, section: {}, footnote_report: {} }))
  await updateWritingSectionDraft('task-1', 'section/1', { markdown: 'Text', footnotes: [] }, 'v2')
  expect(lastCall()[0]).toBe('/api/writing-workbench/projects/task-1/phase34/sections/section%2F1')

  fixture.fetch.mockResolvedValue(jsonResponse({ project: {}, snapshot: {} }))
  await rollbackWritingRevision('task-1', 'snapshot/1', {}, 'v3')
  expect(lastCall()[0]).toBe('/api/writing-workbench/projects/task-1/phase65/revisions/snapshot%2F1/rollback')
  expect(JSON.parse(String(lastCall()[1].body))).toEqual({ expected_updated_at: 'v3' })
})

it('covers the JSON and read routes with their exact methods and paths', async () => {
  const expected = 'v1'
  const cases: Array<{
    run: () => Promise<unknown>
    path: string
    method: string
    body?: unknown
  }> = [
    { run: () => listWritingPresets(), path: '/api/writing-workbench/presets', method: 'GET' },
    {
      run: () => createWritingProjectFromLibrary({} as never),
      path: '/api/writing-workbench/projects/from-library',
      method: 'POST',
      body: {},
    },
    { run: () => readWritingProject('task-1'), path: '/api/writing-workbench/projects/task-1', method: 'GET' },
    {
      run: () => initWritingProject('task-1', {} as never),
      path: '/api/writing-workbench/projects/task-1/init',
      method: 'POST',
      body: {},
    },
    {
      run: () => patchWritingProjectConfig('task-1', {}, expected),
      path: '/api/writing-workbench/projects/task-1/config',
      method: 'PATCH',
      body: { expected_updated_at: expected },
    },
    {
      run: () => runWritingDigest('task-1', {}, expected),
      path: '/api/writing-workbench/projects/task-1/phase01/digest',
      method: 'POST',
      body: { expected_updated_at: expected },
    },
    {
      run: () => runWritingBrainstorm('task-1', {}, expected),
      path: '/api/writing-workbench/projects/task-1/phase2/brainstorm',
      method: 'POST',
      body: { expected_updated_at: expected },
    },
    {
      run: () => saveWritingBrainstormDecisions('task-1', {} as never, expected),
      path: '/api/writing-workbench/projects/task-1/phase2/decisions',
      method: 'PUT',
      body: { expected_updated_at: expected },
    },
    ...([1, 2, 3] as const).flatMap(gate => ([
      {
        run: () => ({ 1: lockWritingGate1, 2: lockWritingGate2, 3: lockWritingGate3 })[gate]('task-1', {} as never, expected),
        path: `/api/writing-workbench/projects/task-1/gates/gate${gate}/lock`,
        method: 'POST',
        body: { expected_updated_at: expected },
      },
      {
        run: () => ({ 1: unlockWritingGate1, 2: unlockWritingGate2, 3: unlockWritingGate3 })[gate]('task-1', {} as never, expected),
        path: `/api/writing-workbench/projects/task-1/gates/gate${gate}/unlock`,
        method: 'POST',
        body: { expected_updated_at: expected },
      },
    ])),
    {
      run: () => autoVerifyWritingChecklist('task-1', {} as never, expected),
      path: '/api/writing-workbench/projects/task-1/phase34/verify/auto',
      method: 'POST',
      body: { expected_updated_at: expected },
    },
    {
      run: () => updateWritingChecklistItem('task-1', 'item-1', {} as never, expected),
      path: '/api/writing-workbench/projects/task-1/phase34/checklist/item-1',
      method: 'PUT',
      body: { expected_updated_at: expected },
    },
    {
      run: () => generateWritingSectionDrafts('task-1', {}, expected),
      path: '/api/writing-workbench/projects/task-1/phase34/draft',
      method: 'POST',
      body: { expected_updated_at: expected },
    },
    {
      run: () => updateWritingSectionDraft('task-1', 'section-1', {} as never, expected),
      path: '/api/writing-workbench/projects/task-1/phase34/sections/section-1',
      method: 'PUT',
      body: { expected_updated_at: expected },
    },
    {
      run: () => scanWritingDraftStyle('task-1'),
      path: '/api/writing-workbench/projects/task-1/phase5/scan',
      method: 'POST',
    },
    {
      run: () => runWritingVoicePolish('task-1', {}, expected),
      path: '/api/writing-workbench/projects/task-1/phase5/polish',
      method: 'POST',
      body: { expected_updated_at: expected },
    },
    {
      run: () => applyWritingPolishDecisions('task-1', {} as never, expected),
      path: '/api/writing-workbench/projects/task-1/phase5/apply',
      method: 'PUT',
      body: { expected_updated_at: expected },
    },
    {
      run: () => buildWritingDocx('task-1', {} as never, expected),
      path: '/api/writing-workbench/projects/task-1/phase6/build-docx',
      method: 'POST',
      body: { expected_updated_at: expected },
    },
    {
      run: () => measureWritingLayout('task-1', {}, expected),
      path: '/api/writing-workbench/projects/task-1/phase6/measure',
      method: 'POST',
      body: { expected_updated_at: expected },
    },
    {
      run: () => proposeWritingRevision('task-1', {} as never, expected),
      path: '/api/writing-workbench/projects/task-1/phase65/revisions/propose',
      method: 'POST',
      body: { expected_updated_at: expected },
    },
    {
      run: () => applyWritingRevision('task-1', {} as never, expected),
      path: '/api/writing-workbench/projects/task-1/phase65/revisions/apply',
      method: 'POST',
      body: { expected_updated_at: expected },
    },
    {
      run: () => rollbackWritingRevision('task-1', 'snapshot-1', {}, expected),
      path: '/api/writing-workbench/projects/task-1/phase65/revisions/snapshot-1/rollback',
      method: 'POST',
      body: { expected_updated_at: expected },
    },
    {
      run: () => listLibraryWritingProjects('library-1'),
      path: '/api/writing-workbench/libraries/library-1/projects',
      method: 'GET',
    },
  ]

  for (const entry of cases) {
    fixture.fetch.mockResolvedValue(jsonResponse({}))
    await entry.run()
    const [url, init] = lastCall()
    expect(url).toBe(entry.path)
    expect((init?.method ?? 'GET')).toBe(entry.method)
    if (entry.body !== undefined) expect(JSON.parse(String(init.body))).toEqual(entry.body)
  }
})

it('preserves structured backend error detail', async () => {
  fixture.fetch.mockResolvedValue(jsonResponse({
    detail: {
      reason: 'gate1_lock_rejected',
      message: 'Gate requirements are missing',
      field: 'gates.gate1',
      details: { gate: 'gate1' },
      missing_reasons: [{ code: 'missing_digest', message: 'Digest missing' }],
      confirmation_required: true,
      trace_id: 'trace-1',
    },
  }, 400))

  let captured: unknown
  try {
    await lockWritingGate1('task-1', { confirmed: true }, 'v1')
  } catch (error) {
    captured = error
  }

  expect(captured).toBeInstanceOf(WritingWorkbenchError)
  const error = captured as WritingWorkbenchError
  expect(error.status).toBe(400)
  expect(error.reason).toBe('gate1_lock_rejected')
  expect(error.message).toBe('Gate requirements are missing')
  expect(error.field).toBe('gates.gate1')
  expect(error.details).toEqual({ gate: 'gate1' })
  expect(error.missing_reasons).toEqual([{ code: 'missing_digest', message: 'Digest missing' }])
  expect(error.confirmation_required).toBe(true)
  expect(error.detail).toMatchObject({ trace_id: 'trace-1' })
})

it('builds workspace-preserving artifact and preview URLs', () => {
  window.history.replaceState({}, '', '/tasks/task-1/write?dt_workspace=ws%2F1')

  expect(writingArtifactUrl('task/1', 'docx')).toBe(
    '/api/writing-workbench/projects/task%2F1/phase6/export/docx?dt_workspace=ws%2F1',
  )
  expect(writingArtifactUrl('task/1', 'pdf')).toBe(
    '/api/writing-workbench/projects/task%2F1/phase6/export/pdf?dt_workspace=ws%2F1',
  )
  expect(writingPreviewUrl('task/1', 2)).toBe(
    '/api/writing-workbench/projects/task%2F1/phase6/preview/2?dt_workspace=ws%2F1',
  )
})

it('fetches artifacts as blobs and preserves the content-disposition filename', async () => {
  window.history.replaceState({}, '', '/tasks/task-1/write?dt_workspace=ws-1')
  fixture.fetch.mockResolvedValue(new Response('docx-bytes', {
    status: 200,
    headers: { 'Content-Disposition': 'attachment; filename="final-paper.docx"' },
  }))

  const artifact = await fetchWritingArtifact('task-1', 'docx')

  expect(artifact.filename).toBe('final-paper.docx')
  expect(await artifact.blob.text()).toBe('docx-bytes')
  expect(fixture.fetch).toHaveBeenCalledWith(
    '/api/writing-workbench/projects/task-1/phase6/export/docx?dt_workspace=ws-1',
    expect.objectContaining({ cache: 'no-store' }),
  )
})

it('keeps artifact kinds narrow at compile time', () => {
  const kind: WritingArtifactKind = 'pdf'
  expect(kind).toBe('pdf')
})

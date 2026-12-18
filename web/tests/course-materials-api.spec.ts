import { beforeEach, expect, it, vi } from 'vitest'
import {
  confirmKnowledgePoint,
  deleteCourseMaterial,
  getMaterialPage,
  listCourseMaterials,
  listMaterialPages,
  materialPageAttachment,
  readMaterialPageWithVision,
  readPointEvidence,
  replaceCourseMaterial,
  retryCourseMaterial,
  uploadCourseMaterial,
} from '@/lib/course-materials-api'

const fixture = vi.hoisted(() => ({ fetch: vi.fn() }))
vi.mock('@/shared/api/client', () => ({ apiFetch: fixture.fetch, apiUrl: (path: string) => path }))

const response = (value: unknown) => ({ ok: true, status: 200, json: async () => value }) as Response
const failure = (status: number, detail: string) => ({ ok: false, status, json: async () => ({ detail }) }) as Response

beforeEach(() => {
  vi.clearAllMocks()
})

it('uploads the original itself and never re-encodes the file', async () => {
  const file = new File(['%PDF-1.4'], 'lecture.pdf', { type: 'application/pdf' })
  fixture.fetch.mockResolvedValue(response({ material: { id: 'cm_1', status: 'queued' }, job: { task_id: 'job_1' } }))
  const result = await uploadCourseMaterial('course/1', file)
  expect(result.material.status).toBe('queued')
  const [url, init] = fixture.fetch.mock.calls[0]
  expect(url).toBe('/api/courses/course%2F1/materials')
  expect(init.method).toBe('POST')
  expect(init.body).toBeInstanceOf(FormData)
  expect((init.body as FormData).get('file')).toBeInstanceOf(File)
  expect(init.headers).toBeUndefined()
})

it('replaces only the selected material and sends the confirmed version', async () => {
  const file = new File(['%PDF-1.4'], 'replacement.pdf', { type: 'application/pdf' })
  fixture.fetch.mockResolvedValue(response({ material: { id: 'cm_1' }, job: { task_id: 'job_2' } }))
  await replaceCourseMaterial('course/1', 'cm_1', file, '1'.repeat(64))
  const [url, init] = fixture.fetch.mock.calls[0]
  expect(url).toBe(`/api/courses/course%2F1/materials/cm_1/original?expected_version=${'1'.repeat(64)}`)
  expect(init.method).toBe('PUT')
  expect((init.body as FormData).get('file')).toMatchObject({ name: 'replacement.pdf', size: file.size })
})

it('lists what this machine can read alongside the course materials', async () => {
  fixture.fetch.mockResolvedValue(response({ materials: [{ id: 'cm_1' }], capability: { formats: ['pdf'], max_pages: 400, ocr: false } }))
  const payload = await listCourseMaterials('course-1')
  expect(payload.materials).toHaveLength(1)
  expect(payload.capability.max_pages).toBe(400)
  expect(fixture.fetch).toHaveBeenCalledWith('/api/courses/course-1/materials', { cache: 'no-store' })
})

it('asks for page status without asking for forty pages of text', async () => {
  fixture.fetch.mockResolvedValue(response({ material_id: 'cm_1', version: 'v1', pages: [{ number: 1, status: 'available', reason: '', characters: 220 }] }))
  const payload = await listMaterialPages('course-1', 'cm_1')
  expect(payload.pages[0]).toMatchObject({ number: 1, status: 'available' })
  expect(fixture.fetch).toHaveBeenCalledWith('/api/courses/course-1/materials/cm_1/pages', { cache: 'no-store' })
})

it('reads one page on demand and keeps an unreadable page an explicit answer', async () => {
  fixture.fetch.mockResolvedValue(response({ material_id: 'cm_1', version: 'v1', page: { number: 2, status: 'unavailable', reason: 'image_only', text: '' } }))
  const payload = await getMaterialPage('course-1', 'cm_1', 2)
  expect(payload.page.reason).toBe('image_only')
  fixture.fetch.mockResolvedValue(failure(404, 'Page not found'))
  await expect(getMaterialPage('course-1', 'cm_1', 99)).rejects.toMatchObject({ status: 404 })
})

it.each(['cm_2', undefined])('rejects a page from a different or unknown file even at the same version (%s)', async materialId => {
  const receipt = { material_id: materialId, version: 'v1' }
  fixture.fetch.mockResolvedValueOnce(response({ ...receipt, page: { number: 2, status: 'available', text: 'Other file' } }))
  await expect(getMaterialPage('course-1', 'cm_1', 2)).rejects.toThrow('Invalid material page receipt')
  fixture.fetch.mockResolvedValueOnce(response({ ...receipt, pages: [{ number: 2, status: 'available' }] }))
  await expect(listMaterialPages('course-1', 'cm_1')).rejects.toThrow('Invalid page list receipt')
})

it('confirms a point against the alignment version the student was looking at', async () => {
  fixture.fetch.mockResolvedValue(response({ material: { id: 'cm_1', knowledge_points: [] } }))
  await confirmKnowledgePoint('course-1', 'cm_1', 'kp_1', { confirmed: true, alignmentVersion: 'align-9' })
  expect(fixture.fetch).toHaveBeenCalledWith('/api/courses/course-1/materials/cm_1/points/kp_1/confirm', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ confirmed: true, alignment_version: 'align-9' }),
  })
})

it('surfaces a stale quote as a state the student can see', async () => {
  fixture.fetch.mockResolvedValue(response({ point_id: 'kp_1', page: 3, quote: '引文', stale: true, reason: 'stale_evidence' }))
  const reading = await readPointEvidence('course-1', 'kp_1')
  expect(reading.stale).toBe(true)
  expect(fixture.fetch).toHaveBeenCalledWith('/api/courses/course-1/points/kp_1/evidence', { cache: 'no-store' })
})

it('re-reads a stored file and removes a material without a second upload', async () => {
  fixture.fetch.mockResolvedValueOnce(response({ material: { id: 'cm_1', status: 'parsing' }, job: { task_id: 'job_2' } }))
  const retried = await retryCourseMaterial('course-1', 'cm_1')
  expect(retried.material.status).toBe('parsing')
  expect(fixture.fetch).toHaveBeenCalledWith('/api/courses/course-1/materials/cm_1/retry', { method: 'POST' })
  fixture.fetch.mockResolvedValueOnce(response({ deleted: 'cm_1' }))
  await deleteCourseMaterial('course-1', 'cm_1')
  expect(fixture.fetch).toHaveBeenLastCalledWith('/api/courses/course-1/materials/cm_1', { method: 'DELETE' })
})

it('sends consent for the confirmed photo version only', async () => {
  fixture.fetch.mockResolvedValue(response({ material: { id: 'cm_1' }, job: { task_id: 'job_2' } }))
  await retryCourseMaterial('course-1', 'cm_1', { version: 'v2/opaque', recipient: 'b'.repeat(64) })
  expect(fixture.fetch).toHaveBeenCalledWith('/api/courses/course-1/materials/cm_1/retry?use_vision=true&version=v2%2Fopaque&vision_recipient=' + 'b'.repeat(64), { method: 'POST' })
})

it('binds the vision request and metadata-free JPEG draft to the selected version and page', async () => {
  const version = 'a'.repeat(64)
  const page = '/api/courses/math/materials/cm_1/pages/3'
  fixture.fetch.mockResolvedValueOnce(response({ material: { version }, page: { visual_text: 'sin(x)' } }))
  expect((await readMaterialPageWithVision('math', 'cm_1', 3, version, 'b'.repeat(64))).page.visual_text).toBe('sin(x)')
  expect(fixture.fetch).toHaveBeenCalledWith(page + '/vision-read', expect.objectContaining({
    method: 'POST', body: JSON.stringify({ version, confirmed_by_user: true, vision_recipient: 'b'.repeat(64) }),
  }))
  const blob = new Blob([new Uint8Array([255, 216, 255, 217])], { type: 'image/jpeg' })
  fixture.fetch.mockResolvedValueOnce({ ok: true, blob: async () => blob })
  const image = await materialPageAttachment('math', 'cm_1', 3, version)
  expect(image).toEqual({
    filename: 'page-3.jpg', mimeType: 'image/jpeg', base64: '/9j/2Q==',
    source: {
      kind: 'course_page_snapshot', courseId: 'math', materialId: 'cm_1',
      version, page: 3, snapshotId: expect.stringMatching(/^[0-9a-f-]{36}$/),
    },
  })
  fixture.fetch.mockResolvedValueOnce({ ok: true, blob: async () => blob })
  const repeated = await materialPageAttachment('math', 'cm_1', 3, version)
  expect(repeated.source.snapshotId).not.toBe(image.source.snapshotId)
  expect(fixture.fetch).toHaveBeenLastCalledWith(page + '/image?version=' + version, { cache: 'no-store' })
  fixture.fetch.mockResolvedValueOnce(failure(409, 'changed'))
  await expect(materialPageAttachment('math', 'cm_1', 3, version)).rejects.toMatchObject({ status: 409 })
})

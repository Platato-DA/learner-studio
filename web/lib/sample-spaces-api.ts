import { apiFetch, apiUrl } from '@/lib/api'
import { invalidateClientCache } from '@/lib/client-cache'
import { scopedUrl } from '@/lib/workspace-scope'

export type SampleSpaceKey = 'probability' | 'contract-law'

export interface SampleSpace {
  key: SampleSpaceKey
  subject_family: 'stem' | 'humanities'
  title: { zh: string; en: string }
  description: { zh: string; en: string }
  course_id: string | null
}

const path = '/api/learner/sample-spaces'

async function getJson<T>(response: Response): Promise<T> {
  if (!response.ok) throw new Error(`Sample spaces: HTTP ${response.status}`)
  return response.json()
}

export async function listSampleSpaces(workspace?: string): Promise<SampleSpace[]> {
  const { samples } = await getJson<{ samples: SampleSpace[] }>(
    await apiFetch(apiUrl(scopedUrl(path, workspace)), { cache: 'no-store' })
  )
  return samples
}

export async function openSampleSpace(key: SampleSpaceKey, workspace?: string): Promise<string> {
  const { course } = await getJson<{ course: { id: string } }>(
    await apiFetch(apiUrl(scopedUrl(`${path}/${key}`, workspace)), { method: 'POST' })
  )
  invalidateClientCache('courses:')
  return course.id
}

export async function clearSampleSpaces(
  workspace?: string
): Promise<{ removed: string[]; retained: string[] }> {
  const result = await getJson<{ removed: string[]; retained: string[] }>(
    await apiFetch(apiUrl(scopedUrl(`${path}/clear`, workspace)), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ confirmed: true }),
    })
  )
  invalidateClientCache('courses:')
  return result
}

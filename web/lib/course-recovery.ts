import { browserStorage } from '@/shared/storage'
import { recoveryPrincipal } from './recovery-principal'

// Never stage a draft under an anonymous key while the account is resolving.
// Encode each component separately so a course, workspace or account cannot
// share another owner's prefix, even when their names contain separators.
export function courseRecoveryKey(...parts: string[]): string | null {
  const owner = recoveryPrincipal()
  if (!owner) return null
  return 'deeptutor.course.v1:' + [owner, ...parts].map(encodeURIComponent).join(':') + ':'
}

export function readCourseValue(key: string | null): string | null {
  return key ? browserStorage.readRaw('local', key) : null
}

export function storeCourseValue(key: string | null, text: string): boolean {
  if (!key) return false
  return text ? browserStorage.writeRaw('local', key, text) : browserStorage.removeRaw('local', key)
}

export function clearCourseValues(...parts: string[]) {
  const prefix = courseRecoveryKey(...parts)
  if (!prefix) return
  for (const [key] of browserStorage.listRaw('local', prefix)) browserStorage.removeRaw('local', key)
}

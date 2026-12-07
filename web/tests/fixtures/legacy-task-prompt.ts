import { browserStorage } from '@/shared/storage'
import { recoveryPrincipal, recoveryPrincipalEpoch } from '@/lib/recovery-principal'

const PREFIX = 'learner-studio.task-prompt.v1'
const MAX_PROMPT_LENGTH = 100000

function binding(taskId: string, workspaceId: string) {
  const principal = recoveryPrincipal()
  if (typeof window === 'undefined' || !principal || !taskId.trim()) return null
  return { principal, epoch: recoveryPrincipalEpoch(), taskId, workspaceId }
}

function key(value: NonNullable<ReturnType<typeof binding>>) {
  return `${PREFIX}:${encodeURIComponent(JSON.stringify(value))}`
}

/** Private task text never enters the unowned, general-purpose hand-off slot. */
export function stageLearnerTaskPrompt(taskId: string, workspaceId: string, text: string): void {
  const owner = binding(taskId, workspaceId)
  if (!owner || !text || text.length > MAX_PROMPT_LENGTH) return
  browserStorage.writeRaw('session', key(owner), JSON.stringify({ version: 1, ...owner, text }))
}

/** Consume only in the same verified login lifetime, task and content store. */
export function consumeLearnerTaskPrompt(taskId: string, workspaceId: string): string {
  const owner = binding(taskId, workspaceId)
  if (!owner) return ''
  try {
    const storageKey = key(owner)
    const raw = browserStorage.readRaw('session', storageKey)
    if (!raw) return ''
    const record: unknown = JSON.parse(raw)
    if (!record || typeof record !== 'object') return ''
    const value = record as Record<string, unknown>
    if (value.version !== 1 || value.principal !== owner.principal || value.epoch !== owner.epoch ||
      value.taskId !== taskId || value.workspaceId !== workspaceId ||
      typeof value.text !== 'string' || value.text.length > MAX_PROMPT_LENGTH) return ''
    if (!browserStorage.removeRaw('session', storageKey)) return ''
    if (recoveryPrincipal() !== owner.principal || recoveryPrincipalEpoch() !== owner.epoch) return ''
    return value.text
  } catch { return '' }
}

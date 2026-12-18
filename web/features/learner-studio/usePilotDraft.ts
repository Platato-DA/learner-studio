import { useCallback, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { courseRecoveryKey, readCourseValue, storeCourseValue } from '@/lib/course-recovery'
import { randomUuid } from '@/lib/random-uuid'
import { recoveryPrincipalEpoch } from '@/lib/recovery-principal'
import { activeWorkspaceId } from '@/lib/workspace-scope'
import { saveProbabilityPilotDraft, type PilotActive } from '@/lib/probability-pilot-api'
import { ApiError } from '@/shared/api/errors'

type SaveState = 'idle' | 'saving' | 'saved' | 'error' | 'conflict'
type Values = { draft: string; selectedChoice: string | null }
type Update = Values & { writerId: string; sequence: number; baseRevision: number }
type Editor = {
  key: string
  storage: string | null
  owner: number
  workspace: string
  position: {
    conceptId: string
    roundId: string
    itemId: string
    presentationId?: string
    materialId: string
    version: string
  }
  values: Values
  revision?: number
  writer: string
  sequence: number
  pending?: Update
  serverValues?: Values
  saving?: { update: Update; result: Promise<void> }
  timer?: ReturnType<typeof setTimeout>
}

const blank: Values = { draft: '', selectedChoice: null }

// The current editing session is also updated by browser lifecycle events
// and server receipts. Publish its values and status as a single snapshot.
function createDraftView() {
  let snapshot = { ...blank, draftStatus: 'idle' as SaveState, conflictingCopy: null as Values | null }
  const listeners = new Set<() => void>()
  return {
    read: () => snapshot,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    publish(change: Partial<typeof snapshot>) {
      snapshot = { ...snapshot, ...change }
      for (const listener of listeners) listener()
    },
  }
}

function recover(key: string | null, active: PilotActive): Update | undefined {
  const raw = readCourseValue(key)
  if (!raw || active.draft_revision === undefined) return
  try {
    const candidate: Update = JSON.parse(raw)
    if (
      typeof candidate.draft === 'string' && candidate.draft.length <= 2000 &&
      (candidate.selectedChoice === null || active.item?.choices.some(choice => choice.label === candidate.selectedChoice)) &&
      typeof candidate.writerId === 'string' && candidate.writerId.length > 0 &&
      Number.isSafeInteger(candidate.sequence) && candidate.sequence > 0 &&
      Number.isSafeInteger(candidate.baseRevision) && candidate.baseRevision >= 0
    ) return candidate
  } catch {
    // Corrupt recovery data must never replace the authoritative server draft.
  }
}

function forget(editor: Editor) {
  clearTimeout(editor.timer)
  // A receipt from an old editor must leave a newer tab's recovery copy alone.
  if (editor.pending && readCourseValue(editor.storage) === JSON.stringify(editor.pending)) {
    storeCourseValue(editor.storage, '')
  }
  editor.pending = undefined
}

function conflict() {
  return new ApiError({ code: 'draft_conflict', message: 'Draft changed', status: 409, retryable: false, scope: 'network' })
}

/**
 * A revision belongs to one presentation of a question. A sequence orders
 * edits made before earlier requests return. Save and acknowledge the radio
 * and text as one snapshot, even on pagehide and offline recovery.
 */
export function usePilotDraft(courseId: string, active: PilotActive | null) {
  const [view] = useState(createDraftView)
  const snapshot = useSyncExternalStore(view.subscribe, view.read, view.read)
  const current = useRef<Editor | null>(null)

  const flushDraft = useCallback(async (): Promise<number | undefined> => {
    const editor = current.current
    if (!editor) return
    clearTimeout(editor.timer)
    const update = editor.pending
    if (!update) return editor.revision
    if (editor.owner !== recoveryPrincipalEpoch() || editor.workspace !== activeWorkspaceId()) throw conflict()
    const latest = () => current.current === editor && editor.pending === update
    if (editor.saving?.update !== update) {
      view.publish({ draftStatus: 'saving' })
      const { conceptId, roundId, itemId, presentationId } = editor.position
      const versioned = editor.revision !== undefined
      const request = versioned ? { ...editor.position, ...update } : { conceptId, roundId, itemId, draft: update.draft }
      const result = saveProbabilityPilotDraft(courseId, request).then(receipt => {
        if (!receipt.saved || receipt.round_id !== roundId || receipt.item_id !== itemId || receipt.draft !== update.draft ||
          (versioned && (receipt.presentation_id !== presentationId || receipt.writer_id !== update.writerId ||
            receipt.sequence !== update.sequence || receipt.selected_choice !== update.selectedChoice ||
            receipt.draft_revision === undefined || receipt.draft_revision <= update.baseRevision))) {
          throw conflict()
        }
        if (editor.pending !== update) return
        editor.revision = receipt.draft_revision
        forget(editor)
        if (current.current === editor) view.publish({ draftStatus: 'saved' })
      }).catch(error => {
        if (latest()) {
          editor.saving = undefined
          const changed = error instanceof ApiError && error.status === 409
          if (changed && editor.serverValues) {
            // An old tab's rejected local copy must not take the place of the
            // newer saved answer when another window reloads this question.
            editor.values = editor.serverValues
            view.publish({ ...editor.values, draftStatus: 'conflict', conflictingCopy: update })
          } else {
            view.publish({ draftStatus: changed ? 'conflict' : 'error' })
          }
        }
        throw error
      })
      editor.saving = { update, result }
    }
    await editor.saving.result
    if (current.current !== editor || editor.pending) throw conflict()
    return editor.revision
  }, [courseId, view])

  const saveInBackground = useCallback(() => {
    void flushDraft().catch(() => { /* Keep the unacknowledged snapshot for retry. */ })
  }, [flushDraft])

  useLayoutEffect(() => {
    const item = active?.item
    const previous = current.current
    const workspace = activeWorkspaceId()
    const parts = active && item ? [workspace, courseId, 'pilot', active.concept_id, active.material_id,
      active.material_version, active.round_id, item.id, active.presentation_id ?? 'legacy'] : []
    const key = JSON.stringify(parts)
    if (previous && previous.key === key) {
      // A focus refresh may carry an older revision, or race with new typing.
      if (previous.pending || (active?.draft_revision ?? 0) <= (previous.revision ?? 0)) return
    } else if (previous?.pending) {
      saveInBackground()
    }
    current.current = null
    if (!active || !item) {
      view.publish({ ...blank, draftStatus: 'idle', conflictingCopy: null })
      return
    }
    const storage = courseRecoveryKey(...parts)
    const pending = recover(storage, active)
    const serverValues = pending && pending.baseRevision < (active.draft_revision ?? 0)
      ? { draft: active.draft, selectedChoice: active.selected_choice ?? null } : undefined
    const next = {
      draft: pending?.draft ?? active.draft,
      selectedChoice: pending ? pending.selectedChoice : active.selected_choice ?? null,
    }
    current.current = {
      key, storage, workspace, owner: recoveryPrincipalEpoch(), values: next, pending, serverValues,
      writer: randomUuid(), sequence: 0, revision: active.draft_revision,
      position: {
        conceptId: active.concept_id, roundId: active.round_id, itemId: item.id,
        presentationId: active.presentation_id, materialId: active.material_id, version: active.material_version,
      },
    }
    view.publish({ ...next, draftStatus: 'idle', conflictingCopy: null })
    if (pending) saveInBackground()
  }, [active, courseId, saveInBackground, view])

  useEffect(() => {
    const beforeSwitch = (event: Event) => {
      if (!current.current?.pending) return
      const editor = current.current
      const pending = (event as CustomEvent<Promise<void>[]>).detail
      pending.push(flushDraft().then(() => undefined).catch(error => {
        if (readCourseValue(editor.storage) !== JSON.stringify(editor.pending)) throw error
      }))
    }
    window.addEventListener('pagehide', saveInBackground)
    window.addEventListener('online', saveInBackground)
    window.addEventListener('deeptutor:before-workspace-switch', beforeSwitch)
    return () => {
      window.removeEventListener('pagehide', saveInBackground)
      window.removeEventListener('online', saveInBackground)
      window.removeEventListener('deeptutor:before-workspace-switch', beforeSwitch)
      saveInBackground()
      current.current = null
    }
  }, [saveInBackground, flushDraft])

  function updateDraft(change: Partial<Values>) {
    const editor = current.current
    if (!editor) return
    editor.serverValues = undefined
    editor.values = { ...editor.values, ...change }
    if (editor.revision === undefined && change.draft === undefined) {
      view.publish(editor.values)
      return
    }
    clearTimeout(editor.timer)
    editor.pending = {
      ...editor.values, writerId: editor.writer, sequence: ++editor.sequence, baseRevision: editor.revision ?? 0,
    }
    if (editor.revision !== undefined) storeCourseValue(editor.storage, JSON.stringify(editor.pending))
    view.publish({ ...editor.values, draftStatus: 'saving', conflictingCopy: null })
    editor.timer = setTimeout(saveInBackground, 350)
  }

  function discardDraft() {
    if (current.current) forget(current.current)
    current.current = null
    view.publish({ ...blank, draftStatus: 'idle', conflictingCopy: null })
  }

  return { ...snapshot, updateDraft, flushDraft, saveInBackground, discardDraft }
}

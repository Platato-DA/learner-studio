import { useLayoutEffect, useSyncExternalStore } from 'react'

/** Only an explicit selection can own the workbench. No message or draft travels here. */
export type StudyTarget =
  | { kind: 'pack'; id: string; rev: number; courseId?: never; materialId?: never; version?: never; page?: never }
  | { kind: 'page'; courseId: string; materialId: string; version: string; page: number; id?: never; rev?: never }

/** In-memory only. The host unregisters this port on scope, account or target changes. */
export interface AskPort {
  focus(): void
  stage(text: string): boolean
}

type ImportScope = { principalEpoch: number; workspace: string; courseId: string; materialId: string }
export type ImportIntent = ImportScope & { requestId: string; createdAt: number }
export const IMPORT_INTENT_KEY = 'learner-studio:single-import'

/** The caller takes and removes the tab marker before validation, even on a mismatch. */
export function readImportIntent(raw: string | null, scope: ImportScope, now: number): ImportIntent | null {
  if (!raw) return null
  let marker: ImportIntent
  try { marker = JSON.parse(raw) } catch { return null }
  if (!marker || typeof marker.requestId !== 'string' || !marker.requestId.trim() ||
      marker.principalEpoch !== scope.principalEpoch || marker.workspace !== scope.workspace ||
      !scope.courseId || marker.courseId !== scope.courseId ||
      !scope.materialId || marker.materialId !== scope.materialId ||
      !Number.isSafeInteger(marker.createdAt) || marker.createdAt > now || now - marker.createdAt > 60_000) return null
  return { ...scope, requestId: marker.requestId, createdAt: marker.createdAt }
}

/** The utility page owns two siblings. Share only a live, scoped URL, never material text. */
const sources = new Map<string, string>()
const listeners = new Set<() => void>()
function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

export function useCourseSource(course: string, workspace: string) {
  return useSyncExternalStore(subscribe, () => sources.get(JSON.stringify([course, workspace])), () => undefined)
}

export function usePublishSource(courseId: string, workspace: string, href: string | undefined) {
  useLayoutEffect(() => {
    if (!href) return
    const key = JSON.stringify([courseId, workspace])
    sources.set(key, href)
    listeners.forEach(update => update())
    return () => {
      sources.delete(key)
      listeners.forEach(update => update())
    }
  }, [courseId, workspace, href])
}

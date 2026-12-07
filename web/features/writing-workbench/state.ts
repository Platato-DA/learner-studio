'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import type { SchemaWritingProject } from '@/contracts/generated/api'
import {
  initWritingProject,
  readWritingProject,
  WritingWorkbenchError,
} from './api'
import type { InitializeWritingProjectInput } from './types'

export interface WritingWorkbenchController {
  taskId: string
  project: SchemaWritingProject | null
  loading: boolean
  missing: boolean
  error: WritingWorkbenchError | null
  conflict: boolean
  busyKey: string | null
  reload: () => Promise<SchemaWritingProject | null>
  initialize: (input: InitializeWritingProjectInput) => Promise<boolean>
  run: <T>(key: string, action: () => Promise<T>) => Promise<T | null>
  mutate: <T extends { readonly project: SchemaWritingProject }>(
    key: string,
    action: (expectedUpdatedAt: string) => Promise<T>,
  ) => Promise<T | null>
  clearError: () => void
}

function asWritingError(error: unknown): WritingWorkbenchError {
  if (error instanceof WritingWorkbenchError) return error
  return new WritingWorkbenchError({
    status: 0,
    reason: 'network_error',
    message: error instanceof Error && error.message ? error.message : 'Unable to reach the server',
  })
}

function isMissingProject(error: WritingWorkbenchError): boolean {
  return error.status === 404 && error.reason === 'project_not_found'
}

export function useWritingWorkbenchController(taskId: string): WritingWorkbenchController {
  const [project, setProject] = useState<SchemaWritingProject | null>(null)
  const [loading, setLoading] = useState(true)
  const [missing, setMissing] = useState(false)
  const [error, setError] = useState<WritingWorkbenchError | null>(null)
  const [conflict, setConflict] = useState(false)
  const [busyKey, setBusyKeyState] = useState<string | null>(null)
  const projectRef = useRef<SchemaWritingProject | null>(null)
  const busyRef = useRef<string | null>(null)
  const requestRef = useRef(0)

  const publishProject = useCallback((next: SchemaWritingProject | null) => {
    projectRef.current = next
    setProject(next)
  }, [])

  const publishBusy = useCallback((key: string | null) => {
    busyRef.current = key
    setBusyKeyState(key)
  }, [])

  const reload = useCallback(async (): Promise<SchemaWritingProject | null> => {
    const request = ++requestRef.current
    setLoading(true)
    try {
      const response = await readWritingProject(taskId)
      if (request !== requestRef.current) return null
      publishProject(response.project)
      setMissing(false)
      setError(null)
      setConflict(false)
      return response.project
    } catch (cause) {
      if (request !== requestRef.current) return null
      const nextError = asWritingError(cause)
      if (isMissingProject(nextError)) {
        publishProject(null)
        setMissing(true)
        setError(null)
      } else {
        setError(nextError)
      }
      return null
    } finally {
      if (request === requestRef.current) setLoading(false)
    }
  }, [publishProject, taskId])

  useEffect(() => {
    publishProject(null)
    setMissing(false)
    setError(null)
    setConflict(false)
    publishBusy(null)
    void reload()
  }, [publishBusy, publishProject, reload])

  const refreshAfterConflict = useCallback(async () => {
    try {
      const response = await readWritingProject(taskId)
      publishProject(response.project)
      setMissing(false)
    } catch {
      // The original conflict error remains visible; a follow-up reload action is available.
    }
  }, [publishProject, taskId])

  const run = useCallback(async <T,>(key: string, action: () => Promise<T>): Promise<T | null> => {
    if (busyRef.current) return null
    publishBusy(key)
    setError(null)
    try {
      return await action()
    } catch (cause) {
      const nextError = asWritingError(cause)
      setError(nextError)
      if (nextError.status === 409 && nextError.reason === 'stale_project_version') {
        setConflict(true)
        void refreshAfterConflict()
      }
      return null
    } finally {
      publishBusy(null)
    }
  }, [publishBusy, refreshAfterConflict])

  const mutate = useCallback(async <T extends { readonly project: SchemaWritingProject }>(
    key: string,
    action: (expectedUpdatedAt: string) => Promise<T>,
  ): Promise<T | null> => {
    const current = projectRef.current
    if (!current?.updated_at || busyRef.current) return null
    publishBusy(key)
    setError(null)
    try {
      const result = await action(current.updated_at)
      publishProject(result.project)
      setMissing(false)
      setConflict(false)
      return result
    } catch (cause) {
      const nextError = asWritingError(cause)
      setError(nextError)
      if (nextError.status === 409 && nextError.reason === 'stale_project_version') {
        setConflict(true)
        void refreshAfterConflict()
      }
      return null
    } finally {
      publishBusy(null)
    }
  }, [publishBusy, publishProject, refreshAfterConflict])

  const initialize = useCallback(async (input: InitializeWritingProjectInput): Promise<boolean> => {
    if (busyRef.current) return false
    publishBusy('writing.initialize')
    setError(null)
    try {
      const response = await initWritingProject(taskId, input)
      publishProject(response.project)
      setMissing(false)
      setConflict(false)
      return true
    } catch (cause) {
      setError(asWritingError(cause))
      return false
    } finally {
      publishBusy(null)
    }
  }, [publishBusy, publishProject, taskId])

  const clearError = useCallback(() => setError(null), [])

  return {
    taskId,
    project,
    loading,
    missing,
    error,
    conflict,
    busyKey,
    reload,
    initialize,
    run,
    mutate,
    clearError,
  }
}

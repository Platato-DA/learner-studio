'use client'

import { useSyncExternalStore } from 'react'
import { useSearchParams } from 'next/navigation'
import { browserStorage } from '@/shared/storage'
import { RECOVERY_PRINCIPAL_CHANGED, recoveryPrincipal } from '@/lib/recovery-principal'

function subscribe(listener: () => void) {
  window.addEventListener(RECOVERY_PRINCIPAL_CHANGED, listener)
  return () => window.removeEventListener(RECOVERY_PRINCIPAL_CHANGED, listener)
}

function noPrincipal() { return null }

export function useStudyDeskScope() {
  const search = useSearchParams()
  const workspace = search.get('dt_workspace') ?? search.get('workspace') ?? ''
  const principal = useSyncExternalStore(subscribe, recoveryPrincipal, noPrincipal)
  return { workspace, key: JSON.stringify([principal, workspace]), principal }
}

export function readDeskState<T>(key: string, fallback: T): T {
  try {
    return JSON.parse(browserStorage.readRaw('session', key) || 'null') ?? fallback
  } catch {
    return fallback
  }
}

export function writeDeskState(key: string, value: unknown) {
  browserStorage.writeRaw('session', key, JSON.stringify(value))
}

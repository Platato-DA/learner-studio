'use client'

import { useCallback, useEffect, useState } from 'react'

/** A failed refresh keeps the last successful result, including an empty list. */
export function useRetriableRead<T>(read: (scope: string) => Promise<T>, scope = '') {
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<{
    scope: string
    attempt: number
    data?: T
    error: boolean
  }>()
  const current = result?.scope === scope ? result : undefined

  useEffect(() => {
    let active = true
    void read(scope).then(data => {
      if (active) setResult({ scope, attempt, data, error: false })
    }, () => {
      if (active) {
        setResult(previous => ({
          scope,
          attempt,
          data: previous?.scope === scope ? previous.data : undefined,
          error: true,
        }))
      }
    })
    return () => { active = false }
  }, [attempt, read, scope])

  const retry = useCallback(() => setAttempt(value => value + 1), [])
  return {
    data: current?.data,
    error: current?.error ?? false,
    pending: attempt !== current?.attempt,
    retry,
  }
}

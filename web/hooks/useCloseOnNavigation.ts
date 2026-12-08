'use client'

import { useEffect, useEffectEvent } from 'react'

export const STUDIO_ROUTE_CHANGED = 'learner-studio:route-changed'

/** Close an old surface on committed navigation, including same-page Back. */
export function useCloseOnNavigation(
  open: boolean,
  close: () => void,
  consumedRequest?: { param: string; value: string },
) {
  const param = consumedRequest?.param
  const value = consumedRequest?.value
  const onClose = useEffectEvent(close)
  useEffect(() => {
    if (!open) return
    let openedAt = window.location.href
    const url = new URL(openedAt)
    let afterConsumption: string | undefined
    if (param && value && url.searchParams.get(param) === value) {
      url.searchParams.delete(param)
      afterConsumption = url.href
    }
    const onRouteChange = () => {
      const current = window.location.href
      if (current === openedAt) return
      // A one-shot deep link removes its own open command from this history entry.
      if (current === afterConsumption) {
        afterConsumption = undefined
        openedAt = current
        return
      }
      onClose()
    }
    window.addEventListener(STUDIO_ROUTE_CHANGED, onRouteChange)
    window.addEventListener('popstate', onClose)
    window.addEventListener('hashchange', onRouteChange)
    return () => {
      window.removeEventListener(STUDIO_ROUTE_CHANGED, onRouteChange)
      window.removeEventListener('popstate', onClose)
      window.removeEventListener('hashchange', onRouteChange)
    }
  }, [open, param, value])
}

'use client'

import { useLayoutEffect, useRef, useState } from 'react'

/** Keep an activated retry mounted through its settlement commit. */
export function useRetryFocus(
  { error, pending, retry }: { error: boolean; pending: boolean; retry: () => void },
  focusRecovered: () => void,
) {
  const buttonRef = useRef<HTMLButtonElement>(null)
  const [submitted, setSubmitted] = useState(false)

  useLayoutEffect(() => {
    if (!submitted || pending || error) return
    const button = buttonRef.current
    if (button && button === document.activeElement) focusRecovered()
    // Release the retained button after the success commit can hand off focus.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setSubmitted(false)
  }, [error, pending, submitted, focusRecovered])

  return {
    buttonRef,
    showError: error || submitted,
    pending,
    retry: () => {
      if (pending) return
      setSubmitted(true)
      retry()
    },
  }
}

import { act, fireEvent, render, screen } from '@testing-library/react'
import { useRef } from 'react'
import { expect, it, vi } from 'vitest'
import { useRetryFocus } from '@/hooks/useRetryFocus'

function Region({ error, pending, retry }: { error: boolean; pending: boolean; retry: () => void }) {
  const heading = useRef<HTMLHeadingElement>(null)
  const { buttonRef, showError, retry: retryRead } = useRetryFocus({ error, pending, retry }, () => heading.current?.focus())
  return <>
    <h2 ref={heading} tabIndex={-1}>List</h2>
    {showError && <button type="button" ref={buttonRef}
      aria-disabled={pending} onClick={retryRead}>Retry</button>}
    <button type="button">Keep working</button>
  </>
}

it('keeps the retry focus through waiting and failure, then hands off after success', () => {
  const retry = vi.fn()
  const { rerender } = render(<Region error pending={false} retry={retry} />)
  const button = screen.getByRole('button', { name: 'Retry' })
  act(() => button.focus())
  fireEvent.click(button)
  rerender(<Region error pending retry={retry} />)
  expect(button).toHaveFocus()
  fireEvent.click(button)
  expect(retry).toHaveBeenCalledTimes(1)
  rerender(<Region error pending={false} retry={retry} />)
  expect(button).toHaveFocus()
  expect(button).toHaveAttribute('aria-disabled', 'false')

  fireEvent.click(button)
  rerender(<Region error pending retry={retry} />)
  rerender(<Region error={false} pending={false} retry={retry} />)
  expect(screen.getByRole('heading', { name: 'List' })).toHaveFocus()
  expect(button).not.toBeInTheDocument()
})

it('leaves focus where the user moved it during a retry', () => {
  const retry = vi.fn()
  const { rerender } = render(<Region error pending={false} retry={retry} />)
  const button = screen.getByRole('button', { name: 'Retry' })
  const other = screen.getByRole('button', { name: 'Keep working' })
  act(() => button.focus())
  fireEvent.click(button)
  rerender(<Region error pending retry={retry} />)
  act(() => other.focus())
  rerender(<Region error={false} pending={false} retry={retry} />)
  expect(other).toHaveFocus()
})

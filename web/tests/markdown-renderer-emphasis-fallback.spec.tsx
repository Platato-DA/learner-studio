import { render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'

import MarkdownRenderer from '@/components/common/MarkdownRenderer'

it('never uses a standalone emphasis label as the lazy Markdown placeholder', async () => {
  const { container } = render(<MarkdownRenderer content={'**Source excerpt**\n\n**模型讲解**\n\nFriction slows motion.'} />)

  // The fallback is intentionally fast, but it is still reader-facing text:
  // standalone bold markers must not be exposed as source syntax before the
  // Markdown bundle arrives.
  expect(container.textContent).toContain('Source excerpt')
  expect(container.textContent).toContain('模型讲解')
  expect(container.textContent).not.toContain('**')

  expect((await screen.findByText('Source excerpt')).tagName).toBe('STRONG')
  expect((await screen.findByText('模型讲解')).tagName).toBe('STRONG')
})

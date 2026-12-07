import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'

import SettingsNav from '@/components/settings/SettingsNav'

const mocks = vi.hoisted(() => ({ pathname: '/settings/llm' }))

vi.mock('next/navigation', () => ({
  usePathname: () => mocks.pathname,
}))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: { language: 'en' },
  }),
}))
vi.mock('@/shared/ui/Tooltip', () => ({
  default: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))
vi.mock('@/features/settings/navigation/SettingsAccessProvider', () => ({
  useSettingsAccess: () => ({
    resolved: true,
    hideAdminOnly: false,
    showLearnerOnly: true,
    showGuardianOnly: true,
  }),
}))

it('shows exactly five keyboard-operable groups and expands only the active one by default', () => {
  mocks.pathname = '/settings/llm'
  render(<SettingsNav />)

  const groups = [
    'Models & connections',
    'Learning preferences',
    'Data & privacy',
    'Appearance & language',
    'About',
  ]
  expect(screen.getAllByRole('button').map(button => button.textContent)).toEqual(groups)
  expect(screen.getByRole('button', { name: 'Models & connections' })).toHaveAttribute('aria-expanded', 'true')
  for (const name of groups.slice(1)) {
    expect(screen.getByRole('button', { name })).toHaveAttribute('aria-expanded', 'false')
  }
  expect(screen.getByRole('link', { name: 'Language models' })).toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'Conversation' })).not.toBeInTheDocument()
})

it('expands collapsed groups from the keyboard and search shows matching leaves directly', () => {
  mocks.pathname = '/settings/general'
  render(<SettingsNav />)

  const learning = screen.getByRole('button', { name: 'Learning preferences' })
  expect(learning).toHaveAttribute('aria-expanded', 'false')
  fireEvent.keyDown(learning, { key: 'Enter' })
  fireEvent.click(learning)
  expect(learning).toHaveAttribute('aria-expanded', 'true')
  expect(screen.getByRole('link', { name: 'Conversation' })).toBeInTheDocument()

  fireEvent.change(screen.getByRole('textbox', { name: 'Search settings' }), {
    target: { value: 'embedding' },
  })
  expect(screen.getByRole('link', { name: 'Knowledge retrieval models' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Models & connections' })).not.toBeInTheDocument()
})

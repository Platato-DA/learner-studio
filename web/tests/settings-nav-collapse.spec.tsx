import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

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

afterEach(() => { vi.unstubAllEnvs() })

it('with setup v1 disabled shows exactly five keyboard-operable groups and expands only the active one by default', () => {
  vi.stubEnv('NEXT_PUBLIC_LEARNER_STUDIO_MODEL_SETUP_V1', '0')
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

it('uses one summary link for a deep link and clears a targeted search after selection', () => {
  vi.stubEnv('NEXT_PUBLIC_LEARNER_STUDIO_MODEL_SETUP_V1', '1')
  mocks.pathname = '/settings/embedding'
  const navigate = vi.fn()
  render(<SettingsNav onNavigate={navigate} />)
  const overview = () => screen.getByRole('link', { name: 'Models & connections' })
  expect(overview()).toHaveAttribute('href', '/settings/model-setup')
  expect(overview()).toHaveAttribute('aria-current', 'location')
  expect(screen.getAllByRole('link')).toHaveLength(1)
  const search = screen.getByRole('textbox')
  fireEvent.change(search, { target: { value: '模型与连接' } })
  expect(screen.getAllByRole('link')).toEqual([overview()])
  fireEvent.change(search, { target: { value: 'embedding' } })
  const result = screen.getByRole('link', { name: 'Knowledge retrieval models' })
  expect(result).toHaveAttribute('aria-current', 'page')
  result.addEventListener('click', event => event.preventDefault())
  fireEvent.click(result)
  expect(navigate).toHaveBeenCalledWith(true)
  expect(search).toHaveValue('')
  expect(screen.getAllByRole('link')).toEqual([overview()])
})

it('finds Data & privacy from credential, photo and scan search terms', () => {
  mocks.pathname = '/settings/general'
  render(<SettingsNav />)
  const search = screen.getByRole('textbox', { name: 'Search settings' })
  for (const term of ['密钥', '照片', '扫描']) {
    fireEvent.change(search, { target: { value: term } })
    expect(screen.getByRole('link', { name: 'Data & privacy' })).toHaveAttribute('href', '/settings/data-migration')
  }
})

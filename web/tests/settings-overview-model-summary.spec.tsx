import { render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import SettingsOverview from '@/components/settings/SettingsOverview'

const fixture = vi.hoisted(() => ({ enabled: true, catalogEditable: true }))

vi.mock('next/link', () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))
vi.mock('@/lib/studio-setup-api', () => ({
  modelSetupV1Enabled: () => fixture.enabled,
}))
vi.mock('@/features/settings/store', () => ({
  RESPONSE_LANGUAGE_OPTIONS: [{ value: 'auto', label: 'Auto' }],
  useUiSettings: () => ({
    language: 'en',
    responseLanguage: 'auto',
    updateLanguage: vi.fn(),
    updateResponseLanguage: vi.fn(),
  }),
}))
vi.mock('@/features/settings/store/SettingsStore', () => ({
  useSettings: () => ({ catalogEditable: fixture.catalogEditable, reloadSettings: vi.fn() }),
}))
vi.mock('@/components/settings/ModelConnectionSummary', () => ({
  default: () => <div data-testid="model-summary">connection summary</div>,
}))
vi.mock('@/components/settings/AgentSetupHelp', () => ({
  default: () => <p>setup help</p>,
}))
vi.mock('@/components/settings/shared', () => ({
  SettingSection: ({ title, children }: { title: string; children: React.ReactNode }) => (
    <section>
      <h2>{title}</h2>
      {children}
    </section>
  ),
  SettingRow: ({ title, control }: { title: string; control: React.ReactNode }) => (
    <div>
      <span>{title}</span>
      {control}
    </div>
  ),
  SettingsPageHeader: ({ title, description }: { title: string; description: string }) => (
    <header>
      <h1>{title}</h1>
      <p>{description}</p>
    </header>
  ),
  selectClass: '',
  selectOptionClass: '',
}))
vi.mock('@/i18n/init', () => ({
  APP_LANGUAGES: [{ code: 'en', labelKey: 'English' }],
  isAppLanguage: (value: string) => value === 'en',
}))

beforeEach(() => {
  fixture.enabled = true
  fixture.catalogEditable = true
})

describe('SettingsOverview model setup v1', () => {
  it('shows one connection summary and folds legacy links under Advanced settings', () => {
    const { container } = render(<SettingsOverview />)
    expect(screen.getByTestId('model-summary')).toBeInTheDocument()
    const details = container.querySelector('details[data-settings-advanced]')
    expect(details).toBeInTheDocument()
    expect(details).not.toHaveAttribute('open')
    expect(within(details as HTMLElement).getByText('Advanced settings')).toBeInTheDocument()
    for (const href of [
      '/settings/connections',
      '/settings/llm',
      '/settings/status',
      '/settings/embedding',
      '/settings/search',
      '/settings/task-models',
      '/settings/voice',
      '/settings/multimodal',
      '/settings/network',
      '/studio/setup',
    ]) {
      expect(container.querySelectorAll(`a[href="${href}"]`)).toHaveLength(1)
    }
    expect(screen.getByText('Language')).toBeInTheDocument()
    expect(
      screen.getByText('Make DeepTutor feel at home. Preferences here are saved automatically.')
    ).toBeInTheDocument()
  })

  it('returns to the old overview without the summary when the flag is off', () => {
    fixture.enabled = false
    const { container } = render(<SettingsOverview />)
    expect(screen.queryByTestId('model-summary')).not.toBeInTheDocument()
    expect(container.querySelector('details[data-settings-advanced]')).not.toBeInTheDocument()
    expect(screen.getByText('Set up chat first')).toBeInTheDocument()
    expect(screen.getByText('Add more when you need it')).toBeInTheDocument()
    expect(container.querySelectorAll('a[href="/settings/llm"]')).toHaveLength(1)
    expect(container.querySelectorAll('a[href="/studio/setup"]')).toHaveLength(0)
  })
})

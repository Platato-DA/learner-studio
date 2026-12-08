import { render } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { AppShellProvider } from '@/context/AppShellContext'
import { apiFetch } from '@/lib/api'
import { getStoredTheme, setTheme, toggleTheme, THEME_STORAGE_KEY } from '@/lib/theme'

vi.mock('@/lib/api', () => ({
  apiFetch: vi.fn(),
  apiUrl: (path: string) => path,
}))

beforeEach(() => {
  localStorage.clear()
  document.documentElement.className = ''
})

it('preserves a legacy Glass selection even before either family preference has been saved', () => {
  localStorage.setItem(THEME_STORAGE_KEY, 'glass')
  toggleTheme('glass')
  expect(getStoredTheme()).toBe('snow')
  toggleTheme('snow')
  expect(getStoredTheme()).toBe('glass')
  expect(document.documentElement).toHaveClass('dark', 'theme-glass')
})

it('restores each family’s most recently selected palette', () => {
  setTheme('glass')
  setTheme('light')
  toggleTheme('light')
  expect(getStoredTheme()).toBe('glass')
  toggleTheme('glass')
  expect(getStoredTheme()).toBe('light')
  setTheme('dark')
  toggleTheme('dark')
  expect(getStoredTheme()).toBe('light')
  toggleTheme('light')
  expect(getStoredTheme()).toBe('dark')
  expect(document.documentElement).not.toHaveClass('theme-glass')
})

it('syncs the native titlebar through the desktop bridge without blocking theme application', () => {
  const invoke = vi.fn(() => Promise.reject(new Error('native window unavailable')))
  ;(window as typeof window & { __TAURI__?: unknown }).__TAURI__ = { core: { invoke } }
  try {
    setTheme('glass')
    expect(invoke).toHaveBeenCalledWith('desktop_set_window_theme', { theme: 'dark' })
    expect(document.documentElement).toHaveClass('dark', 'theme-glass')
    invoke.mockClear()
    setTheme('snow')
    expect(invoke).toHaveBeenCalledWith('desktop_set_window_theme', { theme: 'light' })
    expect(document.documentElement).toHaveClass('theme-snow')
  } finally {
    delete (window as typeof window & { __TAURI__?: unknown }).__TAURI__
  }
})

it('syncs a stored dark-family theme to the native titlebar on cold mount without any toggle', () => {
  localStorage.setItem(THEME_STORAGE_KEY, 'glass')
  vi.mocked(apiFetch).mockReturnValue(new Promise<Response>(() => {}))
  const invoke = vi.fn(() => Promise.resolve(null))
  ;(window as typeof window & { __TAURI__?: unknown }).__TAURI__ = { core: { invoke } }
  try {
    render(<AppShellProvider><div /></AppShellProvider>)
    expect(invoke).toHaveBeenCalledWith('desktop_set_window_theme', { theme: 'dark' })
    expect(document.documentElement).toHaveClass('dark', 'theme-glass')
  } finally {
    delete (window as typeof window & { __TAURI__?: unknown }).__TAURI__
  }
})

it('syncs a stored light-family theme to the native titlebar on cold mount without any toggle', () => {
  localStorage.setItem(THEME_STORAGE_KEY, 'snow')
  vi.mocked(apiFetch).mockReturnValue(new Promise<Response>(() => {}))
  const invoke = vi.fn(() => Promise.resolve(null))
  ;(window as typeof window & { __TAURI__?: unknown }).__TAURI__ = { core: { invoke } }
  try {
    render(<AppShellProvider><div /></AppShellProvider>)
    expect(invoke).toHaveBeenCalledWith('desktop_set_window_theme', { theme: 'light' })
    expect(document.documentElement).toHaveClass('theme-snow')
    expect(document.documentElement).not.toHaveClass('dark')
  } finally {
    delete (window as typeof window & { __TAURI__?: unknown }).__TAURI__
  }
})

it('stays a no-op on cold mount in a plain browser without the desktop bridge', () => {
  localStorage.setItem(THEME_STORAGE_KEY, 'dark')
  vi.mocked(apiFetch).mockReturnValue(new Promise<Response>(() => {}))
  render(<AppShellProvider><div /></AppShellProvider>)
  expect(document.documentElement).toHaveClass('dark')
  expect((window as typeof window & { __TAURI__?: unknown }).__TAURI__).toBeUndefined()
})

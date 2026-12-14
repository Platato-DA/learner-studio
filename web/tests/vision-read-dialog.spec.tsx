import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { VisionReadDialog } from '@/features/learner-studio/VisionReadDialog'
import type { LLMOption, LLMOptionsResponse } from '@/lib/llm-options'

const fixture = vi.hoisted(() => ({ options: vi.fn() }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: { language: 'zh', resolvedLanguage: 'zh' },
  }),
}))
vi.mock('@/lib/llm-options', () => ({ listLLMOptions: () => fixture.options() }))

const option = (changes: Partial<LLMOption> = {}): LLMOption => ({
  profile_id: 'p1',
  model_id: 'm1',
  profile_name: '阿里百炼',
  model_name: 'qwen-vl-max',
  model: 'qwen-vl-max',
  provider: 'dashscope',
  provider_label: 'Alibaba Cloud',
  supports_vision: true,
  is_local: false,
  is_active_default: true,
  credential_configured: true,
  vision_recipient: 'a'.repeat(64),
  ...changes,
})

const payload = (options: LLMOption[], active: { profile_id: string; model_id: string } | null = null): LLMOptionsResponse => ({
  active,
  options,
})

beforeEach(() => {
  vi.clearAllMocks()
  fixture.options.mockResolvedValue(payload([]))
})

describe('VisionReadDialog model disclosure', () => {
  it('names the active cloud vision model with its provider and cloud nature', async () => {
    fixture.options.mockResolvedValue(payload([option()], { profile_id: 'p1', model_id: 'm1' }))
    render(<VisionReadDialog filename="lecture.pdf" page={2} onConfirm={() => {}} onCancel={() => {}} />)
    const dialog = await screen.findByRole('alertdialog')
    expect(dialog).toHaveTextContent('将使用「qwen-vl-max」· Alibaba Cloud 识别')
    expect(dialog).toHaveTextContent('云端模型，图片会发送到该服务商')
  })

  it('identifies a local loopback recipient', async () => {
    fixture.options.mockResolvedValue(payload([
      option({ provider: 'ollama', provider_label: 'Ollama', model_name: 'qwen3-vl', is_local: true }),
    ], { profile_id: 'p1', model_id: 'm1' }))
    render(<VisionReadDialog filename="lecture.pdf" page={2} onConfirm={() => {}} onCancel={() => {}} />)
    const dialog = await screen.findByRole('alertdialog')
    expect(dialog).toHaveTextContent('本地模型，图片将发送到本机回环地址')
    expect(dialog).not.toHaveTextContent('云端模型')
  })

  it('falls back to the first configured model when nothing is active', async () => {
    fixture.options.mockResolvedValue(payload([
      option({ model_name: 'first-vl' }),
      option({ profile_id: 'p2', model_id: 'm2', model_name: 'second-vl' }),
    ]))
    render(<VisionReadDialog filename="lecture.pdf" page={2} onConfirm={() => {}} onCancel={() => {}} />)
    const dialog = await screen.findByRole('alertdialog')
    expect(dialog).toHaveTextContent('first-vl')
    expect(dialog).not.toHaveTextContent('second-vl')
  })

  it('warns that nothing has been sent when the model cannot read images, linking settings', async () => {
    fixture.options.mockResolvedValue(payload([
      option({ model_name: 'text-only', supports_vision: false }),
    ], { profile_id: 'p1', model_id: 'm1' }))
    render(<VisionReadDialog filename="lecture.pdf" page={2} onConfirm={() => {}} onCancel={() => {}} />)
    const dialog = await screen.findByRole('alertdialog')
    expect(dialog).toHaveTextContent('当前模型「text-only」不支持读取图片，目前不会发送任何内容')
    expect(dialog).not.toHaveTextContent('将使用')
    const link = screen.getByRole('link', { name: '前往模型设置' })
    expect(link).toHaveAttribute('href', expect.stringContaining('/settings/llm'))
  })

  it('warns that nothing has been sent when the model credential is not connected', async () => {
    fixture.options.mockResolvedValue(payload([
      option({ model_name: 'no-key-vl', credential_configured: false }),
    ], { profile_id: 'p1', model_id: 'm1' }))
    render(<VisionReadDialog filename="lecture.pdf" page={2} onConfirm={() => {}} onCancel={() => {}} />)
    const dialog = await screen.findByRole('alertdialog')
    expect(dialog).toHaveTextContent('当前模型「no-key-vl」尚未连接，目前不会发送任何内容')
    expect(screen.getByRole('link', { name: '前往模型设置' })).toBeInTheDocument()
  })

  it('warns that nothing has been sent when no model is configured at all', async () => {
    fixture.options.mockResolvedValue(payload([]))
    render(<VisionReadDialog filename="lecture.pdf" page={2} onConfirm={() => {}} onCancel={() => {}} />)
    const dialog = await screen.findByRole('alertdialog')
    expect(dialog).toHaveTextContent('还没有配置可读取图片的模型，目前不会发送任何内容')
    expect(screen.getByRole('link', { name: '前往模型设置' })).toBeInTheDocument()
  })

  it('still confirms through the explicit button', async () => {
    fixture.options.mockResolvedValue(payload([option()], { profile_id: 'p1', model_id: 'm1' }))
    const onConfirm = vi.fn()
    render(<VisionReadDialog filename="lecture.pdf" page={2} onConfirm={onConfirm} onCancel={() => {}} />)
    fireEvent.click(await screen.findByRole('button', { name: '发送并读取' }))
    expect(onConfirm).toHaveBeenCalledExactlyOnceWith('a'.repeat(64))
  })

  it.each([
    payload([]),
    payload([option({ credential_configured: false })]),
    payload([option({ credential_configured: undefined })]),
    payload([option({ supports_vision: undefined })]),
    payload([option({ supports_vision: false })]),
    payload([option({ is_local: undefined })]),
    payload([option({ vision_recipient: undefined })]),
    payload([option({ vision_recipient: 'incomplete' })]),
    payload([option()], { profile_id: 'different', model_id: 'm1' }),
  ])('disables unknown or unusable recipients (#%#)', async data => {
    fixture.options.mockResolvedValue(data)
    const onConfirm = vi.fn()
    render(<VisionReadDialog filename="photo.jpg" onConfirm={onConfirm} onCancel={() => {}} />)
    expect(await screen.findByRole('link')).toHaveAttribute('href', expect.stringContaining('/settings/llm'))
    const button = screen.getByRole('button', { name: '发送并读取' })
    expect(button).toBeDisabled()
    fireEvent.click(button)
    expect(onConfirm).not.toHaveBeenCalled()
  })

  it('stays closed to submission during loading and failure, and requires a click after retry', async () => {
    const pending = Promise.withResolvers<LLMOptionsResponse>()
    fixture.options.mockReturnValueOnce(pending.promise).mockResolvedValueOnce(payload([option()]))
    const onConfirm = vi.fn()
    render(<VisionReadDialog filename="photo.jpg" onConfirm={onConfirm} onCancel={() => {}} />)
    const button = screen.getByRole('button', { name: '发送并读取' })
    expect(button).toBeDisabled()
    expect(screen.getByRole('status')).toHaveTextContent('正在确认')
    fireEvent.click(button)
    pending.reject(new Error('offline'))
    expect(await screen.findByRole('alert')).toHaveTextContent('无法加载模型信息')
    expect(button).toBeDisabled()
    fireEvent.click(button)
    fireEvent.click(screen.getByRole('button', { name: '重试' }))
    await waitFor(() => expect(button).toBeEnabled())
    expect(onConfirm).not.toHaveBeenCalled()
    fireEvent.click(button)
    expect(onConfirm).toHaveBeenCalledExactlyOnceWith('a'.repeat(64))
  })

  it('keeps keyboard focus on Cancel while Retry is removed and when the model becomes ready', async () => {
    const user = userEvent.setup()
    const loading = Promise.withResolvers<LLMOptionsResponse>()
    fixture.options.mockRejectedValueOnce(new Error('503')).mockReturnValueOnce(loading.promise)
    const onConfirm = vi.fn()
    const onCancel = vi.fn()
    render(<VisionReadDialog filename="photo.jpg" onConfirm={onConfirm} onCancel={onCancel} />)
    const retry = await screen.findByRole('button', { name: '重试' })
    const cancel = screen.getByRole('button', { name: 'Cancel' })
    expect(cancel).toHaveFocus()
    await user.tab({ shift: true })
    expect(retry).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(screen.getByRole('status')).toHaveTextContent('正在确认')
    expect(cancel).toHaveFocus()
    loading.resolve(payload([option({ model_name: 'Vision', model: 'vision-v2' })]))
    expect(await screen.findByText(/vision-v2/)).toHaveTextContent('Vision')
    expect(screen.getByRole('button', { name: '发送并读取' })).toBeEnabled()
    expect(cancel).toHaveFocus()
    expect(onConfirm).not.toHaveBeenCalled()
    expect(onCancel).not.toHaveBeenCalled()
  })

  it('shows the disclosure on the photo branch too', async () => {
    fixture.options.mockResolvedValue(payload([option()], { profile_id: 'p1', model_id: 'm1' }))
    render(<VisionReadDialog filename="photo.jpg" onConfirm={() => {}} onCancel={() => {}} />)
    const dialog = await screen.findByRole('alertdialog')
    expect(dialog).toHaveTextContent('将使用「qwen-vl-max」')
  })
})

import { fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { expect, it } from 'vitest'
import { StudyField } from '@/components/manual-study/shared'

it('keeps restored textarea content out of its exact accessible label and associates help as a description', () => {
  const restored = '这是刷新后恢复的草稿正文。\n它不能成为控件名称的一部分。'
  render(<StudyField label="你的作答" hint="请独立填写回答。"><textarea defaultValue={restored} /></StudyField>)
  const input = screen.getByRole('textbox', { name: '你的作答' }) as HTMLTextAreaElement
  expect(screen.getByLabelText('你的作答', { exact: true })).toBe(input)
  expect(input).toHaveValue(restored)
  expect(input.textContent).toBe(restored)
  expect(input).toHaveAccessibleName('你的作答')
  expect(input).toHaveAccessibleDescription('请独立填写回答。')
  expect(input.labels).toHaveLength(1)
  expect(input.labels?.[0].textContent).toBe('你的作答')
  expect(input.labels?.[0]).not.toContainElement(input)
  expect(input.labels?.[0].htmlFor).toBe(input.id)
})

it('preserves explicit control IDs, existing descriptions and input behavior', () => {
  function Editor() {
    const [value, setValue] = useState('恢复的笔记')
    return <><p id="existing-help">已有说明。</p><StudyField label="笔记标题" hint="可以随时修改。"><input id="note-title" aria-describedby="existing-help" value={value} onChange={event => setValue(event.target.value)} /></StudyField></>
  }
  render(<Editor />)
  const input = screen.getByRole('textbox', { name: '笔记标题' })
  expect(input.id).toBe('note-title')
  expect(input.getAttribute('aria-describedby')).toBe('existing-help note-title-hint')
  expect(input).toHaveAccessibleDescription('已有说明。 可以随时修改。')
  fireEvent.change(input, { target: { value: '修改后的笔记' } })
  expect(input).toHaveValue('修改后的笔记')
})

it('gives multiple editors unique stable control IDs across edits and rerenders', () => {
  function Fields({ hint }: { hint?: string }) {
    return <><StudyField label="第一份回答" hint={hint}><textarea defaultValue="第一份草稿" /></StudyField><StudyField label="第二份回答"><textarea defaultValue="第二份草稿" /></StudyField></>
  }
  const mounted = render(<Fields hint="初始说明" />)
  const first = screen.getByRole('textbox', { name: '第一份回答' })
  const second = screen.getByRole('textbox', { name: '第二份回答' })
  const firstId = first.id
  expect(firstId).toBeTruthy()
  expect(second.id).not.toBe(firstId)
  fireEvent.change(first, { target: { value: '编辑后草稿' } })
  mounted.rerender(<Fields hint="新说明" />)
  expect(screen.getByLabelText('第一份回答', { exact: true }).id).toBe(firstId)
  expect(first).toHaveAccessibleName('第一份回答')
  expect(first).toHaveAccessibleDescription('新说明')
  expect(second).not.toHaveAttribute('aria-describedby')
})

import { useState, type ComponentProps } from 'react'
import { act, fireEvent, render, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import fc from 'fast-check'
import { expect, it, vi } from 'vitest'
import Modal from '@/components/common/Modal'
import CourseDialog from '@/components/courses/CourseDialog'
import MobileTabs from '@/components/layout/MobileTabs'
import StudioNavigation from '@/components/layout/StudioNavigation'
import { STUDIO_ROUTE_OWNER_TABLE } from '@/components/layout/studio-navigation'
import { STUDIO_ROUTE_CHANGED } from '@/hooks/useCloseOnNavigation'
import { DEFAULT_COURSE_COLORS } from '@/lib/courses-api'
import en from '@/locales/en/app.json'
import zh from '@/locales/zh/app.json'
import commonEn from '@/locales/en/common.json'
import commonZh from '@/locales/zh/common.json'

const location = vi.hoisted(() => ({ path: '/studio' }))
vi.mock('next/navigation', () => ({ usePathname: () => location.path, useSearchParams: () => new URLSearchParams() }))
vi.mock('next/link', () => ({ default: (props: ComponentProps<'a'>) => <a {...props} /> }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ i18n: { language: 'en' }, t: (key: string) => key }) }))
vi.mock('@/context/AppShellContext', () => ({ useAppShell: () => ({ theme: 'snow' }) }))

const paths = fc.constantFrom(...STUDIO_ROUTE_OWNER_TABLE.filter(rule => rule.owner && rule.prefix !== '/studio/setup').map(rule => rule.prefix))
const segment = fc.stringMatching(/^[a-z0-9-]{1,18}$/)

it('P11 identifies one current primary action per navigation surface on student routes', () => {
  fc.assert(fc.property(paths, fc.array(segment, { maxLength: 3 }), (base, tail) => {
    location.path = [base, ...tail].join('/')
    const surface = render(<><StudioNavigation open={false} onOpen={() => undefined} opener={null} /><MobileTabs onOpen={() => undefined} /></>)
    try {
      for (const nav of within(surface.container).getAllByRole('navigation')) {
        expect(nav.querySelectorAll('[aria-current="page"]')).toHaveLength(1)
        const links = Array.from(nav.querySelectorAll('a[href]'), link => link.getAttribute('href'))
        expect(new Set(links).size).toBe(links.length)
      }
    } finally {
      surface.unmount()
    }
  }), { numRuns: 40 })
})

it('P11 requires matching keys, visible messages and interpolation variables for every bilingual app and common resource', () => {
  const fields = (text: string) => [...new Set([...text.matchAll(/{{\s*([\w.]+)\s*}}/g)].map(match => match[1]))].sort()
  for (const [english, chinese] of [[en, zh], [commonEn, commonZh]] as [Record<string,string>, Record<string,string>][]) {
    expect(Object.keys(chinese).sort()).toEqual(Object.keys(english).sort())
    for (const [key, value] of Object.entries(english)) {
      expect(value.trim(), key).not.toBe('')
      expect(chinese[key].trim(), key).not.toBe('')
      expect(fields(chinese[key]), key).toEqual(fields(value))
      expect(chinese[key], key).not.toMatch(/Choose File|Microphone permission denied|Pro Vide Writing/i)
    }
  }
})

function DialogFixture() {
  const [open, setOpen] = useState(false)
  return <><button type="button" onClick={() => setOpen(true)}>Show</button>
    <Modal isOpen={open} title="Materials" onClose={() => setOpen(false)}>Original pages</Modal></>
}

it('P11 closes the current modal after committed navigation or Back across action sequences', () => {
  fc.assert(fc.property(fc.array(fc.constantFrom('open', 'navigate', 'query', 'back', 'hash'), { minLength: 1, maxLength: 12 }), actions => {
    const surface = render(<DialogFixture />)
    const ui = within(surface.container)
    try {
      for (const [index, action] of actions.entries()) {
        if (action === 'open') {
          fireEvent.click(ui.getByText('Show'))
          expect(ui.getByRole('dialog')).toBeInTheDocument()
        } else {
          act(() => {
            if (action === 'navigate') {
              window.history.replaceState({}, '', `/courses/unit-${index}/${actions.length}`)
              window.dispatchEvent(new Event(STUDIO_ROUTE_CHANGED))
            } else if (action === 'query') {
              window.history.replaceState({}, '', '?tab=' + index)
              window.dispatchEvent(new Event(STUDIO_ROUTE_CHANGED))
            } else if (action === 'hash') {
              window.history.replaceState({}, '', '#page-' + index)
              window.dispatchEvent(new Event('hashchange'))
            } else window.dispatchEvent(new PopStateEvent('popstate'))
          })
          expect(ui.queryByRole('dialog')).toBeNull()
        }
      }
    } finally {
      surface.unmount()
      window.history.replaceState({}, '', '/')
    }
  }), { numRuns: 35 })
})

it('P11 selects course colours with native radio keys and leaves one checked item', async () => {
  await fc.assert(fc.asyncProperty(fc.array(fc.constantFrom('ArrowLeft', 'ArrowRight'), { minLength: 1, maxLength: 7 }), async keys => {
    const user = userEvent.setup()
    const surface = render(<CourseDialog open onClose={() => undefined} onSave={async () => undefined} />)
    try {
      await user.click(within(surface.container).getByText('More options'))
      const group = within(surface.container).getByRole('radiogroup')
      const radios = within(group).getAllByRole('radio')
      radios[0].focus()
      let expected = 0
      for (const key of keys) {
        await user.keyboard(`{${key}}`)
        expected = (expected + (key === 'ArrowRight' ? 1 : -1) + radios.length) % radios.length
        expect(within(group).getAllByRole('radio', { checked: true })).toEqual([radios[expected]])
      }
      expect(radios).toHaveLength(DEFAULT_COURSE_COLORS.length)
    } finally { surface.unmount() }
  }), { numRuns: 12 })
})

it('P11 selects the title on returning by Tab and asks before discarding the edited course', async () => {
  const user = userEvent.setup({ delay: null })
  const leave = vi.fn()
  const surface = render(<CourseDialog open initialName="Initial course" onClose={leave} onSave={async () => undefined} />)
  const title = within(surface.container).getByRole('textbox', { name: 'Course name' }) as HTMLInputElement
  await waitFor(() => expect(title).toHaveFocus())
  await user.clear(title)
  await user.type(title, 'Different title')
  await user.tab()
  await user.tab({ shift: true })
  expect(title).toHaveFocus()
  expect([title.selectionStart, title.selectionEnd]).toEqual([0, title.value.length])
  await user.keyboard('{Escape}')
  const confirm = within(surface.container).getByRole('alertdialog')
  await user.click(within(confirm).getByRole('button', { name: 'Keep editing' }))
  expect(title).toHaveValue('Different title')
  expect(leave).not.toHaveBeenCalled()
  await user.keyboard('{Escape}')
  await user.click(within(surface.container).getByRole('button', { name: 'Discard changes' }))
  expect(leave).toHaveBeenCalledTimes(1)
})

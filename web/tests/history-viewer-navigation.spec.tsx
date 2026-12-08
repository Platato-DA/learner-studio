import { act, fireEvent, render, screen } from '@testing-library/react'
import fc from 'fast-check'
import { expect, it, vi } from 'vitest'
import KbFilePreview from '@/components/knowledge/KbFilePreview'
import MathAnimatorViewer from '@/components/math-animator/MathAnimatorViewer'
import VisualizationViewer from '@/components/visualize/VisualizationViewer'
import { STUDIO_ROUTE_CHANGED } from '@/hooks/useCloseOnNavigation'
import { extractMathAnimatorResult } from '@/lib/math-animator-types'
import { extractVisualizeResult } from '@/lib/visualize-types'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }))

type Action = 'query' | 'hash' | 'back'
const names = fc.stringMatching(/^[a-z]{1,12}$/)
const actions = fc.array(fc.constantFrom<Action>('query', 'hash', 'back'), { minLength: 1, maxLength: 5 })

function navigate(action: Action, step: number) {
  act(() => {
    if (action === 'query') {
      window.history.replaceState({}, '', '?section=' + step)
      window.dispatchEvent(new Event(STUDIO_ROUTE_CHANGED))
    } else if (action === 'hash') {
      window.history.replaceState({}, '', '#item-' + step)
      window.dispatchEvent(new HashChangeEvent('hashchange'))
    } else {
      window.dispatchEvent(new PopStateEvent('popstate'))
    }
  })
}

it.each(['knowledge file', 'saved diagram', 'saved math image'] as const)(
  'P11 returns %s to its original inline view without losing historical content',
  (surface) => {
    fc.assert(fc.property(names, actions, (name, sequence) => {
      const kind = surface === 'knowledge file' ? 'pdf' : 'png'
      const filename = name + '.' + kind
      const url = '/files/archive/' + filename
      const code = '<svg xmlns="http://www.w3.org/2000/svg"><text>' + name + '</text></svg>'
      const visual = extractVisualizeResult({ render_type: 'svg', code: { language: 'svg', content: code } })!
      const math = extractMathAnimatorResult({
        output_mode: 'image', artifacts: [{ type: 'image', filename, url }], code: { language: 'python', content: 'print("' + name + '")' },
      })!
      window.history.replaceState({}, '', surface === 'knowledge file' ? '/knowledge-bases/archive' : '/chat/saved')
      const view = render(surface === 'knowledge file'
        ? <KbFilePreview source={{ filename, url }} />
        : surface === 'saved diagram' ? <VisualizationViewer result={visual} /> : <MathAnimatorViewer result={math} />)
      const currentOverlay = () => surface === 'knowledge file'
        ? screen.queryByRole('button', { name: 'Exit fullscreen' })
        : surface === 'saved diagram' ? screen.queryByRole('button', { name: 'Close' })
        : screen.queryByAltText('Fullscreen math animation output')
      try {
        if (surface === 'saved diagram') fireEvent.click(screen.getByRole('button', { name: 'Show code' }))
        const inline = surface === 'knowledge file' ? screen.getByRole('link', { name: 'Download' })
          : surface === 'saved diagram' ? screen.getByText(code, { selector: 'code' }) : screen.getByAltText(filename)
        const originalOverflow = document.body.style.overflow
        for (const [step, action] of sequence.entries()) {
          fireEvent.click(screen.getByRole('button', { name: /Fullscreen$/ }))
          expect(currentOverlay()).toBeInTheDocument()
          navigate(action, step + 1)
          expect(currentOverlay()).toBeNull()
          expect(inline).toBeInTheDocument()
          if (surface === 'knowledge file') expect(inline.getAttribute('href')).toContain(url)
          if (surface === 'saved diagram') expect(inline.textContent).toBe(code)
          if (surface === 'saved math image') expect(inline.getAttribute('src')).toContain(url)
          expect(document.body.style.overflow).toBe(originalOverflow)
        }
      } finally {
        view.unmount()
        window.history.replaceState({}, '', '/')
      }
    }), { numRuns: 8, examples: [['archived', ['query', 'hash', 'back']]] })
  },
)

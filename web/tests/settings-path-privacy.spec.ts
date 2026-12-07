import { expect, it } from 'vitest'
import { folderPreview, shortenHomePaths } from '@/features/settings/components/local-path'

it.each([
  [['', 'Users', 'example', 'Downloads', 'notes'].join('/'), '~/Downloads/notes'],
  [['', 'home', 'example', 'course', 'tmp', 'files'].join('/'), '~/…/files'],
  [['C:', 'Users', 'Example Owner', 'Documents', 'notes'].join('\\'), '~/Documents/notes'],
  [['', 'srv', 'studio', 'notes'].join('/'), '…/notes'],
])('keeps the account out of the default folder display', (original, expected) => {
  expect(folderPreview(original)).toBe(expected)
  expect(shortenHomePaths('Cannot read ' + original)).not.toMatch(/example/i)
})

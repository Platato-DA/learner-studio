import assert from 'node:assert/strict'
import test from 'node:test'
import {
  courseWorkbenchHref, studyDeskCourseRedirect,
  studyDeskIndexRedirect,
  studyDeskQueryString,
  studyLibraryHref,
} from '../lib/study-desk-routes'

import { courseReturnHref, courseSourceHref, deskConversationHref, firstSessionHref } from '../lib/workbench-routes'
import { readImportIntent } from '../lib/workbench-entry'

test('course libraries link directly to their course route', () => {
  assert.equal(
    studyLibraryHref('course:logic', 'study'),
    '/courses/logic?dt_workspace=study'
  )
  assert.equal(
    studyLibraryHref('course:logic 101', 'study', 'session-1'),
    '/courses/logic%20101?conversation=session-1&dt_workspace=study'
  )
})

test('non-course libraries keep their direct study-desk deep link', () => {
  assert.equal(
    studyLibraryHref('notebook:logic notes', 'study', 'session-1'),
    '/study-desk/notebook%3Alogic%20notes?conversation=session-1&dt_workspace=study'
  )
})

test('study-desk redirects preserve scalar and repeated query parameters', () => {
  const query = studyDeskQueryString({
    dt_workspace: 'study',
    conversation: 'session 1',
    tag: ['a', 'b'],
    ignored: undefined,
  })
  assert.equal(query, 'dt_workspace=study&conversation=session+1&tag=a&tag=b')
  assert.equal(studyDeskIndexRedirect(query), `/courses?${query}`)
  assert.equal(studyDeskIndexRedirect(''), '/courses')
  assert.equal(
    studyDeskCourseRedirect('course:logic 101', query),
    `/courses/logic%20101?${query}`
  )
  assert.equal(studyDeskCourseRedirect('notebook:logic', query), null)
  assert.equal(studyDeskCourseRedirect('course:', query), null)
})


test('the explicit workbench from course chat opens the library and keeps workspace scope', () => {
  const href = new URL(courseWorkbenchHref('logic 101', 'study'), 'https://local.invalid')
  assert.equal(href.pathname, '/study-desk/course%3Alogic%20101')
  assert.equal(href.searchParams.get('dt_workspace'), 'study')
  assert.equal(studyDeskCourseRedirect('course:logic 101', href.searchParams.toString()), null)
})

test('explicit desk selection preserves the host, workspace and valid answer without double encoding', () => {
  assert.equal(courseWorkbenchHref('logic 101', 'study', 'S1', 4),
    '/study-desk/course%3Alogic%20101?view=desk&conversation=S1&answer=4&dt_workspace=study')
  assert.equal(deskConversationHref('course:C', 'W', 'S1'), '/study-desk/course%3AC?view=desk&conversation=S1&dt_workspace=W')
  assert.equal(deskConversationHref('kb:K', 'W', 'S1'), studyLibraryHref('kb:K', 'W', 'S1'))
  for (const invalid of [0, -1, 1.2, Number.MAX_SAFE_INTEGER + 1]) {
    assert.equal(courseWorkbenchHref('C', 'W', 'S1', invalid), courseWorkbenchHref('C', 'W', 'S1'))
  }
})

test('first admission keeps a source and draft, strips consumed targets, never rewrites a desk URL', () => {
  const query = new URLSearchParams('material=M%2B&version=v1&page=2&conversation=S&answer=3&extra=bad')
  const back = courseReturnHref('C', 'W', query, '#materials')
  assert.equal(back, '/courses/C?material=M%2B&version=v1&page=2&dt_workspace=W#materials')
  const first = courseSourceHref({ kind: 'page', courseId: 'C', materialId: 'M+', version: 'v1', page: 2 }, 'W')
  const draft = '12345678-1234-1234-1234-123456789abc'
  const result = new URL(firstSessionHref(first + '&draft=' + draft + '&extra=bad#source', 'W', 'course:C', 'S')!, 'http://localhost')
  assert.equal(result.pathname, '/chat/S')
  assert.equal(result.searchParams.get('return'), back)
  assert.equal(result.searchParams.get('bench'), 'source')
  assert.equal(result.searchParams.get('material'), 'M+')
  assert.equal(result.searchParams.get('draft'), draft)
  assert.equal(result.searchParams.has('extra'), false)
  assert.equal(result.hash, '#source')
  assert.equal(firstSessionHref(courseWorkbenchHref('C', 'W'), 'W', 'course:C', 'S'), null)
  assert.equal(firstSessionHref('/studio?conversation=existing', 'W', 'course:C', 'S'), null)
  assert.equal(firstSessionHref('/chat?dt_workspace=W&workspace=other', 'W', 'course:C', 'S'), null)
  const unsafe = firstSessionHref('/chat?draft=bad&return=//other.host', 'W', 'course:C', 'S')!
  assert.doesNotMatch(unsafe, /draft|return/)
})

test('a single import intent belongs only to this file, course, workspace, epoch and short time window', () => {
  const scope = { principalEpoch: 2, workspace: 'W', courseId: 'C', materialId: 'M' }
  const intent = { ...scope, requestId: 'one', createdAt: 20 }
  const raw = JSON.stringify(intent)
  assert.deepEqual(readImportIntent(raw, scope, 30), intent)
  for (const key of Object.keys(scope)) assert.equal(readImportIntent(raw, { ...scope, [key]: 'other' }, 30), null)
  for (const value of [null, '{}', 'broken']) assert.equal(readImportIntent(value, scope, 30), null)
  for (const now of [19, 60_021]) assert.equal(readImportIntent(raw, scope, now), null)
})

import assert from 'node:assert/strict'
import test from 'node:test'
import {
  courseWorkbenchHref, studyDeskCourseRedirect,
  studyDeskIndexRedirect,
  studyDeskQueryString,
  studyLibraryHref,
} from '../lib/study-desk-routes'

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

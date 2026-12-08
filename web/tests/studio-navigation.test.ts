import assert from 'node:assert/strict'
import test from 'node:test'
import {
  STUDIO_NAV_LINKS,
  STUDIO_ROUTE_OWNER_TABLE,
  studioRouteOwner,
} from '../components/layout/studio-navigation'
import {
  activeStudioDrawerEntry,
  STUDIO_DRAWER_NAV_ENTRIES,
} from '../components/sidebar/nav-entries'

test('primary navigation has only the three approved first-level owners', () => {
  assert.deepEqual(
    STUDIO_NAV_LINKS.map(link => [link.id, link.href]),
    [['today', '/studio'], ['courses', '/courses'], ['tasks', '/tasks']]
  )
  assert.equal(new Set(STUDIO_ROUTE_OWNER_TABLE.map(rule => rule.prefix)).size, STUDIO_ROUTE_OWNER_TABLE.length)
  assert.deepEqual(
    [...new Set(STUDIO_ROUTE_OWNER_TABLE.map(rule => rule.owner).filter(Boolean))].sort(),
    ['courses', 'more', 'tasks', 'today']
  )
})

test('core routes have one owner and unlisted children inherit the nearest owner', () => {
  for (const [path, owner] of [
    ['/studio', 'today'],
    ['/studio/plan', 'more'],
    ['/studio/review', 'more'],
    ['/studio/methods', 'more'],
    ['/studio/plan/2026-12-01', 'more'],
    ['/learning/today', 'today'],
    ['/courses', 'courses'],
    ['/courses/logic', 'courses'],
    ['/study-desk/course%3Alogic', 'courses'],
    ['/studio/study', 'courses'],
    ['/tasks', 'tasks'],
    ['/tasks/task-1', 'tasks'],
    ['/kanban', 'tasks'],
    ['/learning/practice', 'tasks'],
    ['/learning/practice/details', 'tasks'],
  ] as const) {
    assert.equal(studioRouteOwner(path), owner, path)
  }
})

test('utility and learning-library sections belong to the single More owner', () => {
  for (const path of [
    '/learning',
    '/learning/reading/workspace-1',
    '/knowledge-bases/example',
    '/space/chat-history',
    '/co-writer/doc-1',
    '/notebooks',
    '/memory',
    '/agents',
    '/partners',
  ]) {
    assert.equal(studioRouteOwner(path), 'more', path)
  }
  assert.equal(studioRouteOwner('/chat/session-1'), 'today')
  assert.equal(studioRouteOwner('/settings/appearance'), null)
  assert.equal(studioRouteOwner('/unlisted'), null)
})

test('route ownership ignores query strings and trailing slashes', () => {
  assert.equal(studioRouteOwner('/courses/logic/?material=m1#materials'), 'courses')
  assert.equal(studioRouteOwner('/learning/practice/?view=due'), 'tasks')
})

test('the drawer has seven unique static entries and longest-prefix highlighting', () => {
  assert.equal(STUDIO_DRAWER_NAV_ENTRIES.length, 7)
  assert.equal(new Set(STUDIO_DRAWER_NAV_ENTRIES.map(entry => entry.href)).size, 7)
  assert.equal(new Set(STUDIO_DRAWER_NAV_ENTRIES.map(entry => entry.id)).size, 7)
  assert.deepEqual(
    STUDIO_DRAWER_NAV_ENTRIES.map(entry => [entry.id, entry.href]),
    [
      ['plan-review', '/studio/plan'],
      ['personalized-learning', '/learning'],
      ['knowledge-hub', '/knowledge-bases'],
      ['learning-records', '/space/chat-history'],
      ['extensions', '/space'],
      ['settings', '/settings'],
      ['help', '/settings/about'],
    ]
  )
  assert.equal(activeStudioDrawerEntry('/settings/about'), 'help')
  assert.equal(activeStudioDrawerEntry('/settings/general'), 'settings')
  assert.equal(activeStudioDrawerEntry('/space/chat-history'), 'learning-records')
  assert.equal(activeStudioDrawerEntry('/space/questions'), 'extensions')
})

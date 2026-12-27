// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import fs from 'node:fs'
import assert from 'node:assert/strict'
import { setTimeout as sleep } from 'node:timers/promises'

const targets = [
  '/chat',
  '/chat/[sessionId]',
  '/studio',
  '/courses/[courseId]',
  '/settings',
  '/tasks',
  '/tasks/[taskId]/write',
  '/knowledge-bases',
  '/learning/reading/[workspaceId]/sessions/[sessionId]',
]

// The unrounded numbers cannot be recovered from perf.log. Run fixture on the B baseline too.
async function measure(c, origin) {
  const routes = {}
  const manifest = c.json(c.next + '/build-manifest.json')
  const excluded = new Set([...manifest.rootMainFiles, ...manifest.polyfillFiles])
  for (const route of [...targets, '/login', '/study-desk/[libraryId]']) {
    const uri = route
      .replace('[libraryId]', 'course%3Aperf-budget?view=desk')
      .replace('[workspaceId]', 'perf-budget')
      .replace('[sessionId]', route.startsWith('/learning') ? 'perf-session' : 'perf-budget')
      .replace(/\[\w+\]/g, 'perf-budget')
    const res = await fetch(origin + uri, { redirect: 'manual' })
    assert(res.ok, route + ' HTTP ' + res.status)
    const paths = [...(await res.text()).matchAll(/<script\b[^>]*\bsrc="([^"]+\.js(?:\?[^"]*)?)"/g)]
      .map(m => decodeURIComponent(new URL(m[1], origin).pathname).replace(/^\/_next\//, ''))
      .filter(f => f.startsWith('static/') && !f.includes('..') && !excluded.has(f))
    assert(paths.length, route + ' no script chunks')
    routes[route] = [...new Set(paths)].sort()
  }
  const root = routes['/login'].filter(f => targets.every(t => routes[t].includes(f)))
  assert(root.length, 'No common shell')
  const chunks = {}
  for (const [name, files] of Object.entries({ ...routes, root })) {
    const relative = name === 'root' ? files : files.filter(f => !root.includes(f))
    chunks[name] = Object.fromEntries(relative.map(f => [f, fs.statSync(c.next + '/' + f).size]))
  }
  c.save('bytes.json', { sha: c.sha, build: c.report.build, chunks })
}
export function totals(data, project) {
  const results = []
  function visit(suite) {
    for (const s of suite.suites ?? []) visit(s)
    for (const spec of suite.specs ?? [])
      for (const t of spec.tests) {
        assert(t.projectName === project, 'Unexpected Playwright project')
        const passed =
          t.expectedStatus === 'passed' &&
          t.status === 'expected' &&
          t.results.length === 1 &&
          t.results[0].status === 'passed'
        results.push({ file: spec.file, line: spec.line, title: spec.title, passed })
      }
  }
  visit(data)
  assert(results.length && !data.errors?.length, 'No tests or Playwright errors')
  return results
}
export async function runFixture(c) {
  for (const project of ['ui-audit', 'course-citation-real-chrome']) {
    const ui = project === 'ui-audit',
      dir = c.out + '/fixture/' + project
    fs.mkdirSync(dir, { recursive: true })
    try {
      await c.stack(
        project,
        async ({ vars, b, origin }) => {
          const args = ui
            ? ['run', 'audit', '--']
            : ['--no-install', 'playwright', 'test', '--project=' + project]
          const child = c.start(
            project,
            ui ? 'npm' : 'npx',
            [...args, '--workers=1', '--retries=0', '--reporter=json', '--output=' + dir + '/artifacts'],
            {
              ...vars,
              CITATION_LOOPBACK_BACKEND_PORT: String(b),
              PLAYWRIGHT_JSON_OUTPUT_FILE: dir + '/result.json',
              TMPDIR: c.sandbox('browser') + '/',
            },
            c.web
          )
          const deadline = Date.now() + 45 * 60 * 1000
          while (child.exitCode === null && child.signalCode === null && child.pid && Date.now() < deadline)
            await sleep(300)
          if (child.exitCode === null) await c.stop(child)
          const exitCode = await child.done
          const tests = totals(c.json(dir + '/result.json'), project)
          const listed = ui
            ? c
                .read(c.out + '/ui-tests.txt')
                .split('\n')
                .filter(s => s.includes('[ui-audit] ›')).length
            : 1
          c.save('fixture/' + project + '/summary.json', { exitCode, listed, tests })
          assert(
            exitCode === 0 && listed > 0 && tests.length === listed && tests.every(t => t.passed),
            project + ' failed or incomplete'
          )
          if (ui) await measure(c, origin)
        },
        { fixture: true, pair: !ui }
      )
    } catch (e) {
      c.report.failures.push(project + ' ' + c.safe(e))
    }
  }
}

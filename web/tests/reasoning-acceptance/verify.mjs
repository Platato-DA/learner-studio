// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
// Verify never starts a browser or rebuilds the candidate. It can be rerun after review.
// Human evidence in OUT (never generated here):
// contribution.json {sha, reviewer, independent:true, readmes:["en","zh-CN"], template,
//   newFile, exitCodes:[0,1,0], pointer, setupSeconds, preparedSeconds, notes}
// inspection.json {sha, build, reviewer, independent:true, screenshotsSha256, visual:true,
//   accessibility:true, ownerWalkthrough:true, notes}. The digest is supplied by manifest.json.
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { totals } from './fixture.mjs'
import { corpus } from './blind.mjs'
import { agentModes } from './live.mjs'
import { p95, views, themes } from './visual.mjs'

// The three canvas launchers still have separate gesture and agent scenarios.
const ids = ['ride.home', 'books.blue', 'logic.badge']
const reviewed = {
  'bayes.screening': '047105495a6e9f7cd049eb4603a8e82751b894ded2d2684f33696b271397bec9', // pragma: allowlist secret
  'berkson.filter': '41a831b97f72ba6e336de81e29a3e8546603aba02b20075ee6135bfd404b8f29', // pragma: allowlist secret
  'books.blue': '387a1dc190e5c4b3fb7987f3031d593422c00ee0f241a6773fc9ce6f85de3a44', // pragma: allowlist secret
  'braess.shortcut': '8e800e08ea0a3420f0e71a4980202ff6d68441e7114beb9088079aabaa468d1b', // pragma: allowlist secret
  'ergodic.gamble': '6a19a5c0894ae8fbd082daf73aba8499692d9f8a61cbc8df4f68560211d3813e', // pragma: allowlist secret
  'float.cancel': '59da0a9ce70a1d0a610151d8a621fcda44862af53e6049e33ac922460580171e', // pragma: allowlist secret
  'hash.birthday': '2dc6184b4216e547ea2e5694fb9c5de99d5ff52628592ec56e51b071c35fa785', // pragma: allowlist secret
  'highdim.shell': 'c6add6dbefe77a11989dadb92e8094c68aaba3a99befdf8864c967d6866041b2', // pragma: allowlist secret
  'law.overdetermination': '8c7d29aaf30c6eb17e3a429acc0698e1769a3d4f86fe203e494d2ac1a0da9918', // pragma: allowlist secret
  'logic.badge': 'a0a1e0c9580b67925e440d271fbee39e65f57ebbedbf7d25a3f1cc8dba73438e', // pragma: allowlist secret
  'ride.home': '7512a697d284a8e2b9d7a0936b5e61a18bb65275a02f7e2a2ac227d977c125d2', // pragma: allowlist secret
  'series.rearrangement': '0f7fa6063641083d15153922e19a832fff79e5573c43fc5cfb2766af3af20a83', // pragma: allowlist secret
  'simpson.clinic': '4cac6d783aa87950faf96ad5146803685275d105b3801d13bba7c42a5c54ed01', // pragma: allowlist secret
}
const packIds = Object.keys(reviewed)

function allowed() {
  const rules = {}
  function add(lane, dir, names, suffix = '') {
    for (const item of names.trim().split(/\s+/)) (rules[lane] ??= new Set()).add(dir + item + suffix)
  }
  const lab = 'deeptutor/services/reasoning_labs/',
    studio = 'web/features/learner-studio/'
  add(1, lab, 'binding preview', '.py')
  add(1, 'deeptutor/api/routers/', 'tools', '.py') // ToolsListResponse.reasoning_labs_enabled
  add(
    1,
    'deeptutor/',
    'core/turn_request services/session/turns/request_preparer services/session/turns/executor tools/builtin_specs tools/reasoning_lab agents/_shared/tool_composition agents/loop/pipeline agents/loop/agent_loop api/contracts/reasoning_labs api/routers/reasoning_labs api/local_access api/main',
    '.py'
  )
  add(
    1,
    'web/contracts/',
    'schema/openapi.json schema/turn-protocol.json generated/api.ts generated/turn-protocol.ts'
  )
  add(
    1,
    'tests/',
    'api/test_reasoning_labs services/test_reasoning_binding agents/chat/test_run_reasoning_lab agents/loop/test_lab_result_gate',
    '.py'
  )
  add(
    2,
    lab,
    '__init__ contracts pack registry engine projection oracle calculators/__init__ calculators/rates calculators/counts calculators/implication',
    '.py'
  )
  add(2, lab + 'calculators/', 'bayes_rate simpson_rates collider_bias ergodicity_bet highdim_shell series_rearrangement birthday_hash precision_cancel braess_network overdetermination', '.py')
  add(2, 'deeptutor/packs/', '__init__ __main__', '.py')
  add(
    2,
    'packs/',
    'study-pack.v1.schema.json SCHEMA.md ' + packIds.map(id => 'examples/' + id + '.json').join(' ')
  )
  add(
    2,
    '',
    'setup.py MANIFEST.in README.md README.zh-CN.md CONTRIBUTING.md .github/ISSUE_TEMPLATE/learning_quality.yml .github/ISSUE_TEMPLATE/counterexample.yml .github/pull_request_template.md'
  )
  add(2, 'docs-for-user/images/reasoning/', 'studio ride books badge source', '.png')
  add(2, 'tests/packs/test_', 'cli engine projection resources n1_p1_prob n1_p2_causal n1_p3_math n1_p4_cs n1_p5_game', '.py')
  add(
    3,
    studio,
    'StudioHome StudioQuickAsk CourseMaterials CourseChatRail canvas/CanvasHome canvas/StudioHero canvas/IdeaCanvas canvas/LearnerCommandBar canvas/LaunchCases reasoning/SplitLearnerWorkbench reasoning/LocalWorkbench reasoning/WorkbenchEntry reasoning/SourceStage reasoning/DecisionCard reasoning/CounterexampleStage reasoning/PackPicker reasoning/widgets/TripClocks reasoning/widgets/FrequencyGrid reasoning/widgets/LogicWitness',
    '.tsx'
  )
  add(
    3,
    studio,
    'canvas/canvas.module.css reasoning/workbench.module.css reasoning/copy.ts launch/entry-copy.ts launch/rail-copy.ts'
  )
  add(3, 'web/', 'lib/reasoning-labs-api.ts lib/reasoning-packs.ts locales/zh/app.json locales/en/app.json tests/reasoning-copy.test.ts')
  add(
    3,
    'web/tests/',
    'learner-studio-ui canvas-stable-scatter file-first-course-import course-material-stage2-p5 model-connection-card reasoning-home reasoning-labs',
    '.spec.tsx'
  )
  add(4, '', 'MODIFICATIONS.md web/app/(utility)/courses/[courseId]/page.tsx')
  add(4, 'web/lib/', 'course-resume study-desk-routes studio-conversation workbench-routes workbench-entry', '.ts')
  add(4, 'web/features/study-desk/', 'StudyDesk LibraryHistory LibraryConversation', '.tsx')
  add(4, studio, 'SourceConversationAction.tsx')
  add(
    4,
    'web/features/chat/',
    'ChatStateAdapter.tsx model/start-turn.ts controllers/buildStartTurnInput.ts components/ChatWorkspace.tsx components/ActivityRail.tsx components/activity.module.css trace/learner-activity.ts messages/CourseCitationCards.tsx'
  )
  add(4, 'web/tests/', 'study-desk-routes course-resume reasoning-start-turn', '.test.ts')
  add(
    4,
    'web/tests/',
    'study-desk-library study-desk-recovery chat-submission-clock course-citation-cards reasoning-activity',
    '.spec.tsx'
  )
  add(5, '', 'web/scripts/reasoning-acceptance.mjs tests/reasoning/test_black_box.py')
  add(5, 'web/tests/reasoning-acceptance/', 'fixture live blind visual verify', '.mjs')
  return rules
}
function boundary(c) {
  assert(c.base && process.env.LISTS && process.env.BASE_EVIDENCE, 'Missing baseline or lists')
  const lists = process.env.LISTS,
    rules = allowed(),
    seen = new Set()
  const changed = c.git('diff', '--name-only', '--no-renames', c.base, 'HEAD', '--').split('\n').sort()
  const byLane = {}
  for (let n = 1; n <= 5; n++) {
    const file = 'L' + n + '.files'
    const rows = c.read(path.join(lists, file)).split('\n')
    for (const name of rows) {
      assert(name && !seen.has(name), 'Overlapping or empty lane ' + n + ' ' + name)
      assert(
        rules[n].has(name.replace(/\.modification\.md$/, '')),
        'Outside allowed paths for group ' + n + ' ' + name
      )
      seen.add(name)
    }
    byLane[file] = rows
  }
  assert.deepEqual([...seen].sort(), changed, 'Lane union differs from frozen diff')
  assert.equal(
    c
      .git('ls-files', 'web/app')
      .split('\n')
      .filter(f => f.endsWith('/page.tsx')).length,
    55
  )
  c.git('diff', '--check', c.base, '--')
  assert(!c.git('diff', '--diff-filter=DR', '--name-only', c.base, 'HEAD'), 'Deletion or rename')
  const prefix = 'web/contracts/schema/'
  const old = f => JSON.parse(c.git('show', c.base + ':' + prefix + f + '.json'))
  const current = f => c.json(prefix + f + '.json')
  const api = current('openapi').paths
  const route = '/api/reasoning-labs/preview'
  assert.deepEqual(Object.keys(api[route]), ['post'])
  const oldPaths = old('openapi').paths
  if (!oldPaths[route]) delete api[route]
  assert.deepEqual(api, oldPaths, 'Existing OpenAPI routes changed')
  const defs = current('turn-protocol').$defs,
    was = old('turn-protocol').$defs
  const start = defs.StartTurnCommand
  assert(start.properties.course_lab && !start.required?.includes('course_lab'))
  const expansion = !!was.StartTurnCommand.properties.course_lab
  if (expansion) {
    // The preview and the course tool shipped together. On top of that baseline
    // only the reviewed enum additions are allowed in the turn protocol.
    assert(oldPaths[route])
    assert.deepEqual(was.LabPackOrigin.properties.id.enum, ids)
    was.LabPackOrigin.properties.id.enum.push(...packIds.filter(id => !ids.includes(id)))
    const selection = was.CourseLabRequest.properties
    selection.change.enum.push(
      'lower_prevalence', 'admit_either', 'open_shortcut', 'add_volatility', 'increase_big',
      'add_keys', 'raise_dimension', 'add_cause_b', 'rearrange', 'shift_case_mix'
    )
    selection.rule.anyOf[0].enum.push(
      'sensitivity', 'positive_predictive_value', 'given_a', 'pool_rate', 'social_optimum',
      'nash_equilibrium', 'ensemble_mean', 'time_compound', 'add_first', 'cancel_first',
      'linear', 'single_target', 'any_pair', 'linear_shell', 'volume_shell', 'but_for', 'ness',
      'order_invariant', 'rearranged_sum', 'pooled', 'equal_weights'
    )
    assert.deepEqual(defs, was, 'Unexpected turn protocol changes')
  } else {
    delete start.properties.course_lab
  }
  for (const [k, v] of Object.entries(was)) assert.deepEqual(defs[k], v, 'Changed turn protocol ' + k)
  const patch = c.git(
    'diff',
    '-U0',
    c.base,
    'HEAD',
    '--',
    'deeptutor',
    'web/features',
    'web/lib',
    'setup.py'
  )
  const additions = patch
    .split('\n')
    .filter(l => l.startsWith('+') && !l.startsWith('+++'))
    .join('\n')
  assert(
    !/\b(?:CREATE|ALTER|DROP)\s+(?:TABLE|INDEX)|\blocalStorage\.setItem|install_requires\s*=/i.test(
      additions
    ),
    'Unexpected schema, preference or dependency change'
  )
  const tools = c.git('diff', '-U0', c.base, 'HEAD', '--', 'deeptutor/tools/builtin_specs.py')
  if (expansion) {
    assert.equal(tools, '')
    assert(c.git('show', 'HEAD:deeptutor/tools/builtin_specs.py').includes('run_reasoning_lab'))
  } else {
    assert(tools.includes('run_reasoning_lab'))
  }
  const baseline = process.env.BASE_EVIDENCE
  const schemas = c.json(c.out + '/live/schema.json')
  assert(schemas.sha === c.sha && schemas.build === c.report.build && Object.keys(schemas.tables).length)
  assert.deepEqual(schemas.tables, c.json(baseline + '/live/schema.json').tables, 'SQLite schema changed')
  c.save('boundaries.json', { byLane, changed, route, tools: ['run_reasoning_lab'], pages: 55 })
  return { files: changed.length }
}

const junit = String.raw`
import json,sys,xml.etree.ElementTree as ET
from pathlib import Path
from collections import Counter
def read(base):
    root=ET.parse(Path(base)/'pytest.xml').getroot()
    items=list(root.iter('testcase'))
    assert items and not list(root.iter('failure')) and not list(root.iter('error'))
    suites=list(root.iter('testsuite'))
    assert all(int(s.attrib['failures'])==0 and int(s.attrib['errors'])==0 for s in suites)
    # pytest 9.2 counts successful unittest subTests in the header, not as separate testcases.
    suite_tests=sum(int(s.attrib['tests']) for s in suites)
    assert suite_tests >= len(items), 'JUnit header undercounts testcases'
    collected=(Path(base)/'pytest-collected.txt').read_text(encoding='utf-8').splitlines()
    assert len(items)==sum('.py::' in line for line in collected), 'JUnit and collection counts differ'
    counts=dict(suiteTests=suite_tests,testcaseCount=len(items),subtestDelta=suite_tests-len(items))
    passed=Counter()
    skipped=Counter()
    for case in items:
        name=case.attrib['classname']+'.'+case.attrib['name']
        skip=case.find('skipped')
        if skip is None: passed[name]+=1
        else: skipped[name+' '+skip.get('message','')]+=1
    return passed,skipped,counts
old,previous,base_counts=read(sys.argv[1])
new,skips,counts=read(sys.argv[2])
assert counts['subtestDelta'] >= base_counts['subtestDelta'], 'Lost passing subtests'
print(json.dumps(dict(**counts,baselineJUnit=base_counts,
    passed=sum(new.values()),baseline=sum(old.values()),skipped=sum(skips.values()),
    lost=list((old-new).elements()),newSkips=list((skips-previous).elements()),reasons=skips,nodes=list(new))))
`
function backendResults(c) {
  assert(c.base && process.env.BASE_EVIDENCE, 'Missing baseline evidence')
  const runs = JSON.parse(c.python(junit, c.env, [process.env.BASE_EVIDENCE, c.out]))
  c.save('backend.json', runs)
  assert(!runs.lost.length && !runs.newSkips.length, 'Lost executed cases or added skips')
  const collected = c.read(c.out + '/pytest-collected.txt')
  const log = c.read(c.out + '/pytest.log')
  assert(
    log.match(new RegExp('\\b' + runs.passed + ' passed\\b')) && !/\b[1-9]\d* (failed|errors?)\b/.test(log),
    'Pytest log incomplete'
  )
  for (const name of [
    'course_lookup_mount',
    'study_library_chat',
    'probability_pilot',
    'course_answer_gate',
    'course_materials',
    'course_practice',
    'study_backup',
    'reasoning_labs',
    'reasoning_binding',
    'run_reasoning_lab',
    'lab_result_gate',
    'engine',
    'projection',
    'resources',
    'n1_p1_prob',
    'n1_p2_causal',
    'n1_p3_math',
    'n1_p4_cs',
    'n1_p5_game',
    'cli',
    'black_box',
  ]) {
    assert(
      collected.includes('test_' + name + '.py') && runs.nodes.some(n => n.includes('.test_' + name + '.')),
      'Missing pytest module ' + name
    )
  }
  for (const pattern of [
    /task_board/,
    /replay/,
    /course.*span/,
    /legacy_submission/,
    /intersects_server_and_request_tools/,
    /authorization_rechecked/,
    /mismatch_forgery/,
    /another_account_or_workspace/,
    /permission_revocation/,
  ]) {
    assert(
      runs.nodes.some(n => pattern.test(n)),
      'Missing regression ' + pattern
    )
  }
  const baseline = c.read(process.env.BASE_EVIDENCE + '/pytest-collected.txt')
  const nodes = new Set(collected.split('\n'))
  for (const node of baseline.split('\n').filter(n => n.includes('.py::')))
    assert(nodes.has(node), 'Missing collected node ' + node)
  return runs
}
function backend(c) {
  const runs = backendResults(c)
  const scripts = [
    ['check_modification_notices.py'],
    ['check_architecture.py'],
    ['check_secret_changes.py', c.base],
    ['export_frontend_contracts.py', '--check'],
  ]
  const checks = []
  for (const [name, ...argv] of scripts) {
    const output = c.check(c.bin, ['scripts/' + name, ...argv])
    checks.push({ name, exitCode: 0, outputHash: c.hash(output) })
    c.save('checks.json', checks)
  }
  return { passed: runs.passed, skipped: runs.skipped, baseline: runs.baseline }
}
function packs(c) {
  const good = c.json(c.out + '/packs-good.json'),
    bad = c.json(c.out + '/packs-bad.json')
  assert(good.passed === 13 && good.results.length === 13 && good.results.every(r => r.ok))
  assert.deepEqual(good.results.map(r => r.id).sort(), [...packIds].sort())
  for (const r of good.results) {
    assert.equal(r.rev, 1)
    assert.equal(r.digest, reviewed[r.id])
    assert.equal(r.visibility, 'question-only')
  }
  // Pin both resource roots so a checkout accidentally shadowing an installed
  // wheel fails even when all thirteen receipts happen to match.
  assert.equal(good.source, 'packs')
  assert.deepEqual(c.json(c.out + '/packs-wheel.json'), { ...good, source: 'builtin_packs' })
  assert(bad.passed === 0 && bad.results.length === 1)
  const r = bad.results[0]
  assert(
    !r.ok &&
      r.code === 'E_EXPECT' &&
      r.pointer === '/expect/after/1' &&
      r.declared === '20' &&
      r.computed === '15'
  )
  const names = fs.readdirSync(c.out + '/wheel').filter(n => n.endsWith('.whl'))
  assert.equal(names.length, 1)
  const wheel = c.out + '/wheel/' + names[0]
  assert.equal(c.digest(wheel), c.read(c.out + '/wheel.sha256').split(/\s+/)[0])
  c.python(
    String.raw`
import zipfile,sys
from pathlib import Path
with zipfile.ZipFile(sys.argv[1]) as archive:
    root='deeptutor/services/reasoning_labs/builtin_packs/'
    expected=['study-pack.v1.schema.json', *['examples/'+name+'.json' for name in sys.argv[2:]]]
    assert len(expected)==len(set(expected))==14
    assert sorted(n[len(root):] for n in archive.namelist() if n.startswith(root) and not n.endswith('/'))==sorted(expected)
    for name in expected: assert archive.read(root+name)==(Path('packs')/name).read_bytes()
`,
    c.env,
    [wheel, ...packIds]
  )
  const cases = c
    .json(c.out + '/backend.json')
    .nodes.filter(n => n.includes('test_black_box.test_cli_rejects_bad_packs'))
  assert(cases.length >= 14)
  const person = c.json(c.out + '/contribution.json')
  assert(
    person.sha === c.sha &&
      person.independent === true &&
      person.reviewer &&
      person.notes &&
      person.template
  )
  assert.deepEqual(person.readmes, ['en', 'zh-CN'])
  assert.deepEqual(person.exitCodes, [0, 1, 0])
  assert(
    person.newFile?.endsWith('.json') &&
      person.pointer === '/expect/after/1' &&
      person.setupSeconds > 0 &&
      person.preparedSeconds > 0,
    'Missing independent contribution evidence'
  )
  return { samples: 13, negativeCases: cases.length, wheel: c.digest(wheel) }
}
function oracle(c) {
  const data = JSON.parse(c.check(c.bin, ['-B', '-m', 'tests.reasoning.test_black_box']))
  c.save('oracle.json', data)
  assert(data.rates.length === 64 && data.rates.filter(r => r.mutant_rejected).length === 36)
  for (const [n, count] of [
    [1, 16],
    [2, 12],
    [3, 36],
  ])
    assert.equal(data.rates.filter(r => r.distinct === n).length, count)
  assert(data.worlds[0].every(g => g.cells.length === 100) && data.worlds[1].length === 4)
  assert.equal(Object.keys(data.snapshots).length, 26)
  for (const id of packIds) {
    for (const lang of ['en', 'zh-CN']) {
      const { prepare, reveal } = data.snapshots[id + '/' + lang]
      assert.equal(prepare.origin.id, id)
      assert.equal(reveal.origin.id, id)
      assert.equal(/\p{Script=Han}/u.test(prepare.prompt), lang === 'zh-CN')
      assert(!prepare.comparison && reveal.comparison.after.length === 2)
    }
  }
  for (const id of ids) {
    scene(c, 'cards/' + id)
    scene(c, 'interaction/' + id)
    scene(c, 'agent/' + id)
  }
  return { rates: 64, mutants: 36, worlds: 4, books: 100 }
}
const limits = {
  root: 390,
  '/chat': 1020,
  '/chat/[sessionId]': 1020,
  '/studio': 1020,
  '/courses/[courseId]': 1020,
  '/settings': 840,
  '/tasks': 840,
  '/tasks/[taskId]/write': 840,
  '/knowledge-bases': 550,
  '/learning/reading/[workspaceId]/sessions/[sessionId]': 1160,
}
const growth = {
  root: 0,
  '/chat': 8192,
  '/chat/[sessionId]': 8192,
  '/studio': 12288,
  '/courses/[courseId]': 6144,
}
function budget(c) {
  const now = c.json(c.out + '/bytes.json'),
    old = c.json(process.env.BASE_EVIDENCE + '/bytes.json')
  assert(
    now.sha === c.sha &&
      now.build === c.report.build &&
      old.sha === c.base &&
      old.build === c.read(process.env.BASE_EVIDENCE + '/build-id.txt')
  )
  const sum = items => Object.values(items).reduce((a, b) => a + b, 0)
  const sizes = {}
  for (const [route, kb] of Object.entries(limits)) {
    for (const [file, bytes] of Object.entries(now.chunks[route])) {
      assert(
        file.startsWith('static/') &&
          !file.includes('..') &&
          fs.statSync(c.next + '/' + file).size === bytes
      )
    }
    const actual = sum(now.chunks[route]),
      base = sum(old.chunks[route])
    assert(
      actual > 0 && base > 0 && actual <= kb * 1024 && actual - base <= (growth[route] ?? Infinity),
      'Raw JS budget ' + route
    )
    sizes[route] = { actual, base, growth: actual - base }
  }
  assert(now.chunks['/study-desk/[libraryId]'])
  const log = c.read(c.out + '/web-check.log'),
    strict = c.read(c.out + '/i18n.log')
  for (const step of [
    'contracts:check',
    'architecture:check',
    'typecheck',
    'test:node',
    'test:unit',
    'lint',
    'i18n:parity',
    'i18n:audit',
    'build',
    'perf:check',
  ])
    assert(log.includes(step), 'Missing npm stage ' + step)
  assert(
    strict.includes('i18n:audit:strict') && !/mismatches|below \d|literals lack|^error\b/im.test(strict),
    'Strict i18n did not pass'
  )
  for (const perf of [log, c.read(c.out + '/perf.log')]) {
    for (const route of Object.keys(limits))
      assert(
        perf
          .split('\n')
          .some(
            l =>
              /^OK\s/.test(l) && l.trim().split(/\s+/)[1] === (route === 'root' ? 'root-app-shell' : route)
          ),
        'No perf row ' + route
      )
  }
  for (const id of ids) {
    const samples = c.json(c.out + '/live/cards/' + id + '/samples.json')
    assert(samples.length === 60)
    const first = samples[0]
    assert(
      first.unique.some(r => r.file.endsWith('.js')),
      'No recorded activation chunks'
    )
    for (const row of samples) {
      assert(
        row.bytes > 0 &&
          row.bytes <= 4096 &&
          row.unique.reduce((s, f) => s + f.bytes, 0) <= 61440 &&
          row.unique.reduce((s, f) => s + f.gzip, 0) <= 20480,
        'Lazy budget ' + id
      )
      if (row.cold) assert(!first.unique.some(r => row.preload.includes(r.file)), 'Eager lab chunk ' + id)
    }
  }
  return sizes
}

function phase(c, name) {
  const raw = c.json(c.out + '/' + name + '.json')
  assert(
    raw.phase === name &&
      raw.sha === c.sha &&
      raw.build &&
      raw.build === c.report.build &&
      raw.server === c.report.server &&
      raw.staticHash === c.report.staticHash,
    'Stale ' + name
  )
  assert(
    raw.finished &&
      raw.ports.length &&
      raw.ports.every(p => p.released === true) &&
      raw.processes.length &&
      raw.processes.every(p => p.pid > 0 && p.closed === true),
    'Unverified processes ' + name
  )
  return raw
}
function scene(c, label) {
  const dir = c.out + '/live/' + label
  const row = c.json(dir + '/result.json')
  assert(
    row.ok === true && row.label === label && row.finished && row.screens?.length >= 3,
    label + ' ' + (row.error ?? 'incomplete')
  )
  const t = c.json(dir + '/trace.json')
  assert(t.requests.length && !t.issues.some(i => i.startsWith('external')))
  assert(!t.sent.some(f => f.type === 'start_turn' && !label.startsWith('agent/')))
  assert.deepEqual(c.scenes?.get(label), row, 'Unbound scene ' + label)
  if (label === 'agent/stop') {
    const cancel = t.sent.find(e => e.type === 'cancel_turn' && e.turn === row.turn)
    const done = t.events.find(e => e.type === 'done' && e.turn === row.turn)
    assert(row.turn && cancel && done && cancel.at < done.at, 'Missing same-turn cancellation')
    assert(row.status === 'cancelled' && done.status === row.status && done.seq === row.seq)
    assert(row.toolResults === 0 && !t.events.some(e => e.type === 'tool_result'))
  }
  for (const s of row.screens) {
    assert(/^[\w.-]+\.png$/.test(s.file) && s.roles.length && s.treeHash)
    const image = fs.readFileSync(dir + '/' + s.file)
    assert(
      image.subarray(1, 4).toString() === 'PNG' && image.length > 1024 && c.hash(image) === s.sha256,
      'Invalid screenshot ' + s.file
    )
  }
  return row
}
function cards(c) {
  scene(c, 'home/command')
  const summary = {}
  for (const id of ids) {
    scene(c, 'cards/' + id)
    const interaction = scene(c, 'interaction/' + id)
    const samples = c.json(c.out + '/live/cards/' + id + '/samples.json')
    summary[id] = []
    for (const cold of [true, false]) {
      const times = samples.filter(s => s.cold === cold).map(s => s.ready)
      assert(times.length >= 30 && times.every(t => t > 0 && t <= 3000) && p95(times) <= 1000)
      summary[id].push({ cold, n: times.length, p95: p95(times), max: Math.max(...times) })
    }
    if (id === ids[0]) {
      assert(
        interaction.previewTimes.length >= 100 &&
          p95(interaction.previewTimes) <= 100 &&
          interaction.dragRequests === 0 &&
          interaction.receiptMs > 0
      )
    }
  }
  return summary
}
function agent(c) {
  const rows = [...ids, ...agentModes].map(id => scene(c, 'agent/' + id))
  assert(rows.every(r => r.provider.length > 1 && r.provider[0].probe && r.turn && r.session))
  for (const r of rows.slice(0, 3))
    assert(
      r.action === 'await_prediction' && r.status === 'completed' && r.toolResults > 0 && r.count === 2
    )
  assert(rows.find(r => r.mode === 'lookup').span.startsWith('span_'))
  assert(rows.find(r => r.mode === 'stop').status !== 'completed')
  const executed = c.json(c.out + '/backend.json').nodes
  for (const part of [
    'intersects_server_and_request_tools',
    'unapproved_calls',
    'mismatch_forgery',
    'ordinary_lookups',
  ]) {
    assert(
      executed.some(n => n.includes(part)),
      'Missing permission/failure test ' + part
    )
  }
  return { scenarios: rows.length, provider: 'controlled loopback' }
}
function short(c) {
  const rows = c.json(c.out + '/live/short/timings.json')
  assert.equal(rows.length, 9)
  const times = []
  for (const r of corpus(c).short)
    for (let i = 0; i < 3; i++) {
      const row = scene(c, 'short/' + r.file + '-' + i)
      const { change, confirm, receipt, ready, firstAnswer, verified } = row.timings
      assert(
        change === 0 &&
          confirm >= change &&
          receipt > 0 &&
          receipt <= ready &&
          ready <= 30000 &&
          firstAnswer >= ready &&
          verified >= firstAnswer &&
          row.automatic &&
          row.verified &&
          row.version === r.sha256 &&
          row.unit === r.family &&
          row.page === r.page &&
          row.oral === (i === 2)
      )
      assert.deepEqual(rows.find(t => t.file === r.file && t.i === i).timings, row.timings)
      times.push(ready)
    }
  return { n: 9, maxMs: Math.max(...times) }
}
function blind(c) {
  const sets = corpus(c),
    counts = { rate: 0, necessity: 0, abstain: 0 }
  for (const entry of sets.blind24) {
    const r = scene(c, 'blind/' + entry.file)
    if (entry.family === 'abstain') {
      assert(r.abstained)
      counts.abstain++
    } else {
      assert(r.page === entry.page && r.verified && r.selections <= 1 && r.version === entry.sha256)
      if (r.automatic) counts[entry.family]++
    }
  }
  assert(counts.rate >= 6 && counts.necessity >= 6 && counts.abstain === 8)
  for (const variant of ['rename', 'revise']) assert(scene(c, 'blind/' + variant).verified)
  for (const key of [...sets.edge.map(r => r.family), 'oversize', 'partial']) {
    const edge = scene(c, 'edge/' + key)
    assert(edge.statusMs <= 30000)
    if (key === 'pressure-80') assert(edge.pages === 80 && edge.completedMs > 0)
  }
  return { counts, total: 24, verified: 16, errors: 0 }
}
function resume(c) {
  for (const binding of ['course', 'study_library'])
    for (const rank of [2, 61, 201]) {
      const row = scene(c, 'resume/' + binding + '-' + rank)
      assert(
        row.binding === binding && row.rank === rank && !row.created && !row.automatic && row.s1 !== row.s2
      )
      assert(row.invalid.length === 4 && row.explicit === (rank === 61 ? 1 : 0))
      for (const key of [
        'legacy',
        'same-page',
        'new-tab',
        'history',
        'refresh',
        'invalid-answer',
        'explicit-desk',
      ]) {
        assert(
          row.checks.some(
            test =>
              test.kind === key &&
              test.detailGets === 1 &&
              test.sid === (['same-page', 'explicit-desk'].includes(key) ? row.s2 : row.s1)
          )
        )
      }
    }
  return { bindings: 2, ranks: [2, 61, 201] }
}
function data(c) {
  const row = scene(c, 'data/isolation')
  assert(row.version !== row.newVersion && row.denied.length === 2 && row.retryId)
  for (const id of ids) {
    const trial = scene(c, 'cards/' + id)
    assert.deepEqual(trial.before, trial.after)
  }
  const nodes = c.json(c.out + '/backend.json').nodes
  assert(
    nodes.some(n => n.includes('test_probability_pilot.')) &&
      nodes.some(n => n.includes('permission_revocation'))
  )
  return { denied: row.denied.length }
}
function visual(c, screenHash) {
  for (const name of ['live', 'fixture']) {
    const run = phase(c, name)
    assert(run.exitCode === 0 && !run.failures.length, 'Nonzero ' + name)
  }
  const counts = {}
  for (const project of ['ui-audit', 'course-citation-real-chrome']) {
    const dir = c.out + '/fixture/' + project
    const rows = totals(c.json(dir + '/result.json'), project)
    const record = c.json(dir + '/summary.json')
    assert.deepEqual(record.tests, rows)
    assert(record.exitCode === 0 && rows.length === record.listed && rows.every(r => r.passed))
    if (project === 'ui-audit')
      for (const file of ['studio-layout-widths.audit.ts', 'n12-navigation.audit.ts']) {
        assert(
          rows.some(t => t.file.endsWith(file)),
          file
        )
      }
    counts[project] = rows.length
  }
  const frames = scene(c, 'layout/canvas'),
    base = c.json(process.env.BASE_EVIDENCE + '/frames.json')
  assert(base.sha === c.base && base.ok && base.frames.length >= 100 && frames.frames.length >= 100)
  assert(
    p95(frames.frames) <= p95(base.frames) + 5 &&
      frames.frames.filter(f => f > 100).length <= base.frames.filter(f => f > 100).length,
    'Frame regression'
  )
  for (const t of themes)
    for (const lang of ['en', 'zh']) {
      const label = 'layout/' + t + '-' + lang,
        rows = scene(c, label).records
      assert(
        !c.json(c.out + '/live/' + label + '/trace.json').issues.length &&
          rows.some(r => r.zoom === 200 && r.pageScale === 2 && r.reduced)
      )
      for (const [w, h] of [...views, [720, 450]]) {
        const row = rows.find(r => r.width === w && r.height === h)
        assert(
          row &&
            row.body.text >= 4.5 &&
            row.primary.text >= 4.5 &&
            row.button.text >= 4.5 &&
            row.primary.ring >= 3 &&
            row.primary.boundary >= 3 &&
            row.button.ring >= 3
        )
        for (const g of [row.home, row.lab]) assert(g.scroll <= g.client + 1)
      }
    }
  const review = c.json(c.out + '/inspection.json')
  assert(
    review.sha === c.sha &&
      review.build === c.report.build &&
      review.independent === true &&
      review.reviewer &&
      review.visual === true &&
      review.accessibility === true &&
      review.ownerWalkthrough === true &&
      review.screenshotsSha256 === screenHash &&
      review.notes,
    'Independent visual inspection missing'
  )
  return { counts, p95: p95(frames.frames), baseP95: p95(base.frames) }
}
export async function verify(c) {
  const gates = {}
  const files = {}
  const blindFiles = {}
  const failures = c.report.failures
  function index(dir, table) {
    for (const rel of fs.readdirSync(dir, { recursive: true }).sort()) {
      if (['manifest.json', 'gates.json'].includes(rel)) continue
      const file = path.join(dir, rel)
      const stat = fs.lstatSync(file)
      assert(!stat.isSymbolicLink(), 'Evidence link ' + rel)
      if (stat.isFile()) table[rel] = { sha256: c.digest(file), bytes: stat.size }
    }
  }
  try {
    index(c.out, files)
    if (c.blind) index(c.blind, blindFiles)
    const live = phase(c, 'live')
    c.scenes = new Map(live.scenarios.map(s => [s.label, s]))
    assert.equal(c.scenes.size, live.scenarios.length)
  } catch (e) {
    failures.push(c.safe(e))
  }
  const screenshots = Object.entries(files).filter(([f]) => f.endsWith('.png'))
  const screenHash = c.hash(JSON.stringify(screenshots))
  const checks = [
    [boundary, 'boundaries.json revision.txt before.txt after.txt live/schema.json'],
    [backend, 'pytest.xml pytest.log pytest-collected.txt backend.json checks.json'],
    [packs, 'packs-good.json packs-bad.json packs-wheel.json wheel.sha256 contribution.json'],
    [oracle, 'oracle.json pytest.xml live/interaction/'],
    [budget, 'bytes.json web-check.log perf.log i18n.log live/cards/'],
    [cards, 'live/home/ live/cards/ live/interaction/'],
    [agent, 'live/agent/ backend.json'],
    [short, 'live/short/timings.json'],
    [blind, 'live/blind/summary.json live/blind/trials.json live/edge/'],
    [resume, 'live/resume/'],
    [data, 'live/data/ backend.json live/cards/'],
    [visual, 'fixture.json fixture/ live.json live/layout/matrix.json frames.json inspection.json'],
  ]
  for (const [index, [fn, paths]] of checks.entries()) {
    const gate = 'G' + String(index + 1).padStart(2, '0')
    const result = { status: 'FAIL', evidence: paths.split(' '), reasons: [...failures] }
    try {
      result.measurements = fn(c, screenHash)
      for (const name of result.evidence) assert(fs.existsSync(c.out + '/' + name), 'Missing ' + name)
    } catch (e) {
      result.reasons.push(c.safe(e))
    }
    if (!result.reasons.length) result.status = 'PASS'
    gates[gate] = result
  }
  try {
    index(c.out, files)
  } catch (error) {
    const reason = c.safe(error)
    failures.push(reason)
    for (const item of Object.values(gates)) {
      item.status = 'FAIL'
      if (!item.reasons.includes(reason)) item.reasons.push(reason)
    }
  }
  const failed = Object.values(gates).filter(g => g.status !== 'PASS').length
  c.save('gates.json', gates)
  const device = { os: os.platform(), arch: os.arch(), release: os.release(), cpu: os.cpus()[0]?.model }
  const runs = ['fixture', 'live'].map(name => name + '.json').filter(f => files[f])
  c.save('manifest.json', {
    sha: c.sha,
    base: c.base,
    build: c.report.build,
    device,
    node: process.version,
    generated: new Date().toISOString(),
    pythonDeps: files['python-deps.txt']?.sha256,
    commands: runs,
    phases: [...runs, 'verify'],
    samples: c.scenes?.size ?? 0,
    failedSamples: [...(c.scenes?.values() ?? [])].filter(s => !s.ok).length,
    gates: 12,
    failed,
    gatesSha256: c.digest(c.out + '/gates.json'),
    screenshots: screenshots.length,
    screenshotsSha256: screenHash,
    files,
    blindFiles,
    failures,
  })
  console.log(12 - failed + '/12 gates passed. ' + c.out + '/gates.json')
  return failed ? 1 : 0
}

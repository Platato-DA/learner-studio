// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { setTimeout as sleep } from 'node:timers/promises'

// Labels are sealed outside the app. Neither labels nor expected locations are sent to it.
const seals = {
  short: '482cd8b672044ad5a288b62e13f8ab5dff59a64debe0fb06e6aad6047ecd4908', // pragma: allowlist secret
  blind24: 'fb71f2854803725acdb2ad88bf919675cdd6a1f3cceac95f58426773ec96f657', // pragma: allowlist secret
  edge: '165702fdff93933d1ec883cea266d1547142a4f93ce83433b0bd3b252c54979f', // pragma: allowlist secret
}
export function corpus(c) {
  const groups = {}
  let bytes = 0
  for (const [group, seal] of Object.entries(seals)) {
    const dir = path.join(c.blind, group),
      file = dir + '/manifest.json'
    assert(fs.realpathSync(dir) === dir && c.digest(file) === seal, 'Unsealed corpus ' + group)
    const rows = c.json(file)
    assert.deepEqual(fs.readdirSync(dir).sort(), ['manifest.json', ...rows.map(r => r.file)].sort())
    groups[group] = rows.map(r => {
      const source = path.join(dir, r.file)
      assert(
        fs.lstatSync(source).isFile() &&
          c.digest(source) === r.sha256 &&
          fs.statSync(source).size === r.bytes
      )
      bytes += r.bytes
      if (group === 'short') assert(r.bytes <= 2 * 1024 ** 2 && r.page <= 3 && r.sentence)
      return { ...r, source }
    })
  }
  assert(
    groups.short.length === 3 && groups.edge.length === 6 && groups.blind24.length === 24 && bytes < 20e6
  )
  for (const family of ['rate', 'necessity', 'abstain'])
    assert.equal(groups.blind24.filter(r => r.family === family).length, 8)
  return groups
}
const compact = s => s.normalize('NFC').replace(/\s+/g, '')
const compare = /^(Compare with original|对照原句)$/i
const blocked =
  /No reliable|original|select a phrase|select a unique|export|could not|choose a text|password protected|unsupported|无法|未能|原页|选词|导出|密码|不支持|换一份|手贴/i
const fileInput = p =>
  p
    .locator(
      'input[type=file][aria-label="选择课件文件"],input[type=file][aria-label="Choose courseware file"]'
    )
    .first()

async function openPicker({ page, homeReady }) {
  await page.goto('/studio')
  // Each blind trial starts in a fresh English home. The actions swap places during setup.
  const launcher = page.getByRole('button', { name: 'Import your first handout', exact: true })
  await launcher.waitFor()
  await homeReady()
  await launcher.click()
  const input = fileInput(page)
  await input.waitFor({ state: 'attached' })
  return input
}

async function chooseOnce(page, r) {
  const choose = page.getByRole('button', { name: /^(Select a phrase|手动选词)$/i })
  if (await choose.isVisible()) await choose.click()
  const token = r.keywords.find(s => r.sentence.split(s).length === 2)
  assert(token, 'No unique span')
  // Use the native selection on the real text and trigger selectionchange.
  const found = await page
    .locator('dialog[open]')
    .last()
    .evaluate((dialog, word) => {
      const field = dialog.querySelector('textarea[readonly]')
      if (field) {
        const index = field.value.indexOf(word)
        if (index < 0) return false
        field.focus()
        field.setSelectionRange(index, index + word.length)
        return field.value.slice(field.selectionStart, field.selectionEnd) === word
      }
      const walker = document.createTreeWalker(dialog, NodeFilter.SHOW_TEXT)
      while (walker.nextNode()) {
        const node = walker.currentNode,
          index = node.data.indexOf(word)
        if (index < 0 || !node.parentElement.getClientRects().length) continue
        const range = new Range()
        range.setStart(node, index)
        range.setEnd(node, index + word.length)
        const selection = window.getSelection()
        selection.removeAllRanges()
        selection.addRange(range)
        return selection.toString() === word
      }
      return false
    }, token)
  assert(found, 'Manual word not on original page')
  await page.getByRole('button', { name: /Hide selection|遮住选词/ }).click()
}

async function inspect(x, r, kind, iteration, upload = r.source) {
  const { page, ctx, c, shot, previews, requests } = x
  const name = typeof upload === 'string' ? r.file : upload.name
  const timings = {}
  const input = await openPicker(x)
  await shot('before')
  const started = performance.now(),
    elapsed = () => Math.round(performance.now() - started)
  const timeout = () => Math.max(1, 30000 - elapsed())
  const imported = page
    .waitForResponse(res => new URL(res.url()).pathname === '/api/courses/import', { timeout: 30000 })
    .then(async res => {
      timings.receipt = elapsed()
      return res.ok() ? res.json() : null
    })
    .catch(() => null)
  timings.change = 0
  await input.setInputFiles(upload)
  const confirm = page.getByRole('button', {
    name: /^确认导入|^保存并导入|^Confirm import|^Save and import/i,
  })
  if (await confirm.isVisible()) await confirm.click()
  timings.confirm = elapsed()
  const receipt = await imported
  const answer = page.getByRole('button', { name: compare })
  const stop = page
    .locator('dialog[open], [role=alert], [role=status], main [aria-live]')
    .getByText(blocked)
    .filter({ visible: true })
    .first()
  const abstain = r.family === 'abstain'
  if (abstain) {
    await stop.or(answer).first().waitFor({ timeout: timeout() })
    await shot('decision')
    await sleep(600)
    assert(!(await answer.isVisible()) && (await stop.isVisible()), 'Ambiguity forced a decision')
    assert(
      !previews.some(p => p.body?.state === 'await_prediction' || p.request?.origin?.kind === 'pack'),
      'Ambiguous document was bound to a lab'
    )
    assert(
      requests.some(q => q.path === '/api/courses/import'),
      'No import request'
    )
    if (receipt?.material) {
      const { material, course } = receipt
      assert(material.version === r.sha256 && material.filename === name, 'Wrong rejected document')
      for (const p of previews) {
        const o = p.request?.origin
        assert(
          o?.kind === 'page' &&
            o.course_id === course.id &&
            o.version === material.version &&
            o.material_id === material.id &&
            Number.isInteger(o.page) &&
            o.page >= 1 &&
            o.page <= material.page_count,
          'Rejected document has an invalid binding'
        )
      }
    }
    await shot('restored')
    return { abstained: true, observed: elapsed(), timings }
  }
  assert(
    receipt?.course?.id && receipt.material?.id && receipt.material.version === r.sha256,
    'Wrong file receipt'
  )
  const { material, course } = receipt
  assert.equal(material.filename, name)
  if (kind === 'short')
    assert(material.page_count >= r.page && material.page_count <= 10, 'Wrong short unit count')
  // Manual selection is allowed only in the readable blind families, after a real refusal.
  const manual = page.locator('dialog[open] textarea[readonly]')
  await (kind === 'short' ? answer : answer.or(manual).first()).waitFor({ timeout: timeout() })
  let selections = 0
  if (!(await answer.isVisible())) {
    assert.equal(kind, 'blind')
    selections++
    await chooseOnce(page, r)
  }
  await answer.waitFor({ timeout: timeout() })
  const recall = page.getByRole('textbox', { name: /Recall the phrase|补回原词/ })
  await recall.waitFor({ timeout: timeout() })
  assert((await recall.isEditable()) && (await answer.isEnabled()))
  timings.ready = elapsed()
  if (kind === 'short') assert(timings.ready <= 30000, 'Exceeded 30s')
  await shot('masked')
  const prepare = previews.findLast(p => p.request.op === 'prepare' && p.body?.state === 'await_prediction')
  assert(
    prepare && !previews.some(p => p.request.origin?.kind === 'pack'),
    'Missing cloze or substituted pack'
  )
  const { body, request } = prepare,
    o = request.origin,
    view = body.view
  const before = await x.inventory()
  assert.deepEqual(body.origin, o)
  assert(
    o.kind === 'page' &&
      o.material_id === material.id &&
      o.version === r.sha256 &&
      o.course_id === course.id
  )
  assert.equal(o.page, r.page, 'Wrong physical page')
  assert.equal(view.page, o.page)
  const unit = r.file.endsWith('.md') ? 'block' : r.file.endsWith('.pptx') ? 'slide' : 'page'
  assert(
    view.kind === 'cloze' &&
      view.page_kind === unit &&
      body.response.kind === 'self_check' &&
      !body.comparison
  )
  const raw = await ctx.request.get(
    '/api/courses/' + course.id + '/materials/' + material.id + '/pages/' + o.page
  )
  assert(raw.ok())
  const result = await raw.json()
  assert(
    result.version === o.version && result.page.number === o.page && result.material_id === o.material_id
  )
  const chars = Array.from(result.page.text)
  assert(o.start >= 0 && o.start < o.end && o.end <= chars.length)
  const word = chars.slice(o.start, o.end).join('')
  const sentence = view.left + word + view.right
  assert(c.hash(word) === o.quote_digest && result.page.text.includes(sentence))
  assert(compact(sentence) === compact(r.sentence), 'Truncated sentence or changed qualifier')
  assert(
    r.keywords.some(k => compact(word).toLowerCase().includes(k.toLowerCase())),
    'Insignificant mask'
  )
  const dialog = page.locator('dialog[open]').last()
  const visible = compact(await dialog.innerText())
  const labels = { page: ['Page', '页'], block: ['Textblock', '段'], slide: ['Slide', '张'] }[unit]
  assert(
    visible.includes(compact(name)) &&
      (visible.includes(labels[0] + o.page) || visible.includes('第' + o.page + labels[1])),
    'Wrong displayed source or unit'
  )
  assert(visible.includes(compact(view.left)) && visible.includes(compact(view.right)))
  for (const v of [visible, compact(await dialog.ariaSnapshot()), compact(await dialog.textContent())]) {
    assert(!v.includes(compact(sentence)), 'Original leaked before reveal')
  }
  const excerpt = dialog.locator('blockquote').first()
  const masked = await excerpt.innerText()
  assert(
    !masked.toLowerCase().includes(word.toLowerCase()) &&
      !(await excerpt.ariaSnapshot()).toLowerCase().includes(word.toLowerCase()),
    'Phrase still visible'
  )
  const hidden = await dialog
    .locator('textarea, [title], [aria-label]')
    .evaluateAll(nodes =>
      nodes.map(n => [n.value, n.title, n.getAttribute('aria-label')].join(' ')).join(' ')
    )
  assert(!compact(hidden).includes(compact(sentence)), 'Answer left in copy or tooltip layer')
  if (iteration !== 2) await recall.fill(word)
  timings.firstAnswer = elapsed()
  await answer.click()
  await page
    .getByText(/Source checked|已核对原文/)
    .first()
    .waitFor()
  timings.verified = elapsed()
  const reveal = previews.findLast(p => p.request.op === 'reveal')
  assert.deepEqual(reveal.request.origin, o)
  assert.equal(reveal.request.binding_ref, body.binding_ref)
  assert.deepEqual(reveal.body.comparison, { source_verified: true, original: word })
  assert(compact(await dialog.innerText()).includes(compact(sentence)), 'Source not restored')
  await shot('restored')
  const after = await x.inventory()
  assert.deepEqual(after, before, 'Self-check changed study data')
  return {
    before,
    after,
    selections,
    automatic: selections === 0,
    verified: true,
    page: o.page,
    unit,
    version: o.version,
    quoteDigest: o.quote_digest,
    timings,
    oral: iteration === 2,
  }
}

async function edge(x, r) {
  const { page, ctx, shot, previews } = x
  const input = await openPicker(x)
  await shot('before')
  const begin = performance.now()
  await input.setInputFiles(r.upload ?? r.source)
  const long = r.family === 'pressure-80',
    batch = r.family === 'partial'
  const next = batch
    ? /Open imported materials|打开已导入的课件/
    : long
      ? /原页|导入中|读取|处理中|贴一句|查看|original|reading|importing|processing|paste|select a phrase/i
      : /export|password|text version|too large|25 MiB|unsupported|choose another|original|无法读取|不支持|过大|超过|解锁|另存|文字版|原页|已跳过/i
  await page.getByText(next).filter({ visible: true }).first().waitFor({ timeout: 30000 })
  const statusMs = Math.round(performance.now() - begin)
  assert(statusMs <= 30000)
  await shot('status')
  const evidence = { statusMs }
  if (long) {
    await page.waitForURL(/\/courses\/[^?]+\?[^#]*material=/, { timeout: 120000 })
    const here = new URL(page.url()),
      id = here.searchParams.get('material')
    const url = '/api' + here.pathname + '/materials/' + id + '/pages/'
    for (const n of [2, 9, 53, 77, 80]) {
      const response = await ctx.request.get(url + n)
      assert(response.ok())
      const d = await response.json()
      assert(d.version === r.sha256 && d.page.number === n)
      assert(n === 80 ? d.page.text.includes('marker 80') : d.page.text.includes('striped flag'))
    }
    evidence.completedMs = Math.round(performance.now() - begin)
    evidence.pages = 80
  } else if (batch) {
    await page
      .getByText(/legacy\.ppt/)
      .first()
      .waitFor()
    await page.getByRole('link', { name: next }).click()
    await page.waitForURL(/\/courses\//)
  } else
    assert(!previews.some(p => p.body?.state === 'await_prediction'), 'Unsafe input treated as readable')
  await shot('restored')
  return evidence
}
export async function runBlind(c, scenario) {
  const { short, blind24, edge: edges } = corpus(c)
  const timings = [],
    trials = [],
    extra = []
  for (const r of short)
    for (let i = 0; i < 3; i++) {
      const name = 'short/' + r.file + '-' + i
      const result = await scenario(name, x => inspect(x, r, 'short', i))
      timings.push({ file: r.file, i, ...result })
      c.save('live/short/timings.json', timings)
    }
  for (const r of blind24) {
    const result = await scenario('blind/' + r.file, x => inspect(x, r, 'blind', 0))
    trials.push({ file: r.file, family: r.family, sha256: r.sha256, ...result })
    c.save('live/blind/trials.json', trials)
  }
  const original = blind24.find(r => r.family === 'rate' && r.file.endsWith('.md') && /\d/.test(r.sentence))
  for (const change of ['rename', 'revise']) {
    const sentence = change === 'rename' ? original.sentence : original.sentence.replace(/\d+/, '137')
    const raw = fs.readFileSync(original.source)
    const buffer =
      change === 'rename' ? raw : Buffer.from(raw.toString('utf8').replace(original.sentence, sentence))
    assert((c.hash(buffer) === original.sha256) === (change === 'rename'), 'Invalid blind variant')
    const input = { ...original, sentence, sha256: c.hash(buffer), keywords: [...original.keywords, '137'] }
    const upload = {
      name: change === 'rename' ? 'unrelated.md' : original.file,
      mimeType: 'text/markdown',
      buffer,
    }
    extra.push(await scenario('blind/' + change, x => inspect(x, input, 'blind', 0, upload)))
  }
  for (const r of [
    ...edges,
    { family: 'partial', upload: [short[2].source, edges.find(e => e.family === 'legacy').source] },
    {
      family: 'oversize',
      upload: { name: 'limit.pdf', mimeType: 'application/pdf', buffer: Buffer.alloc(25 * 1024 ** 2 + 1) },
    },
  ]) {
    extra.push(await scenario('edge/' + r.family, x => edge(x, r)))
  }
  const counts = Object.fromEntries(
    ['rate', 'necessity', 'abstain'].map(f => {
      const group = trials.filter(t => t.family === f)
      return [
        f,
        {
          total: group.length,
          automatic: group.filter(t => t.ok && t.automatic).length,
          verified: group.filter(t => t.ok && t.verified).length,
          stopped: group.filter(t => t.ok && t.abstained).length,
        },
      ]
    })
  )
  const failed = trials.filter(t => !t.ok).length
  c.save('live/blind/summary.json', {
    counts,
    failed,
    denominator: 24,
    refusalRate: counts.abstain.stopped / 8,
    zeroWrongBindingProven: !failed && extra.every(t => t.ok),
    extra,
  })
  for (const f of ['rate', 'necessity'])
    if (counts[f].automatic < 6) c.report.failures.push('G09 insufficient automatic ' + f)
}

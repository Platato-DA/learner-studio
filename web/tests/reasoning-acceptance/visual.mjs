// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import assert from 'node:assert/strict'
import { setTimeout as sleep } from 'node:timers/promises'

export const views = [
  [390, 844],
  [950, 640],
  [951, 640],
  [960, 640],
  [1063, 720],
  [1064, 720],
  [1159, 590],
  [1160, 590],
  [1279, 720],
  [1280, 720],
  [1400, 900],
  [1440, 900],
]
export const themes = ['light', 'snow', 'dark', 'glass']
export const p95 = list => [...list].sort((a, b) => a - b)[Math.ceil(0.95 * list.length) - 1]

async function settledPaint(page) {
  await sleep(275)
  await page.evaluate(async () => {
    await document.fonts.ready
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
  })
}

async function geometry(page) {
  const g = await page.evaluate(() => {
    const root = document.documentElement
    const rect = el => el?.getBoundingClientRect().width
    const panel = document.querySelector('dialog[open] [data-mode="full"]')
    return {
      client: root.clientWidth,
      scroll: root.scrollWidth,
      width: rect(panel),
      stage: rect(panel?.querySelector('section')),
      rail: rect(panel?.querySelector('aside')),
      overflow: panel ? panel.scrollWidth - panel.clientWidth : 0,
    }
  })
  assert(g.scroll <= g.client + 1 && g.overflow <= 1, 'Horizontal overflow ' + JSON.stringify(g))
  if (g.width >= 1064) {
    const net = Math.min(1664, g.width) - 64
    const left = Math.max(680, Math.min(net - 320, Math.round(net * 0.65)))
    assert(
      Math.abs(g.stage - left) <= 1 && Math.abs(g.rail - (net - left)) <= 1,
      'Unexpected split ' + JSON.stringify(g)
    )
  }
  return g
}

// Capture the final painted surface, including translucent ancestors and backdrop filters.
// Sample the most common background under the text rather than treating transparent as white.
async function contrast(page, target, focus = false) {
  await settledPaint(page)
  await target.scrollIntoViewIfNeeded()
  const png = await page.screenshot({ scale: 'css' })
  const sample = await target.evaluate(
    async (el, { png, focus }) => {
      const b = el.getBoundingClientRect(),
        style = getComputedStyle(el)
      const mid = document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2)
      if (!el.contains(mid)) throw Error('Occluded control or text')
      const image = new Image()
      image.src = 'data:image/png;base64,' + png
      await image.decode()
      const canvas = document.createElement('canvas')
      canvas.width = image.width
      canvas.height = image.height
      const g = canvas.getContext('2d', { willReadFrequently: true })
      g.drawImage(image, 0, 0)
      const rgb = color => {
        g.clearRect(0, 0, 1, 1)
        g.fillStyle = color
        g.fillRect(0, 0, 1, 1)
        return [...g.getImageData(0, 0, 1, 1).data]
      }
      const lum = color =>
        color.slice(0, 3).reduce((total, u, i) => {
          u /= 255
          return (
            total + [0.2126, 0.7152, 0.0722][i] * (u <= 0.04045 ? u / 12.92 : ((u + 0.055) / 1.055) ** 2.4)
          )
        }, 0)
      const ratio = (a, b) => (Math.max(lum(a), lum(b)) + 0.05) / (Math.min(lum(a), lum(b)) + 0.05)
      function pixel(x, y) {
        return [...g.getImageData(Math.round(x), Math.round(y), 1, 1).data]
      }
      const hist = new Map()
      for (let i = 1; i <= 30; i++)
        for (let j = 1; j <= 12; j++) {
          const p = pixel(b.x + (i * b.width) / 31, b.y + (j * b.height) / 13).join(',')
          hist.set(p, (hist.get(p) ?? 0) + 1)
        }
      const bg = [...hist]
        .sort((a, b) => b[1] - a[1])[0][0]
        .split(',')
        .map(Number)
      const ink = rgb(style.color)
      const alpha = (ink[3] / 255) * Number(style.opacity)
      const fg = ink.slice(0, 3).map((u, i) => alpha * u + (1 - alpha) * bg[i])
      let ring = null,
        boundary = null
      if (focus) {
        if (document.activeElement !== el || !el.matches(':focus-visible'))
          throw Error('Lost keyboard focus')
        const x = b.x + b.width / 2,
          y = b.top >= 10 ? b.top : b.bottom,
          sign = b.top >= 10 ? -1 : 1
        const outside = pixel(x, y + sign * 9)
        const line = rgb(style.borderTopColor)
        const edge = style.borderTopStyle !== 'none' && line[3] === 255 ? ratio(line, outside) : 1
        boundary = Math.max(edge, ratio(bg, outside))
        ring = Math.max(...[1, 2, 3, 4, 5, 6].map(d => ratio(pixel(x, y + sign * d), outside)))
      }
      return { text: ratio(bg, fg), bg, fg, ring, boundary }
    },
    { png: png.toString('base64'), focus }
  )
  assert(sample.text >= 4.5, 'Text contrast ' + sample.text)
  if (focus) assert(sample.ring >= 3, 'Focus contrast ' + sample.ring)
  return sample
}
async function tabTo(page, target) {
  for (let i = 0; i < 60; i++) {
    await page.keyboard.press('Tab')
    if (await target.evaluate(node => node === document.activeElement)) return
  }
  throw Error('Control unreachable by Tab')
}
async function layout(x, theme, language) {
  const { page, ctx, shot } = x,
    records = []
  const settings = await ctx.request.put('/api/settings/ui', { data: { theme, language } })
  assert(settings.ok() && (await settings.json()).theme === theme)
  await page.goto('/studio')
  await page.evaluate(
    ({ theme, language }) => {
      localStorage.setItem('deeptutor-theme', theme)
      localStorage.setItem('deeptutor-language', language)
    },
    { theme, language }
  )
  await page.reload()
  const launch = page.getByRole('button', { name: language === 'zh' ? /骑到家还是/ : /Still 20/ })
  await launch.waitFor()
  await settledPaint(page)
  const actual = await page.evaluate(() => {
    const c = document.documentElement.classList
    return c.contains('theme-glass')
      ? 'glass'
      : c.contains('theme-snow')
        ? 'snow'
        : c.contains('dark')
          ? 'dark'
          : 'light'
  })
  assert.equal(actual, theme)
  for (const [width, height] of [...views, [720, 450]]) {
    const zoom = width === 720,
      reduced = zoom || width === 390 || width === 1064
    const key = width + 'x' + height
    await page.setViewportSize({ width, height })
    // 1440x900 physical display at 200% browser zoom has a 720x450 CSS viewport and DPR 2.
    const cdp = await ctx.newCDPSession(page)
    if (zoom)
      await cdp.send('Emulation.setDeviceMetricsOverride', {
        width,
        height,
        deviceScaleFactor: 2,
        mobile: false,
      })
    await page.emulateMedia({ reducedMotion: reduced ? 'reduce' : 'no-preference' })
    await settledPaint(page)
    assert.equal(await page.evaluate(() => matchMedia('(prefers-reduced-motion: reduce)').matches), reduced)
    if (zoom) assert.equal(await page.evaluate(() => devicePixelRatio), 2)
    await launch.scrollIntoViewIfNeeded()
    const home = await geometry(page)
    await shot(key + '-before')
    if (width === 390) await launch.tap()
    else {
      await tabTo(page, launch)
      await page.keyboard.press('Enter')
    }
    const dialog = page.locator('dialog[open]').last()
    const choice = dialog.locator('button[aria-keyshortcuts="2"]').first()
    await choice.waitFor()
    await settledPaint(page)
    const lab = await geometry(page)
    if ([1063, 1064].includes(width)) assert.equal(lab.width, width)
    const body = await contrast(page, dialog.locator('aside h2').first())
    await tabTo(page, choice)
    const button = await contrast(page, choice, true)
    await page.keyboard.press('Space')
    assert.equal(await choice.getAttribute('aria-pressed'), 'true')
    const reveal = dialog.getByRole('button', { name: /^(Reveal|揭晓)$/ })
    await tabTo(page, reveal)
    const primary = await contrast(page, reveal, true)
    assert(primary.boundary >= 3, 'Primary action boundary ' + primary.boundary)
    await shot(key + '-focused')
    await page.keyboard.press('Enter')
    await dialog.getByText('15', { exact: true }).first().waitFor()
    await settledPaint(page)
    await geometry(page)
    await shot(key + '-after')
    await page.keyboard.press('Escape')
    await dialog.waitFor({ state: 'hidden' })
    assert(await launch.evaluate(el => el === document.activeElement), 'Focus did not return')
    await shot(key + '-restored')
    let pageScale = 1
    if (zoom) {
      // In addition to layout reflow, check visual-viewport magnification at the native size.
      await cdp.send('Emulation.clearDeviceMetricsOverride')
      await page.setViewportSize({ width: 1440, height: 900 })
      try {
        await cdp.send('Emulation.setPageScaleFactor', { pageScaleFactor: 2 })
        await settledPaint(page)
        pageScale = await page.evaluate(() => visualViewport.scale)
        assert.equal(pageScale, 2)
        await geometry(page)
        await shot('zoom-200')
      } finally {
        await cdp.send('Emulation.setPageScaleFactor', { pageScaleFactor: 1 })
      }
    }
    records.push({
      width,
      height,
      zoom: zoom ? 200 : 100,
      pageScale,
      reduced,
      home,
      lab,
      body,
      button,
      primary,
    })
    await cdp.detach()
  }
  return { theme, language, records }
}

export async function canvas(x) {
  const { page, shot } = x
  await page.goto('/studio')
  const card = page.locator('[data-node^="sample:"] article').first()
  const pos = async () =>
    card.evaluate(el => {
      const node = el.closest('[data-node]'),
        rect = node.getBoundingClientRect()
      return {
        id: node.dataset.node,
        x: rect.x,
        y: rect.y,
        left: node.style.left,
        top: node.style.top,
        world: node.parentElement.style.transform,
      }
    })
  // Read only this stack's new study home. Capture table definitions without rows or paths.
  const tables = JSON.parse(
    x
      .python(
        String.raw`
import json,sqlite3,sys
from pathlib import Path
home=Path(sys.argv[1])
schemas={}
for file in home.joinpath("data").rglob("*"):
    if not file.is_file() or file.suffix not in (".db",".sqlite",".sqlite3"):continue
    with file.open("rb") as stream:
        if stream.read(16)!=b"SQLite format 3\0":continue
    with sqlite3.connect(file.as_uri()+"?mode=ro",uri=True) as db:
        sql=db.execute("select name,sql from sqlite_master where type='table' and name not like 'sqlite_%' order by name").fetchall()
    if sql: schemas[file.relative_to(home).as_posix()]=dict(sql)
print(json.dumps(schemas))
`,
        [x.home]
      )
      .split('\n')
      .at(-1)
  )
  assert(Object.keys(tables).length, 'No SQLite schema captured')
  x.c.save('live/schema.json', { sha: x.c.sha, build: x.c.report.build, tables })
  const stablePosition = async () => {
    await card.waitFor()
    await x.homeReady()
    await settledPaint(page)
    let previous = await pos()
    const deadline = Date.now() + 5000
    while (Date.now() < deadline) {
      await sleep(100)
      const current = await pos()
      if (current.world && current.left && current.top && JSON.stringify(current) === JSON.stringify(previous))
        return current
      previous = current
    }
    throw Error('Canvas camera or card did not settle')
  }
  const before = await stablePosition()
  await shot('before')
  const box = await card.boundingBox()
  const a = box.x + box.width / 2,
    b = box.y + box.height / 2
  await page.mouse.move(a, b)
  await page.mouse.down()
  await page.mouse.move(a + 36, b + 28, { steps: 9 })
  const [write] = await Promise.all([
    page.waitForResponse(res =>
      res.request().method() === 'PUT' &&
      decodeURIComponent(new URL(res.url()).pathname) === '/api/task-board/canvas-positions/' + before.id
    ),
    page.mouse.up(),
  ])
  assert(write.ok() && !(await write.finished()), 'Canvas position write failed')
  const moved = await stablePosition()
  assert(Math.hypot(moved.x - before.x, moved.y - before.y) > 10, 'Canvas card did not move')
  await shot('moved')
  await page.reload()
  const saved = await stablePosition()
  assert(
    saved.id === moved.id && Math.abs(saved.x - moved.x) < 3 && Math.abs(saved.y - moved.y) < 3,
    'Layout not persisted'
  )
  const session = await page.context().newCDPSession(page)
  await session.send('Input.dispatchMouseEvent', {
    type: 'mouseWheel',
    x: a,
    y: b,
    deltaY: 48,
    deltaX: 0,
    modifiers: 2,
  })
  await sleep(200)
  const zoomed = await pos()
  assert(zoomed.world !== saved.world, 'Zoom failed')
  const series = page.evaluate(
    () =>
      new Promise(resolve => {
        const samples = [],
          start = performance.now()
        function tick(now) {
          samples.push(now - start)
          if (now - start < 10000) requestAnimationFrame(tick)
          else resolve(samples)
        }
        requestAnimationFrame(tick)
      })
  )
  const start = performance.now()
  while (performance.now() - start < 10000) {
    await page.mouse.wheel(4, 6)
    await page.mouse.wheel(-4, -6)
  }
  const stamps = await series
  const frames = stamps.slice(1).map((v, i) => v - stamps[i])
  assert(frames.length > 100 && stamps.at(-1) >= 10000)
  await shot('restored')
  return {
    before,
    moved,
    saved,
    zoomed,
    frames,
    p95: p95(frames),
    stalls: frames.filter(v => v > 100).length,
  }
}
export async function runVisual(c, scenario) {
  const frames = await scenario('layout/canvas', canvas)
  c.save('frames.json', { sha: c.sha, build: c.report.build, ...frames })
  if (c.base === c.sha) return
  const matrix = []
  for (const theme of themes)
    for (const lang of ['en', 'zh']) {
      matrix.push(
        await scenario('layout/' + theme + '-' + lang, x => layout(x, theme, lang), { touch: true })
      )
      c.save('live/layout/matrix.json', matrix)
    }
}

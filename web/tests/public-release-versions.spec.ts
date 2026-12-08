import { execFileSync } from 'node:child_process'
import { copyFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import os from 'node:os'
import path from 'node:path'
import fc from 'fast-check'
import { describe, expect, it } from 'vitest'

const root = path.resolve(process.cwd(), '..')
const text = (relative: string) => readFileSync(path.join(root, relative), 'utf8')
const webRequire = createRequire(path.join(root, 'web/package.json'))
const semver = webRequire('next/dist/compiled/semver') as { satisfies(version: string, range: string): boolean }

function nodeVersions(markdown: string): string[] {
  return Array.from(markdown.matchAll(/\bNode(?:\.js)?\s+(\d+(?:\.\d+)*(?:\+)?)/gi), match => match[1])
}

function requirementVersions(markdown: string, row: string, column: number): string[] {
  return markdown.split(/\r?\n/)
    .map(line => line.split('|').map(cell => cell.trim()))
    .filter(cells => cells[1] === row)
    .flatMap(cells => nodeVersions(cells[column] ?? ''))
}

describe('published version and runtime contracts', () => {
  it('injects the exact backend version into the compiled frontend, including prereleases', () => {
    // P2-06. Evaluate the real next.config in a fresh source checkout for each example.
    fc.assert(fc.property(
      fc.tuple(fc.integer({ min: 0, max: 80 }), fc.integer({ min: 0, max: 80 }), fc.integer({ min: 0, max: 80 })),
      fc.constantFrom('', 'b', 'rc'),
      fc.integer({ min: 0, max: 30 }),
      (parts, stage, sequence) => {
        const version = parts.join('.') + (stage ? stage + sequence : '')
        const fixture = mkdtempSync(path.join(os.tmpdir(), 'Learner Studio 课程-'))
        try {
          mkdirSync(path.join(fixture, 'web'))
          mkdirSync(path.join(fixture, 'deeptutor'))
          const config = path.join(fixture, 'web', 'next.config.js')
          copyFileSync(path.join(root, 'web', 'next.config.js'), config)
          writeFileSync(path.join(fixture, 'deeptutor', '__version__.py'), `__version__ = "${version}"\n`)
          const shown = execFileSync(process.execPath, ['-e',
            'process.stdout.write(require(process.argv[1]).env.NEXT_PUBLIC_APP_VERSION)', config],
            { cwd: fixture, env: { NODE_ENV: 'test', HOME: fixture, DEEPTUTOR_HOME: fixture }, encoding: 'utf8' })
          expect(shown).toBe(version)
        } finally {
          rmSync(fixture, { recursive: true, force: true })
        }
      }
    ), { numRuns: 22 })
  })

  it('matches published install pins and admits the documented Node major for source development', () => {
    // P2-07. Use npm-compatible semver, not a text comparison of range spellings.
    const range = JSON.parse(text('web/package.json')).engines.node as string
    const pinned = /^node_version=(\d+\.\d+\.\d+)$/m.exec(text('packaging/macos-fast-install/install-online.sh'))![1]
    const major = pinned.split('.')[0]
    const supported = Number(major)
    const lockRange = JSON.parse(text('web/package-lock.json')).packages[''].engines.node as string
    expect(lockRange).toBe(range)

    const guide = text('docs-for-user/INSTALL-MACOS.md').split(/^## macOS 安装指南\s*$/m)
    const contributing = text('CONTRIBUTING.md').split(/^## 贡献指南\s*$/m)
    expect(guide).toHaveLength(2)
    expect(contributing).toHaveLength(2)
    const locales = [
      { readme: 'README.md', runtime: 'Runtime', computer: 'Computer' },
      { readme: 'README.zh-CN.md', runtime: '运行时', computer: '电脑' },
    ]
    for (const [index, { readme, runtime, computer }] of locales.entries()) {
      for (const [file, markdown] of [[readme, text(readme)], ['INSTALL-MACOS.md', guide[index]]]) {
        expect(requirementVersions(markdown, runtime, 2), `${file} / ${runtime} / Terminal`).toEqual([pinned])
        expect(requirementVersions(markdown, computer, 3), `${file} / ${computer} / source`).toEqual([major])
      }
      const testedRuntime = /\bNode(?:\.js)?\s+(\d+)\s+LTS\s*[(（][^()（）\d]*(\d+\.\d+\.\d+)[)）]/
      expect(testedRuntime.exec(guide[index])?.slice(1), `INSTALL-MACOS.md / ${runtime} introduction`).toEqual([major, pinned])
      expect(new Set(nodeVersions(contributing[index])), `CONTRIBUTING.md / ${computer}`).toEqual(new Set([major]))
    }
    expect(semver.satisfies(pinned, range)).toBe(true)
    fc.assert(fc.property(
      fc.integer({ min: Math.max(0, supported - 5), max: supported + 5 }),
      fc.integer({ min: 0, max: 100 }), fc.integer({ min: 0, max: 100 }),
      (major, minor, patch) => {
        expect(semver.satisfies(`${major}.${minor}.${patch}`, range)).toBe(major === supported)
      }
    ), { numRuns: 80, examples: [[supported, 0, 0], [supported - 1, 99, 99], [supported + 1, 0, 0]] })
  })
})

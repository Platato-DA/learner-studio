import fc from 'fast-check'
import { expect, it } from 'vitest'
import { importMaterialBatch } from '@/lib/course-material-batch'
import { COURSE_MATERIAL_FILENAME_MAX_CHARS, COURSE_MATERIAL_MAX_BYTES, precheckCourseMaterialFile, safeFilename } from '@/lib/course-materials-api'

const nameChars = fc.constantFrom('本', '课', '讲', 'a', 'é', '🍎', '。', '-', '_')
const suffix = fc.constantFrom('.jpg', '.JPEG', '.png', '.webp', '.pdf', '.docx', '.pptx', '.md', '.txt')

it('P1 preserves the extension on long Unicode originals and enforces the same 25 MiB limit on notes and documents', () => {
  fc.assert(fc.property(fc.array(nameChars, {minLength: 1, maxLength: 300}), suffix, fc.constantFrom(-1, 0, 1), (stem, extension, offset) => {
    const filename = stem.join('') + extension
    const safe = safeFilename(filename)
    expect(Array.from(safe)).toHaveLength(Math.min(Array.from(filename).length, COURSE_MATERIAL_FILENAME_MAX_CHARS))
    expect(safe.endsWith(extension)).toBe(true)
    const file = new File(['fixture'], filename)
    Object.defineProperty(file, 'size', {value: COURSE_MATERIAL_MAX_BYTES + offset})
    expect(precheckCourseMaterialFile(file)?.code ?? null).toBe(offset > 0 ? 'file_too_large' : null)
  }), { numRuns: 150 })
})

it('P1 imports each selected original once, retains every rejected file, and bounds concurrent uploads at two', async () => {
  await fc.assert(fc.asyncProperty(fc.array(fc.boolean(), { minLength: 1, maxLength: 12 }), async outcomes => {
    const files = outcomes.map((_, index) => new File([String(index)], `同名课件.txt`))
    let active = 0
    let highWater = 0
    const invoked: File[] = []
    const accepted: File[] = []
    const failures = await importMaterialBatch(files, async file => {
      invoked.push(file)
      highWater = Math.max(highWater, ++active)
      await Promise.resolve()
      active--
      if (!outcomes[files.indexOf(file)]) throw new Error('unavailable')
      return file
    }, file => accepted.push(file))
    expect(highWater).toBe(Math.min(2, files.length))
    expect(invoked).toEqual(files)
    expect(new Set(invoked).size).toBe(files.length)
    expect(accepted).toEqual(files.filter((_, index) => outcomes[index]))
    expect(failures.map(failure => failure.file)).toEqual(files.filter((_, index) => !outcomes[index]))
  }), { numRuns: 80 })
})

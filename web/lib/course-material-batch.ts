import type { DragEvent } from 'react'

export function materialDropHandlers(importFiles: (files: File[]) => void, disabled = false) {
  return {
    onDragOver(event: DragEvent) {
      if (!event.dataTransfer.types.includes('Files')) return
      event.preventDefault()
      event.dataTransfer.dropEffect = disabled ? 'none' : 'copy'
    },
    onDrop(event: DragEvent) {
      if (!event.dataTransfer.types.includes('Files')) return
      event.preventDefault()
      event.stopPropagation()
      if (!disabled && event.dataTransfer.files.length) importFiles(Array.from(event.dataTransfer.files))
    },
  }
}

/** Independent originals can stream together. List failures in picker order. */
export async function importMaterialBatch<T>(
  files: readonly File[],
  upload: (file: File) => Promise<T>,
  onImport: (result: T) => void,
  current: () => boolean = () => true,
): Promise<{ file: File; error: unknown }[]> {
  let nextIndex = 0
  const failures: { file: File; error: unknown }[] = []
  async function worker() {
    while (current() && nextIndex < files.length) {
      const file = files[nextIndex++]
      try {
        const result = await upload(file)
        if (current()) onImport(result)
      } catch (error) {
        failures.push({ file, error })
      }
    }
  }
  await Promise.all(Array.from({ length: Math.min(2, files.length) }, worker))
  return failures.sort((a, b) => files.indexOf(a.file) - files.indexOf(b.file))
}

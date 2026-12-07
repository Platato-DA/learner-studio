import {
  COURSE_MATERIAL_MAX_BYTES,
  courseFileRejectionFromError,
  type CourseFileRejection,
} from '@/lib/course-materials-api'

type Copy = (zh: string, en: string) => string

/**
 * Localized, actionable copy for a courseware file rejection.
 *
 * The server and the client precheck speak the same machine codes, so a file
 * refused before transmission and a file refused at the boundary read exactly
 * the same. The English backend debug message is never shown: every code the
 * server can produce has its own copy here, and each one names what the
 * student can do next instead of offering only a retry.
 */
export function courseFileRejectionCopy(rejection: CourseFileRejection, ux: Copy): string {
  switch (rejection.code) {
    case 'file_too_large': {
      const maxBytes = rejection.maxBytes ?? COURSE_MATERIAL_MAX_BYTES
      const size = maxBytes % (1024 * 1024) === 0
        ? `${maxBytes / (1024 * 1024)} MiB`
        : ux(`${maxBytes.toLocaleString('zh-CN')} 字节`, `${maxBytes.toLocaleString('en-US')} bytes`)
      return ux(
        `这个文件超过 ${size} 上限。请拆分章节、压缩 PDF 并保留文字层，或上传更小的文本版。`,
        `This file exceeds the ${size} limit. Split it by chapter, compress the PDF while keeping its text layer, or upload a smaller text version.`
      )
    }
    case 'legacy_file_type':
      return ux(
        `旧版 ${rejection.suffix} 格式不能直接读取。请把它另存为 ${rejection.target} 后再添加。`,
        `Old ${rejection.suffix} files cannot be read directly. Save it as ${rejection.target} and add that file instead.`
      )
    case 'unsupported_file_type':
      return ux(
        `暂时无法读取${rejection.suffix || '这种'}格式的文件。可另存为 PDF、DOCX、PPTX、Markdown、纯文本或 JPG、PNG、WebP 图片。`,
        `${rejection.suffix || 'This file type'} cannot be read yet. Use PDF, DOCX, PPTX, Markdown, plain text, JPG, PNG or WebP instead.`
      )
    case 'empty_file':
      return ux(
        '空文件无法读取。请确认文件里有内容后再试。',
        'An empty file cannot be read. Check that the file has content, then try again.'
      )
    case 'missing_filename':
      return ux(
        '这个文件没有可用的文件名。请重命名后再试。',
        'This file has no usable name. Rename it, then try again.'
      )
  }
}

/**
 * The localized rejection copy for an upload/replace failure, or `null` when
 * the failure is not a file rejection (network, conflict, server error) and
 * the caller should fall back to its generic handling.
 */
export function describeCourseFileError(error: unknown, ux: Copy): string | null {
  const rejection = courseFileRejectionFromError(error)
  return rejection ? courseFileRejectionCopy(rejection, ux) : null
}

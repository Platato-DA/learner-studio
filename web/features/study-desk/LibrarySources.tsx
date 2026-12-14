'use client'

import { useEffect, useRef, useState } from 'react'
import { courseMaterialFileAccept, listCourseMaterials, precheckCourseMaterialFile, type CourseFileRejection, type CourseMaterial } from '@/lib/course-materials-api'
import { importMaterialBatch, materialDropHandlers } from '@/lib/course-material-batch'
import { captureClientBoundary } from '@/lib/client-cache'
import { ImportPrivacy } from '@/features/learner-studio/ImportPrivacy'
import { VisionReadDialog, awaitingVision, needsVision } from '@/features/learner-studio/VisionReadDialog'
import { scopedUrl } from '@/lib/workspace-scope'
import { listCourses, type StudyCourse } from '@/lib/courses-api'
import { fieldClass, secondaryClass } from '@/features/learner-studio/shared'
import { courseFileRejectionCopy } from '@/features/learner-studio/upload-error-copy'
import { useSpaceCopy } from '@/features/learner-studio/space-copy'
import { libraryMaterialPath, studyLibraryApi, studyRequest, StudyRequestError, type LibrarySource, type LibraryView } from './api'

export const sourceInProgress = (source: LibrarySource) => ['queued', 'parsing'].includes(source.detail?.status || '')

export function httpHref(value?: string) {
  return value && /^https?:\/\//i.test(value) ? value : undefined
}

/** The file rejection a study-library import returned, or null for other failures. */
function studyImportFileRejection(error: unknown): CourseFileRejection | null {
  if (!(error instanceof StudyRequestError)) return null
  const code = error.code
  if (
    code !== 'file_too_large' &&
    code !== 'empty_file' &&
    code !== 'unsupported_file_type' &&
    code !== 'legacy_file_type' &&
    code !== 'missing_filename'
  ) return null
  const details = error.details ?? {}
  return {
    code,
    suffix: String(details.suffix ?? ''),
    target: details.target ? String(details.target) : undefined,
    maxBytes: typeof details.max_bytes === 'number' ? details.max_bytes : undefined,
  }
}

/** The qa-ready sources a question will use: explicit choices win, otherwise the server default scope. */
export function selectedLibrarySources(sources: LibrarySource[], choices: Record<string, boolean>) {
  return sources.filter(source => source.qa_ready && (choices[source.key] ?? source.qa_scope === 'default'))
}

export function LibrarySources({ view, workspace, choices, applyChoices, refresh, openOriginal }: {
  view: LibraryView
  workspace: string
  choices: Record<string, boolean>
  applyChoices: (next: Record<string, boolean>) => void
  refresh: () => Promise<void>
  openOriginal: (source: LibrarySource) => void
}) {
  const toggle = (key: string, value: boolean) => applyChoices({ ...choices, [key]: value })
  const { copy } = useSpaceCopy()
  const [busy, setBusy] = useState('')
  const uploading = useRef(false)
  const [progress, setProgress] = useState({ imported: 0, total: 0 })
  const [visionTarget, setVisionTarget] = useState<{ source: LibrarySource; changed?: boolean } | null>(null)
  const [error, setError] = useState('')
  const [add, setAdd] = useState<'original' | 'link' | null>(null)
  const [url, setUrl] = useState('')
  const library = view.library
  const base = studyLibraryApi(library.id)
  const acceptsUpload = library.owner.kind === 'course' || library.owner.kind === 'topic'
  const statuses: Record<string, string> = {
    queued: copy('等待处理', 'Queued'), parsing: copy('正在处理', 'Reading'),
    ready: copy('可用于问答', 'Ready for questions'), partial: copy('部分可读', 'Partially readable'),
    failed: copy('需要处理', 'Needs attention'), interrupted: copy('读取中断', 'Reading interrupted'),
    pending: copy('未读取', 'Unread'), unavailable: copy('不可用', 'Unavailable'),
  }
  async function update(id: string, request: () => Promise<unknown>, describeError?: (error: unknown) => string) {
    setBusy(id)
    setError('')
    try {
      await request()
    } catch (error) {
      setError(describeError ? describeError(error) : error instanceof Error ? error.message : String(error))
    } finally {
      try {
        await refresh()
      } catch {
        setError(previous => previous || copy('资料列表暂时无法刷新。请重新打开资料库。', 'The source list could not refresh. Reopen the library.'))
      } finally {
        setBusy('')
      }
    }
  }

  function describeUploadError(error: unknown): string {
    const rejection = studyImportFileRejection(error)
    if (rejection) return courseFileRejectionCopy(rejection, copy)
    return copy('课件没有上传成功。请稍后重试。', 'The material could not be uploaded. Try again.')
  }
  async function importFiles(files: File[]) {
    if (!files.length || uploading.current) return
    uploading.current = true
    setBusy('upload')
    setError('')
    setProgress({ imported: 0, total: files.length })
    const boundary = captureClientBoundary()
    try {
      const failures = await importMaterialBatch(files, async file => {
        const rejection = precheckCourseMaterialFile(file)
        if (rejection) throw new Error(courseFileRejectionCopy(rejection, copy))
        const form = new FormData()
        form.append('file', file, file.name)
        try {
          await studyRequest(`${base}/imports`, workspace, form)
        } catch (cause) {
          throw new Error(describeUploadError(cause))
        }
      }, () => setProgress(previous => ({ ...previous, imported: previous.imported + 1 })), boundary.isCurrent)
      if (!boundary.isCurrent()) return
      if (failures.length) setError(failures.map(({ file, error }) =>
        `${file.name} · ${error instanceof Error ? error.message : copy('上传失败，请重试。', 'Upload failed. Try again.')}`,
      ).join(' · '))
      if (failures.length < files.length) await refresh()
    } catch {
      if (boundary.isCurrent()) setError(copy('课件已提交，资料列表暂时未能刷新。请重新打开资料库。', 'The upload finished, but the list could not refresh. Reopen the library.'))
    } finally {
      uploading.current = false
      if (boundary.isCurrent()) setBusy('')
    }
  }

  function retryRead(source: LibrarySource, recipient?: string) {
    if (!source.ref.material_id) return
    if (needsVision(source.detail?.reason || source.qa_reason) && !recipient) { setVisionTarget({ source }); return }
    const path = libraryMaterialPath(library.id, source.ref.material_id, source.key, recipient ? source.ref.version : undefined, '/retry')
    const requestPath = recipient ? path + '&use_vision=true&vision_recipient=' + encodeURIComponent(recipient) : path
    void update(source.key, () => studyRequest(requestPath, workspace, {}), error => {
      if (error instanceof StudyRequestError && error.code === 'vision_recipient_changed') {
        setVisionTarget({ source, changed: true })
        return ''
      }
      return error instanceof StudyRequestError && error.status === 409
        ? copy('照片已更换。请查看当前原件，再确认读取。', 'The photo changed. Check the current original and confirm again.')
        : copy('未能开始读取，请再试一次。', 'Reading could not start. Try again.')
    })
  }

  const reasonCopy = (reason: string) => {
    switch (reason) {
      case 'vision_consent_required': return copy('照片已保存在本机，可以用视觉模型识别文字。', 'The photo is saved locally. You can read it with your vision model.')
      case 'vision_model_required': return copy('请连接支持图片的视觉模型，或添加文字版。', 'Connect a vision model or add a text copy.')
      case 'vision_read_failed': return copy('视觉模型读取失败。可以重试或换一张照片。', 'The vision model could not read the image. Retry or use another photo.')
      case 'image_unreadable': return copy('没有识别到文字。可以换一张清晰的照片。', 'No legible text was found. Try a clearer photo.')
      case 'unparsed': return copy('未能读取内容。', 'Could not read the material.')
      case 'text_layer': return copy('这份文件没有可复制的文本层。可打开原件，或换一份可访问的导出。', 'This file has no copyable text layer. Open the original or use an accessible export.')
      case 'sparse_text': return copy('这份文件能提取的文字很少。可打开原件核对，或换一份完整导出。', 'Very little text could be extracted. Check the original or use a complete export.')
      case 'no_points': return copy('没有定位到可引用的内容。可打开原件核对。', 'No citable content was located. Check the original.')
      case 'image_only': return copy('这一页只有图片。可打开原件查看。', 'This page is image-only. Open the original to view it.')
      case 'empty_page': return copy('这一页是空页。', 'This page is empty.')
      case 'encrypted': return copy('文件已加密。请导出为未加密副本后重新上传。', 'The file is encrypted. Export an unencrypted copy and upload it again.')
      case 'corrupt': return copy('文件损坏或格式不完整。可重试读取，或换一份文件。', 'The file is corrupt or incomplete. Retry reading or replace the file.')
      case 'time_budget': return copy('解析超时。可重试读取，或拆分成更小的文件。', 'Reading timed out. Retry or split the file into smaller parts.')
      case 'unsupported': return copy('暂不支持这种格式。可使用 PDF、PPTX、DOCX、MD、TXT 或 JPG、PNG、WebP。', 'This format is unsupported. Use PDF, PPTX, DOCX, MD, TXT, JPG, PNG or WebP.')
      case 'page_limit_exceeded': return copy('一份文件只自动读取前 400 页。可以拆分文件读取后面的内容，或打开原页用画面识别阅读。', 'Only the first 400 pages of one file are read automatically. Split the file to read the rest, or open the original page and read it with vision.')
      case 'ocr_low_confidence': return copy('文字识别置信度低。可打开原件核对，或提供更清晰的文本。', 'Text recognition confidence is low. Check the original or provide clearer text.')
      case 'formula_text_incomplete': return copy('公式文本不完整。可打开原件核对。', 'Formula text is incomplete. Check the original.')
      default: return ''
    }
  }
  const sourceCheckbox = (source: LibrarySource, name: string) => {
    const sameName = view.sources.some(row => row.key !== source.key && row.label === source.label)
    const localOriginal = acceptsUpload && source.ref.course_id === library.owner.id
    const owner = sameName || (source.ref.course_id && !localOriginal)
      ? source.detail?.owner?.name || (localOriginal ? library.title : undefined)
      : undefined
    const count = source.detail?.page_count
    const pages = count ? source.detail?.page_kind === 'slide' ? copy(`${count} 张幻灯片`, `${count} slides`)
      : source.detail?.page_kind === 'block' ? copy(`${count} 段`, `${count} sections`)
        : copy(`${count} 页`, `${count} pages`) : undefined
    const version = sameName && source.ref.version ? copy(`版本 ${source.ref.version.slice(0, 8)}`, `Version ${source.ref.version.slice(0, 8)}`) : undefined
    const detail = [owner, pages, version].filter(Boolean).join(' · ')
    return <label className="flex min-h-11 min-w-0 flex-1 items-start gap-2 py-2 text-sm">
    <input type="checkbox" checked={source.qa_ready && (choices[source.key] ?? source.qa_scope === 'default')}
      onChange={event => toggle(source.key, event.target.checked)} disabled={!source.qa_ready}
      className="mt-0.5 h-4 w-4 shrink-0 accent-[var(--studio-accent)]" />
    <span className="min-w-0 break-words">{name}
      {detail && <span className="mt-0.5 block text-xs text-[var(--muted-foreground)]">{detail}</span>}
    </span>
    </label>
  }
  const materials = view.sources.filter(source => source.kind !== 'web_link')
  const selectable = view.sources.filter(source => source.qa_ready)
  return <div className="space-y-3 p-4" {...(acceptsUpload && materialDropHandlers(files => { void importFiles(files) }, Boolean(busy)))}>
    <h2 className="font-semibold">{copy('资料', 'Sources')}</h2>
    <div className="flex flex-wrap gap-2">
      {acceptsUpload && <label className={`${secondaryClass} relative cursor-pointer focus-within:ring-2 focus-within:ring-[var(--ring)]`}>
        {busy === 'upload' ? copy('上传中…', 'Uploading…') : copy('上传课件', 'Upload material')}
        <input type="file" multiple accept={courseMaterialFileAccept} className="sr-only" disabled={Boolean(busy)}
          onChange={event => {
            const files = Array.from(event.target.files ?? [])
            event.target.value = ''
            void importFiles(files)
          }} />
      </label>}
      <button type="button" className={secondaryClass} aria-expanded={add === 'original'}
        onClick={() => setAdd(add === 'original' ? null : 'original')}>{copy('复用课件', 'Reuse material')}</button>
      <button type="button" className={secondaryClass} aria-expanded={add === 'link'}
        onClick={() => setAdd(add === 'link' ? null : 'link')}>{copy('添加网页', 'Add web page')}</button>
    </div>
    {acceptsUpload && <ImportPrivacy workspace={workspace} />}
    {progress.total > 1 && <p role="status" className="text-xs tabular-nums">{copy(
      `已导入 ${progress.imported} / ${progress.total}`, `Imported ${progress.imported} / ${progress.total}`,
    )}</p>}
    <VisionReadDialog filename={visionTarget?.source.label} recipientChanged={visionTarget?.changed} onCancel={() => setVisionTarget(null)}
      onConfirm={recipient => { const source = visionTarget?.source; setVisionTarget(null); if (source) retryRead(source, recipient) }} />
    {add === 'original' && <ReuseOriginal workspace={workspace} busy={Boolean(busy)} onAttach={(course, material) => {
      void update('attach', async () => {
        await studyRequest(`${base}/sources`, workspace, { course_id: course, material_id: material })
        setAdd(null)
      })
    }} />}
    {add === 'link' && <form className="space-y-2" onSubmit={event => {
      event.preventDefault()
      void update('link', async () => {
        await studyRequest(`${base}/links`, workspace, { url: url.trim() })
        setUrl('')
        setAdd(null)
      })
    }}>
      <label className="block text-sm">{copy('网页地址', 'Web page URL')}
        <input name="url" type="url" className={`${fieldClass} mt-1`} required value={url} onChange={event => setUrl(event.target.value)} />
      </label>
      <button className={secondaryClass} disabled={Boolean(busy)}>{copy('保存链接', 'Save link')}</button>
    </form>}
    {error && <p role="alert" className="break-words text-sm text-[var(--destructive)]">{error}</p>}
    {!materials.length && !view.links.length && <p className="text-sm text-[var(--muted-foreground)]">{copy('库里还没有资料。', 'This library is empty.')}</p>}
    {selectable.length > 1 && <div className="flex flex-wrap gap-2">
      <button type="button" className="min-h-9 px-2 text-xs underline underline-offset-4" onClick={() => applyChoices({})}>{copy('全选', 'Select all')}</button>
      <button type="button" className="min-h-9 px-2 text-xs underline underline-offset-4" onClick={() => applyChoices(Object.fromEntries(selectable.map(row => [row.key, false])))}>{copy('清空', 'Clear all')}</button>
    </div>}
    <ul className="divide-y divide-[var(--border)]">
      {materials.map(source => {
        const status = source.detail?.status || (source.qa_ready ? 'ready' : 'unavailable')
        const reason = source.detail?.reason || source.qa_reason
        return <li key={source.key} className="py-2">
          {sourceCheckbox(source, source.label)}
          <div className="flex flex-wrap items-center gap-x-3 px-6 text-xs text-[var(--muted-foreground)]">
            <span role={sourceInProgress(source) ? 'status' : undefined}>{awaitingVision(status, reason) ? copy('已保存，等待读取图片', 'Saved · awaiting image reading') : statuses[status] || status}</span>
            {source.qa_ready && selectable.length > 1 &&
              <button type="button" className="min-h-9 underline underline-offset-4" onClick={() => applyChoices({
                ...Object.fromEntries(selectable.map(row => [row.key, false])), [source.key]: true,
              })}>{copy('仅此项', 'Only this one')}</button>}
            {source.ref.material_id && source.ref.version && <>
              <button type="button" className="min-h-9 underline underline-offset-4" onClick={() => openOriginal(source)}>{copy('查看原件', 'View original')}</button>
              {['failed', 'interrupted', 'partial', 'awaiting_vision'].includes(status) &&
                <button type="button" className="min-h-9 underline underline-offset-4" disabled={Boolean(busy)}
                  onClick={() => retryRead(source)}>{busy === source.key ? copy('重试中…', 'Retrying…') : needsVision(reason) ? copy('用视觉模型读取', 'Read with vision model') : copy('重试读取', 'Retry reading')}</button>}
            </>}
          </div>
          {(!source.qa_ready || status === 'partial') && reason && !sourceInProgress(source) &&
            <div className="px-6 text-xs text-[var(--muted-foreground)]">{reasonCopy(reason) || copy('暂时无法用于问答。可以打开原件核对或重新读取。', 'Not available for questions yet. Check the original or read it again.')}
              {reason === 'vision_model_required' && <a className="ml-2 underline" href={scopedUrl('/settings/llm', workspace)}>{copy('连接视觉模型', 'Connect a vision model')}</a>}
              {!reasonCopy(reason) && <details><summary className="cursor-pointer py-1">{copy('诊断信息', 'Diagnostic details')}</summary><code>{reason}</code></details>}
            </div>}
        </li>
      })}
      {view.links.map(link => {
        const source = view.sources.find(row => row.key === `web_link:${link.id}`)
        const label = link.label || link.url
        return <li key={link.id} className="py-2">
          {source ? sourceCheckbox(source, label) : <p className="break-all py-2 text-sm">{label}</p>}
          {label !== link.url && <p className="break-all text-xs text-[var(--muted-foreground)]">{link.url}</p>}
          <div className="flex flex-wrap items-center gap-x-3 text-xs text-[var(--muted-foreground)]">
            <span>{busy === link.id ? copy('正在读取…', 'Reading…') : statuses[link.status] || link.status}</span>
            {source?.qa_ready && selectable.length > 1 &&
              <button type="button" className="min-h-9 underline underline-offset-4" onClick={() => applyChoices({
                ...Object.fromEntries(selectable.map(row => [row.key, false])), [source.key]: true,
              })}>{copy('仅此项', 'Only this one')}</button>}
            {httpHref(link.url) && <a className="inline-flex min-h-9 items-center underline underline-offset-4" href={link.url} target="_blank" rel="noreferrer">{copy('打开网页', 'Open page')}</a>}
            <button type="button" className="min-h-9 underline underline-offset-4" disabled={Boolean(busy)}
              onClick={() => void update(link.id, () => studyRequest(`${base}/links/${encodeURIComponent(link.id)}/read`, workspace, {}))}>
              {link.status === 'pending' ? copy('读取网页', 'Read page') : link.status === 'failed' ? copy('重试读取', 'Retry reading') : copy('重新读取', 'Read again')}
            </button>
          </div>
          {link.error && <p className="break-words text-xs text-[var(--muted-foreground)]">{link.error}</p>}
          {link.body_state && !link.readable && <p className="text-xs text-[var(--muted-foreground)]">{copy('已读正文不可用', 'Saved page text is unavailable')} · {link.body_state}</p>}
        </li>
      })}
    </ul>
  </div>
}

function ReuseOriginal({ workspace, busy, onAttach }: { workspace: string; busy: boolean; onAttach: (course: string, material: string) => void }) {
  const { copy } = useSpaceCopy()
  const [courses, setCourses] = useState<StudyCourse[] | null>(null)
  const [course, setCourse] = useState('')
  const [materials, setMaterials] = useState<CourseMaterial[] | null>(null)
  const [material, setMaterial] = useState('')
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    let active = true
    const write = (run: () => void) => { if (active) run() }
    const request = course
      ? listCourseMaterials(course).then(data => write(() => setMaterials(data.materials)))
      : listCourses({ force: true, workspaceId: workspace }).then(data => write(() => setCourses(data)))
    void request.catch(error => write(() => setError(error.message)))
    return () => { active = false }
  }, [course, retry, workspace])
  return <form className="space-y-2 rounded-xl border border-[var(--border)] p-3" onSubmit={event => {
    event.preventDefault()
    if (material) onAttach(course, material)
  }}>
    <label className="block text-sm">{copy('原件所属课程', 'Original course')}
      <select value={course} className={`${fieldClass} mt-1`} onChange={event => {
        setCourse(event.target.value); setMaterials(null); setMaterial(''); setError('')
      }}>
        <option value="">{courses ? copy('选择课程', 'Choose a course') : copy('加载课程…', 'Loading courses…')}</option>
        {courses?.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
      </select>
    </label>
    {course && <label className="block text-sm">{copy('原件', 'Original')}
      <select value={material} className={`${fieldClass} mt-1`} onChange={event => setMaterial(event.target.value)}>
        <option value="">{materials ? materials.length ? copy('选择课件', 'Choose material') : copy('此课程没有课件', 'No course materials') : copy('加载课件…', 'Loading materials…')}</option>
        {materials?.map(row => <option key={row.id} value={row.id}>{row.filename}
          {materials.some(other => other.id !== row.id && other.filename === row.filename) && ` · ${copy('版本', 'Version')} ${row.version.slice(0, 8)}`}
        </option>)}
      </select>
    </label>}
    {error && <div role="alert" className="text-sm"><p>{error}</p><button type="button" className={secondaryClass}
      onClick={() => { setError(''); setRetry(value => value + 1) }}>{copy('重试', 'Try again')}</button></div>}
    <button className={secondaryClass} disabled={busy || !material}>{copy('加入本库', 'Add to this library')}</button>
  </form>
}

'use client'

import { useRef, useState } from 'react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { ArrowRight, Paperclip, SendHorizontal } from 'lucide-react'
import { ApiError } from '@/shared/api/errors'
import { DEFAULT_COURSE_COLORS, type StudyCourse } from '@/lib/courses-api'
import {
  courseMaterialFileAccept,
  importCourseWithMaterial,
  precheckCourseMaterialFile,
  safeFilename,
  uploadCourseMaterial,
} from '@/lib/course-materials-api'
import { importMaterialBatch, materialDropHandlers } from '@/lib/course-material-batch'
import { IMPORT_INTENT_KEY } from '@/lib/workbench-entry'
import { browserStorage } from '@/shared/storage'
import { randomUuid } from '@/lib/random-uuid'
import { ImportPrivacy } from './ImportPrivacy'
import { recoveryPrincipalEpoch } from '@/lib/recovery-principal'
import { questionDraftHref } from '@/lib/learner-composer'
import { activeWorkspaceId, scopedUrl } from '@/lib/workspace-scope'
import { useStudioCopy } from './copy'
import { useAccountEpoch } from './shared'
import { useSpaceCopy } from './space-copy'
import { StudioCard, StudioPill } from './StudioUI'
import { courseFileRejectionCopy, describeCourseFileError } from './upload-error-copy'

const inputChrome =
  'rounded-xl border border-[var(--studio-border)] bg-[var(--studio-canvas)] px-3 text-base text-[var(--studio-ink)] placeholder:text-[var(--studio-muted)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--studio-accent)] sm:text-sm'

type FileFirstTarget = Pick<StudyCourse, 'id'> | null

type FileFirstFailure = {
  message: string
  files?: File[]
  courseId?: string
  requestId?: string
  retryable: boolean
}

function inputForFileCourse(file: File, fallbackName: string) {
  // The filename is already the learner's own name for the material. Only the
  // extension is removed; subject pack, color, mode and persona stay at their
  // defaults and can be edited on the course later.
  const stripped = safeFilename(file.name).replace(/\.[^.]+$/, '').trim()
  return {
    name: Array.from(stripped || fallbackName).length > 60
      ? Array.from(stripped).slice(0, 59).join('') + '…' : stripped || fallbackName,
    color: DEFAULT_COURSE_COLORS[0],
  }
}

/** Read the first file before creating a new course. Existing courses keep their normal upload flow. */
export function useFileFirstCourseImport({
  scope,
  target = null,
  navigate,
  beforeCreate,
}: {
  scope: string
  target?: FileFirstTarget
  navigate: (href: string) => void
  beforeCreate?: { run: () => Promise<void>; failureMessage: string }
}) {
  const { copy: ux } = useSpaceCopy()
  const inputRef = useRef<HTMLInputElement | null>(null)
  const inFlight = useRef(false)
  const preparedRequest = useRef<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [fileName, setFileName] = useState('')
  const [failure, setFailure] = useState<FileFirstFailure | null>(null)

  const [progress, setProgress] = useState({ imported: 0, total: 0 })
  const [partialHref, setPartialHref] = useState('')

  async function importFiles(files: File[], destination: FileFirstTarget, requestId = randomUuid(), skipped: { file: File; message: string }[] = []) {
    if (inFlight.current || !files.length) return
    inFlight.current = true
    setBusy(true)
    setFileName(files[0].name)
    setFailure(null)
    setPartialHref('')
    setProgress({ imported: 0, total: files.length })
    const epoch = recoveryPrincipalEpoch()
    const current = () => scope === activeWorkspaceId() && epoch === recoveryPrincipalEpoch()
    const remaining = [...files]
    const failed = skipped.map(item => ({ ...item, retryable: false }))
    let course = destination
    let firstMaterial = ''
    const received = (receipt: { material: { id: string; status?: string } }) => {
      if (!firstMaterial && course && current()) {
        firstMaterial = receipt.material.id
        if (files.length === 1 && !skipped.length && receipt.material.status !== 'failed') {
          browserStorage.writeRaw('session', IMPORT_INTENT_KEY, JSON.stringify({
            requestId, principalEpoch: epoch, workspace: scope, courseId: course.id,
            materialId: firstMaterial, createdAt: Date.now(),
          }))
        }
      }
      setProgress(previous => ({ ...previous, imported: previous.imported + 1 }))
    }
    try {
      if (!course && beforeCreate && preparedRequest.current !== requestId) {
        try {
          await beforeCreate.run()
        } catch {
          if (current()) setFailure({ files, requestId, retryable: true, message: beforeCreate.failureMessage })
          return
        }
        if (!current()) return
        preparedRequest.current = requestId
      }
      // A lost creation receipt must replay the same request, even in a batch.
      while (!course && remaining.length && current()) {
        const file = remaining[0]
        const first = await importCourseWithMaterial(file, inputForFileCourse(file, ux('新建课程', 'New course')), requestId)
        if (!current()) return
        remaining.shift()
        if (first.course) {
          course = first.course
          received(first)
        } else {
          failed.push({ file, retryable: false, message: first.material.reason === 'encrypted'
            ? ux('这份 PDF 有密码保护。请先解锁并另存，再选择新文件。', 'This PDF is password protected. Unlock it, save a new copy, then select that file.')
            : ux('无法读取这份课件。请重新导出 PDF、DOCX 或 PPTX，或选择文字版。', 'Export a fresh PDF, DOCX or PPTX you can open, or choose a text version.') })
          requestId = randomUuid()
        }
      }
      if (!current()) return
      if (course) {
        const courseId = course.id
        const errors = await importMaterialBatch(remaining, file => uploadCourseMaterial(courseId, file), received, current)
        if (!current()) return
        for (const { file, error } of errors) {
          const reason = describeCourseFileError(error, ux)
          failed.push({ file, retryable: !reason, message: reason ?? ux('未添加成功，请重试。', 'Could not add this file. Try again.') })
        }
      }
      const search = firstMaterial ? '?' + new URLSearchParams({ material: firstMaterial }) : ''
      const href = course ? scopedUrl(`/courses/${encodeURIComponent(course.id)}${search}`, scope) : ''
      if (failed.length) {
        const retryFiles = failed.filter(item => item.retryable).map(item => item.file)
        setFailure({ files: retryFiles, courseId: course?.id, retryable: retryFiles.length > 0,
          message: [
            ...(firstMaterial ? [] : [ux('没有导入任何文件。', 'No files were imported.')]),
            ...failed.map(item => `${item.file.name} · ${item.message}`),
          ].join(' ') })
        if (firstMaterial) setPartialHref(href)
      } else if (href) {
        navigate(href)
      }
    } catch (error) {
      if (!current()) return
      const rejection = error instanceof ApiError && error.code === 'course_name_conflict'
        ? ux('已有同名课程。请打开该课添加资料，或给文件改名后再新建。', 'A course with this name exists. Add the file to that course or rename the file to create another course.')
        : describeCourseFileError(error, ux)
      const previous = failed.map(item => `${item.file.name} · ${item.message}`)
      setFailure({ files: remaining, requestId, courseId: course?.id, retryable: !rejection,
        message: [...previous, rejection ?? ux('还没收到导入结果。请点「重试上传」确认这次导入。', 'The import result did not arrive. Use Retry upload to check this import.')].join(' · ') })
    } finally {
      inFlight.current = false
      if (current()) setBusy(false)
    }
  }

  function chooseFiles(selection: FileList | readonly File[], chosenTarget: FileFirstTarget = target) {
    if (inFlight.current || !selection.length) return
    const valid: File[] = []
    const skipped: { file: File; message: string }[] = []
    for (const file of Array.from(selection)) {
      const rejection = precheckCourseMaterialFile(file)
      if (rejection) skipped.push({ file, message: ux('已跳过：', 'Skipped: ') + courseFileRejectionCopy(rejection, ux) })
      else valid.push(file)
    }
    if (!valid.length) {
      setPartialHref('')
      setProgress({ imported: 0, total: 0 })
      setFailure({ retryable: false, message: [ux('没有导入任何文件。', 'No files were imported.'),
        ...skipped.map(item => `${item.file.name} · ${item.message}`)].join(' ') })
      return
    }
    void importFiles(valid, chosenTarget, undefined, skipped)
  }

  function retry() {
    if (!failure?.retryable || !failure.files?.length) return
    void importFiles(failure.files, failure.courseId ? { id: failure.courseId } : target, failure.requestId)
  }

  const input = <>
    <input ref={inputRef} aria-label={ux('选择课件文件', 'Choose courseware file')}
      type="file" multiple accept={courseMaterialFileAccept} hidden disabled={busy}
      onChange={event => {
        if (event.target.files?.length) chooseFiles(event.target.files)
        event.target.value = ''
      }} />
    {progress.total > 1 && <p role="status" className="basis-full text-xs tabular-nums">
      {ux(`已导入 ${progress.imported} / ${progress.total}`, `Imported ${progress.imported} / ${progress.total}`)}
    </p>}
    {partialHref && <Link href={partialHref} className="text-sm underline">{ux('打开已导入的课件', 'Open imported materials')}</Link>}
  </>

  return {
    input,
    busy,
    fileName,
    failure,
    chooseFiles,
    retry,
    clearFailure: () => setFailure(null),
    openFilePicker: () => inputRef.current?.click(),
  }
}

/** Hand questions to the owning chat composer and originals to the course parser. */
export function StudioQuickAsk({ courses, importOnly = false }: { courses: StudyCourse[]; importOnly?: boolean }) {
  const accountEpoch = useAccountEpoch()
  const scope = activeWorkspaceId()
  return (
    <StudioQuickAskForm
      key={JSON.stringify([accountEpoch, scope])}
      scope={scope}
      courses={courses.filter(course => course.status !== 'archived')}
      importOnly={importOnly}
    />
  )
}

function StudioQuickAskForm({ courses, scope, importOnly }: { courses: StudyCourse[]; scope: string; importOnly: boolean }) {
  const { copy } = useStudioCopy()
  const { copy: ux } = useSpaceCopy()
  const router = useRouter()
  const input = useRef<HTMLInputElement | null>(null)
  const [question, setQuestion] = useState('')
  const [preparing, setPreparing] = useState(false)
  const [draftError, setDraftError] = useState(false)
  const [course, setCourse] = useState('')
  const selected = courses.find(item => item.id === course)
  const fileImport = useFileFirstCourseImport({
    scope,
    target: selected ?? null,
    navigate: href => router.push(href),
  })

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    const text = question.trim()
    if (!text || preparing || scope !== activeWorkspaceId()) return
    const epoch = recoveryPrincipalEpoch()
    const current = () => scope === activeWorkspaceId() && epoch === recoveryPrincipalEpoch()
    const chatUrl = scopedUrl(
      selected ? `/chat?course=${encodeURIComponent(selected.id)}` : '/chat',
      scope
    )
    setPreparing(true)
    setDraftError(false)
    try {
      const href = await questionDraftHref(chatUrl, text, scope, () => {
        if (!current()) throw new DOMException('The account or workspace changed.', 'AbortError')
      })
      if (current()) router.push(href)
    } catch {
      if (current()) setDraftError(true)
    } finally {
      setPreparing(false)
    }
  }

  const intents = [
    [ux('我没学懂', 'Get unstuck'), ux('我卡在这里：', 'I’m stuck on ')],
    [ux('我要备考', 'Prepare for an exam'), ux('帮我备考，先从', 'Help me study for ')],
    [
      ux('我要推进作业', 'Work on an assignment'),
      ux('这份作业的要求是：', 'My assignment asks me to '),
    ],
  ]

  return (
    <StudioCard className="p-4 sm:p-5">
      <form onSubmit={event => { if (importOnly) event.preventDefault(); else void submit(event) }} className="space-y-3">
        {!importOnly && <>
        <div className="grid grid-cols-[minmax(0,1fr)_auto] gap-2">
          <input
            ref={input}
            id="studio-quick-ask"
            autoFocus
            value={question}
            maxLength={2000}
            readOnly={preparing}
            onChange={event => setQuestion(event.target.value)}
            placeholder={ux('一句话说你卡在哪', 'What are you stuck on?')}
            aria-label={copy.quickAsk.label}
            enterKeyHint="send"
            className={`${inputChrome} min-h-12 min-w-0`}
          />
          <button
            type="submit"
            disabled={!question.trim() || preparing}
            aria-busy={preparing}
            className="inline-flex min-h-12 items-center justify-center gap-2 rounded-xl bg-[var(--studio-accent)] px-3 text-sm font-semibold text-[var(--studio-surface)] hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--studio-accent)] disabled:opacity-55 sm:px-4"
          >
            {preparing ? ux('正在准备…', 'Preparing…') : copy.quickAsk.submit}
            <SendHorizontal size={16} aria-hidden />
          </button>
        </div>
        {draftError && (
          <p role="alert" className="text-xs text-[var(--destructive)]">
            {ux(
              '问题仍在这里。暂时无法交给对话，请重试。',
              'Your question is still here. It could not open in chat. Try again.'
            )}
          </p>
        )}
        <div className="flex flex-wrap items-center gap-2">
          {intents.map(([label, prefix]) => (
            <StudioPill
              key={label}
              onClick={() => {
                if (!question.trim()) setQuestion(prefix)
                input.current?.focus()
              }}
            >
              {label}
            </StudioPill>
          ))}
          <Link
            href={scopedUrl('/courses?new=goal', scope)}
            className="studio-pill inline-flex items-center gap-1.5"
          >
            {ux('我有自学目标', 'Start a self-study goal')}
            <ArrowRight size={13} aria-hidden />
          </Link>
        </div>
        </>}
        <div className="flex flex-wrap items-center gap-3 border-t border-[var(--studio-border)] pt-3">
          <label className="flex w-full min-w-0 max-w-full flex-wrap items-center gap-x-3 gap-y-2 text-xs font-medium text-[var(--studio-muted)] sm:w-auto sm:flex-nowrap">
            <span className="shrink-0">{importOnly ? ux('导入到', 'Import into') : ux('学习空间', 'Learning space')}</span>
            <select
              value={course}
              disabled={fileImport.busy || preparing}
              onChange={event => setCourse(event.target.value)}
              className={`${inputChrome} min-h-10 min-w-0 max-w-full flex-1 basis-32 pr-7 sm:max-w-64 sm:flex-auto`}
            >
              <option value="">{importOnly ? ux('新建课程', 'New course') : ux('通用对话', 'General chat')}</option>
              {courses.map(item => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
          </label>
          {!selected && !importOnly && (
            <p className="max-w-lg text-xs leading-5 text-[var(--studio-muted)]">
              {courses.length === 0
                ? ux('还没有课程。先导入第一份课件，或打开示例课。', 'No courses yet. Import your first courseware file, or open an example course.')
                : copy.quickAsk.generalNotice}
              {courses.length === 0 && (
                <> <Link href={scopedUrl('/studio?examples=1#studio-samples', scope)} className="underline underline-offset-2">{ux('打开示例课', 'Open an example')}</Link></>
              )}
            </p>
          )}
        </div>
      </form>

      <div
        className="mt-3 rounded-xl border border-dashed border-[var(--studio-border)] bg-[var(--studio-canvas)] p-3"
        {...materialDropHandlers(fileImport.chooseFiles, fileImport.busy)}
      >
        {fileImport.input}
        {fileImport.busy ? (
          <p role="status" className="flex min-h-8 flex-wrap items-center gap-x-2 text-sm">
            <span className="min-w-0 break-words font-medium">{fileImport.fileName}</span>
            <span className="text-xs text-[var(--studio-muted)]">{ux('正在创建课程并添加…', 'Creating the course and adding it…')}</span>
          </p>
        ) : (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <button
              type="button"
              onClick={fileImport.openFilePicker}
              className="inline-flex min-h-8 items-center gap-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-4 hover:underline"
            >
              <Paperclip size={15} aria-hidden />
              {importOnly ? ux('选择文件', 'Choose file') : copy.firstCourse.import}
            </button>
            <span className="text-xs text-[var(--studio-muted)]">
              {ux(
                '支持多选，也可拖入文档或笔记照片。',
                'Choose multiple documents or photos, or drop them here.'
              )}
            </span>
          </div>
        )}
        <ImportPrivacy workspace={scope} />
        {fileImport.failure && (
          <p role="alert" className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-[var(--destructive)]">
            <span>{fileImport.failure.message}</span>
            {fileImport.failure.retryable && (
              <button type="button" onClick={fileImport.retry} className="underline underline-offset-4">
                {ux('重试上传', 'Retry upload')}
              </button>
            )}
          </p>
        )}
      </div>
    </StudioCard>
  )
}

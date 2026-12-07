"use client";

import { useLocalCalendarDay } from "@/hooks/useLocalCalendarDay";
import Link from "next/link";
import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { useSpaceCopy } from "@/features/learner-studio/space-copy";
import { calendarDayForDeadline, isCalendarDay, moveTaskDeadline } from "@/features/learner-studio/study-calendar";
import { useTaskBoard, refreshTaskBoard } from "@/lib/task-board-store";
import { TaskBoardError, updateTaskCard } from "@/lib/task-board-api";
import { activeWorkspaceId, scopedUrl } from "@/lib/workspace-scope";
import type { StreamEvent } from "@/features/chat/model/protocol";

export function AgendaTaskAction({ result }: { result: StreamEvent }) {
  const { copy } = useSpaceCopy();
  const today = useLocalCalendarDay();
  const { board, error } = useTaskBoard();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState(false);
  const [saved, setSaved] = useState(false);
  const lock = useRef(false);
  const workspace = activeWorkspaceId();
  const proposal = result.metadata.deadline_proposal;
  if (result.source !== "study_agenda" || result.metadata.workspace_id !== workspace ||
      !proposal || typeof proposal !== "object") return null;
  const row = proposal as Record<string, unknown>;
  if (typeof row.id !== "string" || typeof row.title !== "string" ||
      typeof row.course_id !== "string" || typeof row.course_name !== "string" ||
      typeof row.updated_at !== "string" || typeof row.due !== "string" ||
      typeof row.proposed_date !== "string" || !isCalendarDay(row.proposed_date)) return null;
  const { id, title, course_id, course_name, updated_at, due, proposed_date } = row;
  const task = board?.cards.find(card => card.id === id &&
    (card.workspace_id ?? "") === workspace && (card.course_id ?? "") === course_id);
  const applied = saved || (task?.due_at && calendarDayForDeadline(task.due_at) === proposed_date);
  const canApply = !applied && task?.due_at && task.updated_at === updated_at &&
    !task.archived && !task.skipped && task.status !== "done" && today && proposed_date >= today;
  const apply = async () => {
    if (!canApply || !task?.due_at || lock.current) return;
    lock.current = true;
    setBusy(true);
    setFailure(false);
    try {
      await updateTaskCard(id, {
        due_at: moveTaskDeadline(task.due_at, proposed_date),
        expected_updated_at: updated_at,
      });
      setSaved(true);
      setOpen(false);
    } catch (reason) {
      if (reason instanceof TaskBoardError && reason.status === 409) {
        setOpen(false);
        await refreshTaskBoard().catch(() => {});
      } else {
        setFailure(true);
      }
    } finally {
      lock.current = false;
      setBusy(false);
    }
  };
  const details = <p className="text-sm">{course_name || copy("未归课", "Unassigned")} · {title} · {due} → {proposed_date}</p>;
  return (
    <div className="mt-3 space-y-1.5 rounded-xl border border-[var(--studio-border)] bg-[var(--studio-surface)] p-3">
      {details}
      {canApply ? <button type="button" className="studio-pill" onClick={() => setOpen(true)}>
        {copy("核对改期", "Review deadline change")}
      </button> : <p role="status" className="text-xs text-[var(--studio-muted)]">
        {applied ? copy("此日期已保存", "This date is saved")
          : error ? copy("暂时无法读取任务", "Task unavailable")
          : !board || !today ? copy("正在核对任务…", "Checking task…")
          : copy("历史提案。任务已变更，打开任务查看当前日期。", "Historical proposal. Open the task to see its current deadline.")}
      </p>}
      {task && <Link className="text-xs underline" href={scopedUrl(`/tasks/${encodeURIComponent(id)}`, workspace)}>
        {copy("打开任务", "Open task")}
      </Link>}
      {open && createPortal(<ConfirmDialog open={open} title={copy("确认改期", "Confirm deadline change")}
        confirmLabel={copy("保存新日期", "Save new date")} busy={busy}
        onCancel={() => setOpen(false)} onConfirm={() => void apply()}>
        {details}
        {failure && <p role="alert">{copy("暂时无法保存，请重试。", "Could not save. Try again.")}</p>}
      </ConfirmDialog>, document.body)}
    </div>
  );
}

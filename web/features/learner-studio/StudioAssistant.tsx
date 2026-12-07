"use client";

import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { setOwnExplanationStyle } from "@/lib/profile-api";
import { recoveryPrincipalEpoch } from "@/lib/recovery-principal";
import { useSpaceCopy } from "./space-copy";

export default function StudioAssistant({ className }: { className?: string }) {
  const { copy } = useSpaceCopy();
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState("");
  const inFlight = useRef(false);
  const preference = copy("先给一个简短的例子，再解释概念。", "Start with a short example, then explain the concept.");

  async function save() {
    if (inFlight.current) return;
    inFlight.current = true;
    const epoch = recoveryPrincipalEpoch();
    setSaving(true);
    setNotice("");
    try {
      await setOwnExplanationStyle(preference);
      if (epoch !== recoveryPrincipalEpoch()) return;
      setOpen(false);
      setNotice(copy("已保存到你的学习档案。", "Saved to your learner profile."));
    } catch {
      if (epoch === recoveryPrincipalEpoch()) setNotice(copy("没能保存，请重试。", "Could not save. Try again."));
    } finally {
      inFlight.current = false;
      setSaving(false);
    }
  }

  return (
    <>
      <button className={className} type="button" onClick={() => { setNotice(""); setOpen(true); }}>
        {copy("讲解时先举个例子", "Start explanations with an example")}
      </button>
      {!open && notice && <p className="px-2 text-xs" role="status">{notice}</p>}
      {open && createPortal(<ConfirmDialog
        title={copy("讲解偏好提案", "Proposed explanation preference")}
        confirmLabel={copy("确认保存偏好", "Confirm and save preference")}
        open={open}
        busy={saving}
        onConfirm={() => void save()}
        onCancel={() => setOpen(false)}
      >
        <p className="text-sm">{preference}</p>
        <p className="mt-2 text-xs text-[var(--muted-foreground)]">{copy("保存到个人学习档案，适用于之后的讲解。", "Save to your learner profile for future explanations.")}</p>
        {notice && <p role="alert" className="mt-2 text-sm">{notice}</p>}
      </ConfirmDialog>, document.body)}
    </>
  );
}

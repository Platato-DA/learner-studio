"use client";

import { useEffect, useState } from "react";
import Modal from "@/components/common/Modal";
import type { ModelConnectionCard, ModelConnectionCardProps } from "./ModelConnectionCard";
import { useSpaceCopy } from "./space-copy";

// Keep one focus trap from first intent through retry and connection. The
// parent unmounts it on cancellation or scope change, discarding late loads.
export function OnDemandModelConnection({ onClose, onConnected }: {
  onClose: () => void;
  onConnected: ModelConnectionCardProps["onConnected"];
}) {
  const { copy } = useSpaceCopy();
  const [Card, setCard] = useState<typeof ModelConnectionCard>();
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    void import("./ModelConnectionCard").then(
      module => { if (active) setCard(() => module.ModelConnectionCard); },
      () => { if (active) setFailed(true); },
    );
    return () => { active = false; };
  }, [attempt]);

  return (
    <Modal isOpen onClose={onClose} width="lg" title={copy("连接学习助手", "Connect your learning assistant")}>
      {Card ? (
        <div data-model-connection-dialog="">
          <Card onClose={onClose} onConnected={onConnected} />
        </div>
      ) : failed ? (
        <div className="space-y-3 p-4 text-sm">
          <p role="alert">{copy("连接面板加载失败，请重试。", "Could not load the connection panel. Try again.")}</p>
          <button type="button" className="min-h-11 rounded-full border px-4" onClick={event => {
            event.currentTarget.closest<HTMLElement>('[role="dialog"]')?.focus();
            setFailed(false);
            setAttempt(value => value + 1);
          }}>{copy("重试", "Retry")}</button>
        </div>
      ) : (
        <p role="status" className="p-4 text-sm">{copy("正在加载连接面板…", "Loading connection panel…")}</p>
      )}
    </Modal>
  );
}

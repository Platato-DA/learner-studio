"use client";

import { useState, type ReactNode } from "react";

/** Keep the last open contents during exit, even if the caller clears its selection. */
export default function SurfaceContents({ open, children }: { open: boolean; children: ReactNode }) {
  const [visibleContents, setVisibleContents] = useState(children);
  if (open && visibleContents !== children) setVisibleContents(children);
  return visibleContents;
}

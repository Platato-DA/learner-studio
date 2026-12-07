"use client";

import { useLayoutEffect, useRef, useState } from "react";

/** Keep a closed surface mounted only while its own CSS exit is playing. */
export function useSurfacePresence(open: boolean) {
  const surfaceRef = useRef<HTMLDivElement>(null);
  const [present, setPresent] = useState(open);
  if (open && !present) setPresent(true);

  useLayoutEffect(() => {
    if (open || !present) return;
    const animations = surfaceRef.current?.getAnimations?.() ?? [];
    if (animations.length === 0) {
      // No CSS exit was generated (for example, before the first paint).
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setPresent(false);
      return;
    }
    let cancelled = false;
    void Promise.allSettled(animations.map((animation) => animation.finished)).then(() => {
      if (!cancelled) setPresent(false);
    });
    return () => { cancelled = true; };
  }, [open, present]);

  return { present, surfaceRef };
}

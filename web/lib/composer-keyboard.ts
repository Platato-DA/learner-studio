// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { useSyncExternalStore } from "react";

export interface KeyboardSubmitEventLike {
  key: string;
  shiftKey?: boolean;
  isComposing?: boolean;
  keyCode?: number;
  which?: number;
  nativeEvent?: {
    isComposing?: boolean;
    keyCode?: number;
    which?: number;
  };
}

const IME_PROCESS_KEY_CODE = 229;

export function isImeComposing(
  event: KeyboardSubmitEventLike,
  compositionActive = false,
): boolean {
  const nativeEvent = event.nativeEvent;
  return Boolean(
    compositionActive ||
    event.isComposing ||
    nativeEvent?.isComposing ||
    event.keyCode === IME_PROCESS_KEY_CODE ||
    event.which === IME_PROCESS_KEY_CODE ||
    nativeEvent?.keyCode === IME_PROCESS_KEY_CODE ||
    nativeEvent?.which === IME_PROCESS_KEY_CODE,
  );
}

export function shouldSubmitOnEnter(
  event: KeyboardSubmitEventLike,
  compositionActive = false,
): boolean {
  return (
    event.key === "Enter" &&
    !event.shiftKey &&
    !isImeComposing(event, compositionActive)
  );
}

/* --- Soft-keyboard space below the visual viewport ------------------------

   `interactive-widget=resizes-content` makes the layout viewport shrink with
   the keyboard on the browsers that honor it. iOS Safari does not: its visual
   viewport contracts while layout keeps the keyboard-sized space below the
   fold, which parks a bottom-docked composer under the keyboard.

   This reports that hidden height so a composer can pad itself into view.
   It stays zero on browsers where the layout viewport already resized — the
   two corrections never double up. */
export function visualViewportBottomInset(): number {
  if (typeof window === "undefined" || !window.visualViewport) return 0;
  const viewport = window.visualViewport;
  const visibleBottom = viewport.height + viewport.offsetTop;
  return Math.max(0, window.innerHeight - visibleBottom);
}

function subscribeVisualViewport(listener: () => void): () => void {
  const viewport = window.visualViewport;
  if (!viewport) return () => {};
  viewport.addEventListener("resize", listener);
  viewport.addEventListener("scroll", listener);
  return () => {
    viewport.removeEventListener("resize", listener);
    viewport.removeEventListener("scroll", listener);
  };
}

export function useVisualViewportBottomInset(): number {
  return useSyncExternalStore(
    subscribeVisualViewport,
    visualViewportBottomInset,
    () => 0,
  );
}

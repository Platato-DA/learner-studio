const FOCUSABLE =
  'a[href], area[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), button:not([disabled]), summary, iframe, [tabindex]:not([tabindex="-1"]), [contenteditable="true"]';

export function dialogTabStops(root: HTMLElement) {
  return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
    (element) => {
      if (element.closest("[inert], [hidden], [aria-hidden='true'], [data-focus-skip]")) return false;
      const closed = element.closest("details:not([open])");
      if (closed && !closed.querySelector(":scope > summary")?.contains(element)) return false;
      return element.getAttribute("tabindex") !== "-1" &&
        (element.checkVisibility?.({ visibilityProperty: true }) ?? true);
    },
  );
}

export function trapDialogTab(dialog: HTMLElement, event: Pick<KeyboardEvent, "key" | "shiftKey" | "preventDefault">) {
  if (event.key !== "Tab") return;
  const controls = dialogTabStops(dialog);
  const first = controls[0];
  const last = controls.at(-1);
  const active = document.activeElement;
  const edge = event.shiftKey ? first : last;
  if (active === edge || !controls.some((control) => control === active)) {
    event.preventDefault();
    ((event.shiftKey ? last : first) ?? dialog).focus({ preventScroll: true });
  }
}

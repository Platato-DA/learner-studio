// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { useCloseOnNavigation } from "@/hooks/useCloseOnNavigation";
import {
  Suspense,
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type MouseEvent,
  type ReactNode,
} from "react";
import { usePathname } from "next/navigation";
import { X } from "lucide-react";
import { useTranslation } from "react-i18next";

import MobileTabs from "@/components/layout/MobileTabs";
import StudioNavigation, { StudioDrawerLinks } from "@/components/layout/StudioNavigation";
import { useSurfacePresence } from "@/hooks/useSurfacePresence";
import { dialogTabStops } from "@/lib/dialog-focus";

const SidebarDrawerContext = createContext<{
  close: () => void;
  isOpen: boolean;
  presentation: "studio-drawer";
} | null>(null);

export function useSidebarDrawer() {
  return useContext(SidebarDrawerContext);
}

interface AppShellProps {
  /** The route group's available tools and conversation history. */
  sidebar: ReactNode;
  notice?: ReactNode;
  children: ReactNode;
}

export default function AppShell({ sidebar, notice, children }: AppShellProps) {
  const { t } = useTranslation();
  const pathname = usePathname();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [instant, setInstant] = useState(false);
  const { present: drawerPresent, surfaceRef } = useSurfacePresence(drawerOpen);
  const drawerRef = useRef<HTMLDivElement>(null);
  const openerRef = useRef<HTMLButtonElement>(null);
  const activeOpenerRef = useRef<HTMLButtonElement | null>(null);
  const closerRef = useRef<HTMLButtonElement>(null);
  const close = useCallback(() => setDrawerOpen(false), []);
  useCloseOnNavigation(drawerOpen, close);
  const open = (event: MouseEvent<HTMLButtonElement>) => {
    activeOpenerRef.current = event.currentTarget;
    setInstant(event.detail === 0);
    setDrawerOpen(true);
  };

  const [trackedPathname, setTrackedPathname] = useState(pathname);
  if (trackedPathname !== pathname) {
    setTrackedPathname(pathname);
    setDrawerOpen(false);
  }

  useEffect(() => {
    if (!drawerOpen) return;
    const opener = activeOpenerRef.current ?? openerRef.current;
    closerRef.current?.focus({ preventScroll: true });
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented) return;
      if (event.key === "Escape") {
        event.preventDefault();
        setInstant(true);
        close();
        return;
      }
      if (event.key !== "Tab") return;
      const roots = [drawerRef.current, ...document.querySelectorAll<HTMLElement>("[data-sidebar-menu]")];
      const focusable = roots.flatMap((root) => root ? dialogTabStops(root) : []);
      const first = focusable[0];
      const last = focusable.at(-1);
      const active = document.activeElement as HTMLElement;
      if (!first || !last) return;
      if (event.shiftKey && (active === first || !focusable.includes(active))) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && (active === last || !focusable.includes(active))) {
        event.preventDefault();
        first.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      opener?.focus({ preventScroll: true });
    };
  }, [drawerOpen, close]);

  return (
    <SidebarDrawerContext.Provider value={{ close, isOpen: drawerOpen, presentation: "studio-drawer" }}>
      <div className="dt-app-shell flex h-dvh min-w-0 flex-col overflow-hidden">
        <div className="contents" inert={drawerOpen || undefined}>
          <a href="#main-content" className="dt-skip-link">{t("Skip to content")}</a>
          <Suspense fallback={<div aria-hidden className="studio-topbar min-h-[60px]" />}>
            <StudioNavigation
              open={drawerOpen}
              onOpen={open}
              opener={openerRef}
            />
          </Suspense>
          <div
            id="main-content"
            tabIndex={-1}
            inert={drawerOpen || undefined}
            className="studio-shell-content flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden"
          >
            {notice}
            <div className="min-h-0 flex-1 overflow-hidden">{children}</div>
            <Suspense>
              <MobileTabs onOpen={open} drawerOpen={drawerOpen} />
            </Suspense>
          </div>
        </div>

        <div
          ref={surfaceRef}
          data-open={drawerOpen}
          data-instant={instant || undefined}
          aria-hidden={!drawerOpen || undefined}
          inert={!drawerOpen}
          hidden={!drawerPresent}
          className="dt-surface fixed inset-0 z-50 bg-[var(--overlay)]"
          onMouseDown={(event) => {
            if (drawerOpen && event.target === event.currentTarget) close();
          }}
        >
          <div
            ref={drawerRef}
            id="app-navigation"
            role="dialog"
            aria-modal={drawerOpen || undefined}
            aria-labelledby="studio-navigation-title"
            hidden={!drawerPresent}
            inert={!drawerOpen}
            className="studio-nav-drawer shadow-xl"
          >
            {drawerPresent && <>
            <div className="shrink-0 border-b border-[var(--studio-border)] px-4 py-2">
              <div className="mb-1 flex items-center justify-between gap-2">
                <h2 id="studio-navigation-title" className="font-serif text-xl font-semibold">{t("My studio")}</h2>
                <button
                  ref={closerRef}
                  type="button"
                  onClick={close}
                  aria-label={t("Close navigation")}
                  className="studio-header-action motion-press"
                >
                  <X size={19} aria-hidden />
                </button>
              </div>
              <Suspense>
                <StudioDrawerLinks close={close} />
              </Suspense>
            </div>
            <div className="flex min-h-0 flex-1 flex-col overflow-hidden">{sidebar}</div>
            </>}
          </div>
        </div>
      </div>
    </SidebarDrawerContext.Provider>
  );
}

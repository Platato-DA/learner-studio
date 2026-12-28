// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import type { Metadata, Viewport } from "next";
import { Suspense } from "react";
import "./globals.css";
import "./local-fonts.css";
import "./studio.css";
import ThemeScript from "@/components/ThemeScript";
import ToastViewport from "@/components/common/ToastViewport";
import CommandPalette from "@/components/layout/CommandPalette";
import MotionProvider from "@/components/common/MotionProvider";
import SettingsReturnTracker from "@/components/settings/SettingsReturnTracker";
import { WorkspaceNavigation } from "@/components/workspaces/WorkspaceNavigation";
import { AppShellProvider } from "@/context/AppShellContext";
import { I18nClientBridge } from "@/i18n/I18nClientBridge";

// Let the soft keyboard take layout space instead of covering the composer:
// `resizes-content` shrinks the layout viewport on mobile browsers that honor
// it, so a bottom-docked input stays visible while typing. iOS Safari ignores
// the directive, which is why the chat composer also tracks visualViewport.
export const viewport: Viewport = {
  interactiveWidget: "resizes-content",
};

export const metadata: Metadata = {
  // The interface language is resolved in I18nClientBridge, which owns the
  // document title and description across client-side navigations.
  icons: {
    icon: [
      { url: "/learner-studio-16.png", sizes: "16x16", type: "image/png" },
      { url: "/learner-studio-32.png", sizes: "32x32", type: "image/png" },
    ],
    apple: "/learner-studio-180.png",
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="zh"
      suppressHydrationWarning
      data-scroll-behavior="smooth"
    >
      <head>
        <ThemeScript />
      </head>
      <body
        className="font-sans bg-[var(--background)] text-[var(--foreground)]"
        suppressHydrationWarning
      >
        <AppShellProvider>
          <SettingsReturnTracker />
          <WorkspaceNavigation />
          <MotionProvider>
            <I18nClientBridge>
              {children}
              <Suspense fallback={null}>
                <CommandPalette />
              </Suspense>
              <ToastViewport />
            </I18nClientBridge>
          </MotionProvider>
        </AppShellProvider>
      </body>
    </html>
  );
}

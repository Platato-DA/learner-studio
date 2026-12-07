// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import { useAuthStatus } from "@/hooks/useAuthStatus";
import { scopedUrl } from "@/lib/workspace-scope";

import { capabilityForPath } from "@/lib/capability-routes";

import { RequireCapability } from "./RequireCapability";

/**
 * Route-level gate: derives the required model capability from the current
 * pathname and locks the page when the user lacks it. Mounted once per authed
 * layout group, so direct-URL access to a gated feature is covered too.
 */
export default function CapabilityGate({
  children,
}: {
  children: React.ReactNode;
}) {
  const pathname = usePathname() ?? "";
  const capability = capabilityForPath(pathname);
  const router = useRouter();
  const auth = useAuthStatus();
  const studioRoute = pathname === "/studio" || pathname.startsWith("/studio/") || pathname === "/tasks" || pathname.startsWith("/tasks/");
  const legacyLearningAccount = studioRoute && auth.learningPolicy !== null;
  useEffect(() => {
    if (!auth.loading && legacyLearningAccount) router.replace(scopedUrl("/learning"));
  }, [auth.loading, legacyLearningAccount, router]);
  // Existing restricted learning accounts retain their established entry and
  // surfaces. University accounts without a policy use the new workspace.
  if (studioRoute && (auth.loading || legacyLearningAccount)) return null;
  return (
    <RequireCapability capability={capability}>{children}</RequireCapability>
  );
}

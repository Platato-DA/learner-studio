// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { Suspense } from "react";
import { ManualReviewEntry } from "@/components/manual-study/ManualReviewEntry";
import { LearningSkeleton } from "@/components/learning/LearningShell";

export default function Page() {
  return <Suspense fallback={<LearningSkeleton />}><ManualReviewEntry /></Suspense>;
}

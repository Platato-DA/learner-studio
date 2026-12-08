"use client";

import { useEffect, useState } from "react";
import { localCalendarDay } from "@/features/learner-studio/study-calendar";

/** Device-local day. The server and first hydration render both use the empty value. */
export function useLocalCalendarDay(): string {
  const [today, setToday] = useState("");
  useEffect(() => {
    let timer: number;
    function updateDay() {
      const now = new Date();
      setToday(localCalendarDay(now));
      const midnight = new Date(now);
      midnight.setHours(24, 0, 0, 0);
      window.clearTimeout(timer);
      timer = window.setTimeout(updateDay, midnight.getTime() - now.getTime());
    }
    updateDay();
    window.addEventListener("focus", updateDay);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("focus", updateDay);
    };
  }, []);
  return today;
}

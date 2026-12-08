// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";

import {
  PENDING_SETTINGS_ACCESS,
  settingsAccessFromAuthStatus,
} from "../features/settings/navigation/settings-access";
import {
  isSettingsCategoryVisible,
  SETTINGS_CATEGORIES,
} from "../features/settings/navigation/settings-nav";

const readWebFile = (...parts: string[]) =>
  readFileSync(path.join(process.cwd(), ...parts), "utf8");

test("settings visibility is shared by the navigator and independent pages", () => {
  const nav = readWebFile("components", "settings", "SettingsNav.tsx");
  const settingsPage = readWebFile(
    "components",
    "settings",
    "SettingsPageContent.tsx",
  );
  const layout = readWebFile("app", "(settings)", "settings", "layout.tsx");

  assert.match(nav, /useSettingsAccess/);
  assert.match(nav, /visibleSettingsPages/);
  assert.match(settingsPage, /useSettingsAccess/);
  assert.match(settingsPage, /visibleSettingsPages/);
  assert.match(settingsPage, /if \(!access\.resolved\)/);
  assert.match(layout, /<SettingsAccessProvider>/);
});

test("the local student app does not offer guardian or agent management", () => {
  assert.equal(SETTINGS_CATEGORIES.some(category => ["agents", "guardian"].includes(category.key)), false);
  const learner = SETTINGS_CATEGORIES.find(category => category.key === "learner-profile")!;
  assert.equal(isSettingsCategoryVisible(learner, PENDING_SETTINGS_ACCESS), false);
  assert.equal(isSettingsCategoryVisible(learner, settingsAccessFromAuthStatus({
    enabled: true, authenticated: true, is_admin: false, preset: "learner",
  })), true);
});

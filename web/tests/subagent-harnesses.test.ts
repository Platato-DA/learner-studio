// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { resolveSettingsKey } from "../features/settings/navigation/settings-nav";

const readWebFile = (...parts: string[]) =>
  readFileSync(path.join(process.cwd(), ...parts), "utf8");

test("retired agent settings resolve to model connections and remaining glyphs have local assets", () => {
  assert.equal(resolveSettingsKey("agent-codex"), "connections");
  const icons = readWebFile("components", "agents", "agent-icons.tsx");
  const registry = readWebFile(
    "..",
    "deeptutor",
    "services",
    "subagent",
    "registry.py",
  );

  assert.doesNotMatch(registry, /GeminiBackend/);
  const retiredRoute = path.join(
    process.cwd(),
    "app/(utility)/settings/agents/gemini/page.tsx",
  );
  assert.equal(existsSync(retiredRoute), false);

  for (const asset of [
    "kimi-color.svg",
    "opencode.svg",
    "xiaomimimo.svg",
    "hermesagent.svg",
    "openclaw-color.svg",
    "deepseek-color.svg",
  ]) {
    assert.ok(
      existsSync(path.join(process.cwd(), "public", "agent-icons", asset)),
      `${asset} official icon asset is missing`,
    );
    assert.match(icons, new RegExp(`/agent-icons/${asset}`));
  }
});

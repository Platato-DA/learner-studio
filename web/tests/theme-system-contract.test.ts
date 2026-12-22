import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

function readWebFile(...parts: string[]) {
  return fs.readFileSync(path.join(process.cwd(), ...parts), "utf8");
}

function blockFor(css: string, selector: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return css.match(new RegExp(`${escaped}\\s*\\{([^}]+)\\}`))?.[1] ?? "";
}

const studioTokens = [
  "--studio-canvas",
  "--studio-bg",
  "--studio-surface",
  "--studio-ink",
  "--studio-muted",
  "--studio-border",
  "--studio-accent",
  "--studio-accent-wash",
  "--studio-active",
  "--studio-active-ink",
  "--studio-hero-from",
  "--studio-hero-to",
  "--studio-shadow",
];

test("studio shell publishes a complete distinct token set for all four themes", () => {
  const css = readWebFile("app", "studio.css");
  const accents = new Set<string>();
  for (const selector of [":root", ".theme-snow", ".dark", ".theme-glass"]) {
    const block = blockFor(css, selector);
    assert.ok(block, `missing ${selector} studio token block`);
    for (const token of studioTokens) {
      assert.match(block, new RegExp(`${token}\\s*:`), `${selector} missing ${token}`);
    }
    accents.add(block.match(/--studio-accent:\s*([^;]+)/)?.[1]?.trim() ?? "");
  }
  assert.equal(accents.size, 4, "each theme family must have its own studio accent");
  assert.match(css, /\.theme-glass \.studio-shell-content\s*\{\s*background:\s*transparent/);
  assert.match(css, /\.theme-glass :where\(\.studio-card, \.studio-hero, \.studio-topbar, \.studio-nav-drawer\)/);
  assert.match(css, /backdrop-filter:\s*blur/);
});

test("canvas and doubt sheet publish snow and glass palettes without changing layout tokens", () => {
  const css = readWebFile("features", "learner-studio", "canvas", "canvas.module.css");
  for (const selector of [":global(.theme-snow) .root", ":global(.dark) .root", ":global(.theme-glass) .root"]) {
    const block = blockFor(css, selector);
    assert.ok(block, `missing ${selector}`);
    for (const token of ["--ink", "--card", "--line", "--primary", "--accent", "--bg", "--shadow-soft"]) {
      assert.match(block, new RegExp(`${token}\\s*:`), `${selector} missing ${token}`);
    }
  }
  assert.match(blockFor(css, ":global(.theme-snow) .root"), /--accent:\s*#2563eb/);
  assert.match(blockFor(css, ":global(.theme-glass) .root"), /--bg:\s*transparent/);
  assert.match(css, /:global\(\.theme-snow\) \.sheet/);
  assert.match(css, /:global\(\.theme-glass\) \.sheet/);
  assert.match(css, /--grid-size, 28px/);
  assert.match(css, /rotate\(var\(--r, 0deg\)\)/);
});

test("theme application syncs the desktop native titlebar only through the Tauri bridge", () => {
  const theme = readWebFile("lib", "theme.ts");
  assert.match(theme, /desktop_set_window_theme/);
  assert.match(theme, /isDarkTheme\(theme\) \? "dark" : "light"/);
  assert.match(theme, /typeof invoke === "function"/);

  const navigation = readWebFile("components", "layout", "StudioNavigation.tsx");
  assert.match(navigation, /updateUiPreference\("theme", nextTheme, theme, \{\s*keepLocalOnUnauthorized: true,?\s*\}\)/);
  assert.doesNotMatch(navigation, /toggleTheme\(theme\)/);
});

test("settings copy no longer tells people to apply personal interface preferences", () => {
  const appearance = readWebFile("features", "settings", "sections", "AppearanceSettingsSection.tsx");
  const overview = readWebFile("components", "settings", "SettingsOverview.tsx");
  assert.match(appearance, /Changes apply immediately and are stored in your account/);
  assert.match(appearance, /Changes apply immediately to saved and streamed responses/);
  assert.match(overview, /Preferences here are saved automatically/);
  assert.doesNotMatch(appearance + overview, /Apply changes using the bar below|Apply your preferences using the bar below/);
});

test("glass dialogs are opaque enough to block page text and the canvas disabled save is neutral", () => {
  const globals = readWebFile("app", "globals.css");
  const dialog = blockFor(globals, ".theme-glass .dt-dialog-card");
  assert.ok(dialog, "missing glass dialog surface rule");
  assert.match(dialog, /background-color:\s*rgba\(22,\s*20,\s*36,\s*0\.97\)/);
  assert.match(dialog, /backdrop-filter:\s*blur\(26px\)/);
  const canvas = readWebFile("features", "learner-studio", "canvas", "canvas.module.css");
  const send = canvas.match(/\.send:disabled\s*\{([^}]+)\}/)?.[1] ?? "";
  assert.ok(send, "missing disabled save rule");
  assert.match(send, /opacity:\s*1/);
  assert.match(send, /color-mix\(in srgb, var\(--ink\) 72%, transparent\)/);
  assert.doesNotMatch(send, /opacity:\s*\.48/);
  const actions = blockFor(globals, ".manual-practice-actions");
  assert.match(actions, /position:\s*static/);
  assert.match(globals, /@media \(min-height: 640px\)\s*\{\s*\.manual-practice-actions\s*\{\s*position:\s*sticky/);
});

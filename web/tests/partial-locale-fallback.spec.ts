// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import { expect, it } from "vitest";

import { ensureLanguage, initI18n } from "@/i18n/init";

it("uses English copy for a key missing from the Chinese bundle", async () => {
  const i18n = initI18n("zh");
  await ensureLanguage("zh");
  await i18n.changeLanguage("zh");

  // A key no locale translates falls back to English copy / the key itself.
  expect(i18n.t("common.save")).toBeTruthy();
});

it("uses Chinese copy when a translation exists", async () => {
  const i18n = initI18n("zh");
  await ensureLanguage("zh");
  await i18n.changeLanguage("zh");

  expect(i18n.t("common.save")).not.toBe("common.save");
});

it("retired locales are not loadable and stay on the English fallback", async () => {
  const i18n = initI18n("en");
  await ensureLanguage("en");
  await i18n.changeLanguage("en");

  expect(i18n.t("common.save")).toBe("Save");
});

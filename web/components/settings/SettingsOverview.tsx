// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import Link from "next/link";
import { ArrowRight, ChevronDown } from "lucide-react";
import { useTranslation } from "react-i18next";
import { APP_LANGUAGES, isAppLanguage, type AppLanguage } from "@/i18n/init";
import AgentSetupHelp from "@/components/settings/AgentSetupHelp";
import ModelConnectionSummary from "@/components/settings/ModelConnectionSummary";
import { MODEL_SETUP_PAGE } from "@/features/settings/navigation/settings-pages";
import { modelSetupV1Enabled } from "@/lib/studio-setup-api";
import {
  SettingRow,
  SettingSection,
  SettingsPageHeader,
  selectClass,
  selectOptionClass,
} from "./shared";
import { RESPONSE_LANGUAGE_OPTIONS, useUiSettings } from "@/features/settings/store";
import { useSettings } from "@/features/settings/store/SettingsStore";

function LanguageSelect({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (next: AppLanguage) => void;
}) {
  const { t } = useTranslation();
  return (
    <select
      aria-label={label}
      className={`${selectClass} min-w-[200px]`}
      value={value}
      onChange={(event) => {
        const next = event.currentTarget.value;
        if (isAppLanguage(next)) onChange(next);
      }}
    >
      {APP_LANGUAGES.map(({ code, labelKey }) => (
        <option key={code} value={code} className={selectOptionClass}>
          {t(labelKey)}
        </option>
      ))}
    </select>
  );
}

export default function SettingsOverview({ modelsOnly = false }: { modelsOnly?: boolean }) {
  const { t, i18n } = useTranslation();
  const { language, responseLanguage, updateLanguage, updateResponseLanguage } =
    useUiSettings();
  const { catalogEditable } = useSettings();
  const modelSetupV1 = modelSetupV1Enabled();
  return (
    <div>
      <SettingsPageHeader
        title={modelsOnly
          ? MODEL_SETUP_PAGE.label[i18n.language.startsWith("zh") ? "zh" : "en"]
          : t("General")}
        description={modelsOnly ? undefined : t(
          "Make DeepTutor feel at home. Preferences here are saved automatically.",
        )}
      />
      {modelSetupV1 ? <ModelConnectionSummary /> : null}
      {!modelsOnly && <SettingSection title={t("Language")}>
        <SettingRow
          title={t("Interface language")}
          description={t(
            "Controls navigation, settings, and status text only.",
          )}
          control={
            <LanguageSelect
              label={t("Interface language")}
              value={language}
              onChange={updateLanguage}
            />
          }
        />
        <SettingRow
          title={t("Model output language")}
          description={t(
            "Sets the default language for chat and capability responses.",
          )}
          control={
            <select
              aria-label={t("Model output language")}
              value={responseLanguage}
              onChange={(event) =>
                void updateResponseLanguage(
                  event.target.value as typeof responseLanguage,
                )
              }
              className={`${selectClass} min-w-[200px] pr-8`}
            >
              {RESPONSE_LANGUAGE_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          }
        />
      </SettingSection>}
      {modelSetupV1 ? (
        <details className="group mb-10 rounded-xl border border-[var(--border)] px-4" data-settings-advanced="">
          <summary className="flex min-h-11 cursor-pointer items-center justify-between rounded-sm text-[14px] font-medium focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--ring)]">
            {t("Advanced settings")}
            <ChevronDown size={16} aria-hidden className="group-open:rotate-180" />
          </summary>
          {catalogEditable && <div className="pb-2">
            <SettingSection
              title={t("Set up chat first")}
              description={t("Connect a provider and choose a language model. Other services are optional.")}
            >
              <AgentSetupHelp />
              {[
                {
                  href: "/settings/connections",
                  title: t("1. Connect a provider"),
                  description: t("Add your provider and credentials, then test the connection."),
                },
                {
                  href: "/settings/llm",
                  title: t("2. Choose a chat model"),
                  description: t("Add a language model, test it, and select it as the default for conversations."),
                },
                {
                  href: "/settings/status",
                  title: t("3. Apply and check"),
                  description: t("Apply your changes using the bottom bar, then check service status before starting a conversation."),
                },
              ].map((item) => (
                <Link
                  key={item.href}
                  href={item.href}
                  className="group flex items-center justify-between gap-5 border-b border-[var(--border)]/50 py-4 last:border-0 rounded-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--ring)]"
                >
                  <div>
                    <div className="text-[14px] font-medium">{item.title}</div>
                    <p className="mt-1 text-[13px] leading-relaxed text-[var(--muted-foreground)]">
                      {item.description}
                    </p>
                  </div>
                  <ArrowRight size={17} className="shrink-0 text-[var(--muted-foreground)]" />
                </Link>
              ))}
              <Link
                href="/studio/setup"
                className="group flex items-center justify-between gap-5 border-b border-[var(--border)]/50 py-4 last:border-0 rounded-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--ring)]"
              >
                <div>
                  <div className="text-[14px] font-medium">{t("Manual setup guide")}</div>
                  <p className="mt-1 text-[13px] leading-relaxed text-[var(--muted-foreground)]">
                    {t("Use the step-by-step guide to choose a provider and model.")}
                  </p>
                </div>
                <ArrowRight size={17} className="shrink-0 text-[var(--muted-foreground)]" />
              </Link>
            </SettingSection>
            <SettingSection
              title={t("Add more when you need it")}
              description={t("These services are not required for basic chat.")}
            >
              {[
                { href: "/settings/embedding", title: t("Knowledge search"), description: t("Configure a knowledge retrieval model before indexing a knowledge base.") },
                { href: "/settings/search", title: t("Web search"), description: t("Connect a search service to find information on the web.") },
                { href: "/settings/task-models", title: t("Background task models"), description: t("Choose models for automatic tasks such as titles and suggestions.") },
              ].map(item => (
                <Link key={item.href} href={item.href} className="flex items-center justify-between gap-5 border-b border-[var(--border)]/50 py-4 last:border-0 rounded-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--ring)]">
                  <div>
                    <div className="text-[14px] font-medium">{item.title}</div>
                    <p className="mt-1 text-[13px] text-[var(--muted-foreground)]">{item.description}</p>
                  </div>
                  <ArrowRight size={17} className="shrink-0 text-[var(--muted-foreground)]" />
                </Link>
              ))}
            </SettingSection>
          </div>}
          {[
            { href: "/settings/voice", title: t("Voice services") },
            ...(catalogEditable ? [{ href: "/settings/multimodal", title: t("Multimodal generation") }] : []),
            { href: "/settings/network", title: t("Network") },
          ].map(item => (
            <Link
              key={item.href}
              href={item.href}
              className="flex min-h-11 items-center justify-between gap-5 rounded-sm border-t border-border/50 text-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--ring)]"
            >
              {item.title}
              <ArrowRight size={17} className="shrink-0 text-[var(--muted-foreground)]" />
            </Link>
          ))}
        </details>
      ) : null}
      {!modelSetupV1 && catalogEditable && <SettingSection
        title={t("Set up chat first")}
        description={t("Connect a provider and choose a language model. Other services are optional.")}
      >
        <AgentSetupHelp />
        {[
          {
            href: "/settings/connections",
            title: t("1. Connect a provider"),
            description: t("Add your provider and credentials, then test the connection."),
          },
          {
            href: "/settings/llm",
            title: t("2. Choose a chat model"),
            description: t("Add a language model, test it, and select it as the default for conversations."),
          },
          {
            href: "/settings/status",
            title: t("3. Apply and check"),
            description: t("Apply your changes using the bottom bar, then check service status before starting a conversation."),
          },
        ].map((item) => (
          <Link
            key={item.href}
            href={item.href}
            className="group flex items-center justify-between gap-5 border-b border-[var(--border)]/50 py-4 last:border-0 rounded-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--ring)]"
          >
            <div>
              <div className="text-[14px] font-medium">{item.title}</div>
              <p className="mt-1 text-[13px] leading-relaxed text-[var(--muted-foreground)]">
                {item.description}
              </p>
            </div>
            <ArrowRight size={17} className="shrink-0 text-[var(--muted-foreground)]" />
          </Link>
        ))}
      </SettingSection>}
      {!modelSetupV1 && catalogEditable && <SettingSection
        title={t("Add more when you need it")}
        description={t("These services are not required for basic chat.")}
      >
        {[
          { href: "/settings/embedding", title: t("Knowledge search"), description: t("Configure a knowledge retrieval model before indexing a knowledge base.") },
          { href: "/settings/search", title: t("Web search"), description: t("Connect a search service to find information on the web.") },
          { href: "/settings/task-models", title: t("Background task models"), description: t("Choose models for automatic tasks such as titles and suggestions.") },
        ].map(item => (
          <Link key={item.href} href={item.href} className="flex items-center justify-between gap-5 border-b border-[var(--border)]/50 py-4 last:border-0 rounded-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--ring)]">
            <div>
              <div className="text-[14px] font-medium">{item.title}</div>
              <p className="mt-1 text-[13px] text-[var(--muted-foreground)]">{item.description}</p>
            </div>
            <ArrowRight size={17} className="shrink-0 text-[var(--muted-foreground)]" />
          </Link>
        ))}
      </SettingSection>}
    </div>
  );
}

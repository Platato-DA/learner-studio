// Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useTranslation } from "react-i18next";
import { useSettings } from "@/features/settings/store/SettingsStore";
import { useSettingsAccess } from "@/features/settings/navigation/SettingsAccessProvider";
import {
  resolveSettingsKey,
  settingsAnchorHref,
} from "@/features/settings/navigation/settings-nav";
import {
  allSettingsPages,
  visibleSettingsPages,
} from "@/features/settings/navigation/settings-pages";

const loading = () => (
  <div
    className="min-h-48 animate-pulse rounded-xl bg-[var(--muted)]/30"
    aria-busy="true"
  />
);
const General = dynamic(() => import("./SettingsOverview"), { loading });
const Usage = dynamic(() => import("@/features/settings/sections/UsageSettingsSection"), { loading });
const DataMigration = dynamic(() => import("@/features/settings/sections/DataMigrationSettingsSection"), { loading });
const Status = dynamic(() => import("./SettingsRuntimePage"), { loading });
const Appearance = dynamic(
  () => import("@/features/settings/sections/AppearanceSettingsSection"),
  {
    loading,
  },
);
const Network = dynamic(
  () => import("@/features/settings/sections/NetworkSettingsSection"),
  {
    loading,
  },
);
const Workspace = dynamic(
  () => import("@/features/settings/sections/WorkspaceSettingsSection"),
  {
    loading,
  },
);
const Knowledge = dynamic(
  () => import("@/features/settings/sections/DocumentParsingSettingsSection"),
  { loading },
);
const Memory = dynamic(
  () => import("@/features/settings/sections/MemorySettingsSection"),
  {
    loading,
  },
);
const About = dynamic(
  () => import("@/features/settings/sections/AboutSettingsSection"),
  {
    loading,
  },
);
const Learner = dynamic(
  () => import("@/features/settings/sections/LearnerProfileSettingsSection"),
  { loading },
);
const Connections = dynamic(
  () =>
    import("@/features/settings/sections/models/ConnectionsSettingsSection"),
  { loading },
);
const Llm = dynamic(
  () => import("@/features/settings/sections/models/LlmSettingsSection"),
  {
    loading,
  },
);
const Task = dynamic(
  () => import("@/features/settings/sections/models/TaskModelsSettingsSection"),
  { loading },
);
const Embedding = dynamic(
  () => import("@/features/settings/sections/models/EmbeddingSettingsSection"),
  { loading },
);
const Search = dynamic(
  () => import("@/features/settings/sections/models/SearchSettingsSection"),
  {
    loading,
  },
);
const Tts = dynamic(
  () => import("@/features/settings/sections/models/TtsSettingsSection"),
  {
    loading,
  },
);
const Stt = dynamic(
  () => import("@/features/settings/sections/models/SttSettingsSection"),
  {
    loading,
  },
);
const Image = dynamic(
  () => import("@/features/settings/sections/models/ImageSettingsSection"),
  {
    loading,
  },
);
const Video = dynamic(
  () => import("@/features/settings/sections/models/VideoSettingsSection"),
  {
    loading,
  },
);
const Tools = dynamic(
  () => import("@/features/settings/sections/ToolsSettingsSection"),
  {
    loading,
  },
);
const Capabilities = dynamic(
  () => import("@/features/settings/sections/CapabilitiesSettingsSection"),
  { loading },
);
const Starters = dynamic(
  () => import("@/features/settings/sections/StartersSettingsSection"),
  {
    loading,
  },
);
const Attachments = dynamic(
  () => import("@/features/settings/sections/AttachmentsSettingsSection"),
  { loading },
);

const Archive = dynamic(
  () => import("@/features/settings/sections/ArchivedChatsSettingsSection"),
  {
    loading,
  },
);

const Voice = dynamic(
  () => import("@/features/settings/sections/models/VoiceSettingsSection"),
  { loading },
);

const Multimodal = dynamic(
  () => import("@/features/settings/sections/models/MultimodalSettingsSection"),
  { loading },
);

const PAGES: Record<string, React.ComponentType> = {
  "data-migration": DataMigration,
  voice: Voice,
  multimodal: Multimodal,
  archive: Archive,
  general: General,
  "model-setup": () => <General modelsOnly />,
  status: Status,
  usage: Usage,
  appearance: Appearance,
  network: Network,
  workspace: Workspace,
  knowledge: Knowledge,
  memory: Memory,
  about: About,
  "learner-profile": Learner,
  connections: Connections,
  llm: Llm,
  "task-models": Task,
  embedding: Embedding,
  search: Search,
  tts: Tts,
  stt: Stt,
  imagegen: Image,
  videogen: Video,
  tools: Tools,
  capabilities: Capabilities,
  starters: Starters,
  attachments: Attachments,
};

export default function SettingsPageContent({ section }: { section: string }) {
  const { t } = useTranslation();
  const router = useRouter();
  const access = useSettingsAccess();
  const { settingsLoading, saving, applying } = useSettings();
  const key = resolveSettingsKey(section);
  const pages = visibleSettingsPages(access);
  const page = pages.find((item) => item.key === key);
  const registeredPage = allSettingsPages().find((item) => item.key === key);
  useEffect(() => {
    if (key !== section)
      router.replace(settingsAnchorHref(key) + window.location.search, {
        scroll: false,
      });
  }, [key, section, router]);
  useEffect(() => {
    if (access.resolved && !settingsLoading && !registeredPage)
      router.replace("/settings/general" + window.location.search, { scroll: false });
  }, [access.resolved, settingsLoading, registeredPage, router]);
  if (!access.resolved) return loading();
  if (settingsLoading) return loading();
  if (!registeredPage) return loading();
  if (!page)
    return (
      <div className="space-y-4">
        <h1 className="text-xl font-semibold">
          {t("You do not have permission to open this settings page.")}
        </h1>
        <Link href="/settings/general" className="text-sm underline">
          {t("Back to settings")}
        </Link>
      </div>
    );
  const Component = PAGES[key];
  return (
    <fieldset disabled={saving || applying} aria-busy={saving || applying} className="min-w-0" data-settings-page={key}>
      {Component && <Component key={key} />}
    </fieldset>
  );
}

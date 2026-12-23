// How the Settings page is organized: tabs, the groups in each tab, and the settings in each group. The settings
// themselves come from .env.example (see _env_schema in web/server.py). One that isn't listed here still shows, under
// its .env.example section at the end of the System tab, so a new setting or adapter works before it's placed.
import {
  ArchiveIcon,
  AudioLinesIcon,
  BotIcon,
  ContactRoundIcon,
  HeadsetIcon,
  type LucideIcon,
  MegaphoneIcon,
  MessageCircleIcon,
  PhoneIcon,
  ServerIcon,
} from "lucide-react";
import type { TKey } from "@/lib/i18n";
import type { SettingField } from "@/lib/types";

export type SettingsPanel = "agents" | "metaCapi" | "whatsApp";
export type SettingsGroup = {
  id: string;
  title: TKey;
  description?: TKey;
  keys: string[];
  /** Rarely changed: folded under "Advanced". */
  advanced?: string[];
  /** What the group shows besides its settings: agents above them, the others below. */
  panel?: SettingsPanel;
};
export type SettingsTab = { id: string; icon: LucideIcon; label: TKey; description: TKey; groups: SettingsGroup[] };

export const SETTINGS_TABS: SettingsTab[] = [
  {
    description: "settings.tab.phoneHint",
    groups: [
      {
        advanced: [
          "TELEPHONY_PROVIDER",
          "GOVOICE_COOKIE",
          "GOVOICE_RECORDINGS_DIR",
          "RECORDING_CLOCK_OFFSET_MINUTES",
          "GOVOICE_VERIFY_SSL",
        ],
        id: "govoice",
        keys: ["GOVOICE_BASE_URL"],
        title: "settings.section.govoice",
      },
      {
        advanced: ["SOFTPHONE_USER_PREFIX", "SOFTPHONE_ICE_SERVERS"],
        description: "settings.section.softphoneHint",
        id: "softphone",
        keys: ["SOFTPHONE_WS_URL", "SOFTPHONE_DOMAIN"],
        title: "settings.section.softphone",
      },
    ],
    icon: PhoneIcon,
    id: "phone",
    label: "settings.tab.phone",
  },
  {
    description: "settings.tab.deskHint",
    groups: [
      {
        id: "desk",
        keys: ["DESK_IDLE_PROMPT_MINUTES", "DESK_EARNED_BREAK", "DESK_EARNED_BREAK_CALLS", "DESK_EARNED_BREAK_MINUTES"],
        title: "settings.section.breaks",
      },
      {
        advanced: ["ALERT_CONTACT_RATE_WINDOW_MINUTES", "ALERT_CONTACT_RATE_MIN_CALLS"],
        description: "settings.section.alertsHint",
        id: "alerts",
        keys: [
          "ALERT_IDLE_MINUTES",
          "ALERT_LONG_CALL_MINUTES",
          "ALERT_NO_ANSWER_STREAK",
          "ALERT_CALLBACK_OVERDUE_MINUTES",
          "ALERT_MISSED_CALL_MINUTES",
          "ALERT_CONTACT_RATE_DROP_PERCENT",
        ],
        title: "settings.section.alerts",
      },
    ],
    icon: HeadsetIcon,
    id: "desk",
    label: "settings.section.callDesk",
  },
  {
    description: "settings.tab.crmHint",
    groups: [
      { advanced: ["CRM_QUEUE_BATCH"], id: "crm", keys: ["CRM_PROVIDER"], title: "settings.section.crm" },
      {
        advanced: ["CRM_VERIFY_SSL"],
        description: "settings.section.crmTwentyHint",
        id: "twenty",
        keys: ["CRM_BASE_URL", "CRM_API_KEY"],
        title: "settings.section.crmTwenty",
      },
    ],
    icon: ContactRoundIcon,
    id: "crm",
    label: "settings.section.crm",
  },
  {
    description: "settings.tab.whatsappHint",
    groups: [
      {
        advanced: ["WHATSAPP_API_VERSION"],
        id: "whatsapp",
        keys: [
          "WHATSAPP_SEND_VIA",
          "CHATWOOT_BASE_URL",
          "CHATWOOT_API_TOKEN",
          "CHATWOOT_ACCOUNT_ID",
          "CHATWOOT_INBOX_ID",
          "WHATSAPP_TOKEN",
          "WHATSAPP_PHONE_NUMBER_ID",
          "WHATSAPP_BUSINESS_ACCOUNT_ID",
        ],
        panel: "whatsApp",
        title: "settings.section.whatsapp",
      },
    ],
    icon: MessageCircleIcon,
    id: "whatsapp",
    label: "settings.section.whatsapp",
  },
  {
    description: "settings.tab.facebookHint",
    groups: [
      {
        advanced: ["META_CAPI_LOST_STAGES", "META_CAPI_LEAD_ID_FIELD", "META_CAPI_SYNC_MINUTES", "META_CAPI_API_VERSION"],
        id: "meta",
        keys: [
          "META_CAPI_ENABLED",
          "META_CAPI_DATASET_ID",
          "META_CAPI_TOKEN",
          "META_CAPI_GOAL_STAGE",
          "META_CAPI_TEST_EVENT_CODE",
        ],
        panel: "metaCapi",
        title: "settings.section.metaCapi",
      },
    ],
    icon: MegaphoneIcon,
    id: "facebook",
    label: "settings.tab.facebook",
  },
  {
    description: "settings.tab.processingHint",
    groups: [
      { id: "ongoing", keys: ["AUTO_PROCESS", "AUTO_PROCESS_MINUTES", "SKIP_NUMBERS"], title: "settings.section.ongoing" },
      {
        advanced: ["WHISPER_DEVICE", "WHISPER_MODEL_DIR"],
        id: "stt",
        keys: [
          "TRANSCRIBE_PROVIDER",
          "ELEVENLABS_API_KEY",
          "OPENAI_API_KEY",
          "WHISPER_MODEL",
          "WHISPER_LANGUAGE",
          "WHISPER_PROMPT",
        ],
        title: "settings.section.speechToText",
      },
      { id: "voice", keys: ["VOICE_ANALYSIS", "VOICE_MODEL"], title: "workers.step.voice" },
      {
        id: "analysis",
        keys: [
          "ANALYSIS_BACKEND",
          "CLAUDE_BACKEND",
          "CLAUDE_CODE_OAUTH_TOKEN",
          "ANTHROPIC_API_KEY",
          "CLAUDE_MODEL",
          "CURSOR_API_KEY",
          "CURSOR_MODEL",
          "FEEDBACK_LANGUAGE",
        ],
        title: "settings.section.analysis",
      },
      {
        advanced: ["AGENT_DOWNLOAD_URL"],
        description: "settings.section.runsOnHint",
        id: "agents",
        keys: ["TRANSCRIBE_RUNS_ON", "VOICE_RUNS_ON", "ANALYZE_RUNS_ON"],
        panel: "agents",
        title: "nav.agents",
      },
    ],
    icon: AudioLinesIcon,
    id: "processing",
    label: "settings.tab.processing",
  },
  // No settings of its own: the page shows McpAccessCard here.
  { description: "settings.tab.aiAccessHint", groups: [], icon: BotIcon, id: "ai-access", label: "settings.tab.aiAccess" },
  // No settings of its own either: the page shows BackupCard here.
  { description: "settings.tab.backupHint", groups: [], icon: ArchiveIcon, id: "backup", label: "settings.tab.backup" },
  {
    description: "settings.tab.systemHint",
    groups: [
      { advanced: ["UI_PORT"], id: "sharing", keys: ["PUBLIC_URL", "SHARE_ON_LAN"], title: "settings.section.sharing" },
      {
        advanced: ["ADMIN_USERNAME", "ADMIN_PASSWORD", "SECRET_KEY"],
        id: "security",
        keys: ["SESSION_DAYS", "COOKIE_SECURE"],
        title: "settings.section.security",
      },
      { id: "database", keys: ["DB_POOL_SIZE", "POSTGRES_PASSWORD"], title: "settings.section.database" },
    ],
    icon: ServerIcon,
    id: "system",
    label: "settings.tab.system",
  },
];

/** The tab a #settings/<tab> address opens: the first one when it names none (or one that doesn't exist). */
export const settingsTab = (id: string | null): SettingsTab => SETTINGS_TABS.find((tab) => tab.id === id) ?? SETTINGS_TABS[0];

const PLACED = new Set(SETTINGS_TABS.flatMap((tab) => tab.groups.flatMap((g) => [...g.keys, ...(g.advanced ?? [])])));

/** The settings no group lists, by their .env.example section. */
export function unplacedSections(fields: SettingField[]): { section: string; keys: string[] }[] {
  const rest = fields.filter((f) => !PLACED.has(f.key));
  return [...new Set(rest.map((f) => f.section))].map((section) => ({
    keys: rest.filter((f) => f.section === section).map((f) => f.key),
    section,
  }));
}

/** Read once when the server starts, so a change waits for a restart. */
export const RESTART_KEYS = new Set([
  "ADMIN_PASSWORD",
  "ADMIN_USERNAME",
  "COOKIE_SECURE",
  "DB_POOL_SIZE",
  "GOVOICE_BASE_URL",
  "POSTGRES_PASSWORD",
  "PUBLIC_URL",
  "SESSION_DAYS",
  "SHARE_ON_LAN",
  "TELEPHONY_PROVIDER",
  "UI_PORT",
]);

const usesClaude = (get: (key: string) => string) => get("ANALYSIS_BACKEND") !== "cursor";
const usesCursor = (get: (key: string) => string) => get("ANALYSIS_BACKEND") !== "claude";
const localWhisper = (get: (key: string) => string) => get("TRANSCRIBE_PROVIDER") === "local";
const viaChatwoot = (get: (key: string) => string) => get("WHATSAPP_SEND_VIA") === "chatwoot";
const viaCloudApi = (get: (key: string) => string) => !viaChatwoot(get);

/** Settings that only matter with a given choice in another one: hidden otherwise (search still finds them). */
const SHOWN_WHEN: Record<string, (get: (key: string) => string) => boolean> = {
  ANTHROPIC_API_KEY: (get) => usesClaude(get) && get("CLAUDE_BACKEND") === "api",
  AUTO_PROCESS_MINUTES: (get) => get("AUTO_PROCESS") === "true",
  CHATWOOT_ACCOUNT_ID: viaChatwoot,
  CHATWOOT_API_TOKEN: viaChatwoot,
  CHATWOOT_BASE_URL: viaChatwoot,
  CHATWOOT_INBOX_ID: viaChatwoot,
  CLAUDE_BACKEND: usesClaude,
  CLAUDE_CODE_OAUTH_TOKEN: (get) => usesClaude(get) && get("CLAUDE_BACKEND") !== "api",
  CLAUDE_MODEL: usesClaude,
  CURSOR_API_KEY: usesCursor,
  CURSOR_MODEL: usesCursor,
  DESK_EARNED_BREAK_CALLS: (get) => get("DESK_EARNED_BREAK") === "true",
  DESK_EARNED_BREAK_MINUTES: (get) => get("DESK_EARNED_BREAK") === "true",
  ELEVENLABS_API_KEY: (get) => get("TRANSCRIBE_PROVIDER") === "elevenlabs",
  OPENAI_API_KEY: (get) => get("TRANSCRIBE_PROVIDER") === "openai",
  VOICE_MODEL: (get) => get("VOICE_ANALYSIS") === "true",
  WHATSAPP_API_VERSION: viaCloudApi,
  WHATSAPP_BUSINESS_ACCOUNT_ID: viaCloudApi,
  WHATSAPP_PHONE_NUMBER_ID: viaCloudApi,
  WHATSAPP_TOKEN: viaCloudApi,
  WHISPER_DEVICE: localWhisper,
  WHISPER_MODEL: localWhisper,
  WHISPER_MODEL_DIR: localWhisper,
};
export const settingShown = (key: string, get: (key: string) => string): boolean => SHOWN_WHEN[key]?.(get) ?? true;

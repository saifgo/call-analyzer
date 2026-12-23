// One setting on the Settings page: its name, what it does and the control that fits it.
import { DownloadIcon, EyeIcon, EyeOffIcon } from "lucide-react";
import * as React from "react";
import { MetaGoalSelect } from "@/components/meta-capi-panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, FieldDescription, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { InputGroup, InputGroupAddon, InputGroupInput, InputGroupText } from "@/components/ui/input-group";
import { Select, SelectItem, SelectPopup, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { ChatwootInboxSelect } from "@/components/whatsapp-actions";
import { useApi } from "@/lib/api";
import { getLocale, labels, maybeT, t } from "@/lib/i18n";
import { useJob, useOnJobFinished } from "@/lib/jobs";
import { RESTART_KEYS } from "@/lib/settings-layout";
import type { SettingField, WhisperModel } from "@/lib/types";
import { cn } from "@/lib/utils";
import { RUNS_ON_LABELS } from "@/lib/workers";
import { settingsHelp as arHelp } from "@/locales/ar/settings-help";
import { settingsHelp as enHelp } from "@/locales/en/settings-help";
import { settingsHelp as frHelp } from "@/locales/fr/settings-help";

const SELECT_OPTIONS: Record<string, string[]> = {
  ANALYSIS_BACKEND: ["claude", "cursor", "auto"],
  ANALYZE_RUNS_ON: ["host", "agent", "auto"],
  TRANSCRIBE_RUNS_ON: ["host", "agent", "auto"],
  VOICE_MODEL: [
    "superb/wav2vec2-base-superb-er",
    "Aniemore/wav2vec2-emotion-v1-crosslingual",
    "Lajavaness/wav2vec2-lg-xlsr-fr-speech-emotion-recognition",
  ],
  VOICE_RUNS_ON: ["host", "agent", "auto"],
  CLAUDE_BACKEND: ["subscription", "api"],
  TRANSCRIBE_PROVIDER: ["local", "elevenlabs", "openai"],
  WHATSAPP_SEND_VIA: ["whatsapp", "chatwoot"],
  WHISPER_DEVICE: ["auto", "cuda", "cpu"],
  WHISPER_MODEL: ["large-v3-turbo", "large-v3", "tunisian-large-v3", "arabic-dialectal-turbo", "medium", "small"],
};
const SELECT_LABELS: Record<string, Record<string, string>> = {
  ANALYZE_RUNS_ON: RUNS_ON_LABELS,
  TRANSCRIBE_RUNS_ON: RUNS_ON_LABELS,
  VOICE_RUNS_ON: RUNS_ON_LABELS,
  ANALYSIS_BACKEND: labels({
    auto: "settings.opt.analysisAuto",
    claude: "settings.opt.claude",
    cursor: "settings.opt.cursor",
  }),
  CLAUDE_BACKEND: labels({
    api: "settings.opt.claudeApi",
    subscription: "settings.opt.claudeSubscription",
  }),
  VOICE_MODEL: labels({
    "Aniemore/wav2vec2-emotion-v1-crosslingual": "settings.opt.voiceAniemore",
    "Lajavaness/wav2vec2-lg-xlsr-fr-speech-emotion-recognition": "settings.opt.voiceLajavaness",
    "superb/wav2vec2-base-superb-er": "settings.opt.voiceSuperb",
  }),
  CRM_PROVIDER: labels({
    "": "settings.opt.automatic",
    internal: "settings.opt.crmInternal",
    twenty: "settings.opt.crmTwenty",
  }),
  TELEPHONY_PROVIDER: labels({ govoice: "settings.opt.govoice" }),
  TRANSCRIBE_PROVIDER: labels({
    elevenlabs: "settings.opt.sttElevenlabs",
    local: "settings.opt.sttLocal",
    openai: "settings.opt.sttOpenai",
  }),
  WHATSAPP_SEND_VIA: labels({
    chatwoot: "settings.opt.viaChatwoot",
    whatsapp: "settings.opt.viaWhatsApp",
  }),
  WHISPER_DEVICE: labels({
    auto: "settings.opt.automatic",
    cpu: "settings.opt.cpu",
    cuda: "settings.opt.gpu",
  }),
  WHISPER_MODEL: labels({
    "arabic-dialectal-turbo": "settings.opt.whisperArabic",
    "large-v3": "settings.opt.whisperLarge",
    "large-v3-turbo": "settings.opt.whisperTurbo",
    "tunisian-large-v3": "settings.opt.whisperTunisian",
  }),
};

const BOOLEAN_KEYS = new Set([
  "AUTO_PROCESS",
  "COOKIE_SECURE",
  "CRM_VERIFY_SSL",
  "DESK_EARNED_BREAK",
  "GOVOICE_VERIFY_SSL",
  "META_CAPI_ENABLED",
  "SHARE_ON_LAN",
  "VOICE_ANALYSIS",
]);
/** Whole numbers with no unit; those ending in _MINUTES, _PERCENT or _DAYS are numbers too. */
const NUMBER_KEYS = new Set([
  "ALERT_CONTACT_RATE_MIN_CALLS",
  "ALERT_NO_ANSWER_STREAK",
  "CRM_QUEUE_BATCH",
  "DB_POOL_SIZE",
  "DESK_EARNED_BREAK_CALLS",
  "UI_PORT",
]);
const HELP: Record<string, Record<string, string>> = { ar: arHelp, en: enHelp, fr: frHelp };
/** Help longer than this is cut to three lines, with a button for the rest. */
const LONG_HELP = 220;

/** The values to pick from: known here, or sent by the server (the CRMs and phone systems it has adapters for). */
function settingOptions(field: SettingField): string[] | null {
  const known = SELECT_OPTIONS[field.key];
  if (known) return known;
  if (!field.options?.length) return null;
  return field.default ? field.options : ["", ...field.options];
}

/** What the page starts from: a menu left empty in .env shows its default. */
export const initialValue = (field: SettingField): string =>
  field.value || (settingOptions(field) ? field.default : field.value);

export const settingLabel = (key: string): string => maybeT(`settings.field.${key}`) ?? key;

/** From settings-help.ts, else the setting's comment in .env.example (in English), without the "true = " that only
 * makes sense in the file. */
export function settingHelp(field: SettingField): string {
  const help = (HELP[getLocale()][field.key] ?? enHelp[field.key] ?? field.help).replace(/^true\s*=\s*/, "");
  return help.charAt(0).toUpperCase() + help.slice(1);
}

function unitOf(key: string): string | null {
  if (key.endsWith("_MINUTES")) return t("settings.unit.minutes");
  if (key.endsWith("_DAYS")) return t("settings.unit.days");
  return key.endsWith("_PERCENT") ? "%" : null;
}

function SecretInput({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder?: string }) {
  const [shown, setShown] = React.useState(false);
  return (
    <InputGroup>
      <InputGroupInput
        autoComplete="off"
        className="font-mono"
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        type={shown ? "text" : "password"}
        value={value}
      />
      <InputGroupAddon align="inline-end">
        <Button aria-label={shown ? t("settings.hideValue") : t("settings.showValue")} onClick={() => setShown((s) => !s)} size="icon-xs" variant="ghost">
          {shown ? <EyeOffIcon aria-hidden="true" /> : <EyeIcon aria-hidden="true" />}
        </Button>
      </InputGroupAddon>
    </InputGroup>
  );
}

function SettingControl({
  field,
  value,
  onChange,
  refreshKey,
}: {
  field: SettingField;
  value: string;
  onChange: (v: string) => void;
  /** Changes when the settings are saved. */
  refreshKey: unknown;
}) {
  if (BOOLEAN_KEYS.has(field.key)) {
    const effective = (value || field.default).toLowerCase() === "true";
    return <Switch checked={effective} onCheckedChange={(on) => onChange(on ? "true" : "false")} />;
  }
  if (field.key === "META_CAPI_GOAL_STAGE") return <MetaGoalSelect onChange={onChange} value={value || field.default} />;
  if (field.key === "CHATWOOT_INBOX_ID") return <ChatwootInboxSelect onChange={onChange} refreshKey={refreshKey} value={value} />;
  const options = settingOptions(field);
  if (options) {
    const all = !value || options.includes(value) ? options : [value, ...options];
    const items = all.map((o) => ({ label: SELECT_LABELS[field.key]?.[o] ?? o, value: o }));
    return (
      <Select items={items} onValueChange={(v) => onChange(v as string)} value={value || field.default || options[0]}>
        <SelectTrigger>
          <SelectValue />
        </SelectTrigger>
        <SelectPopup>
          {items.map((i) => (
            <SelectItem key={i.value} value={i.value}>
              {i.label}
            </SelectItem>
          ))}
        </SelectPopup>
      </Select>
    );
  }
  if (field.secret) return <SecretInput onChange={onChange} value={value} />;
  const unit = unitOf(field.key);
  if (unit || NUMBER_KEYS.has(field.key)) {
    return (
      <InputGroup className="max-w-44">
        <InputGroupInput
          inputMode="numeric"
          onChange={(e) => /^-?\d*$/.test(e.target.value) && onChange(e.target.value)}
          placeholder={field.default}
          type="text"
          value={value}
        />
        {unit && (
          <InputGroupAddon align="inline-end">
            <InputGroupText>{unit}</InputGroupText>
          </InputGroupAddon>
        )}
      </InputGroup>
    );
  }
  if (field.key === "WHISPER_PROMPT") return <Textarea dir="auto" onChange={(e) => onChange(e.target.value)} value={value} />;
  return <Input dir="auto" onChange={(e) => onChange(e.target.value)} placeholder={field.default} type="text" value={value} />;
}

function Help({ text }: { text: string }) {
  const [open, setOpen] = React.useState(false);
  const long = text.length > LONG_HELP;
  return (
    <div className="flex flex-col items-start gap-1">
      <FieldDescription className={cn("text-pretty break-words leading-relaxed", long && !open && "line-clamp-3")}>
        {text}
      </FieldDescription>
      {long && (
        <button
          aria-expanded={open}
          className="cursor-pointer rounded-sm font-medium text-xs underline underline-offset-2 outline-none focus-visible:ring-2 focus-visible:ring-ring"
          onClick={() => setOpen((o) => !o)}
          type="button"
        >
          {open ? t("settings.showLess") : t("settings.showMore")}
        </button>
      )}
    </div>
  );
}

/** Models that must be downloaded and converted once before use (Tunisian Whisper models, the voice emotion model):
 * says whether the selected one is installed on this server, and offers to install it. */
function ModelNote({
  endpoint,
  name,
  onInstall,
  saved,
  when,
}: {
  endpoint: string;
  name: string;
  onInstall: () => void;
  saved: boolean;
  /** When it would otherwise be installed by itself, e.g. "at the first transcription". */
  when: string;
}) {
  const job = useJob();
  const { data: models, reload } = useApi<WhisperModel[]>(endpoint);
  useOnJobFinished(reload);
  const model = models?.find((m) => m.name === name);
  if (!model) return null;
  return (
    <div className="flex items-center justify-between gap-3 rounded-lg border bg-muted/50 px-3 py-2 text-sm">
      <span className="text-muted-foreground">
        {model.installed ? (
          <>
            <Badge variant="success">{t("settings.installed")}</Badge> {model.repo}
          </>
        ) : (
          t("settings.notInstalled", { repo: model.repo, size: model.size_gb, when })
        )}
      </span>
      {!model.installed && (
        <Button disabled={!!job.state?.running} onClick={onInstall} size="sm" variant="outline">
          <DownloadIcon aria-hidden="true" />
          {saved ? t("settings.installNow") : t("settings.saveInstall")}
        </Button>
      )}
    </div>
  );
}

export function SettingRow({
  field,
  value,
  changed,
  onChange,
  onInstall,
  saved,
  refreshKey,
}: {
  field: SettingField;
  value: string;
  changed: boolean;
  onChange: (v: string) => void;
  onInstall: (command: "install-model" | "install-voice-model") => void;
  /** No unsaved changes on the page. */
  saved: boolean;
  refreshKey: unknown;
}) {
  const help = settingHelp(field);
  const label = settingLabel(field.key);
  return (
    <Field className="grid w-full gap-x-8 gap-y-3 py-4 first:pt-0 last:pb-0 @2xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <div className="flex min-w-0 flex-col items-start gap-1.5">
        <div className="flex flex-wrap items-center gap-2">
          <FieldLabel>{label}</FieldLabel>
          {RESTART_KEYS.has(field.key) && (
            <Badge size="sm" variant="outline">
              {t("settings.needsRestart")}
            </Badge>
          )}
          {changed && (
            <Badge size="sm" variant="warning">
              {t("settings.changed")}
            </Badge>
          )}
        </div>
        {help && <Help text={help} />}
        {label !== field.key && (
          <code className="break-all font-mono text-[0.6875rem] text-muted-foreground" dir="ltr">
            {field.key}
          </code>
        )}
      </div>
      <div className="flex min-w-0 flex-col gap-2">
        <SettingControl field={field} onChange={onChange} refreshKey={refreshKey} value={value} />
        {field.key === "WHISPER_MODEL" && (
          <ModelNote
            endpoint="/api/whisper-models"
            name={value}
            onInstall={() => onInstall("install-model")}
            saved={saved}
            when={t("settings.whenTranscription")}
          />
        )}
        {field.key === "VOICE_MODEL" && (
          <ModelNote
            endpoint="/api/voice-models"
            name={value || field.default}
            onInstall={() => onInstall("install-voice-model")}
            saved={saved}
            when={t("settings.whenVoice")}
          />
        )}
      </div>
    </Field>
  );
}

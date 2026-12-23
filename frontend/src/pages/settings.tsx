// Settings: every value in .env, in tabs (#settings/<tab>) laid out by lib/settings-layout.ts. Changes in all the tabs
// are saved together.
import {
  ChevronRightIcon,
  CircleAlertIcon,
  CpuIcon,
  LogInIcon,
  MonitorSmartphoneIcon,
  RefreshCwIcon,
  SearchIcon,
  StethoscopeIcon,
} from "lucide-react";
import * as React from "react";
import { BackupCard } from "@/components/backup-panel";
import { JobLog } from "@/components/job-log";
import { McpAccessCard } from "@/components/mcp-access";
import { MetaCapiPanel } from "@/components/meta-capi-panel";
import { PageHeader } from "@/components/page-header";
import { initialValue, settingHelp, settingLabel, SettingRow } from "@/components/setting-row";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardPanel, CardTitle } from "@/components/ui/card";
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@/components/ui/collapsible";
import {
  Dialog,
  DialogClose,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogPanel,
  DialogPopup,
  DialogTitle,
} from "@/components/ui/dialog";
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/components/ui/empty";
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/components/ui/input-group";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { toastManager } from "@/components/ui/toast";
import { WhatsAppActions } from "@/components/whatsapp-actions";
import { api, useApi } from "@/lib/api";
import { fmtTime } from "@/lib/format";
import { useGoVoice } from "@/lib/govoice";
import { joinList, t } from "@/lib/i18n";
import { useJob } from "@/lib/jobs";
import { href, type Route } from "@/lib/router";
import {
  RESTART_KEYS,
  SETTINGS_TABS,
  settingShown,
  type SettingsPanel,
  settingsTab,
  type SettingsTab,
  unplacedSections,
} from "@/lib/settings-layout";
import type { SettingField } from "@/lib/types";
import { cn } from "@/lib/utils";
import { STEP_NAMES, useWorkers, WORKER_STEPS } from "@/lib/workers";

/** The agents connected right now, shown above the settings that choose between this server and agents. */
function AgentsSummary() {
  const { state } = useWorkers();
  if (!state) return <Skeleton className="h-16 rounded-xl" />;
  const { workers } = state;
  const online = workers.filter((w) => w.online && w.enabled).length;
  return (
    <div className="flex flex-col gap-3 rounded-xl border bg-muted/32 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 font-medium text-sm">
          <MonitorSmartphoneIcon aria-hidden="true" className="size-4 text-muted-foreground" />
          {workers.length === 0 ? t("settings.noAgents") : t("settings.agentsOnlineOf", { count: workers.length, online })}
        </div>
        <Button render={<a href={href("agents")} />} size="sm" variant="outline">
          {workers.length === 0 ? t("settings.addAgent") : t("settings.manageAgents")}
        </Button>
      </div>
      {workers.length > 0 && (
        <ul className="flex flex-col gap-2">
          {workers.map((w) => (
            <li className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm" key={w.id}>
              <span className="flex min-w-0 items-center gap-2">
                <span
                  aria-hidden="true"
                  className={`size-2 shrink-0 rounded-full ${w.online ? (w.enabled ? "bg-success" : "bg-warning") : "bg-muted-foreground/40"}`}
                />
                <span className="truncate font-medium" dir="auto">
                  {w.name}
                </span>
              </span>
              <span className="text-muted-foreground text-xs">
                {!w.online
                  ? t("settings.worker.offline")
                  : w.enabled
                    ? w.running.length
                      ? t("settings.worker.working", { count: w.running.length })
                      : t("settings.worker.idle")
                    : t("settings.worker.paused")}
              </span>
              {w.info.gpu !== undefined && (
                <Badge variant="outline">
                  <CpuIcon aria-hidden="true" />
                  {w.info.gpu ? "GPU" : "CPU"}
                </Badge>
              )}
              {WORKER_STEPS.map(
                (step) =>
                  w.info.capabilities?.[step] && (
                    <Badge key={step} variant={w.ready[step] ? "success" : "warning"}>
                      {STEP_NAMES[step]}
                      {w.ready[step] ? "" : ` · ${t("settings.notReady")}`}
                    </Badge>
                  ),
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function GoVoiceCard() {
  const { status, refresh, promptLogin } = useGoVoice();
  const [checking, setChecking] = React.useState(false);
  const check = async () => {
    setChecking(true);
    await refresh();
    setChecking(false);
  };
  const badge =
    status?.connected === true ? (
      <Badge variant="success">{t("settings.connected")}</Badge>
    ) : status?.connected === false ? (
      <Badge variant="error">{t("phone.status.failed")}</Badge>
    ) : status ? (
      <Badge variant="warning">{t("settings.unreachable")}</Badge>
    ) : (
      <Badge variant="outline">{t("settings.checking")}</Badge>
    );
  return (
    <Card>
      <CardPanel className="flex flex-col gap-4 sm:flex-row sm:items-center">
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <div className="flex items-center gap-2 font-medium">
            {t("settings.govoiceAccount")} {badge}
          </div>
          <p className="text-muted-foreground text-sm">
            {status?.message ?? t("settings.checkingSession")}
            {status?.checked_at && ` · ${t("settings.checkedAt", { time: fmtTime(status.checked_at) })}`}.{" "}
            {t("settings.govoiceHint")}
          </p>
        </div>
        <div className="flex shrink-0 gap-2">
          <Button loading={checking} onClick={check} variant="ghost">
            <RefreshCwIcon aria-hidden="true" />
            {t("settings.test")}
          </Button>
          <Button onClick={() => promptLogin()} variant={status?.connected === false ? "default" : "outline"}>
            <LogInIcon aria-hidden="true" className="rtl:-scale-x-100" />
            {status?.connected ? t("settings.logInAgain") : t("govoice.logIn")}
          </Button>
        </div>
      </CardPanel>
    </Card>
  );
}

/** A group ready to show: titles translated, keys turned into the server's fields. */
type Group = {
  id: string;
  title: string;
  description?: string;
  fields: SettingField[];
  advanced: SettingField[];
  panel?: SettingsPanel;
};

/** Lowercase and without accents, so "telephonie" finds "Téléphonie". */
const plain = (text: string) =>
  text
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .toLowerCase();

function SettingsNav({
  active,
  changes,
  onPick,
}: {
  /** null while searching. */
  active: string | null;
  changes: (tab: SettingsTab) => number;
  onPick: () => void;
}) {
  const { status } = useGoVoice();
  const current = React.useRef<HTMLAnchorElement>(null);
  // On a narrow screen the sections are a strip that scrolls sideways: keep the open one in sight.
  React.useEffect(() => {
    current.current?.scrollIntoView({ block: "nearest", inline: "center" });
  }, [active]);
  return (
    <nav aria-label={t("settings.sections")}>
      <ul className="flex gap-1 max-xl:-mx-4 max-xl:overflow-x-auto max-xl:px-4 max-xl:py-1 xl:flex-col">
        {SETTINGS_TABS.map((tab) => {
          const count = changes(tab);
          const isActive = tab.id === active;
          return (
            <li className="shrink-0" key={tab.id}>
              <a
                aria-current={isActive ? "page" : undefined}
                className={cn(
                  "flex h-9 items-center gap-2 whitespace-nowrap rounded-lg px-3 text-sm outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring",
                  isActive ? "bg-accent font-medium text-foreground" : "text-muted-foreground hover:bg-accent hover:text-foreground",
                )}
                href={href("settings", tab.id)}
                onClick={onPick}
                ref={isActive ? current : undefined}
              >
                <tab.icon aria-hidden="true" className="size-4 shrink-0" />
                {t(tab.label)}
                {tab.id === "phone" && status?.connected === false && (
                  <span
                    aria-label={t("settings.govoiceDown")}
                    className="size-2 rounded-full bg-destructive"
                    role="img"
                    title={t("settings.govoiceDown")}
                  />
                )}
                {count > 0 && (
                  <Badge aria-label={t("settings.unsavedCount", { count })} className="ms-auto" size="sm" variant="warning">
                    {count}
                  </Badge>
                )}
              </a>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

export function SettingsPage({ route }: { route: Route }): React.ReactElement {
  const job = useJob();
  const { data: fields, error } = useApi<SettingField[]>("/api/settings");
  const [saved, setSaved] = React.useState<Record<string, string> | null>(null);
  const [values, setValues] = React.useState<Record<string, string>>({});
  const [saving, setSaving] = React.useState(false);
  const [checkOpen, setCheckOpen] = React.useState(false);
  const [search, setSearch] = React.useState("");
  const { status: govoice } = useGoVoice();
  const tab = settingsTab(route.param);

  React.useEffect(() => {
    if (fields && !saved) {
      const v = Object.fromEntries(fields.map((f) => [f.key, initialValue(f)]));
      setSaved(v);
      setValues(v);
    }
  }, [fields, saved]);

  // A tab opens at its top, not where the last one was scrolled to.
  React.useEffect(() => {
    window.scrollTo(0, 0);
  }, [tab.id]);

  // A GoVoice login (or the server keeping the session alive) updates GOVOICE_COOKIE in .env: show the new value.
  const cookieCheckedAt = govoice?.checked_at;
  React.useEffect(() => {
    if (!cookieCheckedAt || !saved) return;
    api<SettingField[]>("/api/settings").then((latest) => {
      const cookie = latest.find((f) => f.key === "GOVOICE_COOKIE")?.value ?? "";
      setSaved((prev) => (prev ? { ...prev, GOVOICE_COOKIE: cookie } : prev));
      setValues((prev) => (saved && prev.GOVOICE_COOKIE === saved.GOVOICE_COOKIE ? { ...prev, GOVOICE_COOKIE: cookie } : prev));
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cookieCheckedAt]);

  const byKey = React.useMemo(() => new Map((fields ?? []).map((f) => [f.key, f])), [fields]);
  const groups = (of: SettingsTab): Group[] => {
    const pick = (keys: string[] = []) => keys.flatMap((key) => byKey.get(key) ?? []);
    const placed = of.groups.map((g) => ({
      advanced: pick(g.advanced),
      description: g.description && t(g.description),
      fields: pick(g.keys),
      id: g.id,
      panel: g.panel,
      title: t(g.title),
    }));
    if (of.id !== "system") return placed;
    const others = unplacedSections(fields ?? []);
    return [...placed, ...others.map((o) => ({ advanced: [], fields: pick(o.keys), id: o.section, title: o.section }))];
  };
  const valueOf = (key: string) => (values[key] || byKey.get(key)?.default || "").toLowerCase();
  const shown = (list: SettingField[]) => list.filter((f) => settingShown(f.key, valueOf));
  const dirtyKeys = saved ? Object.keys(values).filter((k) => values[k] !== saved[k]) : [];
  const dirty = dirtyKeys.length > 0;

  const save = async () => {
    setSaving(true);
    try {
      // Only send what changed, so values the server updated meanwhile (the GoVoice cookie) aren't overwritten.
      await api("/api/settings", { body: Object.fromEntries(dirtyKeys.map((k) => [k, values[k]])), method: "PUT" });
      setSaved(values);
      const restart = dirtyKeys.filter((k) => RESTART_KEYS.has(k)).map(settingLabel);
      toastManager.add({
        description: restart.length ? t("settings.restartFor", { settings: joinList(restart) }) : t("settings.usedByNextJob"),
        title: t("settings.saved"),
        type: "success",
      });
      return true;
    } catch (err) {
      toastManager.add({ description: (err as Error).message, title: t("settings.couldntSave"), type: "error" });
      return false;
    } finally {
      setSaving(false);
    }
  };

  const saveAndInstall = async (command: "install-model" | "install-voice-model") => {
    if (dirty && !(await save())) return;
    await job.start([command]);
  };

  const saveAndCheck = async () => {
    if (dirty && !(await save())) return;
    if (await job.start(["check"])) setCheckOpen(true);
  };

  const changedIn = (list: SettingField[]) => list.filter((f) => dirtyKeys.includes(f.key)).length;
  const row = (f: SettingField) => (
    <SettingRow
      changed={dirtyKeys.includes(f.key)}
      field={f}
      key={f.key}
      onChange={(v) => setValues((prev) => ({ ...prev, [f.key]: v }))}
      onInstall={saveAndInstall}
      refreshKey={saving}
      saved={!dirty}
      value={values[f.key] ?? ""}
    />
  );

  // Search goes through every tab, folded and hidden settings included.
  const words = plain(search).split(/\s+/).filter(Boolean);
  const matches = (...texts: string[]) => {
    const text = plain(texts.join(" "));
    return words.every((w) => text.includes(w));
  };
  const results = words.length
    ? SETTINGS_TABS.flatMap((of) =>
        groups(of).map((g) => ({
          fields: [...g.fields, ...g.advanced].filter((f) =>
            matches(settingLabel(f.key), f.key, settingHelp(f), g.title, t(of.label)),
          ),
          group: g,
          tab: of,
        })),
      ).filter((r) => r.fields.length > 0)
    : [];
  const aiAccessMatches = words.length > 0 && matches(t("mcp.title"), t("mcp.description"), t("mcp.tokens"));
  const backupMatches = words.length > 0 && matches(t("backup.title"), t("backup.description"), t("backup.includeAudio"));

  return (
    <>
      <PageHeader
        actions={
          <Button disabled={!!job.state?.running} onClick={saveAndCheck} variant="outline">
            <StethoscopeIcon aria-hidden="true" />
            {dirty ? t("settings.saveCheck") : t("pipeline.checkSetup")}
          </Button>
        }
        description={t("settings.description")}
        title={t("nav.settings")}
      />

      <div className="grid gap-6 xl:grid-cols-[14rem_minmax(0,56rem)] xl:gap-8">
        <div className="flex min-w-0 flex-col gap-3 xl:sticky xl:top-20 xl:self-start">
          <InputGroup>
            <InputGroupAddon>
              <SearchIcon aria-hidden="true" />
            </InputGroupAddon>
            <InputGroupInput
              aria-label={t("settings.search")}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={t("settings.search")}
              type="search"
              value={search}
            />
          </InputGroup>
          <SettingsNav
            active={words.length ? null : tab.id}
            changes={(of) => groups(of).reduce((n, g) => n + changedIn(g.fields) + changedIn(g.advanced), 0)}
            onPick={() => setSearch("")}
          />
        </div>

        {error && !fields ? (
          <Alert className="self-start" variant="error">
            <CircleAlertIcon aria-hidden="true" />
            <AlertTitle>{t("settings.loadFailed")}</AlertTitle>
            <AlertDescription>{error.message}</AlertDescription>
          </Alert>
        ) : !fields || !saved ? (
          <div className="flex flex-col gap-6">
            <Skeleton className="h-72 rounded-2xl" />
            <Skeleton className="h-72 rounded-2xl" />
          </div>
        ) : words.length ? (
          <div className="@container flex min-w-0 flex-col gap-6 pb-20">
            {results.map((r) => (
              <Card key={`${r.tab.id}/${r.group.id}`}>
                <CardHeader>
                  <CardTitle className="text-base">
                    <a
                      className="inline-flex flex-wrap items-center gap-1 underline-offset-4 hover:underline"
                      href={href("settings", r.tab.id)}
                      onClick={() => setSearch("")}
                    >
                      <span className="text-muted-foreground">{t(r.tab.label)}</span>
                      <ChevronRightIcon aria-hidden="true" className="size-4 text-muted-foreground rtl:rotate-180" />
                      {r.group.title}
                    </a>
                  </CardTitle>
                </CardHeader>
                <CardPanel className="flex flex-col divide-y">{r.fields.map(row)}</CardPanel>
              </Card>
            ))}
            {aiAccessMatches && <McpAccessCard />}
            {backupMatches && <BackupCard />}
            {results.length === 0 && !aiAccessMatches && !backupMatches && (
              <Empty className="rounded-xl border md:py-16">
                <EmptyHeader>
                  <EmptyMedia variant="icon">
                    <SearchIcon />
                  </EmptyMedia>
                  <EmptyTitle>{t("settings.noMatch", { query: search.trim() })}</EmptyTitle>
                  <EmptyDescription>{t("common.tryDifferentSearch")}</EmptyDescription>
                </EmptyHeader>
              </Empty>
            )}
          </div>
        ) : (
          <div className="@container flex min-w-0 flex-col gap-6 pb-20" key={tab.id}>
            <div className="flex flex-col gap-1">
              <h2 className="font-heading font-semibold text-lg">{t(tab.label)}</h2>
              <p className="text-muted-foreground text-sm">{t(tab.description)}</p>
            </div>
            {tab.id === "phone" && <GoVoiceCard />}
            {tab.id === "ai-access" && <McpAccessCard />}
            {tab.id === "backup" && <BackupCard />}
            {groups(tab).map((g) => {
              const main = shown(g.fields);
              const advanced = shown(g.advanced);
              return (
                <Card key={g.id}>
                  <CardHeader>
                    <CardTitle className="text-base">{g.title}</CardTitle>
                    {g.description && <CardDescription>{g.description}</CardDescription>}
                  </CardHeader>
                  <CardPanel className="flex flex-col gap-4">
                    {g.panel === "agents" && <AgentsSummary />}
                    <div className="flex flex-col divide-y">{main.map(row)}</div>
                    {advanced.length > 0 && (
                      <Collapsible className="border-t pt-3">
                        <CollapsibleTrigger className="group flex cursor-pointer items-center gap-1.5 rounded-md py-1 pe-2 font-medium text-muted-foreground text-sm outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
                          <ChevronRightIcon
                            aria-hidden="true"
                            className="size-4 transition-transform group-data-panel-open:rotate-90 rtl:rotate-180 rtl:group-data-panel-open:rotate-90"
                          />
                          {t("settings.advanced")}
                          <span className="font-normal text-xs">({advanced.length})</span>
                          {changedIn(advanced) > 0 && (
                            <Badge size="sm" variant="warning">
                              {t("settings.changed")}
                            </Badge>
                          )}
                        </CollapsibleTrigger>
                        <CollapsiblePanel>
                          <div className="flex flex-col divide-y px-1 pt-4 pb-1">{advanced.map(row)}</div>
                        </CollapsiblePanel>
                      </Collapsible>
                    )}
                    {g.panel === "metaCapi" && <MetaCapiPanel refreshKey={saving} />}
                    {g.panel === "whatsApp" && <WhatsAppActions refreshKey={saving} />}
                  </CardPanel>
                </Card>
              );
            })}
          </div>
        )}
      </div>

      {dirty && (
        <div className="pointer-events-none sticky bottom-4 z-10 -mt-20 flex justify-center">
          <Card className="pointer-events-auto flex-row items-center gap-3 rounded-xl px-4 py-2.5 shadow-lg/5">
            <Badge variant="warning">
              {t("settings.unsavedCount", { count: dirtyKeys.length })}
            </Badge>
            <Button onClick={() => setValues(saved ?? {})} size="sm" variant="ghost">
              {t("common.discard")}
            </Button>
            <Button loading={saving} onClick={save} size="sm">
              {t("settings.saveChanges")}
            </Button>
          </Card>
        </div>
      )}

      <Dialog onOpenChange={setCheckOpen} open={checkOpen}>
        <DialogPopup className="sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              {job.state?.running && <Spinner className="size-4" />}
              {t("jobs.step.check")}
            </DialogTitle>
            <DialogDescription>{t("settings.checkHint")}</DialogDescription>
          </DialogHeader>
          <DialogPanel>
            <JobLog empty={t("shell.job.starting")} lines={job.lines} />
          </DialogPanel>
          <DialogFooter>
            <DialogClose render={<Button variant="ghost" />}>{t("common.close")}</DialogClose>
          </DialogFooter>
        </DialogPopup>
      </Dialog>
    </>
  );
}

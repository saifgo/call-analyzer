import { BotIcon, CheckIcon, CopyIcon, KeyRoundIcon, LogOutIcon, TrashIcon } from "lucide-react";
import * as React from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader, CardPanel, CardTitle } from "@/components/ui/card";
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
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { toastManager } from "@/components/ui/toast";
import { api, useApi } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { t } from "@/lib/i18n";

interface McpToken {
  id: number;
  label: string | null;
  username: string;
  created_at: string;
  last_used_at: string | null;
}

interface McpApp {
  grant_id: string;
  name: string;
  username: string;
  created_at: string;
  last_used_at: string | null;
}

interface McpAccess {
  enabled: boolean;
  url: string;
  oauth: boolean;
  tokens: McpToken[];
  apps: McpApp[];
}

function CopyText({ value, label }: { value: string; label?: string }) {
  const [copied, setCopied] = React.useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      toastManager.add({ title: t("mcp.couldntCopy"), type: "warning" });
    }
  };
  return (
    <div className="flex flex-col gap-1">
      {label && <span className="text-muted-foreground text-xs">{label}</span>}
      <div className="flex items-start gap-2">
        <pre
          className="min-w-0 flex-1 select-all overflow-x-auto whitespace-pre-wrap break-all rounded-lg border bg-muted/48 px-3 py-2 font-mono text-xs"
          dir="ltr"
        >
          {value}
        </pre>
        <Button aria-label={copied ? t("mcp.copied") : t("mcp.copy")} onClick={copy} size="icon" variant="outline">
          {copied ? <CheckIcon aria-hidden="true" /> : <CopyIcon aria-hidden="true" />}
        </Button>
      </div>
    </div>
  );
}

function usedLabel(lastUsed: string | null): string {
  return lastUsed ? t("mcp.lastUsed", { date: fmtDateTime(lastUsed) }) : t("mcp.neverUsed");
}

/** What to paste into the AI app, with the token filled in. */
function TokenSetup({ token, url }: { token: string; url: string }) {
  const json = JSON.stringify(
    { mcpServers: { "call-analyzer": { url, headers: { Authorization: `Bearer ${token}` } } } },
    null,
    2,
  );
  return (
    <div className="flex flex-col gap-3">
      <CopyText label={t("mcp.yourToken")} value={token} />
      <CopyText
        label={t("mcp.setup.claudeCode")}
        value={`claude mcp add --transport http call-analyzer ${url} --header "Authorization: Bearer ${token}"`}
      />
      <CopyText label={t("mcp.setup.json")} value={json} />
      <CopyText label={t("mcp.setup.other")} value={`${url}\nAuthorization: Bearer ${token}`} />
    </div>
  );
}

/** Dialog: name the token, create it, then show it once with the settings to paste. */
function NewTokenDialog({
  open,
  onOpenChange,
  url,
  enabled,
  onCreated,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  url: string;
  enabled: boolean;
  onCreated: () => void;
}) {
  const [label, setLabel] = React.useState("");
  const [creating, setCreating] = React.useState(false);
  const [token, setToken] = React.useState<string | null>(null);

  const changeOpen = (next: boolean) => {
    if (!next) {
      // The token is shown once: forget it when the dialog closes.
      setToken(null);
      setLabel("");
    }
    onOpenChange(next);
  };

  const create = async () => {
    setCreating(true);
    try {
      const made = await api<{ token: string }>("/api/mcp/tokens", { method: "POST", body: { label } });
      setToken(made.token);
      onCreated();
    } catch (err) {
      toastManager.add({ title: (err as Error).message, type: "error" });
    } finally {
      setCreating(false);
    }
  };

  return (
    <Dialog onOpenChange={changeOpen} open={open}>
      <DialogPopup className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{token ? t("mcp.tokenCreated") : t("mcp.getToken")}</DialogTitle>
          <DialogDescription>{token ? t("mcp.tokenCreatedHint") : t("mcp.getTokenHint")}</DialogDescription>
        </DialogHeader>
        <DialogPanel>
          {token ? (
            <div className="flex flex-col gap-3">
              {!enabled && <p className="text-sm text-warning-foreground">{t("mcp.stillOff")}</p>}
              <TokenSetup token={token} url={url} />
            </div>
          ) : (
            <form
              id="mcp-new-token"
              onSubmit={(e) => {
                e.preventDefault();
                void create();
              }}
            >
              <Field>
                <FieldLabel>{t("mcp.tokenLabel")}</FieldLabel>
                <Input
                  autoFocus
                  onChange={(e) => setLabel(e.target.value)}
                  placeholder={t("mcp.tokenLabelPlaceholder")}
                  value={label}
                />
              </Field>
            </form>
          )}
        </DialogPanel>
        <DialogFooter>
          {token ? (
            <DialogClose render={<Button />}>{t("common.done")}</DialogClose>
          ) : (
            <>
              <DialogClose render={<Button variant="ghost" />}>{t("common.cancel")}</DialogClose>
              <Button form="mcp-new-token" loading={creating} type="submit">
                <KeyRoundIcon aria-hidden="true" />
                {t("mcp.createToken")}
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogPopup>
    </Dialog>
  );
}

/** Settings → AI access: the on/off switch, the /mcp address, getting a token, and the tokens and signed-in apps. */
export function McpAccessCard() {
  const { data, reload, setData } = useApi<McpAccess>("/api/mcp");
  const [switching, setSwitching] = React.useState(false);
  const [dialogOpen, setDialogOpen] = React.useState(false);

  const fail = (err: unknown) => toastManager.add({ title: (err as Error).message, type: "error" });

  const toggle = async (enabled: boolean) => {
    setSwitching(true);
    try {
      setData(await api<McpAccess>("/api/mcp", { method: "PUT", body: { enabled } }));
      toastManager.add({ title: enabled ? t("mcp.turnedOn") : t("mcp.turnedOff"), type: "success" });
    } catch (err) {
      fail(err);
    } finally {
      setSwitching(false);
    }
  };

  const remove = async (path: string, done: string) => {
    try {
      await api(path, { method: "DELETE" });
      toastManager.add({ title: done, type: "success" });
      reload();
    } catch (err) {
      fail(err);
    }
  };

  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3">
        <CardTitle className="flex items-center gap-2 text-base">
          <BotIcon aria-hidden="true" className="size-4 text-muted-foreground" />
          {t("mcp.title")}
          {data && (
            <Badge variant={data.enabled ? "success" : "outline"}>{data.enabled ? t("mcp.on") : t("mcp.off")}</Badge>
          )}
        </CardTitle>
        {data && (
          <label className="flex cursor-pointer items-center gap-2 font-medium text-sm">
            {t("mcp.enable")}
            <Switch checked={data.enabled} disabled={switching} onCheckedChange={(on) => void toggle(on)} />
          </label>
        )}
      </CardHeader>
      <CardPanel className="flex flex-col gap-4">
        <p className="text-muted-foreground text-sm">{t("mcp.description")}</p>
        {!data ? (
          <Skeleton className="h-32 rounded-xl" />
        ) : (
          <>
            {!data.enabled && (
              <p className="rounded-xl border border-dashed p-3 text-muted-foreground text-sm">{t("mcp.offHint")}</p>
            )}

            <div className="flex flex-col gap-2">
              <div className="flex items-center gap-2 font-medium text-sm">
                {t("mcp.address")}
                <Badge variant={data.oauth ? "success" : "outline"}>
                  {data.oauth ? t("mcp.oauthOn") : t("mcp.oauthOff")}
                </Badge>
              </div>
              <CopyText value={data.url} />
              {!data.oauth && <p className="text-muted-foreground text-xs">{t("mcp.oauthOffHint")}</p>}
            </div>

            <div className="flex flex-col gap-3 rounded-xl border bg-muted/32 p-4 sm:flex-row sm:items-center">
              <div className="flex min-w-0 flex-1 flex-col gap-1">
                <div className="flex items-center gap-2 font-medium text-sm">
                  <KeyRoundIcon aria-hidden="true" className="size-4 text-muted-foreground" />
                  {t("mcp.getToken")}
                </div>
                <p className="text-muted-foreground text-xs">{t("mcp.howTo.token")}</p>
              </div>
              <Button className="shrink-0" onClick={() => setDialogOpen(true)}>
                <KeyRoundIcon aria-hidden="true" />
                {t("mcp.getToken")}
              </Button>
            </div>

            <details className="rounded-xl border p-4 text-sm">
              <summary className="cursor-pointer font-medium">{t("mcp.howTo")}</summary>
              <div className="mt-3 flex flex-col gap-3">
                <p>{t("mcp.howTo.connector")}</p>
                <p>{t("mcp.howTo.local")}</p>
                <CopyText value="python -m call_analyzer mcp" />
              </div>
            </details>

            <Separator />

            <div className="flex flex-col gap-3">
              <div className="font-medium text-sm">{t("mcp.tokens")}</div>
              {data.tokens.length === 0 ? (
                <p className="text-muted-foreground text-sm">{t("mcp.noTokens")}</p>
              ) : (
                <ul className="flex flex-col gap-2">
                  {data.tokens.map((token) => (
                    <li className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm" key={token.id}>
                      <span className="font-medium" dir="auto">
                        {token.label || `#${token.id}`}
                      </span>
                      <span className="text-muted-foreground text-xs">
                        {t("mcp.as", { user: token.username })} · {t("mcp.created", { date: fmtDateTime(token.created_at) })}{" "}
                        · {usedLabel(token.last_used_at)}
                      </span>
                      <Button
                        className="ms-auto"
                        onClick={() => remove(`/api/mcp/tokens/${token.id}`, t("mcp.revoked"))}
                        size="sm"
                        variant="ghost"
                      >
                        <TrashIcon aria-hidden="true" />
                        {t("mcp.revoke")}
                      </Button>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <Separator />

            <div className="flex flex-col gap-3">
              <div className="font-medium text-sm">{t("mcp.apps")}</div>
              {data.apps.length === 0 ? (
                <p className="text-muted-foreground text-sm">{t("mcp.noApps")}</p>
              ) : (
                <ul className="flex flex-col gap-2">
                  {data.apps.map((app) => (
                    <li className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm" key={app.grant_id}>
                      <span className="font-medium" dir="auto">
                        {app.name}
                      </span>
                      <span className="text-muted-foreground text-xs">
                        {t("mcp.as", { user: app.username })} · {t("mcp.since", { date: fmtDateTime(app.created_at) })} ·{" "}
                        {usedLabel(app.last_used_at)}
                      </span>
                      <Button
                        className="ms-auto"
                        onClick={() => remove(`/api/mcp/apps/${app.grant_id}`, t("mcp.signedOut"))}
                        size="sm"
                        variant="ghost"
                      >
                        <LogOutIcon aria-hidden="true" className="rtl:-scale-x-100" />
                        {t("mcp.signOut")}
                      </Button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </>
        )}
      </CardPanel>

      {data && (
        <NewTokenDialog
          enabled={data.enabled}
          onCreated={reload}
          onOpenChange={setDialogOpen}
          open={dialogOpen}
          url={data.url}
        />
      )}
    </Card>
  );
}

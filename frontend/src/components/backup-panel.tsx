// Settings > Backup: make a ZIP of every call, transcript, analysis, contact, desk call and rating (see backup.py),
// optionally with the recordings and for a period; then download or delete the backups made.
import { ArchiveIcon, CircleAlertIcon, DownloadIcon, Trash2Icon } from "lucide-react";
import * as React from "react";
import { DateRangeFilter } from "@/components/date-range-filter";
import { Alert, AlertDescription } from "@/components/ui/alert";
import {
  AlertDialog,
  AlertDialogClose,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogPopup,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader, CardPanel, CardTitle } from "@/components/ui/card";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { toastManager } from "@/components/ui/toast";
import { api, useApi } from "@/lib/api";
import { fmtBytes, fmtDateTime } from "@/lib/format";
import { t } from "@/lib/i18n";
import type { BackupItem, BackupsStatus } from "@/lib/types";

export function BackupCard() {
  const { data, reload } = useApi<BackupsStatus>("/api/backups");
  const [audio, setAudio] = React.useState(false);
  const [since, setSince] = React.useState("");
  const [until, setUntil] = React.useState("");
  const [starting, setStarting] = React.useState(false);
  const [deleting, setDeleting] = React.useState<BackupItem | null>(null);
  const [busy, setBusy] = React.useState(false);
  const running = !!data?.current?.running;

  // While a backup is being made, check on it every couple of seconds; say how it ended once.
  const wasRunning = React.useRef(false);
  React.useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(reload, 2000);
    return () => window.clearInterval(timer);
  }, [running, reload]);
  React.useEffect(() => {
    if (wasRunning.current && !running && data?.current) {
      if (data.current.error) {
        toastManager.add({ description: data.current.error, title: t("backup.failed"), type: "error" });
      } else {
        toastManager.add({ title: t("backup.ready"), type: "success" });
      }
    }
    wasRunning.current = running;
  }, [running, data]);

  const start = async () => {
    setStarting(true);
    try {
      await api("/api/backups", { body: { include_audio: audio, since: since || null, until: until || null }, method: "POST" });
      wasRunning.current = true;
    } catch (err) {
      toastManager.add({ description: (err as Error).message, title: t("backup.failed"), type: "error" });
    } finally {
      setStarting(false);
      reload();
    }
  };

  const remove = async () => {
    if (!deleting) return;
    setBusy(true);
    try {
      await api(`/api/backups/${encodeURIComponent(deleting.name)}`, { method: "DELETE" });
      setDeleting(null);
    } catch (err) {
      toastManager.add({ description: (err as Error).message, title: t("backup.couldntDelete"), type: "error" });
    } finally {
      setBusy(false);
      reload();
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">{t("backup.title")}</CardTitle>
      </CardHeader>
      <CardPanel className="flex flex-col gap-4">
        <p className="text-muted-foreground text-sm">{t("backup.description")}</p>
        {!data ? (
          <Skeleton className="h-28 rounded-xl" />
        ) : (
          <>
            <div className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
              <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:gap-6">
                <label className="flex items-center gap-3 text-sm">
                  <Switch checked={audio} disabled={running} onCheckedChange={setAudio} />
                  <span className="flex flex-col">
                    <span className="font-medium">{t("backup.includeAudio")}</span>
                    <span className="text-muted-foreground text-xs">
                      {t("backup.audioSize", { size: fmtBytes(data.audio_bytes) })}
                    </span>
                  </span>
                </label>
                <div className="flex flex-col gap-1 text-sm">
                  <span className="font-medium">{t("backup.period")}</span>
                  <DateRangeFilter
                    onChange={(s, u) => {
                      setSince(s);
                      setUntil(u);
                    }}
                    since={since}
                    until={until}
                  />
                </div>
              </div>
              <Button disabled={running} loading={starting} onClick={start}>
                <ArchiveIcon aria-hidden="true" />
                {t("backup.create")}
              </Button>
            </div>
            {since && <p className="text-muted-foreground text-xs">{t("backup.periodHint")}</p>}

            {running && (
              <div className="flex items-center gap-3 rounded-lg border bg-muted/50 px-3 py-2 text-sm">
                <Spinner />
                <span>{t("backup.running")}</span>
              </div>
            )}
            {!running && data.current?.error && (
              <Alert variant="error">
                <CircleAlertIcon />
                <AlertDescription>{data.current.error}</AlertDescription>
              </Alert>
            )}

            {data.backups.length > 0 && (
              <div className="flex flex-col">
                <Separator className="mb-2" />
                {data.backups.map((b) => (
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2" key={b.name}>
                    <div className="flex min-w-0 flex-1 flex-col">
                      <span className="flex flex-wrap items-center gap-2 font-medium text-sm">
                        {fmtDateTime(b.created_at)}
                        {b.include_audio && <Badge variant="outline">{t("backup.withAudio")}</Badge>}
                      </span>
                      <span className="text-muted-foreground text-xs">
                        {[
                          fmtBytes(b.bytes),
                          b.calls != null ? t("backup.calls", { count: b.calls }) : null,
                          b.period || null,
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </span>
                    </div>
                    <Button render={<a download href={`/api/backups/${encodeURIComponent(b.name)}`} />} size="sm" variant="outline">
                      <DownloadIcon aria-hidden="true" />
                      {t("backup.download")}
                    </Button>
                    <Button aria-label={t("common.delete")} onClick={() => setDeleting(b)} size="icon-sm" variant="ghost">
                      <Trash2Icon aria-hidden="true" />
                    </Button>
                  </div>
                ))}
              </div>
            )}
          </>
        )}
      </CardPanel>

      <AlertDialog onOpenChange={(open) => !open && setDeleting(null)} open={!!deleting}>
        <AlertDialogPopup>
          <AlertDialogHeader>
            <AlertDialogTitle>{t("backup.deleteTitle")}</AlertDialogTitle>
            <AlertDialogDescription>
              {t("backup.deleteHint", { date: fmtDateTime(deleting?.created_at) })}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogClose render={<Button variant="ghost" />}>{t("common.cancel")}</AlertDialogClose>
            <Button loading={busy} onClick={remove} variant="destructive">
              {t("common.delete")}
            </Button>
          </AlertDialogFooter>
        </AlertDialogPopup>
      </AlertDialog>
    </Card>
  );
}

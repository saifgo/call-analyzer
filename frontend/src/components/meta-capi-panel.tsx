// Settings > Conversions API (Facebook): whether lead stages are being sent to Meta, what was sent, and buttons to
// check the token, send a test event and send now.
import { CircleAlertIcon, FlaskConicalIcon, PlugZapIcon, SendIcon } from "lucide-react";
import * as React from "react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select, SelectItem, SelectPopup, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { toastManager } from "@/components/ui/toast";
import { api, useApi } from "@/lib/api";
import { fmtRelative } from "@/lib/format";
import { t } from "@/lib/i18n";
import type { MetaCapiRun, MetaCapiStatus } from "@/lib/types";

/** META_CAPI_GOAL_STAGE: one of the CRM's stages. */
export function MetaGoalSelect({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const { data } = useApi<MetaCapiStatus>("/api/meta-capi");
  const stages = data?.stages ?? [];
  const current = value || "ACTIVE";
  const items = stages.some((s) => s.value === current) ? stages : [{ label: current, value: current }, ...stages];
  return (
    <Select items={items} onValueChange={(v) => onChange(v as string)} value={current}>
      <SelectTrigger aria-label="META_CAPI_GOAL_STAGE">
        <SelectValue />
      </SelectTrigger>
      <SelectPopup>
        {items.map((s) => (
          <SelectItem key={s.value} value={s.value}>
            {s.label}
          </SelectItem>
        ))}
      </SelectPopup>
    </Select>
  );
}

function runSummary(run: MetaCapiRun): string {
  const parts = [t("metaCapi.run.sent", { count: run.sent })];
  if (run.failed) parts.push(t("metaCapi.run.failed", { count: run.failed }));
  if (run.no_lead_id) parts.push(t("metaCapi.run.noLeadId", { count: run.no_lead_id }));
  if (run.too_old) parts.push(t("metaCapi.run.tooOld", { count: run.too_old }));
  return parts.join(" · ");
}

/** `refreshKey`: reloaded when it changes, e.g. after the settings above are saved. */
export function MetaCapiPanel({ refreshKey }: { refreshKey: unknown }) {
  const { data, reload } = useApi<MetaCapiStatus>("/api/meta-capi", [refreshKey]);
  const [busy, setBusy] = React.useState<"check" | "test" | "sync" | null>(null);

  if (!data) return <Skeleton className="h-28 rounded-xl" />;

  const act = async (kind: "check" | "test" | "sync") => {
    setBusy(kind);
    try {
      if (kind === "check") {
        const res = await api<{ id: string; name: string }>("/api/meta-capi/check", { method: "POST" });
        toastManager.add({ title: t("metaCapi.checked", { name: res.name || res.id }), type: "success" });
      } else if (kind === "test") {
        const res = await api<{ lead: string; stage: string }>("/api/meta-capi/test", { method: "POST" });
        toastManager.add({
          description: t("metaCapi.testSentHint"),
          title: t("metaCapi.testSent", { lead: res.lead, stage: res.stage }),
          type: "success",
        });
      } else {
        const run = await api<MetaCapiRun>("/api/meta-capi/sync", { method: "POST" });
        toastManager.add({ title: runSummary(run), type: "success" });
      }
    } catch (err) {
      toastManager.add({ description: (err as Error).message, title: t("metaCapi.failed"), type: "error" });
    } finally {
      setBusy(null);
      reload();
    }
  };

  const label = (value: string) => data.stages.find((s) => s.value === value)?.label ?? value;
  const badge = !data.configured ? (
    <Badge variant="outline">{t("metaCapi.status.notSetUp")}</Badge>
  ) : !data.enabled ? (
    <Badge variant="outline">{t("metaCapi.status.off")}</Badge>
  ) : data.test_mode ? (
    <Badge variant="warning">{t("metaCapi.status.test")}</Badge>
  ) : (
    <Badge variant="success">{t("metaCapi.status.on")}</Badge>
  );
  const run = data.last_run;
  const stageCounts = data.stages.filter((s) => data.sent_30d[s.value]);
  const goalCount = data.sent_30d[data.goal] ?? 0;

  return (
    <div className="flex flex-col gap-3 rounded-xl border bg-muted/32 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-col gap-0.5">
          <span className="flex items-center gap-2 font-medium text-sm">
            {t("metaCapi.title")} {badge}
          </span>
          <span className="text-muted-foreground text-xs">
            {t("metaCapi.goalLine", { count: goalCount, goal: label(data.goal) })}
          </span>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button disabled={!data.configured || !!busy} loading={busy === "check"} onClick={() => act("check")} size="sm" variant="ghost">
            <PlugZapIcon aria-hidden="true" />
            {t("metaCapi.check")}
          </Button>
          <Button disabled={!data.configured || !!busy} loading={busy === "test"} onClick={() => act("test")} size="sm" variant="outline">
            <FlaskConicalIcon aria-hidden="true" />
            {t("metaCapi.test")}
          </Button>
          <Button
            disabled={!data.configured || !!busy || data.running}
            loading={busy === "sync"}
            onClick={() => act("sync")}
            size="sm"
            variant="outline"
          >
            <SendIcon aria-hidden="true" />
            {t("metaCapi.sync")}
          </Button>
        </div>
      </div>

      {!data.configured ? (
        <p className="text-muted-foreground text-sm">{t("metaCapi.notSetUpHint")}</p>
      ) : (
        <p className="text-muted-foreground text-sm">
          {run
            ? `${t("metaCapi.lastRun", { when: fmtRelative(run.at) })}${run.test ? ` (${t("metaCapi.status.test")})` : ""}: ${run.error ? t("metaCapi.runFailed") : runSummary(run)}`
            : data.enabled
              ? t("metaCapi.firstRunSoon", { minutes: data.minutes })
              : t("metaCapi.neverRun")}
        </p>
      )}

      {run?.error && (
        <Alert variant="error">
          <CircleAlertIcon aria-hidden="true" />
          <AlertDescription>{run.error}</AlertDescription>
        </Alert>
      )}

      {stageCounts.length > 0 && (
        <div className="flex flex-col gap-1.5">
          <span className="text-muted-foreground text-xs">{t("metaCapi.last30Days")}</span>
          <div className="flex flex-wrap gap-1.5">
            {stageCounts.map((s) => (
              <Badge key={s.value} variant={s.value === data.goal ? "success" : "secondary"}>
                {s.label} · {data.sent_30d[s.value]}
              </Badge>
            ))}
          </div>
        </div>
      )}

      {data.failures.length > 0 && (
        <div className="flex flex-col gap-1.5">
          <span className="text-muted-foreground text-xs">{t("metaCapi.refused", { count: data.totals.failed })}</span>
          <ul className="flex flex-col gap-1 text-xs">
            {data.failures.map((f) => (
              <li className="flex gap-2" key={`${f.opportunity_id}:${f.stage}`}>
                <Badge variant="error">{label(f.stage)}</Badge>
                <span className="min-w-0 truncate text-muted-foreground" title={f.error ?? ""}>
                  {f.error}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <p className="text-muted-foreground text-xs">{t("metaCapi.goalHint", { field: data.lead_id_field })}</p>
    </div>
  );
}

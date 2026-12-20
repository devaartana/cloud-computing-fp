import { Activity, ListPlus, CircleCheck } from "lucide-react";
import type { totals } from "@/lib/usage";
const items = [
  [
    "api_requests",
    "API requests",
    Activity,
    "Authenticated requests to tasks and usage endpoints.",
  ],
  [
    "tasks_created",
    "Tasks created",
    ListPlus,
    "New tasks, including those deleted later.",
  ],
  [
    "tasks_completed",
    "Tasks completed",
    CircleCheck,
    "Each time a task moves into Done.",
  ],
] as const;
export function Summary({
  metrics,
  details = false,
}: {
  metrics: ReturnType<typeof totals>;
  details?: boolean;
}) {
  return (
    <dl className="divide-y">
      {items.map(([key, label, Icon, note]) => (
        <div key={key} className="flex items-center gap-3 py-5">
          <dt className="flex items-center gap-3">
            <span className="rounded-lg bg-muted p-2">
              <Icon size={17} />
            </span>
            <span>
              {label}
              {details && (
                <span className="mt-1 block text-xs text-muted-foreground">
                  {note}
                </span>
              )}
            </span>
          </dt>
          <dd className="ml-auto text-lg font-semibold tabular-nums">
            {metrics[key].toLocaleString("en-US")}
          </dd>
        </div>
      ))}
    </dl>
  );
}
export function periodLabel(period: string) {
  return new Date(period + "-01").toLocaleDateString("en-US", {
    timeZone: "UTC",
    month: "long",
    year: "numeric",
  });
}

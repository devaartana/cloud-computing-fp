import Link from "next/link";
import { ArrowUpRight, ListChecks, CircleDot } from "lucide-react";
import { requireUser } from "@/lib/session";
import { usage } from "@/lib/usage";
import { month, statuses } from "@/lib/validation";
import { counts, list } from "@/lib/tasks";
import { TaskDialog } from "@/components/task-dialog";
import {
  icons,
  labels,
  PriorityLabel,
  toCard,
  displayDate,
} from "@/components/labels";
import { Summary, periodLabel } from "@/components/summary";
export default async function Dashboard() {
  const { tenantId } = await requireUser();
  const period = month();
  const [n, active, metrics] = await Promise.all([
    counts(tenantId),
    list(tenantId, { status: "IN_PROGRESS", limit: 5 }),
    usage(tenantId, period),
  ]);
  const stats = [
    {
      title: "Total tasks",
      num: n.TODO + n.IN_PROGRESS + n.DONE,
      Icon: ListChecks,
      href: "/tasks",
    },
    ...statuses.map((s) => ({
      title: labels[s],
      num: n[s],
      Icon: icons[s],
      href: "/tasks?status=" + s,
    })),
  ];
  return (
    <>
      <div className="mb-8 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1>Dashboard</h1>
          <p className="mt-1.5 text-muted-foreground">
            Your workspace at a glance.
          </p>
        </div>
        <TaskDialog />
      </div>
      <section className="mb-6 grid grid-cols-2 gap-3 xl:grid-cols-4">
        {stats.map(({ title, num, Icon, href }) => (
          <Link
            href={href}
            key={title}
            className="panel p-4 hover:border-ring sm:p-5"
          >
            <div className="flex items-center justify-between gap-2 font-medium text-muted-foreground">
              {title}
              <Icon size={17} />
            </div>
            <div className="mt-4 text-3xl font-semibold tracking-tight tabular-nums">
              {num}
            </div>
          </Link>
        ))}
      </section>
      <div className="grid gap-6 xl:grid-cols-[1.5fr_1fr]">
        <section className="panel min-w-0 p-5 sm:p-6">
          <div className="mb-3 flex items-center justify-between">
            <h2>In progress</h2>
            <Link
              href="/tasks?status=IN_PROGRESS"
              className="inline-flex items-center gap-1 text-xs font-medium hover:underline"
            >
              View board <ArrowUpRight size={14} />
            </Link>
          </div>
          {!active.tasks.length && (
            <div className="flex min-h-56 flex-col items-center justify-center gap-2 text-center">
              <CircleDot size={24} className="mb-2 text-muted-foreground" />
              <p className="font-medium">No tasks in progress</p>
              <p className="text-muted-foreground">
                Move a task to In Progress to see it here.
              </p>
            </div>
          )}
          <div className="divide-y">
            {active.tasks.map((t) => (
              <TaskDialog key={t.id} task={toCard(t)}>
                <button className="flex w-full items-center gap-3 py-4 text-left hover:bg-muted">
                  <CircleDot size={16} />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">
                      {t.title}
                    </span>
                    {t.dueDate && (
                      <span className="eyebrow">
                        Due {displayDate(t.dueDate.toISOString())}
                      </span>
                    )}
                  </span>
                  <PriorityLabel value={t.priority} />
                </button>
              </TaskDialog>
            ))}
          </div>
        </section>
        <section className="panel min-w-0 p-5 sm:p-6">
          <h2>Workspace usage</h2>
          <p className="mt-1 eyebrow">{periodLabel(period)} · UTC</p>
          <Summary metrics={metrics} />
          <Link
            href="/usage"
            className="inline-flex items-center gap-1 text-xs font-medium hover:underline"
          >
            View usage <ArrowUpRight size={14} />
          </Link>
        </section>
      </div>
    </>
  );
}

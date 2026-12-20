import { requireUser } from "@/lib/session";
import { list } from "@/lib/tasks";
import { filters, statuses } from "@/lib/validation";
import { TaskDialog } from "@/components/task-dialog";
import { Filters, Column } from "@/components/board";
import { toCard } from "@/components/labels";
export default async function Page({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const user = await requireUser();
  const params = await searchParams;
  const { priority, status } =
    filters.safeParse({ priority: params.priority, status: params.status })
      .data ?? {};
  const groups = await Promise.all(
    (status ? [status] : statuses).map(async (s) => ({
      status: s,
      ...(await list(user.tenantId, { status: s, priority, limit: 20 })),
    })),
  );
  return (
    <>
      <div className="mb-7 flex items-center justify-between gap-2">
        <h1>Tasks</h1>
        <TaskDialog status={status} priority={priority} />
      </div>
      <Filters status={status} priority={priority} />
      <div
        className={
          "grid items-start gap-4 " + (status ? "max-w-lg" : "md:grid-cols-3")
        }
      >
        {groups.map((g) => (
          <Column
            key={g.status}
            status={g.status}
            priority={priority}
            tasks={g.tasks.map(toCard)}
            next={g.next}
          />
        ))}
      </div>
    </>
  );
}

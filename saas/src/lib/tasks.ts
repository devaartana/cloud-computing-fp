import type { z } from "zod";
import { db } from "./db";
import { increment } from "./usage";
import type { User } from "./session";
import type { filters, createTask, patchTask, Status } from "./validation";
import { HttpError } from "./http";
const select = {
  id: true,
  title: true,
  description: true,
  status: true,
  priority: true,
  dueDate: true,
  createdAt: true,
  updatedAt: true,
} as const;
function taskData(data: z.infer<typeof patchTask>) {
  return {
    ...data,
    dueDate: data.dueDate ? new Date(data.dueDate) : data.dueDate,
  };
}
function missing(): never {
  throw new HttpError(404, "Task not found");
}
export async function list(
  tenantId: string,
  { priority, status, before, cursor, limit }: z.infer<typeof filters>,
) {
  const rows = await db().task.findMany({
    where: {
      tenantId,
      status,
      priority,
      ...(before && {
        OR: [
          { createdAt: { lt: new Date(before) } },
          { createdAt: new Date(before), id: { lt: cursor } },
        ],
      }),
    },
    select,
    orderBy: [{ createdAt: "desc" }, { id: "desc" }],
    take: limit + 1,
  });
  const last = rows[limit - 1];
  return {
    tasks: rows.slice(0, limit),
    next:
      rows.length > limit
        ? { before: last.createdAt.toISOString(), cursor: last.id }
        : null,
  };
}
export async function counts(tenantId: string) {
  const rows = await db().task.groupBy({
    by: ["status"],
    where: { tenantId },
    _count: true,
  });
  const result = { TODO: 0, IN_PROGRESS: 0, DONE: 0 };
  for (const row of rows) result[row.status] = row._count;
  return result;
}
export async function detail(tenantId: string, id: string) {
  return (
    (await db().task.findUnique({ where: { tenantId, id }, select })) ??
    missing()
  );
}
export function create(
  user: User,
  period: string,
  data: z.infer<typeof createTask>,
) {
  const { tenantId } = user;
  return db().$transaction(async (tx) => {
    const task = await tx.task.create({
      data: {
        ...taskData(data),
        title: data.title,
        tenantId,
        createdById: user.id,
      },
      select,
    });
    await increment(tx, tenantId, period, "tasks_created");
    return task;
  });
}
export function update(
  tenantId: string,
  period: string,
  id: string,
  data: z.infer<typeof patchTask>,
) {
  return db().$transaction(async (tx) => {
    // Serialize transitions for this task even across separate app replicas.
    const [previous] = await tx.$queryRaw<
      { status: Status }[]
    >`SELECT "status" FROM "Task" WHERE "tenantId"=${tenantId}::uuid AND "id"=${id}::uuid FOR UPDATE`;
    if (!previous) missing();
    const task = await tx.task.update({
      where: { tenantId, id },
      data: taskData(data),
      select,
    });
    if (previous.status !== "DONE" && task.status === "DONE")
      await increment(tx, tenantId, period, "tasks_completed");
    return task;
  });
}
export async function remove(tenantId: string, id: string) {
  if (!(await db().task.deleteMany({ where: { tenantId, id } })).count)
    missing();
}

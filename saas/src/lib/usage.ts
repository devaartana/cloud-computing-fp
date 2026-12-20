import type { Metric, Prisma } from "@/generated/prisma/client";
import { db } from "./db";
import { randomUUID } from "node:crypto";
export async function increment(
  tx: Prisma.TransactionClient,
  tenantId: string,
  period: string,
  metric: Metric,
) {
  await tx.$executeRaw`INSERT INTO "UsageCounter" ("id","tenantId","period","metric","counter")
 VALUES (${randomUUID()}::uuid,${tenantId}::uuid,${period},${metric}::"Metric",1)
 ON CONFLICT ("tenantId","period","metric") DO UPDATE SET "counter"="UsageCounter"."counter"+1`;
}
export function totals(rows: { metric: Metric; counter: bigint }[]) {
  const metrics = { api_requests: 0, tasks_created: 0, tasks_completed: 0 };
  for (const row of rows) metrics[row.metric] = Number(row.counter);
  return metrics;
}
export async function usage(tenantId: string, period: string) {
  return totals(
    await db().usageCounter.findMany({ where: { tenantId, period } }),
  );
}
export async function providerMetrics(
  period: string,
  limit: number,
  cursor?: string,
) {
  const rows = await db().tenant.findMany({
    where: { id: { gt: cursor } },
    select: {
      id: true,
      counters: { where: { period }, select: { metric: true, counter: true } },
    },
    take: limit + 1,
    orderBy: { id: "asc" },
  });
  const tenants = rows
    .slice(0, limit)
    .map((t) => ({ tenantId: t.id, metrics: totals(t.counters) }));
  return {
    version: 1,
    period,
    tenants,
    nextCursor: rows.length > limit ? rows[limit - 1].id : null,
  };
}

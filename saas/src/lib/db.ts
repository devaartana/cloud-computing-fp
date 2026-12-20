import { PrismaClient } from "@/generated/prisma/client";
import { PrismaPg } from "@prisma/adapter-pg";
import { z } from "zod";
const globalDb = globalThis as typeof globalThis & {
  taskspaceDb?: PrismaClient;
};
export function db() {
  const connectionString = process.env.DATABASE_URL;
  if (!connectionString) throw new Error("DATABASE_URL missing");
  return (globalDb.taskspaceDb ??= new PrismaClient({
    adapter: new PrismaPg({
      connectionString,
      max: z.coerce
        .number()
        .int()
        .min(1)
        .max(20)
        .parse(process.env.DB_POOL_MAX ?? 3),
      connectionTimeoutMillis: 3000,
      idleTimeoutMillis: 30000,
      statement_timeout: 5000,
    }),
  }));
}

import { customer, json, body, query } from "@/lib/http";
import { list, create } from "@/lib/tasks";
import { filters, createTask } from "@/lib/validation";
export function GET(req: Request) {
  return customer(req, async (user) =>
    json(await list(user.tenantId, filters.parse(query(req)))),
  );
}
export function POST(req: Request) {
  return customer(req, async (user, period) =>
    json(
      { task: await create(user, period, createTask.parse(await body(req))) },
      201,
    ),
  );
}

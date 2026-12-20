import { customer, json, query } from "@/lib/http";
import { usage } from "@/lib/usage";
import { usageQuery } from "@/lib/validation";
export function GET(req: Request) {
  return customer(req, async (user, current) => {
    const period = usageQuery.parse(query(req)).period ?? current;
    return json({ period, metrics: await usage(user.tenantId, period) });
  });
}

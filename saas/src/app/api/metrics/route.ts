import { handle, HttpError, json, query } from "@/lib/http";
import { providerMetrics } from "@/lib/usage";
import { metricsQuery, month } from "@/lib/validation";
import { isProvider } from "@/lib/security";
export function GET(req: Request) {
  return handle(req, async () => {
    if (!isProvider(req.headers.get("authorization")))
      throw new HttpError(401, "Provider token required");
    const { period, limit, cursor } = metricsQuery.parse(query(req));
    return json(await providerMetrics(period ?? month(), limit, cursor));
  });
}

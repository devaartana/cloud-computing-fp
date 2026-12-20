import { json } from "@/lib/http";
import { db } from "@/lib/db";
import { settings } from "@/lib/security";
export async function GET(req: Request) {
  const check = new URL(req.url).searchParams.get("ready");
  if (check === "1") {
    try {
      settings();
      await db()
        .$queryRaw`SELECT 1 FROM "Tenant","User","Task","UsageCounter" LIMIT 0`;
      return json({ status: "ready" });
    } catch {
      return json({ status: "unavailable" }, 503);
    }
  }
  return json({ status: "ok" });
}

import { requireUser } from "@/lib/session";
import { usage } from "@/lib/usage";
import { month } from "@/lib/validation";
import { Summary, periodLabel } from "@/components/summary";
export default async function Usage() {
  const user = await requireUser();
  const period = month();
  const metrics = await usage(user.tenantId, period);
  return (
    <>
      <h1>Usage</h1>
      <p className="mt-2 mb-8 wrap-anywhere text-muted-foreground">
        Monthly activity for {user.tenant.name}.
      </p>
      <section className="panel max-w-3xl p-6">
        <h2>{periodLabel(period)} · UTC</h2>
        <Summary metrics={metrics} details />
        <p className="border-t pt-5 text-xs text-muted-foreground">
          Counters start at zero on the first day of each month. Viewing this
          page does not count as an API request.
        </p>
      </section>
    </>
  );
}

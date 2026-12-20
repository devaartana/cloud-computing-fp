import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { cache } from "react";
import { db } from "./db";
import { settings, identify } from "./security";

export async function currentUser() {
  const token = (await cookies()).get(settings().cookie)?.value;
  if (!token) return null;
  const claims = await identify(token).catch(() => null);
  if (!claims) return null;
  return db().user.findUnique({
    where: { id: claims.sub, tenantId: claims.tenantId },
    select: {
      id: true,
      tenantId: true,
      name: true,
      email: true,
      tenant: { select: { name: true } },
    },
  });
}
export type User = NonNullable<Awaited<ReturnType<typeof currentUser>>>;
export const requireUser = cache(
  async () => (await currentUser()) ?? redirect("/login"),
);

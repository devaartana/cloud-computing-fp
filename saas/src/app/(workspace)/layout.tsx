import { requireUser } from "@/lib/session";
import { Shell } from "@/components/shell";
export const dynamic = "force-dynamic";
export default async function Layout({
  children,
}: {
  children: React.ReactNode;
}) {
  const { name, email, tenant } = await requireUser();
  return (
    <Shell name={name} email={email} workspace={tenant.name}>
      {children}
    </Shell>
  );
}

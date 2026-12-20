import { AuthForm } from "@/components/auth-form";
import { currentUser } from "@/lib/session";
import { redirect } from "next/navigation";
export default async function Page() {
  if (await currentUser()) redirect("/dashboard");
  return <AuthForm register />;
}

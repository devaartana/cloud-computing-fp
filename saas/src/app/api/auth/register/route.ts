import { auth } from "@/lib/auth";
export function POST(req: Request) {
  return auth(req, "register");
}

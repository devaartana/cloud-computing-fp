import { NextResponse } from "next/server";
import { z } from "zod";
import { Prisma } from "@/generated/prisma/client";
import { settings } from "./security";
import { currentUser, type User } from "./session";
import { increment } from "./usage";
import { db } from "./db";
import { month } from "./validation";
export class HttpError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}
export function json(data: unknown, status = 200) {
  return NextResponse.json(data, {
    status,
    headers: { "Cache-Control": "private, no-store" },
  });
}
export function query(req: Request) {
  return Object.fromEntries(new URL(req.url).searchParams);
}
export async function body(req: Request) {
  if (
    req.headers.get("content-type")?.split(";")[0].trim() !== "application/json"
  )
    throw new HttpError(415, "Expected JSON");
  const reader = req.body?.getReader();
  const decoder = new TextDecoder();
  let size = 0,
    raw = "";
  if (reader)
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if ((size += value.length) > 32768) {
        await reader.cancel();
        throw new HttpError(413, "Request too large");
      }
      raw += decoder.decode(value, { stream: true });
    }
  try {
    return JSON.parse(raw + decoder.decode());
  } catch {
    throw new HttpError(400, "Invalid JSON");
  }
}
export async function handle(req: Request, fn: () => Promise<Response>) {
  try {
    if (
      !["GET", "HEAD"].includes(req.method) &&
      req.headers.get("origin") !== settings().origin
    )
      throw new HttpError(403, "Invalid origin");
    return await fn();
  } catch (e) {
    if (e instanceof HttpError) return json({ error: e.message }, e.status);
    if (e instanceof z.ZodError)
      return json(
        {
          error: "Invalid input",
          fields: e.issues.map((i) => i.path.join(".") || "request"),
        },
        400,
      );
    if (e instanceof Prisma.PrismaClientKnownRequestError && e.code === "P2002")
      return json({ error: "Account already exists" }, 409);
    console.error(
      "Request failed",
      req.method,
      e instanceof Error ? e.name : "Unknown",
    );
    return json({ error: "Internal server error" }, 500);
  }
}
export function customer(
  req: Request,
  fn: (user: User, period: string) => Promise<Response>,
) {
  return handle(req, async () => {
    const user = await currentUser();
    if (!user) throw new HttpError(401, "Sign in required");
    const period = month();
    if (req.method !== "HEAD")
      await increment(db(), user.tenantId, period, "api_requests");
    return fn(user, period);
  });
}

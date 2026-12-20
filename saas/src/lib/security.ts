import { randomBytes, timingSafeEqual } from "node:crypto";
import { hashRaw } from "@node-rs/argon2";
import { jwtVerify, SignJWT } from "jose";
import { z } from "zod";

export function settings() {
  const origin = process.env.APP_ORIGIN ?? "";
  const http = process.env.ALLOW_INSECURE_HTTP === "true";
  const jwt = process.env.JWT_SECRET ?? "";
  const meter = process.env.METERING_API_TOKEN ?? "";
  if (
    !origin.startsWith(http ? "http://" : "https://") ||
    new URL(origin).origin !== origin ||
    jwt.length < 32 ||
    meter.length < 32 ||
    jwt === meter
  )
    throw new Error("Invalid origin or secrets");
  return {
    origin,
    secure: !http,
    key: new TextEncoder().encode(jwt),
    meter,
    cookie: http ? "taskspace" : "__Host-taskspace",
  };
}
export function isProvider(header: string | null) {
  const expected = Buffer.from("Bearer " + settings().meter);
  const supplied = Buffer.from(header ?? "");
  return (
    supplied.length === expected.length && timingSafeEqual(supplied, expected)
  );
}

function derive(password: string, salt: Buffer) {
  return hashRaw(password, {
    // @node-rs/argon2 declares const enums that cannot be imported with isolatedModules.
    algorithm: 2, // Argon2id
    version: 1, // v0x13
    memoryCost: 19456,
    timeCost: 2,
    parallelism: 1,
    outputLen: 32,
    salt,
  });
}
const format = "argon2id$v=19$m=19456,t=2,p=1";
export async function hashPassword(password: string) {
  const salt = randomBytes(16);
  const result = await derive(password, salt);
  return [format, salt.toString("base64"), result.toString("base64")].join("$");
}
export async function verifyPassword(password: string, encoded?: string) {
  const [salt, hash] = encoded?.startsWith(format + "$")
    ? encoded.slice(format.length + 1).split("$")
    : [];
  const result = await derive(
    password,
    salt ? Buffer.from(salt, "base64") : randomBytes(16),
  );
  const expected = Buffer.from(hash ?? "", "base64");
  return result.length === expected.length && timingSafeEqual(result, expected);
}
export const ttl = 60 * 60 * 8;
export async function issue(user: { id: string; tenantId: string }) {
  const { origin, key } = settings();
  return new SignJWT({ tenantId: user.tenantId })
    .setProtectedHeader({ alg: "HS256" })
    .setSubject(user.id)
    .setIssuer("taskspace")
    .setAudience(origin)
    .setIssuedAt()
    .setExpirationTime("8h")
    .sign(key);
}
export async function identify(token: string) {
  const { origin, key } = settings();
  const { payload } = await jwtVerify(token, key, {
    algorithms: ["HS256"],
    issuer: "taskspace",
    audience: origin,
    requiredClaims: ["exp", "iat", "sub"],
  });
  return z.object({ sub: z.uuid(), tenantId: z.uuid() }).parse(payload);
}

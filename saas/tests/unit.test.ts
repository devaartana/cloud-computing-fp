import test from "node:test";
import assert from "node:assert/strict";
import { randomBytes, randomUUID } from "node:crypto";
import {
  hashPassword,
  verifyPassword,
  issue,
  identify,
  settings,
  isProvider,
} from "../src/lib/security";
import {
  createTask,
  patchTask,
  filters,
  register,
  usageQuery,
} from "../src/lib/validation";
process.env.JWT_SECRET = randomBytes(32).toString("hex");
process.env.METERING_API_TOKEN = randomBytes(32).toString("hex");
process.env.APP_ORIGIN = "https://app.example.org";
process.env.ALLOW_INSECURE_HTTP = "false";
test("Argon2id salts and verifies passwords", async () => {
  const password = randomUUID();
  const hash = await hashPassword(password);
  assert.notEqual(hash, await hashPassword(password));
  assert.equal(await verifyPassword(password, hash), true);
  assert.equal(await verifyPassword("incorrect", hash), false);
  assert.equal(await verifyPassword(password), false);
});
test("accepts the existing Node 24 Argon2id storage format", async () => {
  // Synthetic fixture generated with node:crypto.argon2Sync and a fixed salt.
  const encoded =
    "argon2id$v=19$m=19456,t=2,p=1$dGVzdC1zYWx0LTEyMzQ1Ng==$Nri83xQk7H8KTJz6mJGXCDDk6GgbAkoVxwmrxILNcSM=";
  assert.equal(await verifyPassword("compatibility-test", encoded), true);
});
test("JWT carries signed membership and is bound to the app origin", async () => {
  const user = { id: randomUUID(), tenantId: randomUUID() };
  const token = await issue(user);
  assert.deepEqual(await identify(token), {
    sub: user.id,
    tenantId: user.tenantId,
  });
  await assert.rejects(identify(token + "x"));
  assert.equal(isProvider("Bearer " + token), false);
  assert.equal(settings().secure, true);
  assert.equal(settings().cookie, "__Host-taskspace");
  process.env.APP_ORIGIN = "http://localhost:3000";
  assert.throws(settings);
  process.env.ALLOW_INSECURE_HTTP = "true";
  assert.equal(settings().secure, false);
  await assert.rejects(identify(token));
});
test("validate credentials and normalize email", () => {
  const data = {
    name: "Test",
    workspace: "Demo",
    email: " A@EXAMPLE.ORG ",
    password: randomUUID(),
  };
  assert.equal(register.parse(data).email, "a@example.org");
  for (const invalid of [
    { name: " " },
    { password: "short" },
    { email: "@" },
    { tenantId: randomUUID() },
  ])
    assert.equal(register.safeParse({ ...data, ...invalid }).success, false);
});
test("reject invalid fields, invalid periods, and unbounded lists", () => {
  for (const patch of [
    {},
    { title: " " },
    { title: "a".repeat(161) },
    { priority: "URGENT" },
    { status: "pending" },
    { dueDate: "2025-02-29" },
    { createdById: randomUUID() },
    { tenantId: randomUUID() },
  ])
    assert.equal(patchTask.safeParse(patch).success, false);
  assert.equal(
    createTask.parse({ title: " Test ", dueDate: "2028-02-29" }).title,
    "Test",
  );
  assert.equal(filters.safeParse({ limit: 101 }).success, false);
  assert.equal(filters.safeParse({ cursor: randomUUID() }).success, false);
  assert.equal(usageQuery.safeParse({ period: "2026-13" }).success, false);
});

import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
const base = process.env.TEST_URL;
assert(base, "Set TEST_URL to a disposable test instance");
const seconds = Number(process.env.SECONDS_TO_RUN || 20);
const clients = Number(process.env.CLIENTS || 4);
assert(
  Number.isInteger(seconds) &&
    seconds > 0 &&
    Number.isInteger(clients) &&
    clients > 0,
);
const response = await fetch(base + "/api/auth/register", {
  method: "POST",
  headers: {
    Origin: process.env.APP_ORIGIN || base,
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    name: "Load test",
    workspace: "Load test",
    email: randomUUID() + "@example.org",
    password: randomUUID(),
  }),
});
assert.equal(response.status, 201);
const cookie = response.headers.get("set-cookie").split(";")[0];
const start = performance.now();
let success = 0,
  failed = 0;
async function worker() {
  while (performance.now() - start < seconds * 1000) {
    try {
      const result = await fetch(base + "/api/tasks", {
        headers: { cookie },
        signal: AbortSignal.timeout(8000),
      });
      if (result.ok && Array.isArray((await result.json()).tasks)) success++;
      else failed++;
    } catch {
      failed++;
    }
  }
}
await Promise.all(Array.from({ length: clients }, worker));
const elapsed = (performance.now() - start) / 1000;
console.log({ clients, elapsed, success, failed, rps: success / elapsed });
assert.equal(failed, 0);

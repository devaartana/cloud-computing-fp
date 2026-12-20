import assert from "node:assert/strict";
const base = process.argv[2] || process.env.APP_ORIGIN;
assert(base, "Provide the application origin");
for (const [path, value] of [
  ["/api/health", "ok"],
  ["/api/health?ready=1", "ready"],
  ["/login", "Sign in"],
]) {
  const res = await fetch(new URL(path, base), {
    signal: AbortSignal.timeout(8000),
    redirect: "error",
  });
  assert.equal(res.status, 200, path);
  if (path === "/login") assert((await res.text()).includes(value));
  else assert.equal((await res.json()).status, value);
  console.log("PASS", path);
}

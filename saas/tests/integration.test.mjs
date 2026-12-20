import test from "node:test";
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";

const base = process.env.TEST_URL;
const other = process.env.TEST_REPLICA_URL || base;
const replicas = [base, other, process.env.TEST_THIRD_URL].filter(Boolean);
const origin = process.env.APP_ORIGIN || base;
const token = process.env.METERING_API_TOKEN;
assert(
  base && token,
  "Set TEST_URL and METERING_API_TOKEN for a disposable test environment",
);
function account() {
  const id = randomUUID();
  return {
    name: "Test",
    workspace: "Workspace " + id,
    email: id + "@example.org",
    password: randomUUID(),
  };
}
async function api(
  path,
  expected = 200,
  { method = "GET", cookie = "", data, headers = {}, url = base } = {},
) {
  const res = await fetch(url + "/api/" + path, {
    method,
    headers: { origin, cookie, "content-type": "application/json", ...headers },
    body: JSON.stringify(data),
  });
  const body = await res.json();
  assert.equal(
    res.status,
    expected,
    method + " " + path + " returned " + res.status + " " + (body.error || ""),
  );
  assert.match(res.headers.get("cache-control"), /no-store/);
  return { body, setCookie: res.headers.get("set-cookie") };
}
async function signup(data) {
  const { setCookie } = await api("auth/register", 201, {
    method: "POST",
    data,
  });
  assert.match(setCookie, /HttpOnly/i);
  assert.match(setCookie, /SameSite=lax/i);
  assert.equal(/; Secure/i.test(setCookie), origin.startsWith("https:"));
  return setCookie.split(";")[0];
}
test("health and access controls", async () => {
  assert.equal((await api("health")).body.status, "ok");
  assert.equal((await api("health?ready=1")).body.status, "ready");
  for (const path of ["tasks", "usage", "metrics"]) await api(path, 401);
  await api("auth/register", 403, {
    method: "POST",
    headers: { origin: "https://other.example.org" },
    data: account(),
  });
  await api("auth/register", 400, { method: "POST", data: {} });
  const { email, password } = account();
  await api("auth/login", 401, { method: "POST", data: { email, password } });
  const page = await fetch(base + "/dashboard", { redirect: "manual" });
  assert.equal(page.status, 307);
});
test("two customers, CRUD, authorization and metering across replicas", async () => {
  const a = account(),
    b = account();
  const A = await signup(a),
    B = await signup(b);
  await api("auth/register", 409, { method: "POST", data: a });
  const out = await api("auth/logout", 200, { method: "POST", cookie: A });
  assert.match(out.setCookie, /Max-Age=0/i);
  await api("auth/login", 401, {
    method: "POST",
    data: { email: a.email, password: randomUUID() },
  });
  const login = await api("auth/login", 200, {
    method: "POST",
    data: { email: a.email, password: a.password },
  });
  const cookie = login.setCookie.split(";")[0];
  await api("tasks", 401, { cookie: cookie + "x" });
  await api("metrics", 401, { cookie });
  await api("metrics", 401, {
    cookie,
    headers: { authorization: "Bearer invalid" },
  });
  await api("tasks", 403, {
    cookie,
    method: "POST",
    headers: { origin: "" },
    data: { title: "CSRF" },
  });
  const headers = { authorization: "Bearer " + token };
  const metrics = async () => {
    const all = [];
    let cursor;
    do {
      const result = await api(
        "metrics?limit=1" + (cursor ? "&cursor=" + cursor : ""),
        200,
        { headers },
      );
      assert(!JSON.stringify(result.body).includes(a.email));
      all.push(...result.body.tenants);
      cursor = result.body.nextCursor;
    } while (cursor);
    return all;
  };
  const tenantId = JSON.parse(
    Buffer.from(cookie.split(".")[1], "base64url"),
  ).tenantId;
  const read = async () =>
    (await metrics()).find((t) => t.tenantId === tenantId).metrics;
  const initial = await read();
  assert.deepEqual(initial, {
    api_requests: 0,
    tasks_created: 0,
    tasks_completed: 0,
  });
  const data = {
    title: randomUUID(),
    description: "Private",
    status: "IN_PROGRESS",
    priority: "HIGH",
    dueDate: "2028-02-29",
  };
  const {
    body: { task },
  } = await api("tasks", 201, { cookie, method: "POST", data, url: other });
  assert.equal(task.dueDate.slice(0, 10), data.dueDate);
  const path = "tasks/" + task.id;
  assert.deepEqual((await api(path, 200, { cookie })).body.task, task);
  assert.deepEqual(
    (await api("tasks?status=IN_PROGRESS&priority=HIGH", 200, { cookie })).body
      .tasks,
    [task],
  );
  assert.deepEqual(
    (await api("tasks?priority=LOW", 200, { cookie })).body.tasks,
    [],
  );
  assert.deepEqual((await api("tasks", 200, { cookie: B })).body.tasks, []);
  for (const method of ["GET", "PATCH", "DELETE"])
    await api(path, 404, {
      cookie: B,
      method,
      data: method === "PATCH" ? { title: "Forbidden" } : undefined,
      url: other,
    });
  await api("tasks?tenantId=" + tenantId, 400, { cookie: B });
  await api("usage?tenantId=" + tenantId, 400, { cookie: B });
  await api("tasks", 400, {
    cookie: B,
    method: "POST",
    data: { ...data, tenantId },
  });
  await api(path, 400, { cookie, method: "PATCH", data: { tenantId } });
  assert.equal((await api(path, 200, { cookie })).body.task.title, data.title);
  for (const page of ["/tasks", "/dashboard", "/usage"]) {
    for (const [session, user] of [
      [cookie, a],
      [B, b],
    ]) {
      const res = await fetch(base + page, { headers: { cookie: session } });
      assert.equal(res.status, 200);
      assert.match(res.headers.get("cache-control"), /no-store/);
      const html = await res.text();
      assert(html.includes(user.workspace));
      if (page !== "/usage")
        assert.equal(html.includes(data.title), user === a);
    }
  }
  assert.deepEqual((await api("usage", 200, { cookie: B })).body.metrics, {
    api_requests: 8,
    tasks_created: 0,
    tasks_completed: 0,
  });
  assert.deepEqual(await read(), {
    api_requests: 6,
    tasks_created: 1,
    tasks_completed: 0,
  });
  const parallel = (fn) =>
    Promise.all(
      Array.from({ length: 12 }, (_, i) => fn(replicas[i % replicas.length])),
    );
  await parallel((url) =>
    api(path, 200, { url, cookie, method: "PATCH", data: { status: "DONE" } }),
  );
  assert.deepEqual(await read(), {
    api_requests: 18,
    tasks_created: 1,
    tasks_completed: 1,
  });
  await api(path, 200, {
    cookie,
    method: "PATCH",
    data: { status: "TODO", dueDate: null },
  });
  await api(path, 200, { cookie, method: "PATCH", data: { status: "DONE" } });
  await api(path, 200, { cookie, method: "DELETE" });
  await api(path, 404, { cookie });
  await parallel((url) =>
    api("tasks", 201, {
      url,
      cookie,
      method: "POST",
      data: { title: randomUUID(), status: "DONE" },
    }),
  );
  const first = (await api("tasks?limit=6", 200, { cookie })).body;
  const last = (
    await api("tasks?limit=6&" + new URLSearchParams(first.next), 200, {
      cookie,
    })
  ).body;
  assert.equal(last.next, null);
  assert.equal(
    new Set([...first.tasks, ...last.tasks].map((t) => t.id)).size,
    12,
  );
  await api("health", 200, { cookie });
  assert.deepEqual(await read(), {
    api_requests: 36,
    tasks_created: 13,
    tasks_completed: 2,
  });
  assert.deepEqual(
    (await api("usage", 200, { cookie, url: other })).body.metrics,
    { api_requests: 37, tasks_created: 13, tasks_completed: 2 },
  );
});

import { execFileSync } from "node:child_process";
import { createServer } from "node:http";

// db attach replaces the waiting container with one that has DATABASE_URL.
const attached = Boolean(process.env.DATABASE_URL);
if (attached) {
  execFileSync("./node_modules/.bin/prisma", ["migrate", "deploy"], {
    stdio: "inherit",
  });
}

// A failed migration exits before the PaaS can accept this replica.
createServer((req, res) => {
  res.setHeader("Cache-Control", "no-store");
  if (req.method !== "GET" || req.url !== "/health") {
    res.writeHead(404).end();
    return;
  }
  res.end(attached ? "migrated" : "waiting");
}).listen(Number(process.env.PORT || 3000), "0.0.0.0");

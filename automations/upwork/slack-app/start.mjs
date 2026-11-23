import { existsSync, readFileSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const appDir = fileURLToPath(new URL(".", import.meta.url));
const boltPackage = fileURLToPath(new URL("./node_modules/@slack/bolt/package.json", import.meta.url));
const config = JSON.parse(readFileSync(new URL("../config.json", import.meta.url), "utf8"));


if (!existsSync(boltPackage)) {
  const install = spawnSync("npm", ["ci", "--omit=dev"], {
    cwd: appDir,
    stdio: "inherit",
  });
  if (install.status !== 0) {
    process.exit(install.status ?? 1);
  }
}

await import("./app.mjs");

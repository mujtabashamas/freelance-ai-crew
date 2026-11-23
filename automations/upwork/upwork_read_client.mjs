#!/usr/bin/env node

import os from "node:os";
import path from "node:path";
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { pathToFileURL } from "node:url";

const automationDir = path.dirname(fileURLToPath(import.meta.url));
const sdkRoots = [
  path.join(automationDir, "mcp-client/node_modules/@modelcontextprotocol/sdk/dist/esm/client"),
];
const sdkRoot = sdkRoots.find((candidate) => existsSync(path.join(candidate, "index.js")));
if (!sdkRoot) throw new Error("Upwork MCP client dependencies are missing; run npm ci in automations/upwork/mcp-client");
const { Client } = await import(pathToFileURL(path.join(sdkRoot, "index.js")));
const { StdioClientTransport } = await import(pathToFileURL(path.join(sdkRoot, "stdio.js")));
const remoteCommand = path.join(automationDir, "mcp-client/node_modules/.bin/mcp-remote");
if (!existsSync(remoteCommand)) throw new Error("Upwork MCP bridge is missing; run npm ci in automations/upwork/mcp-client");

const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const request = JSON.parse(Buffer.concat(chunks).toString("utf8"));

const transport = new StdioClientTransport({
  command: remoteCommand,
  args: [
    "https://mcp.upwork.com/mcp",
  ],
  stderr: "inherit",
});
const client = new Client(
  { name: "aiovix-upwork-read-client", version: "1.0.0" },
  { capabilities: {} },
);

try {
  await client.connect(transport);
  if (request.action === "list_tools") {
    const result = await client.listTools();
    process.stdout.write(JSON.stringify(result));
  } else if (request.action === "batch") {
    // The Upwork MCP can return an empty page without an error when calls arrive too quickly,
    // so pace calls and retry an empty search page once before accepting it as empty.
    const delayMs = Number.isFinite(request.delay_ms) ? request.delay_ms : 1200;
    const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
    const isEmptySearch = (call, result) => {
      if (call.name !== "upwork__find_jobs" || call.arguments?.action !== "search") return false;
      const text = result?.content?.find((item) => item.type === "text")?.text;
      try {
        const parsed = JSON.parse(text ?? "");
        return Array.isArray(parsed.jobs) && parsed.jobs.length === 0;
      } catch {
        return false;
      }
    };
    const results = [];
    let first = true;
    for (const call of request.calls ?? []) {
      // Full-pace delay only between searches; detail lookups do not trigger silent empty pages.
      const isSearch = call.arguments?.action === "search" || call.arguments?.action === "smart_search";
      if (!first && delayMs > 0) await sleep(isSearch ? delayMs : Math.min(delayMs, 300));
      first = false;
      if (!call.name.startsWith("upwork__") || !["upwork__find_jobs", "upwork__get_job_posting"].includes(call.name)) {
        throw new Error(`Read-only tool not allowed: ${call.name}`);
      }
      // Retry Upwork's transient server errors with backoff. If a search still fails, return an
      // empty page marked with the error so one bad search cannot stop the whole sweep.
      const transient = /overflow|reset|upstream connect|timed out|timeout|ECONNRESET|50[234]|-32001/i;
      let result;
      for (let attempt = 1; attempt <= 3; attempt++) {
        try {
          result = await client.callTool({ name: call.name, arguments: call.arguments ?? {} });
          break;
        } catch (error) {
          const action = call.arguments?.action ?? "unknown";
          const label = call.arguments?.params?.title ?? call.arguments?.params?.query ?? call.arguments?.params?.category ?? "";
          if (attempt < 3 && transient.test(String(error))) {
            await sleep(3000 * attempt);
            continue;
          }
          if (isSearch) {
            process.stderr.write(`Skipping ${call.name} ${action} ${String(label).slice(0, 80)} after ${attempt} attempt(s): ${error}\n`);
            result = { content: [{ type: "text", text: JSON.stringify({ jobs: [], hasMore: false, search_error: String(error).slice(0, 300) }) }] };
            break;
          }
          throw new Error(`${call.name} ${action} ${String(label).slice(0, 80)} failed after ${attempt} attempt(s): ${error}`);
        }
      }
      if (isEmptySearch(call, result) && !result.content?.[0]?.text?.includes("search_error")) {
        await sleep(Math.max(delayMs * 4, 4000));
        try {
          result = await client.callTool({ name: call.name, arguments: call.arguments ?? {} });
        } catch {
          // Keep the original empty result if the retry itself fails.
        }
      }
      results.push(result);
    }
    process.stdout.write(JSON.stringify({ results }));
  } else {
    throw new Error(`Unknown action: ${request.action}`);
  }
} finally {
  await client.close();
}

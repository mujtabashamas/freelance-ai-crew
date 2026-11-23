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
  { name: "aiovix-upwork-proposal-client", version: "1.0.0" },
  { capabilities: {} },
);

function assertAllowed(call) {
  const { name, arguments: args = {} } = call;
  const action = args.action;

  if (name === "upwork__find_jobs" && action === "get") return;
  if (
    name === "upwork__list_freelancer_proposals" &&
    ["list", "invitations"].includes(action)
  ) return;
  if (name === "upwork__get_profile" && action === "list_highlights") return;
  if (name === "upwork__manage_proposals" && action === "create") return;
  if (
    name === "upwork__confirm_draft" &&
    action === "confirm" &&
    args.params?.type === "proposal" &&
    call.approval_phrase === "I CONFIRM"
  ) return;

  throw new Error(`Proposal tool/action not allowed: ${name} ${action ?? ""}`.trim());
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const TRANSIENT = /overflow|reset|upstream connect|timed out|timeout|ECONNRESET|503|502|-32001/i;

// Read calls and preview creation are safe to retry on transient Upwork errors. Submission
// (confirm_draft) is never retried automatically, so a proposal cannot be sent twice.
async function callTool(call) {
  const retryable = call.name !== "upwork__confirm_draft";
  for (let attempt = 1; ; attempt++) {
    try {
      return await client.callTool({ name: call.name, arguments: call.arguments ?? {} });
    } catch (error) {
      if (!retryable || attempt >= 3 || !TRANSIENT.test(String(error))) throw error;
      await sleep(2000 * attempt);
    }
  }
}

async function callSequentially(calls) {
  const results = [];
  for (const [index, call] of calls.entries()) {
    if (index > 0) await sleep(200);
    results.push(await callTool(call));
  }
  return results;
}

try {
  await client.connect(transport);
  const results = [];
  if (request.action === "batch") {
    for (const call of request.calls ?? []) {
      assertAllowed(call);
      results.push(await callTool(call));
    }
  } else if (request.action === "preflight") {
    const { job_id: jobId, org_uid: orgUid } = request;
    if (!jobId || !orgUid) throw new Error("preflight requires job_id and org_uid");
    const initialCalls = [
      {
        name: "upwork__find_jobs",
        arguments: { action: "get", org_uid: orgUid, params: { id: jobId } },
      },
      {
        name: "upwork__list_freelancer_proposals",
        arguments: {
          action: "invitations",
          org_uid: orgUid,
          params: { job_posting_id: jobId, status: "pending", limit: 10 },
        },
      },
      {
        name: "upwork__get_profile",
        arguments: { action: "list_highlights", org_uid: orgUid, params: {} },
      },
    ];
    initialCalls.forEach(assertAllowed);
    // The job record's `applied` flag already reports an existing proposal, so the five
    // proposal-history lists that used to follow here were redundant and slowed every preview.
    results.push(...await callSequentially(initialCalls));
  } else {
    throw new Error(`Unknown action: ${request.action}`);
  }
  process.stdout.write(JSON.stringify({ results }));
} finally {
  await client.close();
}

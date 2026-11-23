#!/usr/bin/env node

import { App } from "@slack/bolt";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { execFile } from "node:child_process";

const execFileAsync = promisify(execFile);
const appDir = path.dirname(fileURLToPath(import.meta.url));
const automationDir = path.resolve(appDir, "..");
const repoRoot = path.resolve(automationDir, "../..");
const proposalScript = path.join(automationDir, "proposal_submission.py");
const pendingPath = path.join(automationDir, "runtime/pending-proposal.json");
const reportsDir = path.join(automationDir, "runtime/reports");
const receiptsDir = path.join(automationDir, "runtime/proposal-receipts");
const account = process.env.USER || os.userInfo().username;

const services = {
  botToken: "com.aiovix.upwork-slack.bot-token",
  appToken: "com.aiovix.upwork-slack.app-token",
  channelId: "com.aiovix.upwork-slack.channel-id",
  approverId: "com.aiovix.upwork-slack.approver-user-id",
};

function keychain(service) {
  const envNames = {
    [services.botToken]: "SLACK_BOT_TOKEN",
    [services.appToken]: "SLACK_APP_TOKEN",
    [services.channelId]: "SLACK_CHANNEL_ID",
    [services.approverId]: "SLACK_APPROVER_USER_ID",
  };
  const envValue = process.env[envNames[service]];
  if (envValue) return envValue;
  if (process.platform !== "darwin") {
    throw new Error(`Missing ${envNames[service] || service} in the process environment.`);
  }
  return execFileSync("security", ["find-generic-password", "-a", account, "-s", service, "-w"], {
    encoding: "utf8",
  }).trim();
}

const botToken = keychain(services.botToken);
const appToken = keychain(services.appToken);
const configuredChannelId = keychain(services.channelId);
const configuredApproverId = keychain(services.approverId);

const app = new App({ token: botToken, appToken, socketMode: true });
const activeActions = new Set();

function readPending() {
  return JSON.parse(fs.readFileSync(pendingPath, "utf8"));
}

function writePending(payload) {
  const temporary = `${pendingPath}.${process.pid}.tmp`;
  fs.writeFileSync(temporary, `${JSON.stringify(payload, null, 2)}\n`, { mode: 0o600 });
  fs.renameSync(temporary, pendingPath);
}

function findKey(value, key) {
  if (Array.isArray(value)) {
    for (const item of value) {
      const found = findKey(item, key);
      if (found !== undefined) return found;
    }
  } else if (value && typeof value === "object") {
    if (Object.hasOwn(value, key)) return value[key];
    for (const item of Object.values(value)) {
      const found = findKey(item, key);
      if (found !== undefined) return found;
    }
  }
  return undefined;
}

function trackedMonthlyConnects() {
  if (!fs.existsSync(receiptsDir)) return 0;
  const month = new Date().toISOString().slice(0, 7);
  let total = 0;
  for (const name of fs.readdirSync(receiptsDir).filter((item) => item.endsWith(".json"))) {
    try {
      const receipt = JSON.parse(fs.readFileSync(path.join(receiptsDir, name), "utf8"));
      if (String(receipt.submitted_at || "").slice(0, 7) !== month) continue;
      total += Number(findKey(receipt.upwork_preview || {}, "connects_cost") || 0);
      total += Number(receipt.boost_connects || 0);
    } catch {
      // Ignore an unreadable historical receipt; never invent its spend.
    }
  }
  return total;
}

function slackEscape(value) {
  return String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
}

function chunks(value, maximum = 2800) {
  const source = String(value || "");
  const output = [];
  let remaining = source;
  while (remaining.length > maximum) {
    let splitAt = remaining.lastIndexOf("\n", maximum);
    if (splitAt < maximum / 2) splitAt = maximum;
    output.push(remaining.slice(0, splitAt));
    remaining = remaining.slice(splitAt).replace(/^\n+/, "");
  }
  if (remaining) output.push(remaining);
  return output;
}

function assertAuthorized(userId, channelId) {
  if (userId !== configuredApproverId) throw new Error("This Slack user is not authorized to approve proposals.");
  if (channelId !== configuredChannelId) throw new Error("Proposal actions are restricted to the configured Slack channel.");
}

function bindSlackApproval(pending, userId, channelId) {
  const token = crypto.randomBytes(24).toString("hex");
  pending.slack_approval = {
    token,
    user_id: userId,
    channel_id: channelId,
    preview_id: String(pending.preview_id),
    created_at: new Date().toISOString(),
  };
  writePending(pending);
  return token;
}

async function runProposal(args, timeout = 300000) {
  const { stdout, stderr } = await execFileAsync("python3", [proposalScript, ...args], {
    cwd: repoRoot,
    timeout,
    maxBuffer: 2 * 1024 * 1024,
  });
  return `${stdout}${stderr}`.trim();
}

async function runProposalWithProgress(args, client, channel, user) {
  let finished = false;
  const startedAt = Date.now();
  const updates = [
    [45000, "Still waiting for Upwork's live job, invitation, and proposal checks. Nothing has been submitted."],
    [120000, "Upwork's MCP is responding slowly. The preview is still processing and will stop automatically at five minutes."],
  ];
  const timers = updates.map(([delay, text]) => setTimeout(() => {
    if (finished) return;
    ephemeral(client, channel, user, text).catch((error) => {
      process.stderr.write(`${new Date().toISOString()} Slack progress update failed: ${error.message}\n`);
    });
  }, delay));
  try {
    return await runProposal(args);
  } finally {
    finished = true;
    timers.forEach(clearTimeout);
    const seconds = Math.max(1, Math.round((Date.now() - startedAt) / 1000));
    process.stdout.write(`Proposal preparation finished in ${seconds}s.\n`);
  }
}

async function withActionLock(key, task) {
  if (activeActions.has(key)) throw new Error("This proposal action is already running.");
  activeActions.add(key);
  try {
    return await task();
  } finally {
    activeActions.delete(key);
  }
}

function approvalValue(pending, token) {
  return JSON.stringify({ preview_id: String(pending.preview_id), token });
}

function previewBlocks(pending, token) {
  const preview = pending.upwork_preview;
  const connectsCost = findKey(preview, "connects_cost");
  const connectsBalance = findKey(preview, "connects_balance");
  const tracked = trackedMonthlyConnects();
  const proposedMax = connectsCost == null ? null : Number(connectsCost) + Number(pending.boost_connects || 0);
  const unmet = findKey(preview, "unmet_preferred_qualifications");
  const boost = findKey(preview, "boost");
  const hasUnmet = Array.isArray(unmet)
    ? unmet.length > 0
    : Boolean(unmet && (typeof unmet !== "object" || Object.keys(unmet).length > 0));
  const value = approvalValue(pending, token);
  const blocks = [
    {
      type: "header",
      text: { type: "plain_text", text: "Upwork proposal preview", emoji: false },
    },
    {
      type: "section",
      text: {
        type: "mrkdwn",
        text: `*<${pending.job_url}|${slackEscape(pending.job_title)}>*\n*Bid:* $${Number(pending.amount).toFixed(2)} | *Application:* ${connectsCost ?? "unknown"} Connects | *Balance:* ${connectsBalance ?? "unknown"} Connects\n*Boost bid:* ${pending.boost_connects ?? "none"} | *This proposal, max:* ${proposedMax ?? "unknown"} Connects\n*Locally tracked this month:* ${tracked} Connects | *After approval, max:* ${proposedMax == null ? "unknown" : tracked + proposedMax} Connects\n_Tracked submissions only; excludes manual spending, badges and profile boosts. Boost is a maximum bid, not settled spend._\n*Attachments:* ${pending.attachments.length} | *Highlights:* ${pending.certificate_ids.length + pending.portfolio_project_ids.length}${pending.highlight_names?.length ? `\n${pending.highlight_names.map((name) => `• ${slackEscape(name)}`).join("\n")}` : ""}`,
      },
    },
  ];

  for (const [index, part] of chunks(pending.cover_letter).entries()) {
    blocks.push({
      type: "section",
      text: { type: "mrkdwn", text: `${index === 0 ? "*Cover letter*\n" : ""}${slackEscape(part)}` },
    });
  }
  if (pending.answers.length) {
    const answers = pending.answers.map((item, index) => (
      `*${index + 1}. ${slackEscape(item.question)}*\n${slackEscape(item.answer)}`
    )).join("\n\n");
    for (const [index, part] of chunks(answers).entries()) {
      blocks.push({
        type: "section",
        text: { type: "mrkdwn", text: `${index === 0 ? "*Screening answers*\n" : ""}${part}` },
      });
    }
  }
  if (hasUnmet) {
    blocks.push({
      type: "context",
      elements: [{
        type: "mrkdwn",
        text: `Preferred qualification gaps: ${slackEscape(JSON.stringify(unmet))}`.slice(0, 2900),
      }],
    });
  }

  const elements = [{
    type: "button",
    action_id: "proposal_amount_open",
    text: { type: "plain_text", text: "Edit bid", emoji: false },
    value,
  }];
  if (boost && boost.available !== false) {
    elements.push({
      type: "button",
      action_id: "proposal_boost_open",
      text: { type: "plain_text", text: "Set boost", emoji: false },
      value,
    });
  }
  elements.push(
    {
      type: "button",
      action_id: "proposal_discard",
      text: { type: "plain_text", text: "Discard", emoji: false },
      value,
      confirm: {
        title: { type: "plain_text", text: "Discard preview?", emoji: false },
        text: { type: "mrkdwn", text: "This removes the local preview. Nothing will be submitted." },
        confirm: { type: "plain_text", text: "Discard", emoji: false },
        deny: { type: "plain_text", text: "Cancel", emoji: false },
      },
    },
    {
      type: "button",
      action_id: "proposal_submit",
      style: "primary",
      text: { type: "plain_text", text: "Approve and submit", emoji: false },
      value,
      confirm: {
        title: { type: "plain_text", text: "Submit this proposal?", emoji: false },
        text: {
          type: "mrkdwn",
          text: `Submit this exact preview for *$${Number(pending.amount).toFixed(2)}* and spend *${connectsCost ?? "unknown"} Connects*${pending.boost_connects ? ` plus a ${pending.boost_connects}-Connect boost bid` : ""}?`,
        },
        confirm: { type: "plain_text", text: "Submit", emoji: false },
        deny: { type: "plain_text", text: "Cancel", emoji: false },
      },
    },
  );
  blocks.push({ type: "actions", block_id: "proposal_preview_actions", elements });
  return blocks.slice(0, 50);
}

function findReviewJob(jobId) {
  const reports = fs.readdirSync(reportsDir).filter((name) => name.endsWith(".json")).sort().reverse();
  for (const name of reports) {
    const report = JSON.parse(fs.readFileSync(path.join(reportsDir, name), "utf8"));
    const job = (report.review_jobs || []).find((item) => String(item.job_id) === String(jobId));
    if (job) return job;
  }
  throw new Error("This Review job is no longer in the saved sweep reports.");
}

function reviewPreviewView(job) {
  const blocks = [
    {
      type: "section",
      text: { type: "mrkdwn", text: `*<${job.url}|${slackEscape(job.title)}>*\n*Score:* ${job.total_score}/50 | *Budget:* ${slackEscape(job.budget_summary)}\n*Proposals:* ${job.proposal_count ?? "unknown"} | *Invites:* ${job.invites ?? "unknown"}`.slice(0, 2900) },
    },
    {
      type: "section",
      text: { type: "mrkdwn", text: `*Relevant proof*\n${slackEscape(job.closest_proof)}`.slice(0, 2900) },
    },
    {
      type: "section",
      text: { type: "mrkdwn", text: `*Resolve before applying*\n${slackEscape(job.review_reason)}`.slice(0, 2900) },
    },
  ];
  if (job.proposal_draft) {
    blocks.push({ type: "divider" });
    for (const [index, part] of chunks(job.proposal_draft).entries()) {
      blocks.push({
        type: "section",
        text: { type: "mrkdwn", text: `${index === 0 ? "*Provisional cover letter*\n" : ""}${slackEscape(part)}`.slice(0, 2900) },
      });
    }
  }
  blocks.push({
    type: "context",
    elements: [{ type: "mrkdwn", text: "Read-only review. This is not an Upwork proposal preview and cannot submit an application." }],
  });
  return {
    type: "modal",
    title: { type: "plain_text", text: "Opportunity preview", emoji: false },
    close: { type: "plain_text", text: "Close", emoji: false },
    blocks: blocks.slice(0, 50),
  };
}

async function ephemeral(client, channel, user, text) {
  await client.chat.postEphemeral({ channel, user, text });
}

function actionContext(body) {
  return { channel: body.channel?.id, user: body.user?.id, messageTs: body.message?.ts };
}

function parseActionValue(body) {
  return JSON.parse(body.actions?.[0]?.value || "{}");
}

function assertCurrentApproval(pending, body, value) {
  const { channel, user } = actionContext(body);
  assertAuthorized(user, channel);
  const approval = pending.slack_approval || {};
  if (
    String(pending.preview_id) !== String(value.preview_id) ||
    approval.preview_id !== String(value.preview_id) ||
    approval.token !== value.token ||
    approval.user_id !== user ||
    approval.channel_id !== channel
  ) {
    throw new Error("This Slack button is stale or does not match the current proposal preview.");
  }
}

app.action("review_open", async ({ ack, body, client }) => {
  await ack();
  const { channel, user } = actionContext(body);
  try {
    assertAuthorized(user, channel);
    const jobId = String(body.actions?.[0]?.value || "");
    const job = findReviewJob(jobId);
    await client.views.open({ trigger_id: body.trigger_id, view: reviewPreviewView(job) });
  } catch (error) {
    await ephemeral(client, channel, user, `Review preview unavailable: ${error.message}`);
  }
});

app.action("proposal_prepare", async ({ ack, body, client }) => {
  await ack();
  const { channel, user } = actionContext(body);
  try {
    assertAuthorized(user, channel);
    const jobId = String(body.actions?.[0]?.value || "");
    await ephemeral(client, channel, user, `Preparing the Upwork preview for job ${jobId}. No proposal is being submitted.`);
    await withActionLock("prepare", async () => {
      await runProposalWithProgress(
        ["prepare", jobId, "--no-attachments", "--auto-highlights"],
        client,
        channel,
        user,
      );
      const pending = readPending();
      const token = bindSlackApproval(pending, user, channel);
      await client.chat.postMessage({
        channel,
        thread_ts: body.message?.ts,
        text: `Upwork proposal preview for ${pending.job_title}`,
        blocks: previewBlocks(pending, token),
        unfurl_links: false,
      });
      await ephemeral(client, channel, user, `Preview ready for ${pending.job_title}. Review the full message before approving.`);
    });
  } catch (error) {
    await ephemeral(client, channel, user, `Preview stopped: ${error.message}`);
  }
});

app.action("proposal_amount_open", async ({ ack, body, client }) => {
  await ack();
  const { channel, user, messageTs } = actionContext(body);
  try {
    const pending = readPending();
    const value = parseActionValue(body);
    assertCurrentApproval(pending, body, value);
    await client.views.open({
      trigger_id: body.trigger_id,
      view: {
        type: "modal",
        callback_id: "proposal_amount_submit",
        private_metadata: JSON.stringify({ channel, user, message_ts: messageTs, ...value }),
        title: { type: "plain_text", text: "Edit proposal bid", emoji: false },
        submit: { type: "plain_text", text: "Update preview", emoji: false },
        close: { type: "plain_text", text: "Cancel", emoji: false },
        blocks: [{
          type: "input",
          block_id: "amount_input",
          label: { type: "plain_text", text: "Hourly rate or fixed-price total in USD", emoji: false },
          element: {
            type: "plain_text_input",
            action_id: "amount",
            initial_value: String(pending.amount),
          },
          hint: { type: "plain_text", text: "You may match, but not exceed, the posted ceiling. This creates a fresh preview and requires fresh approval." },
        }],
      },
    });
  } catch (error) {
    await ephemeral(client, channel, user, `Bid edit stopped: ${error.message}`);
  }
});

app.view("proposal_amount_submit", async ({ ack, body, view, client }) => {
  const metadata = JSON.parse(view.private_metadata || "{}");
  const raw = view.state.values.amount_input?.amount?.value || "";
  const amount = Number(raw);
  if (!Number.isFinite(amount) || amount <= 0 || !/^\d+(?:\.\d{1,2})?$/.test(raw)) {
    await ack({ response_action: "errors", errors: { amount_input: "Enter a positive USD amount with at most two decimals." } });
    return;
  }
  let pending;
  try {
    pending = readPending();
    const syntheticBody = {
      channel: { id: metadata.channel },
      user: { id: body.user.id },
      actions: [{ value: JSON.stringify(metadata) }],
    };
    assertCurrentApproval(pending, syntheticBody, metadata);
  } catch (error) {
    await ack({ response_action: "errors", errors: { amount_input: error.message.slice(0, 150) } });
    return;
  }
  await ack();
  try {
    await withActionLock(`amount:${pending.preview_id}`, async () => {
      await runProposal(["set-amount", String(amount)]);
      const updated = readPending();
      const token = bindSlackApproval(updated, body.user.id, metadata.channel);
      await client.chat.update({
        channel: metadata.channel,
        ts: metadata.message_ts,
        text: `Updated Upwork proposal preview for ${updated.job_title}`,
        blocks: previewBlocks(updated, token),
      });
    });
  } catch (error) {
    await ephemeral(client, metadata.channel, body.user.id, `Bid update stopped: ${error.message}`);
  }
});

app.action("proposal_boost_open", async ({ ack, body, client }) => {
  await ack();
  const { channel, user, messageTs } = actionContext(body);
  try {
    const pending = readPending();
    const value = parseActionValue(body);
    assertCurrentApproval(pending, body, value);
    const boost = findKey(pending.upwork_preview, "boost") || {};
    await client.views.open({
      trigger_id: body.trigger_id,
      view: {
        type: "modal",
        callback_id: "proposal_boost_submit",
        private_metadata: JSON.stringify({ channel, user, message_ts: messageTs, ...value }),
        title: { type: "plain_text", text: "Set proposal boost", emoji: false },
        submit: { type: "plain_text", text: "Update preview", emoji: false },
        close: { type: "plain_text", text: "Cancel", emoji: false },
        blocks: [
          {
            type: "section",
            text: {
              type: "mrkdwn",
              text: `Recommended: *${boost.recommended_connects ?? "not returned"}* Connects\nMaximum: *${boost.max_boost_connects ?? "not returned"}* Connects\nCurrent top bids: ${slackEscape(JSON.stringify(boost.current_top_bids ?? "unknown"))}`,
            },
          },
          {
            type: "input",
            block_id: "boost_input",
            label: { type: "plain_text", text: "Boost bid in Connects", emoji: false },
            element: {
              type: "plain_text_input",
              action_id: "boost_connects",
              initial_value: String(boost.recommended_connects || 1),
            },
          },
        ],
      },
    });
  } catch (error) {
    await ephemeral(client, channel, user, `Boost stopped: ${error.message}`);
  }
});

app.view("proposal_boost_submit", async ({ ack, body, view, client }) => {
  const metadata = JSON.parse(view.private_metadata || "{}");
  const raw = view.state.values.boost_input?.boost_connects?.value || "";
  const connects = Number(raw);
  if (!Number.isInteger(connects) || connects < 1) {
    await ack({ response_action: "errors", errors: { boost_input: "Enter a whole number of Connects greater than zero." } });
    return;
  }
  let pending;
  try {
    pending = readPending();
    const syntheticBody = {
      channel: { id: metadata.channel },
      user: { id: body.user.id },
      actions: [{ value: JSON.stringify(metadata) }],
    };
    assertCurrentApproval(pending, syntheticBody, metadata);
    const boost = findKey(pending.upwork_preview, "boost") || {};
    if (boost.available === false) throw new Error(boost.reason || "Boosting is unavailable.");
    if (boost.max_boost_connects && connects > Number(boost.max_boost_connects)) {
      await ack({ response_action: "errors", errors: { boost_input: `Maximum allowed is ${boost.max_boost_connects} Connects.` } });
      return;
    }
  } catch (error) {
    await ack({ response_action: "errors", errors: { boost_input: error.message.slice(0, 150) } });
    return;
  }
  await ack();
  try {
    await withActionLock(`boost:${pending.preview_id}`, async () => {
      await runProposal(["set-boost", String(connects)]);
      const updated = readPending();
      const token = bindSlackApproval(updated, body.user.id, metadata.channel);
      await client.chat.update({
        channel: metadata.channel,
        ts: metadata.message_ts,
        text: `Updated Upwork proposal preview for ${updated.job_title}`,
        blocks: previewBlocks(updated, token),
      });
    });
  } catch (error) {
    await ephemeral(client, metadata.channel, body.user.id, `Boost update stopped: ${error.message}`);
  }
});

app.action("proposal_discard", async ({ ack, body, client }) => {
  await ack();
  const { channel, user, messageTs } = actionContext(body);
  try {
    const pending = readPending();
    assertCurrentApproval(pending, body, parseActionValue(body));
    await withActionLock(`discard:${pending.preview_id}`, () => runProposal(["discard"]));
    await client.chat.update({
      channel,
      ts: messageTs,
      text: `Discarded proposal preview for ${pending.job_title}. Nothing was submitted.`,
      blocks: [{
        type: "section",
        text: { type: "mrkdwn", text: `*Discarded:* ${slackEscape(pending.job_title)}\nNothing was submitted.` },
      }],
    });
  } catch (error) {
    await ephemeral(client, channel, user, `Discard stopped: ${error.message}`);
  }
});

app.action("proposal_submit", async ({ ack, body, client }) => {
  await ack();
  const { channel, user, messageTs } = actionContext(body);
  let submitted = false;
  try {
    const pending = readPending();
    const value = parseActionValue(body);
    assertCurrentApproval(pending, body, value);
    await ephemeral(client, channel, user, `Submitting the approved preview for ${pending.job_title}.`);
    await withActionLock(`submit:${pending.preview_id}`, () => runProposal([
      "confirm-slack",
      "--token", value.token,
      "--user-id", user,
      "--channel-id", channel,
      "--preview-id", value.preview_id,
    ], 360000));
    submitted = true;
    await client.chat.update({
      channel,
      ts: messageTs,
      text: `Submitted Upwork proposal for ${pending.job_title}.`,
      blocks: [{
        type: "section",
        text: { type: "mrkdwn", text: `*Submitted:* <${pending.job_url}|${slackEscape(pending.job_title)}>\nBid: $${Number(pending.amount).toFixed(2)} | Boost: ${pending.boost_connects ?? "none"}` },
      }],
    });
    await ephemeral(client, channel, user, `Submitted the approved proposal for ${pending.job_title}. Upwork confirmed the submission.`);
  } catch (error) {
    const message = submitted
      ? `The proposal was submitted, but Slack could not update the confirmation: ${error.message}`
      : `Submission stopped: ${error.message}`;
    await ephemeral(client, channel, user, message);
  }
});

app.error(async (error) => {
  process.stderr.write(`${new Date().toISOString()} Slack approval error: ${error.stack || error.message}\n`);
});

if (process.argv[2] === "post-pending") {
  const pending = readPending();
  const token = bindSlackApproval(pending, configuredApproverId, configuredChannelId);
  await app.client.chat.postMessage({
    channel: configuredChannelId,
    text: `Upwork proposal preview for ${pending.job_title}`,
    blocks: previewBlocks(pending, token),
    unfurl_links: false,
  });
  process.stdout.write(`Posted pending proposal preview for job ${pending.job_id}.\n`);
} else {
  await app.start();
  process.stdout.write(`Upwork Slack approval app connected for channel ${configuredChannelId}.\n`);
}

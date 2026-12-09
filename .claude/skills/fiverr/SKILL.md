---
name: fiverr
description: Manage the seller's own Fiverr profile, gigs, gallery images, portfolio and certifications through Claude in Chrome, from the private Fiverr workspace. Use for any Fiverr seller-side task.
---

# Fiverr seller work

Everything personal lives in `workspaces/fiverr/` (git ignored). Read first:

1. `workspaces/fiverr/AGENTS.md`
2. `workspaces/fiverr/config.json`
3. `workspaces/fiverr/profile/proof.md` and `profile/profile-facts.md`

Then follow `automations/fiverr/README.md` for the gallery, portfolio and certification procedures.

## Rules

- Load the Chrome tools in one ToolSearch call, start with `tabs_context_mcp`, and work in a new tab.
- Ask for the owner's approval in chat before any save, publish, delete or sent message. A request to prepare something is not approval to publish it.
- Only cite proof from `profile/proof.md`. Never name a client marked not public.
- Do the work in small batches and verify each step with a screenshot or the list count before repeating it.
- The Fiverr MCP is buyer side only; do not use it for the seller's own gigs.
- Log meaningful changes in `workspaces/fiverr/agent-updates/`.

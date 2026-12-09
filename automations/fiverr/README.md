# Fiverr

Fiverr has no seller API, so seller-side work (gigs, gallery, portfolio, certifications) is done in
the seller's own signed-in Chrome through Claude in Chrome, one step at a time, with the owner
approving every save or publish. Nothing here runs on a schedule and nothing submits on its own.

The Fiverr MCP server (`https://mcp.fiverr.com/mcp`) is buyer side only: it finds and vets
freelancers. It cannot manage your own gigs.

Your data lives in `workspaces/fiverr/` (git ignored). Create it with
`python3 scripts/init_workspace.py --platform fiverr --name "Your Name" --country "Your Country"`.

## Gig gallery

- Up to 3 images, recommended 1280x769. The gig card crops and zooms the cover and puts a heart
  icon top right, so keep content inside an 8 percent margin and keep that corner clear.
- Dragging does not reorder. To change the cover, delete the first image, upload the new cover,
  then delete and re-upload the others so the order is cover, then the rest.
- The last remaining image cannot be deleted: upload the new one first.
- Upload one file at a time and wait for it to finish. Several at once can reverse the order.
- Hover an image to get the trash icon, then confirm the Delete dialog. Press Save when done.

## Portfolio (`/users/<username>/portfolio/new`)

- Upload the attachments first and wait for them to finish before touching any other field;
  touching the form mid-upload stalls the uploads. 1600 px JPGs upload reliably. After a stall,
  reload the form.
- Step 2 links the project to a catalog category and optionally a gig.
- Check the project count on the list after each publish before retrying, to avoid duplicates.
- Delete: hover the project, click the trash, confirm Delete project.

## Certifications and profile

- Profile settings, then Certifications, Add new: certificate name, awarded by, year, Add.
- Work experience entries may show a review status; do not re-submit rejected ones unchanged.

## Rules that do not bend

No auto-publish, no bulk automation, no fake reviews or orders, no off-platform contact. The owner
approves every save, publish, delete and message.

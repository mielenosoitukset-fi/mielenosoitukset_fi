# Support email attachments

The existing single IMAP poller uses a bounded BODY.PEEK fetch and marks
mail seen after processing. An oversized message (over 25 MiB on the wire)
becomes a header-only ticket with a warning. A message may carry 12 files,
8 MiB each and 16 MiB of decoded files in total. Additional files get a
limit marker. The importer accepts static PNG, JPEG, WebP and GIF images
(up to 16 megapixels), PDFs with a renderable first page and UTF-8 text.
Extensions must match the MIME type. Unsupported, malformed or oversized
parts leave a visible entry. No malware scan is implied.

PDFium renders page one to a bounded PNG in a short-lived Linux process.
The browser receives only the image for preview. Keep the pinned wheel
current. Failures to render, including encrypted files, reject the PDF.
Treat downloads as untrusted. There is no public upload URL.

## Persistence and rollout

Approve the additive schema before merging. MongoDB stores originals
and PDF previews in private `ticket_files` documents below its 16 MiB limit.
The existing public image uploader is unsuitable for private correspondence.
The default unique _id uses the raw message digest and part ordinal.
A retry after an interrupted case write reuses these documents. A failed
write that is never retried can leave an unlinked file. Include this
collection in case backup, retention and privacy handling. Check surviving
references before removing files in any future erasure job.

Metadata lives in `suggestion.attachments` and each incoming
`suggestion.messages[].attachments`. Admin requests require VIEW_CASE
in scope, and [MCP reads](admin_mcp.md) require case read access.
After the normal merge queue and verified deployment, check the exact SHA,
health checks, MIME fixtures and a permitted case through both clients.
Rollback uses the prior release. Its case model preserves the additional
fields and ignores the new collection. Leave stored data intact.

## Mailbox recovery

Run from the configured application environment with a single case number.
The default is read-only. Substitute the actual number for NUMBER.

```sh
python -m mielenosoitukset_fi.scripts.recover_ticket_files NUMBER
```

The command selects the configured IMAP folder read-only over TLS, searches
by Message-ID and fetches by UID without changing flags. It checks the ID,
sender, subject and body. Missing, moved, changed or ambiguous mail stays
unknown. This includes some older messages where the previous parser mixed
text attachments into the body. The command reports counts only. No ticket
creation, notification, reply or re-opening occurs.

Before using `--apply`, obtain specific data approval, verify the nightly
backup and export only the affected case and associated file records under
the repository backup policy. Apply only after checking the dry run.
Conditional updates skip previously checked messages and outgoing replies.
Repeat the dry run to confirm the updated messages are skipped. Verify the
admin and MCP downloads against the originals. To reverse a recovery, use
the scoped export to restore only the added fields after checking for
intervening edits. Retain backups and protect any unlinked bytes.

## Checking one message in the admin view

On an unchecked message, choose **Hae liitteet sähköpostista**. The browser
requests that message only. The server checks the current case permissions,
selects the support mailbox read-only over TLS and applies the same unique
match rules as the recovery command. Incoming replies are numbered in display
order, starting at one. Zero is the original message. The server resolves
the search headers from the case, never from a supplied mailbox query.

The lookup returns validated files and first-page previews for this page only.
It does not update the case or the file collection. A reload requires another
lookup. Normal admin access logging and request limits still apply. If the
message cannot be verified or the mailbox times out, the control allows a
retry. A verified email with no attachments has a separate empty state.
Revert the change to remove the action without any data migration.

---
name: siteworthy-feedback
description: Draft or review private feedback about a Siteworthy bug, feature idea or security issue. Keep sending separate from drafting.
---

## Voice

Honor Siteworthy voice (terse, standard or detailed).
For every Siteworthy answer, use active voice and one instruction in each sentence
(ASD-STE100, about 80%). Announce the first read. Lead with the answer.
Aim for 100–150 words in routine replies. Exclude commands, verbatim reports
and required notices. Expand as needed. Voice changes how a fact is said,
never whether it is said.

## Choose the path

An outage needs help first. For ordinary Club help, offer
`siteworthy support-bundle` for local review. Share only a necessary
reviewed excerpt in members' Discord if they choose. Never post for them.
Use private feedback for security concerns or possible customer data.
Warn them not to post in Discord or GitHub.

## Draft locally

1. Choose `bug`, `idea` or `security`. Ask only if unclear. Remove names,
   addresses, customer data and secrets before any tool call. Never
   repeat pasted credentials. Explain the omission and advise replacement.
2. Use `feedback_draft` if offered, even when the reader cannot connect.
   Pass `kind`, cleaned `text`, any safe Siteworthy `error` and up to five
   short `steps` for a bug. To remove facts use `omit` with `plugin`,
   `client`, `system` or `connection`. Without a tool, offer a local text
   draft to copy. No delivery claim.
3. Check redaction. Show the complete safe report verbatim in a code
   block. Name attachments. If private data remains, redraft first.
   A draft neither sends nor files an issue.

## Send once, only after review

- If the **Send feedback** panel appears, have the person review, edit
  and press **Send** there. Never also call `feedback_send` from chat.
- In chat, ask “Send this? You can change any line.” For edits redraft,
  display it again and require a new yes. Only on explicit approval of
  the latest displayed version call `feedback_send` once with its unchanged
  `id`. Include `reply_to` only if they volunteer a reply email.
- If sending is disabled or missing, explain that nothing was sent.
  Do not claim an outage. Offer the reviewed text to copy privately to
  Mason or the person who invited them. For unconfirmed delivery (`sent` null), keep
  a copy. Give
  the report ID and verify receipt before any retry. Never resend yourself.
  Report success only on a confirmed **Sent** response with its ID.

Do not promise a fix or date, ask for a rating, or repeat an offer
unless asked.

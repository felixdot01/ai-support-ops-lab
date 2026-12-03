---
id: file-upload-errors
title: Fixing file upload errors
category: troubleshooting
tags: [upload, file, pdf, error code, E101, E102, E103, E104, ocr, scanned]
sensitive: false
last_reviewed: 2026-12-01
---

# Fixing file upload errors

## Supported formats

PDF, Word (`.docx`), PowerPoint (`.pptx`), plain text (`.txt`), Markdown (`.md`) and CSV. Old Word files (`.doc`), images, audio and video are not supported.

## Size limits

| Plan | Maximum file size |
|---|---|
| Free | 10 MB |
| Starter | 25 MB |
| Pro | 100 MB |
| Business | 250 MB |

Files can have up to **500 pages** on every plan.

## Error codes

| Code | Message | What to do |
|---|---|---|
| E101 | File too large | Compress the file, split it, or upgrade your plan for a higher limit. |
| E102 | Unsupported format | Save the file as PDF or `.docx` and upload again. |
| E103 | File is encrypted | Remove the password from the PDF or document, then upload again. Password-protected files cannot be read. |
| E104 | Processing timed out | The file has more than 500 pages or is very complex. Split it into smaller files. |
| E105 | Upload interrupted | Check your connection and try again. Turn off VPNs or proxies that limit upload size. |

## Scanned PDFs show no text

Scanned documents are images of text. Hefstai reads them with text recognition (OCR) on the **Pro and Business** plans. On Free and Starter, scanned pages appear empty. Handwriting is not supported on any plan.

## Upload from Google Drive fails

Reconnect Google Drive in **Settings > Integrations** and make sure the file is not in a shared drive you lost access to. See [Integrations](10-integrations.md).

## Still failing?

Contact support with the error code, the file type and size, and the time of the upload. Do not send files that contain sensitive personal data through the chat.

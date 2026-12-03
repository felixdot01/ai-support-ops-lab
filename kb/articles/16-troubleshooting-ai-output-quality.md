---
id: troubleshooting-ai-output-quality
title: Improving AI output quality
category: troubleshooting
tags: [ai quality, wrong answer, hallucination, grounded mode, language, tone, length]
sensitive: false
last_reviewed: 2026-12-01
---

# Improving AI output quality

AI can make mistakes. Always review generated text before you send or publish it.

## The AI invents facts

AI models sometimes write things that sound right but are wrong (often called hallucinations).

1. Turn on **Grounded mode** in the AI box. In Grounded mode, Hefstai only answers from the files you attached and adds a citation to each claim. If the answer is not in the files, it says so.
2. Attach the source files you want it to use.
3. Ask for citations in your instruction, for example "Cite the page for each figure".

Grounded mode is available on Starter, Pro and Business.

## The answer is in the wrong language

The AI answers in the language of your instruction. To force a language, add it to the instruction ("Answer in Portuguese") or set a default in **Settings > Account > AI language**.

## The text is too long, too short or has the wrong tone

- Say the length you want: "in 3 bullet points", "under 150 words".
- Choose a tone preset (Formal, Friendly, Direct, Persuasive) in the AI box.
- Give an example of the style you like.
- Use **Brand voice** (Pro and Business) to save your company's style rules once and apply them to every generation.

## The summary misses important parts of a long file

Summaries of very long files are compressed. Ask about a specific section or page range instead ("Summarize pages 20 to 35"). Files over 500 pages are not supported (see [Fixing file upload errors](17-file-upload-errors.md)).

## Regenerate versus edit

Clicking **Regenerate** gives a new version and uses credits again. For small changes, select the text and use **Rewrite**, which costs 1 credit.

## Report a bad answer

Click the thumbs-down icon under a generation and describe the problem. Reports help us improve; they do not give credits back.

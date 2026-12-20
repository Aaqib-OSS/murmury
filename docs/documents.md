---
title: Documents and call material
description: The file formats Murmury reads, what each keeps, how answers cite them, and how to shape the answers.
---

# Documents and call material

The **call material** is everything an answer may come from: the documents you add to a call, what your
[sources](sources.md) return before it starts, and anything [another app](mcp-server.md) adds during it. Murmury reads
it on your computer, keeps it in memory for the call, and sends it to the AI service with each question. Answers
use nothing else.

## Supported formats

| Format | Extensions | What Murmury keeps |
|---|---|---|
| PDF | `.pdf` | The text of each page, with its page number |
| Excel | `.xlsx`, `.xlsm` | Each visible sheet, every cell as a reference like `B4=1,200`; formulas give the value Excel last computed; hidden sheets are skipped |
| CSV and TSV | `.csv`, `.tsv` | The same cell references as Excel; comma, semicolon or tab, detected |
| Word | `.docx` | Paragraphs and tables in document order |
| PowerPoint | `.pptx` | Each slide's text in order, with its speaker notes |
| OpenDocument text | `.odt` | Paragraphs, headings and tables in document order |
| Rich text | `.rtf` | The text |
| Web page | `.html`, `.htm` | The page title, then headings, paragraphs, lists and table rows in order; scripts, styles, icons (inline SVG), menus and the site's header and footer are left out |
| Markdown and text | `.md`, `.txt` | The text, with headings for citations |

A file Murmury cannot read is named on the setup screen with the reason. A file with no readable text, such as
a scanned PDF without a text layer, gets a warning.

> **Tip:** Excel answers use the value Excel saved in the file. If a sheet's numbers come from formulas, open
> and save it in Excel before the call, so the saved values are current.

## How answers cite the material

Every line of an answer ends with its source: the document and the page, section, slide, sheet or cell. Click a
source on a card and Murmury shows the passage: a PDF opens at the cited page, Markdown and text at the cited
section with the line highlighted, in a small viewer that screen sharing does not show. Other formats open in
their own app.

When the material does not answer a question, the card says so. Murmury does not fill the gap with general
knowledge.

## How much material fits

All the material goes to the model with every question, so it must fit in the model's context window. Cloud
models take hundreds of pages. Local servers often start with a short context: set a long context length in
Ollama or LM Studio, or long documents are cut. See [Local models](local-models.md#context-length).

Each [source](sources.md) adds at most 50 resources and 300,000 characters per server; Murmury warns about
anything it leaves out.

## Describe the call

The description ("a renewal call with a customer whose contract ends in March") tells the model who you are
talking to and why. It changes what the answers stress.

**Names to transcribe** are words the speech model should get right: people, products, companies, acronyms.
Press **Suggest** to take them from your documents, then edit the list.

## Answer style

Choose how the cards look. A live preview on the setup screen shows the shape of a card.

| Setting | Choices |
|---|---|
| Format | **Talking points**: short sentences to say. **Key facts**: a label and a figure per line. **Script**: the whole answer, to read as is. |
| Length | **Short**, **Standard** or **Detailed**: how many words the first line has and how many lines follow. |
| Tone | **Confident** (defends your plan), **Neutral** (states the facts evenly) or **Cautious** (says what is measured, estimated or forecast, and the main limit). |
| Language | The language of the question, or always English, Italian, German, French or Spanish. |
| Sources | Show or hide the source at the end of each line. |
| How to answer | Your own rules, in your words, such as "always give prices without VAT". They are followed unless they conflict with accuracy. |

## Prepare answers before the call

With Anthropic, Murmury can prepare answers to the questions it expects, from 5 to 40, before you start
listening. It takes about 30 seconds and costs about $0.5 for 20 questions. During the call, a prepared answer
shows at once and the live answer replaces it when it is complete.

## Saved calls

A saved call keeps its name, the location of each document (never a copy), the description, the names to
transcribe and the settings. Open it again and the documents are read again from where they are, so a
document you updated is current.

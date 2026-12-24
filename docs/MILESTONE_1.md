# Initial Milestone: Architecture, Scope, Data Sources, Task Plan

Project 03: AI Creative Content & Marketing Engine · 2026-12-24

## Scope

**Mandatory (from the brief):** a structured campaign brief with optional reference images used with permission; Arabic and
English captions, product descriptions, headlines, calls to action and a seven-day plan with platform-specific formatting;
a multi-stage pipeline (analysis, generation, brand and factual review, revision, approval) that returns editable JSON; an
image-generation or image-understanding model, with generated visuals identified; a dashboard with history, previews,
versions, regeneration, editing, approval and export; prompt templates, response schemas, error handling, asset metadata,
a review checklist, usage and cost tracking.

**Optional (chosen):** multi-variant ad creatives (A/B/C) and a brand knowledge base with reusable campaign templates.
**Not chosen:** short-video storyboards.

**Out of scope:** publishing or scheduling on social networks, real client data, paid services, user accounts beyond one
API key plus a reviewer name.

## Architecture

Next.js dashboard → server-side proxy (holds the API key) → FastAPI → persistent pipeline → SQLite and a local media folder.
External services: one OpenAI-compatible text/vision provider and one image endpoint. See [ARCHITECTURE.md](ARCHITECTURE.md).

## Data sources

| Data | Source | Licence / permission |
|---|---|---|
| Two brands, two briefs, four templates | written for this project | synthetic, fictional |
| Two reference images | drawn in code by `scripts/make_samples.py` | own work, synthetic |
| Generated visuals | image model, prompt without any brand name | labelled as AI-generated |
| Cairo font (text on ad creatives) | Google Fonts | SIL Open Font License, `backend/assets/fonts/OFL.txt` |

## Task plan and status

| # | Task | Acceptance check | Status |
|---|---|---|---|
| 1 | Data model, settings, LLM layer | a provider failure raises, never returns content | done |
| 2 | Brief, platform rules, prompts, checklist in code | tests for claims, numbers and brand rules in both languages | done |
| 3 | Pipeline with resume, review, revision | failure and resume tests for every stage | done |
| 4 | Images: upload, generation, creatives | EXIF removed, label and metadata present, Arabic shaped correctly | done |
| 5 | API and exports | full flow over HTTP in `test_api.py` | done |
| 6 | Dashboard | brief → review → approve → export in the browser | done |
| 7 | Two real campaigns, ten or more outputs reviewed | [EVALUATION.md](EVALUATION.md) | done |
| 8 | Demo recording and live review | [DEMO_SCRIPT.md](DEMO_SCRIPT.md) | trainee |

## Main risks and answers

| Risk | Answer |
|---|---|
| A model invents a claim, price or offer | facts are numbered; code checks numbers and claim words; a second model checks the meaning; a person approves |
| Weak Arabic | the Arabic writer was chosen by comparing two models on the same brief; readability checks; approved brand vocabulary |
| Free-tier limits stop a run | limits are read from the provider and respected; a stopped campaign resumes |
| An AI image is taken for a product photo | visible label, metadata, no brand or product name in the image prompt |

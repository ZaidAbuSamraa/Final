# Project 03: AI Creative Content & Marketing Engine

GRIDS Apps · AI & Automation Stack Engineering · Individual practical project

Turns a structured campaign brief into an **Arabic and English** campaign: captions per platform, product descriptions,
headlines, calls to action, a seven-day plan and images. The text is checked by rules and by a second model, corrected,
and then approved by a person. **Nothing is published by the system.**

![workflow](docs/workflow.svg)

Ad variants made by the system for the sample brand: an AI-generated, labelled background with the campaign's own reviewed
text, drawn in code.

![ad variants](docs/images/ad-variants.jpg)

## Run it

Needs Python 3.12+ and Node.js 20+. Commands are for PowerShell.

```powershell
Copy-Item .env.example .env      # set OPENAI_COMPAT_API_KEY (free key: console.groq.com) and APP_API_KEY (any long random text)
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m uvicorn app.main:app --port 8002
```

In a second terminal:

```powershell
cd frontend
Copy-Item .env.example .env.local   # BACKEND_API_KEY = the APP_API_KEY from above
npm ci
npm run dev                         # http://localhost:3002
```

Type your name in the top bar, open **New campaign**, choose a sample brief and generate. On Groq's free tier a campaign
takes several minutes, mostly waiting for per-minute limits. API documentation: <http://localhost:8002/docs>.

| Task | Command (in `backend`) |
|---|---|
| Tests | `.venv\Scripts\python -m pytest` |
| Run a sample campaign from the terminal | `.venv\Scripts\python -m scripts.run_sample olive-oil` |
| Show a failed model call | add `--simulate copy`, then press *Retry* in the dashboard |
| Rebuild the evaluation report | `.venv\Scripts\python -m eval.run_eval` |

## Requirement coverage (assignment brief, Project 03)

| Requirement | Where |
|---|---|
| Structured brief: brand, product, audience, objectives, tone, language, platform, constraints | `schemas.CampaignBrief`, `/new` |
| Optional reference images with permission | `POST /api/assets/reference`, `imaging/reference.py` (rights confirmation is stored) |
| Arabic and English captions, descriptions, headlines, CTAs, seven-day plan | `pipeline._copy`, `pipeline._plan` |
| Platform-specific formatting | `platforms.py`: Instagram, Facebook, X, LinkedIn, TikTok |
| Pipeline: analysis, generation, brand and factual review, revision, approval | `pipeline.py` |
| Editable structured JSON | `schemas.BODY_MODELS`, *Edit* on every item |
| Image-generation or image-understanding model | both: `pipeline._vision`, `imaging/generate.py` |
| Generated visuals identified; no unsupported claims | visible label and IPTC metadata; `checks.py` and cross-model review |
| History, previews, versions, regeneration, editing, approval, export | `/`, `/campaigns/[id]`, `exports.py` |
| Prompt templates, response schemas, model errors, asset metadata, review checklist | `prompts.py`, `schemas.py`, `llm/`, `models.Asset`, `schemas.CHECKLIST` |
| Model usage and estimated cost | `ModelCall`, `/metrics`, [docs/AI_USAGE.md](docs/AI_USAGE.md) |
| Licensed or synthetic assets, no automatic publishing | fictional brands, drawn images, Cairo font (OFL); there is no publish function |
| Two complete bilingual campaigns, ten or more outputs reviewed with a checklist | [docs/EVALUATION.md](docs/EVALUATION.md) |
| A revision and a failed model call | [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md), `tests/test_pipeline.py` |
| Optional: multi-variant creatives, brand knowledge base with campaign templates | `imaging/creative.py`, `/brands`, `data/templates.json` |
| Prompt injection, invalid input, failure tests | [docs/TESTING.md](docs/TESTING.md) |

## Documentation

[Architecture](docs/ARCHITECTURE.md) · [API](docs/API.md) · [Evaluation](docs/EVALUATION.md) · [Testing](docs/TESTING.md) ·
[AI usage and cost](docs/AI_USAGE.md) · [Demo script](docs/DEMO_SCRIPT.md) · [Initial milestone](docs/MILESTONE_1.md)

## Limits

- Automatic checks and the reviewer model miss things. The person who approves is responsible for the text.
- Arabic from free models needs a careful reading before use.
- The free image service is best effort and adds its own watermark; its images are scenes, not product photos.
- One process, SQLite and one shared API key: right for a demonstration, not for many users.

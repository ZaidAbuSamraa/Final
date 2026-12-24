# AI usage, prompts and cost

## Models

| Role | Model (default) | Provider | List price per 1M tokens (in / out) |
|---|---|---|---|
| Analysis, English copy, review of Arabic and of the plan | `openai/gpt-oss-120b` | Groq, free tier | $0.33 / $0.71 |
| Arabic copy, bilingual plan, review of English, reading images | `qwen/qwen3.8-27b` | Groq, free tier | $0.80 / $4.00 |
| Image generation | Pollinations default model | public endpoint, no key | $0 |

Prices were read from the provider's documentation on 24 December 2026. The project ran on the free tier, so **nothing was
paid**; costs are estimates at list price. A model without a known price is shown as "unknown", never as zero.

Models are changed in `.env` only. The Anthropic API and local Ollama models are supported by the same code but were not
run for this project.

## Prompts (`backend/app/prompts.py`)

| Prompt | Version | Purpose | Main rules |
|---|---|---|---|
| `extract_image_attributes` | v1 | describe a reference image | only what is visible; uncertain things are listed as uncertain |
| `analyse_brief` | v1 | key messages, angles, risks, two visual concepts | messages cite fact ids; missing information is reported |
| `write_copy` | v2 | headlines, description, CTAs, captions for one language | facts are the only source of claims; platform rules |
| `plan_week` | v4 | part of the seven-day plan | days, platforms and roles are given |
| `review_content` | v5 | scores 1 to 5 and findings | exact quote needed; no finding for what code already checks |
| `revise_items` | v2 | correct listed problems or follow an instruction | same structure, keep what works |

Each call stores the prompt name, version and a hash of its text, the model, latency, tokens, cost and result. The numbers in
the evaluation come from these records. The review of the second sample ran with `review_content` v4.

## Measured use: the two evaluated campaigns together

| Step | Model | Successful calls | Tokens in | Tokens out | Average latency | Estimated cost |
|---|---|---|---|---|---|---|
| Image reading | qwen | 2 | 3,455 | 371 | 1.6 s | $0.0042 |
| Analysis | gpt-oss | 2 | 2,468 | 1,408 | 1.8 s | $0.0018 |
| Arabic copy | qwen | 2 | 3,720 | 1,289 | 2.1 s | $0.0081 |
| English copy | gpt-oss | 2 | 3,740 | 2,351 | 2.4 s | $0.0029 |
| Seven-day plan | qwen | 4 | 7,273 | 2,976 | 2.3 s | $0.0177 |
| Review | both | 12 | 22,210 | 6,046 | 1.4 s | $0.0185 |
| Revision | both | 6 | 13,483 | 2,744 | 1.5 s | $0.0142 |
| Image generation | Pollinations | 2 | | | 4.3 s | $0 |
| **Total** | | **32** | **56,349** | **17,185** | | **$0.0676** |

About **$0.03 to $0.04 for one bilingual campaign**. One call that was cut at the output limit is not in the table: the provider
returned no usable answer and the adapter does not record its tokens, so the real use is slightly higher.

## How the cost is kept low

- Rules in code run before and after the model, so a second opinion is asked only for meaning and language.
- Only blocked items are rewritten, at most twice, and only they are reviewed again.
- Finished stages are saved: a retry does not repeat them.
- Output limits are set per request, according to the number of items.

## What is sent to the providers

- Text models: the brief, the brand rules and the generated text. Reference images only after the rights confirmation.
- Image model: the description of the scene. The brand and product names are removed from it.
- The API key, reviewer names and file names are not sent.

## Use of an AI coding assistant

The code, tests and documentation were written with an AI coding assistant (Claude Code) and directed by the trainee. The assistant
also did the first checklist reading in [EVALUATION.md](EVALUATION.md). The assignment requires the trainee to understand,
verify and be able to change every part; good places to start are `pipeline.py`, `checks.py` and `prompts.py`.

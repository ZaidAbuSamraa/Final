# API

Base URL `http://localhost:8002`. Interactive documentation: `/docs` (OpenAPI at `/openapi.json`).

Every `/api/*` route except `/api/health` needs the header `X-API-Key` when `APP_API_KEY` is set. Errors are JSON:
`{"detail": "..."}`. Routes that call a model are limited per client (`RATE_LIMIT_PER_MINUTE`).

| Status | Meaning |
|---|---|
| 202 | accepted; the work continues in the background, poll the campaign |
| 401 | missing or wrong API key |
| 404 / 422 | unknown id / invalid input (field-level messages) |
| 409 | not allowed in the current state, for example approving an item without the full checklist |
| 429 | too many model requests |
| 502 | the model provider failed; nothing was changed |

## Campaigns

| Method and path | Body or query | Result |
|---|---|---|
| `POST /api/campaigns` | `{brief, reviewer, reference_asset_ids[], simulate_failure?}` | 202, summary; the pipeline starts |
| `GET /api/campaigns` | `status, brand_id, q, limit, offset` | `{total, items[]}` |
| `GET /api/campaigns/{id}` | | brief, analysis, items with all versions, assets, events, model calls, audit, usage |
| `POST /api/campaigns/{id}/retry` | `{reviewer}` | 202, continues from the failed stage |
| `POST /api/campaigns/{id}/approve` | `{reviewer}` | needs a decision on every item |
| `GET /api/campaigns/{id}/export` | `format=zip\|json\|md\|csv`, `scope=approved\|all` | file; `all` is marked DRAFT |
| `POST /api/campaigns/{id}/visuals` | `{reviewer, platform, concept_index, prompt?}` | 202, an asset in state `generating` |
| `POST /api/campaigns/{id}/creatives` | `{reviewer, language, platform, background_asset_id?}` | three composed variants |

`simulate_failure` (`vision, analysis, copy, plan, review, visual`) works only outside production.

### Brief

```json
{
  "title": "New harvest at your table", "brand_id": "br-zaytoun",
  "product_name": "Zaytoun Valley Extra Virgin Olive Oil", "product_name_ar": "زيت زيتون بكر ممتاز من وادي الزيتون",
  "product_type": "product", "description": "Extra virgin olive oil from this season's harvest…",
  "facts": ["Cold-pressed within 24 hours of picking", "Price: 14 USD per bottle"],
  "offer": "Free delivery on orders of 3 bottles or more until 31 January 2027",
  "audience": "Families who cook at home every day", "objectives": ["launch", "sales"], "tone": "warm",
  "language": "both", "platforms": ["instagram", "facebook"],
  "constraints": ["No health claims of any kind"], "must_include": ["new harvest", "الموسم الجديد"], "link": null
}
```

## Content items

| Method and path | Body | Effect |
|---|---|---|
| `POST /api/items/{id}/edit` | `{reviewer, body}` | new version, checked by the rules, approval removed |
| `POST /api/items/{id}/regenerate` | `{reviewer, instruction?}` | the writer model rewrites, the other model reviews |
| `POST /api/items/{id}/restore` | `{reviewer, version}` | the old text becomes a new version |
| `POST /api/items/{id}/approve` | `{reviewer, checklist{accuracy, relevance, brand_tone, format}, override_note?}` | all four must be true; blocking issues need a note |
| `POST /api/items/{id}/reject` | `{reviewer, note}` | left out of the approved export |

`body` depends on the item kind: `headlines` and `ctas` `{variants[]}`, `description` `{short, long, fact_ids[]}`,
`caption` `{hook, body, cta, hashtags[], fact_ids[]}`, `plan_day` `{day, platform, format, slot, goal, visual_idea, fact_ids[], ar, en}`.

## Images, brands, information

| Method and path | Notes |
|---|---|
| `POST /api/assets/reference` | multipart: `file, rights (own\|licensed\|synthetic), rights_confirmed=true, reviewer, rights_note` |
| `POST /api/assets/sample/{olive-oil\|clinic-app}` | uses a bundled synthetic image |
| `GET /api/assets/{id}/file` | the JPEG |
| `POST /api/assets/{id}/review` | `{reviewer, decision: approved\|rejected}` |
| `POST /api/assets/{id}/retry` | failed generated image only |
| `GET, POST /api/brands`, `PATCH /api/brands/{id}` | brand knowledge base |
| `GET /api/meta, /api/templates, /api/samples, /api/metrics` | models, prompt versions, platform rules, checklist, usage |

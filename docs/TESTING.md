# Testing

```
cd backend
python -m pytest
```

Result on 24 December 2026: **138 passed** (Python 3.14, Windows 11). Tests use scripted models, a temporary database and a
fake image server. They need no key and no network; any unexpected request fails the test.

| Area | Examples | File |
|---|---|---|
| Pipeline | full bilingual run; failure and resume at each stage; failed image does not block; restart during a run | `test_pipeline.py` |
| Review and revision | blocking issue is rewritten; at most two rounds; findings without a real quote are dropped; reviewer is never the writer | `test_pipeline.py`, `test_checks.py` |
| Claims, both languages | superlatives, health, guarantees, organic, handmade, discounts, numbers (also ١٤), links, phone numbers | `test_checks.py` |
| Brand and platform rules | banned words also inside hashtags, required phrase, brand name, X length, hashtag counts | `test_checks.py` |
| Prompt injection | instructions inside the brief stay data and are flagged; a brief cannot close its tag | `test_pipeline.py`, `test_checks.py` |
| Invalid input | wrong platform, language, tone, link, unknown fields, bad ids, incomplete edits | `test_checks.py`, `test_api.py` |
| Uploads | empty, not an image, SVG, too small, truncated, too large; EXIF removed; no use without permission | `test_api.py` |
| Approval | checklist required, reason for blocked items, new version removes approval, every item needs a decision | `test_pipeline.py`, `test_api.py` |
| Export | approved only, draft label, ZIP contents, CSV formula protection | `test_api.py` |
| Access | API key, model rate limit, fault injection off in production, no publish route | `test_api.py` |
| Provider errors | 401, 429 (short, daily, output limit), 500, timeout, wrong shape, invalid JSON, schema mismatch, cut answers | `test_api.py` |

The frontend is checked with `npm run typecheck` and `npm run build`, and by hand in the browser.

## Real failures found while testing with real models

| What happened | Cause | Change |
|---|---|---|
| The revision stage failed | short rate-limit pauses used up the three attempts | pauses are counted separately from failures |
| Campaigns still stopped in the review stage | a limit of 1,000 output tokens a minute, visible only in the error text | the limit is learned and respected; the plan is written in two parts |
| English captions written in Arabic | Arabic guidance in the brand rules, later also an English sentence about Arabic | the English writer gets neither |
| `زجاجةكم`, `ثلاثة زجاجات` | weak Arabic of the first model | a different model writes Arabic |
| "Hand-picked" passed the review | the reviewer missed it | added to the claim rules |
| Hashtags printed twice | the model also added them to the caption | trailing hashtags are moved to their field |
| The internal tone guide was returned as an Arabic post, scored 5/5 | the reviewer model did not notice | copies of the writing guide are blocked in code |
| "No hidden costs" passed the review | wording missing from the claim rules | added to the guarantee rules |
| Two sentences ran together in X posts | parts were joined without punctuation | the formatter adds a full stop |
| Part of the plan was cut at the output limit | four bilingual days did not fit | the part is halved automatically |
| Free delivery promised without the minimum order | the reviewer model did not notice | an offer must be quoted with all its numbers |
| The reviewer model "corrected" a word to the same word | invented finding | corrections that change nothing are dropped |

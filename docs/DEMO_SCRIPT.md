# Demo script (3 to 5 minutes)

Before recording: start both servers, type your name in the top bar, and have the two finished sample campaigns in the
database (`python -m scripts.run_sample olive-oil`, then `clinic-app`). A new campaign takes several minutes on the free
tier, so start one live and show a finished one.

| Time | Show | Say |
|---|---|---|
| 0:00 | *Campaigns* page | A marketing engine for Arabic and English campaigns. AI writes and reviews, a person decides, nothing is published. |
| 0:20 | *New campaign* → sample **Zaytoun Valley** | Facts are the only source of claims. Brand rules, required phrases and constraints are part of the brief. The image needs a rights confirmation. |
| 0:45 | *Demo: simulate a failed model call* → in "copy" → **Generate** | The call fails after three tries. The campaign stops, says why, and no text is invented. |
| 1:10 | **Retry from "copy"** | It continues from the failed stage; analysis is not paid for twice. |
| 1:25 | Open the finished campaign → *Content* | Previews per platform. Arabic by one model, English by another, each reviewed by the other one. |
| 1:50 | An item with *Versions* > 1 | First draft, the problem that was found, and the corrected version. |
| 2:15 | **Regenerate…** with "shorter, start with a question" | A new version, reviewed again. An earlier approval would be removed. |
| 2:40 | **Edit** → write "the best oil in the world, 9 USD" → save | Code blocks the superlative and the price that is not in the brief. Restore the old version. |
| 3:05 | **Approve…** | Four checklist points. With open blocking issues a written reason is required. |
| 3:20 | *7-day plan*, then *Visuals* → **Compose 3 variants** | The scene comes from the image model and is labelled; the Arabic text is drawn in code with the brand colours. |
| 3:50 | *Activity & AI usage* | Every stage, model call, prompt version, token count, estimated cost and human action. |
| 4:10 | **Export** → ZIP, open it | JSON, Markdown, plan as CSV, images with metadata. Drafts are marked DRAFT. |
| 4:30 | `docs/EVALUATION.md` | Results, including what the reviewer model got wrong. |

## Questions to be ready for

- *Why two models?* One wrote poor Arabic, and a model is a weak judge of its own text.
- *How is a hallucinated price caught?* `checks.py` compares every number with the brief's facts.
- *What if the reviewer invents a problem?* A finding needs an exact quote from the text; a person can override with a reason.
- *Where would you change the tone or add a platform?* `prompts.py`; one entry in `platforms.py`.
- *What happens if the server restarts during a run?* At startup, unfinished campaigns continue from their saved stage.

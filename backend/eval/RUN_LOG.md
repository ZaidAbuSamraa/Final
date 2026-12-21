## Run log (hand-kept)

All runs below used `openai/gpt-oss-120b` on Groq's free tier, with the same prompts (`classify_message@v1#0bc2914c9a5c`,
`draft_reply@v1#d6c8515eaa24`), 15 s pacing and `--drafts`.

| Run (2026-12-21, UTC) | Fallbacks | Category strict / lenient | Intent | Sentiment | Urgency | Sensitive | Route | Drafts grounded | Calls | Tokens in/out | Est. cost |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A: ~07:45–07:58, complete | **0 / 32** | 97% / 100% | 84% | 88% | 91% | 97% | **100%** | 16 / 19 | 51 | 49,697 / 20,280 | $0.0308 |
| B: ~08:00–08:20, rate-limited | 23 / 32 | see above | | | | | | 7 / 8 | 51 | 18,369 / 6,419 | $0.0106 |

**Run A** is the complete measurement of the model. Its per-message rows were overwritten by run B (only the summary,
copied from the script's output, is kept here). Average per message: ~2,190 tokens, ~1.7 s of model latency. The 3
drafts that failed grounding in run A:
- S05: an English reply to a message that mixed Arabic and English, flagged as the wrong language. The checker was
  then changed to accept either language for mixed messages, so this would no longer fail.
- S07: the model computed a total ($358 for two locks) despite the prompt rule. This is a correct catch.
- R06: the model quoted support hours from FAQ-HOURS-01 without citing it. This is a correct catch, and the issue
  message now names the uncited article.

Intent misses in run A were reasonable alternatives: pricing → bulk_order (S03), delivery_issue → refund_request (C01),
technical_issue → warranty_claim (C04), payment_issue → refund_request (C06), other → account_access (R09).

**Run B** hit Groq's free-tier quota for this model (**100 requests per day**, rolling window) after 9 messages. The
quota was already partly used by run A and the browser demo. From message 10 on, the pipeline fell back to the rule
classifier, as designed, without errors. To complete it: `python -m eval.run_eval --drafts --pace-s 15 --resume`
once the quota has reset.

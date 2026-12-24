"""HTTP API: validation, access control, uploads, the full approval flow, exports."""
from __future__ import annotations

import csv
import io
import json
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import exports, main
from app.config import get_settings
from app.imaging.reference import ImageRejected, store_reference
from app.llm import CallRecorder, LLMError, build_provider, call_structured
from app.llm.base import ImageInput
from app.llm.pacing import _pacers, pacer_for
from app.pipeline import Pipeline
from app.prompts import IMAGE_PROMPT
from app.schemas import ImageAttributes
from app.security import redact
from conftest import SAMPLES, SEEN, jpeg

ALL = {"accuracy": True, "relevance": True, "brand_tone": True, "format": True}
ME = {"reviewer": "Sara"}


@pytest.fixture
def client(models, monkeypatch):
    monkeypatch.setattr(main, "build_providers", lambda s: models.providers)
    with TestClient(main.app) as c:
        yield c


def create(client, key="olive-oil", **extra):
    r = client.post("/api/campaigns", json={"brief": {**SAMPLES[key], **extra.pop("brief", {})}, **ME, **extra})
    assert r.status_code == 202, r.text
    return client.get(f"/api/campaigns/{r.json()['id']}").json()  # TestClient runs background tasks before returning


def by_key(c, key):
    return next(i for i in c["items_detail"] if i["key"] == key)


def test_full_flow_from_brief_to_approved_export(client):
    c = create(client)
    assert c["status"] == "in_review" and c["usage"]["calls"] >= 7 and len(c["items_detail"]) == 17
    cid = c["id"]
    assert client.get(f"/api/campaigns/{cid}/export").status_code == 409, "nothing approved yet"
    assert client.post(f"/api/campaigns/{cid}/approve", json=ME).status_code == 409
    edited = by_key(c, "ctas.en")
    r = client.post(f"/api/items/{edited['id']}/edit", json={**ME, "body": {"variants": ["Order today", "Learn more", "Ask us"]}})
    assert r.status_code == 200 and r.json()["current_version"] == 2
    rejected = by_key(c, "plan_day.7")
    client.post(f"/api/items/{rejected['id']}/reject", json={**ME, "note": "repeat of day 6"})
    for i in c["items_detail"]:
        if i["id"] != rejected["id"]:
            assert client.post(f"/api/items/{i['id']}/approve", json={**ME, "checklist": ALL}).status_code == 200
    visual = next(a for a in c["assets"] if a["kind"] == "generated")
    assert client.post(f"/api/assets/{visual['id']}/review", json={**ME, "decision": "approved"}).status_code == 200
    made = client.post(f"/api/campaigns/{cid}/creatives", json={**ME, "language": "ar", "platform": "instagram",
                                                                "background_asset_id": visual["id"]}).json()
    assert len(made) == 3
    client.post(f"/api/assets/{made[0]['id']}/review", json={**ME, "decision": "approved"})
    assert client.post(f"/api/campaigns/{cid}/approve", json=ME).json()["status"] == "approved"

    r = client.get(f"/api/campaigns/{cid}/export?format=zip")
    assert r.status_code == 200 and "DRAFT" not in r.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        data = json.loads(z.read("campaign.json"))
        assert data["label"] == "APPROVED" and len(data["content"]) == 16
        files = [n for n in z.namelist() if n.startswith("visuals/")]
        assert len(files) == 2 == len(data["assets"]) and all(a["ai_generated"] for a in data["assets"])
        assert "background_file" not in json.dumps(data)
        rows = list(csv.reader(io.StringIO(z.read("content_plan.csv").decode("utf-8-sig"))))
        assert len(rows) == 7 and rows[1][7], "header + 6 approved days, with Arabic text"
        assert "AI-generated" in z.read("campaign.md").decode()
    actions = [a["action"] for a in client.get(f"/api/campaigns/{cid}").json()["audit"]]
    assert {"campaign_created", "item_edited", "item_rejected", "item_approved", "asset_approved", "campaign_approved",
            "campaign_exported"} <= set(actions)


def test_draft_export_is_marked(client):
    c = create(client)
    r = client.get(f"/api/campaigns/{c['id']}/export?format=json&scope=all")
    assert r.json()["label"].startswith("DRAFT") and "-DRAFT.json" in r.headers["content-disposition"]
    assert "DRAFT" in client.get(f"/api/campaigns/{c['id']}/export?format=md&scope=all").text


def test_csv_cells_cannot_become_formulas():
    assert exports._cell("=HYPERLINK(1)") == "'=HYPERLINK(1)" and exports._cell("@x")[0] == "'" and exports._cell(3) == "3"


def test_failed_model_call_and_retry_over_http(client):
    c = create(client, simulate_failure="plan")
    assert c["status"] == "failed" and c["stage"] == "plan" and "simulated" in c["error"]
    assert client.post(f"/api/items/{c['items_detail'][0]['id']}/reject", json={**ME, "note": "abc"}).status_code == 409
    assert client.post(f"/api/campaigns/{c['id']}/retry", json=ME).json()["resumed_stage"] == "plan"
    assert client.get(f"/api/campaigns/{c['id']}").json()["status"] == "in_review"
    assert client.post(f"/api/campaigns/{c['id']}/retry", json=ME).status_code == 409


def test_fault_injection_is_off_in_production(client, monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    get_settings.cache_clear()
    assert create(client, simulate_failure="copy")["status"] == "in_review"


def test_regenerate_edit_restore_and_errors(client, models):
    c = create(client)
    i = by_key(c, "headlines.en")
    models.answers["revise_items"] = lambda s, u: {"items": [{"key": "headlines.en", "body": {"variants": ["One tale", "Two tales", "Three tales"]}}]}
    r = client.post(f"/api/items/{i['id']}/regenerate", json={**ME, "instruction": "more playful"})
    assert r.status_code == 200 and r.json()["versions"][0]["source"] == "regenerated"
    assert client.post(f"/api/items/{i['id']}/restore", json={**ME, "version": 1}).json()["current_version"] == 3
    assert client.post(f"/api/items/{i['id']}/restore", json={**ME, "version": 9}).status_code == 409
    bad = client.post(f"/api/items/{i['id']}/edit", json={**ME, "body": {"variants": ["just one"]}})
    assert bad.status_code == 422 and bad.json()["detail"][0]["loc"] == ["variants"]
    day = by_key(c, "plan_day.2")
    body = {**day["versions"][0]["body"], "day": 5}
    assert client.post(f"/api/items/{day['id']}/edit", json={**ME, "body": body}).status_code == 409
    models.answers["revise_items"] = lambda s, u: LLMError("provider error 500")
    assert client.post(f"/api/items/{i['id']}/regenerate", json=ME).status_code == 502


def test_invalid_requests(client):
    assert client.post("/api/campaigns", json={"brief": {**SAMPLES["olive-oil"], "platforms": ["fax"]}, **ME}).status_code == 422
    assert client.post("/api/campaigns", json={"brief": {**SAMPLES["olive-oil"], "brand_id": "nope"}, **ME}).status_code == 404
    assert client.post("/api/campaigns", json={"brief": SAMPLES["olive-oil"], "reviewer": " "}).status_code == 422
    assert client.get("/api/campaigns/not-an-id").status_code == 422
    assert client.get("/api/campaigns/" + "0" * 16).status_code == 404
    assert client.get("/api/campaigns?status=weird").status_code == 422


def test_api_key_is_required_when_set(client, monkeypatch):
    monkeypatch.setenv("APP_API_KEY", "secret-key")
    get_settings.cache_clear()
    assert client.get("/api/campaigns").status_code == 401
    assert client.get("/api/campaigns", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/api/campaigns", headers={"X-API-Key": "secret-key"}).status_code == 200
    assert client.get("/api/health").json() == {"status": "ok"}


def test_rate_limit_on_model_routes(client, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "2")
    get_settings.cache_clear()
    codes = [client.post("/api/campaigns", json={}).status_code for _ in range(3)]
    assert codes[-1] == 429


def test_there_is_no_publish_endpoint(client):
    assert not [p for p in client.get("/openapi.json").json()["paths"] if "publish" in p or "post_to" in p]


# ------------------------------------------------------------------ images
def upload(client, data=None, name="a.jpg", **form):
    form = {"rights": "own", "rights_confirmed": "true", **ME, **form}
    return client.post("/api/assets/reference", files={"file": (name, data if data is not None else jpeg(), "image/jpeg")}, data=form)


def test_reference_upload_needs_permission_and_is_used_once(client, models):
    assert upload(client, rights_confirmed="false").status_code == 422
    assert upload(client, rights="stolen").status_code == 422
    asset = upload(client).json()
    assert asset["details"]["rights"] == "own" and asset["details"]["uploaded_by"] == "Sara"
    c = create(client, reference_asset_ids=[asset["id"]])
    assert next(a for a in c["assets"] if a["kind"] == "reference")["attributes"] == SEEN
    again = client.post("/api/campaigns", json={"brief": SAMPLES["olive-oil"], **ME, "reference_asset_ids": [asset["id"]]})
    assert again.status_code == 409
    assert client.post(f"/api/assets/{asset['id']}/review", json={**ME, "decision": "approved"}).status_code == 409


@pytest.mark.parametrize("data", [b"", b"not an image", b"<svg xmlns='http://www.w3.org/2000/svg'/>", jpeg((20, 20)), jpeg()[:200]])
def test_bad_uploads_are_rejected(client, data):
    assert upload(client, data).status_code == 422


def test_large_upload_is_rejected(client):
    assert upload(client, b"\xff" * 5_000_001).status_code == 422


def test_upload_is_downscaled_and_loses_its_metadata(tmp_path):
    exif = Image.Exif()
    exif[0x010E] = "secret location"
    buf = io.BytesIO()
    Image.new("RGB", (3000, 1500), "red").save(buf, "JPEG", exif=exif)
    meta = store_reference(buf.getvalue(), tmp_path / "x.jpg", 5_000_000)
    assert (meta["width"], meta["height"]) == (1024, 512) and b"secret location" not in (tmp_path / "x.jpg").read_bytes()
    gif = io.BytesIO()
    Image.new("RGB", (100, 100)).save(gif, "GIF")
    with pytest.raises(ImageRejected):
        store_reference(gif.getvalue(), tmp_path / "y.jpg", 5_000_000)


def test_visual_can_be_requested_retried_and_served(client, image_model):
    image_model.side_effect = lambda request: httpx.Response(500)
    c = create(client)
    failed = c["assets"][0]
    assert c["status"] == "in_review" and failed["status"] == "failed"
    assert client.get(f"/api/assets/{failed['id']}/file").status_code == 404
    image_model.side_effect = lambda request: httpx.Response(200, content=jpeg())
    assert client.post(f"/api/assets/{failed['id']}/retry", json=ME).status_code == 202
    r = client.get(f"/api/assets/{failed['id']}/file")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and r.headers["x-content-type-options"] == "nosniff"
    r = client.post(f"/api/campaigns/{c['id']}/visuals", json={**ME, "platform": "x", "prompt": "A calm desk with a plant and soft light"})
    assert r.status_code == 202 and r.json()["details"]["requested_size"] == [1024, 576]
    assert client.post(f"/api/campaigns/{c['id']}/visuals", json={**ME, "platform": "x", "concept_index": 2}).status_code == 409


def test_image_provider_returning_garbage_is_a_failure(client, image_model):
    image_model.side_effect = lambda request: httpx.Response(200, content=b"<html>busy</html>")
    assert "not an image" in create(client)["assets"][0]["error"]


def test_brands_can_be_created_and_updated(client):
    body = {"name": "Test Brand", "name_ar": "علامة", "banned_terms": ["cheap", " "], "required_hashtags": ["Test Brand"],
            "colors": {"primary": "#112233", "accent": "#445566", "background": "#ffffff", "text": "#000000"}}
    made = client.post("/api/brands", json=body)
    assert made.status_code == 201 and made.json()["required_hashtags"] == ["#Test_Brand"] and made.json()["banned_terms"] == ["cheap"]
    assert client.post("/api/brands", json=body).status_code == 409
    body["voice"] = "Calm"
    assert client.patch(f"/api/brands/{made.json()['id']}", json=body).json()["voice"] == "Calm"
    assert client.post("/api/brands", json={**body, "name": "X2", "colors": {**body["colors"], "primary": "red"}}).status_code == 422


def test_metrics_templates_and_samples(client):
    create(client)
    m = client.get("/api/metrics").json()
    assert m["items"]["total"] == 17 and m["quality"]["first_draft_clean_rate"] == 1.0 and m["usage_by_purpose"]
    assert len(client.get("/api/templates").json()) >= 3 and len(client.get("/api/samples").json()) == 2
    assert "disabled" in client.get("/api/meta").json()["publishing"]


# ------------------------------------------------------------------ provider adapter
@pytest.fixture
def groq(monkeypatch, respx_mock):
    for k, v in {"LLM_PROVIDER": "openai_compatible", "OPENAI_COMPAT_BASE_URL": "https://llm.test/v1", "OPENAI_COMPAT_API_KEY": "k"}.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    _pacers.clear()
    return build_provider(get_settings(), "vision-model"), respx_mock.post("https://llm.test/v1/chat/completions")


def _answer(content, **kw):
    return httpx.Response(200, json={"choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                                     "usage": {"prompt_tokens": 10, "completion_tokens": 5}}, **kw)


async def _call(provider, **kw):
    rec = CallRecorder()
    out = await call_structured(provider, IMAGE_PROMPT, {"product": "oil"}, ImageAttributes, purpose="t", recorder=rec, backoff_s=0, **kw)
    return out, rec


async def test_vision_request_carries_the_image(groq):
    provider, route = groq
    route.mock(return_value=_answer(json.dumps(SEEN)))
    out, rec = await _call(provider, images=[ImageInput("image/jpeg", b"abc")])
    sent = json.loads(route.calls[0].request.content)
    assert sent["messages"][1]["content"][1]["image_url"]["url"] == "data:image/jpeg;base64,YWJj"
    assert out.colors == ["green", "beige"] and rec.records[0]["estimated_cost_usd"] is None, "unknown model: no invented price"


async def test_short_rate_limit_pauses_do_not_use_up_attempts(groq):
    provider, route = groq
    busy = httpx.Response(429, headers={"retry-after": "0"})
    import app.llm as llm
    real, waits = llm.asyncio.sleep, []

    async def no_sleep(s):
        waits.append(s)
        await real(0)
    llm.asyncio.sleep = no_sleep
    try:
        route.mock(side_effect=[busy] * 4 + [_answer(json.dumps(SEEN))])
        _, rec = await _call(provider, max_attempts=2)
    finally:
        llm.asyncio.sleep = real
    assert len(rec.records) == 5 and rec.records[-1]["ok"] and len(waits) == 4


@pytest.mark.parametrize("response,message,calls", [
    (httpx.Response(401), "authentication", 1),
    (httpx.Response(500), "provider error 500", 3),
    (httpx.Response(200, json={"choices": []}), "unexpected", 3),
    (_answer("no json here"), "non-JSON", 3),
    (_answer(json.dumps({"product_type": "x"})), "schema validation", 3),
    (httpx.Response(429, headers={"retry-after": "5", "x-ratelimit-remaining-requests": "0", "x-ratelimit-reset-requests": "14m24s"}),
     "about 14 min", 1),
])
async def test_provider_failures_raise_and_never_return_content(groq, response, message, calls):
    provider, route = groq
    route.mock(return_value=response)
    with pytest.raises(LLMError, match=message):
        await _call(provider)
    assert route.call_count == calls


async def test_timeout_is_retried(groq):
    provider, route = groq
    route.mock(side_effect=[httpx.ReadTimeout("slow"), _answer(json.dumps(SEEN))])
    _, rec = await _call(provider)
    assert [r["ok"] for r in rec.records] == [False, True]


def test_logs_are_redacted():
    text = redact("key gsk_ABCDEFGHIJKLMNOPQRSTUVWX mail a@b.example password: hunter2")
    assert "gsk_" not in text and "a@b" not in text and "hunter2" not in text


async def test_hidden_output_token_limit_is_learned_and_respected(groq):
    """Groq reports the output-tokens-per-minute limit only in the error text. Waiting never helps: the request must shrink."""
    provider, route = groq
    body = {"error": {"message": "Request too large for model on output tokens per minute (OTPM): Limit 1000, Requested 1448."}}
    route.mock(side_effect=[httpx.Response(429, json=body, headers={"retry-after": "30"}), _answer(json.dumps(SEEN))])
    waits = []
    pacer = pacer_for(provider.base_url, provider.model)

    async def reserve(chars, max_tokens):
        waits.append(pacer._output_wait_s(max_tokens))
    pacer.reserve = reserve
    await _call(provider, max_tokens=3500)
    assert [json.loads(c.request.content)["max_tokens"] for c in route.calls] == [3500, 950]
    assert waits[0] == 0 and waits[1] <= 1, "nothing used yet, so no long wait"

    pacer.used_output(500)
    assert 26 < pacer._output_wait_s(950) < 30, "455 tokens too many at 1000 per minute"
    assert pacer.learn_output_limit("output tokens per minute (OTPM): Limit 1000, Used 553, Requested 950") is False


async def test_answer_cut_at_the_cap_is_not_retried_but_split(groq, models):
    provider, route = groq
    pacer_for(provider.base_url, provider.model).learn_output_limit("output tokens per minute: Limit 1000, Requested 1448")
    route.mock(return_value=httpx.Response(200, json={"choices": [{"message": {"content": "{"}, "finish_reason": "length"}]}))
    with pytest.raises(LLMError, match="truncated") as caught:
        await _call(provider, max_tokens=3000)
    assert route.call_count == 1 and caught.value.truncated

    async def work(keys):
        if len(keys) > 2:
            raise caught.value
        return keys
    assert await Pipeline._in_parts(["a", "b", "c", "d", "e"], work) == [["a", "b"], ["c"], ["d", "e"]]

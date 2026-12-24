"""Runs a sample campaign through the running backend and prints the result (also a small API client example).

    python -m scripts.run_sample olive-oil [--simulate copy] [--no-image]
"""
from __future__ import annotations

import argparse
import sys
import time

import httpx

from app.config import get_settings


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("key", choices=["olive-oil", "clinic-app"])
    parser.add_argument("--simulate", choices=["vision", "analysis", "copy", "plan", "review", "visual"])
    parser.add_argument("--no-image", action="store_true")
    parser.add_argument("--base", default="http://localhost:8002")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    client = httpx.Client(base_url=args.base + "/api", headers={"X-API-Key": get_settings().app_api_key}, timeout=30)
    sample = next(s for s in client.get("/samples").raise_for_status().json() if s["key"] == args.key)
    refs = []
    if not args.no_image:
        refs = [client.post(f"/assets/sample/{sample['sample_image']}", json={"reviewer": "script"}).raise_for_status().json()["id"]]
    c = client.post("/campaigns", json={"brief": sample["brief"], "reviewer": "script", "reference_asset_ids": refs,
                                        "simulate_failure": args.simulate}).raise_for_status().json()
    print("campaign", c["id"])
    seen = 0
    while True:
        d = client.get(f"/campaigns/{c['id']}").raise_for_status().json()
        for e in d["events"][seen:]:
            if e["status"] != "started":
                print(f"  {e['stage']:9} {e['status']:10} {(e['duration_ms'] or 0) / 1000:6.1f}s  {e['message']}")
        seen = len(d["events"])
        if d["status"] not in ("queued", "running"):
            break
        time.sleep(2)
    print(d["status"], d["error"] or "", d["usage"])


if __name__ == "__main__":
    main()

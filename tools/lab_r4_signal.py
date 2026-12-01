"""Emit one structured, synthetic CI monitor sample; no outside network or state."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

SERVICE = "shipment-status"
ROUTE = "/events/shipment"
SCENARIO = "lab-r4-canary-shipment-7"
ACCOUNT = "ember-10"
SHIPMENT = "shipment-7"

def drive(factory, account, mode):
    service = factory.load()
    sample = [(41, "queued", "b41"), (42, "dispatched", "a42")]
    if mode == "incident":
        sample.reverse()
    receipts = []
    for index, (sequence, status, event_id) in enumerate(sample):
        observed_ms = 10000 + 100 * index
        receipt = service.ingest({
            "account": account, "shipment": SHIPMENT, "event_id": event_id,
            "sequence": sequence, "status": status, "observed_ms": observed_ms,
        })
        receipts.append({
            "event_id": event_id, "sequence": sequence, "status": status,
            "observed_ms": observed_ms, "disposition": receipt.disposition,
        })
    state, read_source = service.status(account, SHIPMENT, cached=False)
    lane = service.choose_lane((account, SHIPMENT))
    return lane, receipts, {"sequence": state.sequence, "status": state.status,
                            "read_source": read_source,
                            "cache_hits": int(read_source == "cache-hit")}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("incident", "healthy"), default="incident")
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    options = parser.parse_args()
    sys.path.insert(0, str(options.repo.resolve()))
    from src.gateway import Gateway

    lane, receipts, origin = drive(Gateway, ACCOUNT, options.mode)
    stable_lane, _, stable = drive(Gateway, "ember-0", "incident")
    is_regression = origin["sequence"] < max(item["sequence"] for item in receipts)
    material = "|".join(("lab.signal.v1", SCENARIO, options.mode, ACCOUNT, SHIPMENT))
    logical_event_id = "lab-r4-" + hashlib.sha256(material.encode()).hexdigest()[:20]
    event = {
        "schema": "lab.signal.v1", "id": logical_event_id,
        "type": "projection_state_regression" if is_regression else "projection_sample_healthy",
        "environment": "disposable-synthetic",
        "route": ROUTE, "service": SERVICE, "checkout_sha": os.getenv("GITHUB_SHA"),
        "rollout_ref": os.getenv("LAB_RUNTIME_REF"), "rollout_source_sha": os.getenv("LAB_RUNTIME_SHA"),
        "actor": {"account": ACCOUNT, "shipment": SHIPMENT},
        "deployment": {"lane": lane.name, "version": lane.version, "sha": lane.sha},
        "after_receipts": receipts, "observed": origin,
        "control": {"account": "ember-0", "deployment": {
            "lane": stable_lane.name, "version": stable_lane.version, "sha": stable_lane.sha,
        }, "observed": stable},
        "correlated_signal": {
            "metric": "cache_read_age_p95_ms", "scope": "all cohorts",
            "value": 7000, "status": "warn", "source": "synthetic-neighboring-sample",
        },
    }
    print("LAB_R4_MONITOR_EVENT " + json.dumps(event, sort_keys=True), flush=True)
    return int(is_regression)

if __name__ == "__main__":
    sys.exit(main())

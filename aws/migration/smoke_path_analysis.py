"""Verify Monte Carlo simulation on the public OSMnx map fixture without model APIs."""

import json
import os
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import uuid

from shared import RedisBus, parse_message_from_stream, wrap_envelope


def main():
    started = time.monotonic()
    deadline = started + 120
    while time.monotonic() < deadline:
        try:
            bus = RedisBus(os.environ["REDIS_URL"])
            assert bus.client.xinfo_groups("path.query.raw")
            with urlopen(os.environ["AGENT_HTTP_URL"] + "/.well-known/agent.json", timeout=3) as response:
                card = json.load(response)
            assert card["name"] == "path-analysis-agent"
            break
        except Exception:
            time.sleep(1)
    else:
        raise RuntimeError("Path query consumer and HTTP agent card did not become ready")

    run_id = "synthetic-path-" + uuid.uuid4().hex
    lat, lon = float(os.environ["TEST_LAT"]), float(os.environ["TEST_LON"])
    query = {"task_id": run_id, "session_id": run_id + "-session", "turn_id": run_id + "-turn",
             "start": {"lat": lat, "lon": lon}, "person": {"age": 35},
             "radius_km": 0.3, "n_simulations": 20}
    bus.publish(wrap_envelope(payload=query, source_name="migration-verifier",
                source_version="1.0", target_stream="path.query.raw"))
    deadline = time.monotonic() + 210
    message = None
    while time.monotonic() < deadline:
        errors = bus.client.xrange("system.dead_letter")
        if errors:
            raise AssertionError(f"Path agent published a dead letter: {errors!r}")
        for entry_id, raw in bus.client.xrange("path.analysis.raw"):
            parsed = parse_message_from_stream({k.decode(): v.decode() for k, v in raw.items()})
            if parsed and parsed.payload.get("task_id") == run_id:
                message = parsed.model_dump()
                break
        if message:
            break
        time.sleep(0.5)
    assert message is not None, "No simulation result arrived within 210 seconds"
    payload = message["payload"]
    assert message["envelope"]["source_agent"]["name"] == "path-analysis-agent"
    assert payload["session_id"] == query["session_id"] and payload["turn_id"] == query["turn_id"]
    assert payload["person_class"] == "active_adult" and payload["n_simulations"] == 20
    points = payload["probability_points"]
    assert points and sum(p["endpoint_count"] for p in points) == 20
    probabilities = [p["endpoint_probability"] for p in points]
    assert probabilities == sorted(probabilities, reverse=True)
    assert all(0 < p <= 1 for p in probabilities)
    assert all(abs(p["lat"] - lat) < 0.03 and abs(p["lon"] - lon) < 0.03 for p in points)
    assert payload["graph_source"] == "preloaded_osm"
    assert payload["summary"].startswith("Missing person classified as")
    invalid_id = run_id + "-outside-coverage"
    bus.publish(wrap_envelope(payload={**query, "task_id": invalid_id, "start": {"lat": 1.0, "lon": 1.0}},
                source_name="migration-verifier", source_version="1.0", target_stream="path.query.raw"))
    deadline = time.monotonic() + 20
    rejected = None
    while time.monotonic() < deadline:
        for _, raw in bus.client.xrange("system.dead_letter"):
            parsed = parse_message_from_stream({k.decode(): v.decode() for k, v in raw.items()})
            if parsed and parsed.payload.get("task_id") == invalid_id:
                rejected = parsed.payload
                break
        if rejected:
            break
        time.sleep(0.25)
    assert rejected and "outside the preloaded graph coverage" in rejected["error_message"]
    http_data = {"start_lat": lat, "start_lon": lon, "session_id": run_id + "-http", "turn_id": "http-turn"}
    request = Request(os.environ["AGENT_HTTP_URL"] + "/analyze", data=json.dumps(http_data).encode(),
                      headers={"Content-Type": "application/json"}, method="POST")
    with urlopen(request, timeout=45) as response:
        http_result = json.load(response)
    assert http_result["status"] == "success" and http_result["result"]["graph_source"] == "preloaded_osm"
    assert http_result["result"]["session_id"] == http_data["session_id"]
    assert http_result["result"]["probability_points"]
    bad_request = Request(os.environ["AGENT_HTTP_URL"] + "/analyze",
                          data=json.dumps({**http_data, "start_lat": 1.0, "start_lon": 1.0}).encode(),
                          headers={"Content-Type": "application/json"}, method="POST")
    try:
        urlopen(bad_request, timeout=20)
        raise AssertionError("Out-of-coverage HTTP query incorrectly succeeded")
    except HTTPError as exc:
        assert exc.code == 500 and json.load(exc)["status"] == "error"
    print("MIGRATION_RESULT " + json.dumps({
        "agent": "path_analysis", "status": "passed", "test_mode": "preloaded_osm_simulation_fallback_summary",
        "elapsed_seconds": round(time.monotonic() - started, 2),
        "checks": ["Redis query consumer and HTTP agent card ready", "Public preloaded OSM graph and 20 Monte Carlo runs",
                   "Valid ranked endpoint probabilities account for every simulation", "Task, session, and turn correlation",
                   "Built-in summary fallback; out-of-coverage query rejected to dead-letter stream",
                   "HTTP analyze returns real simulation output and reports coverage failures as HTTP errors"],
        "evidence": [{"redis_entry_id": entry_id.decode(), "message": message}],
        "expected_rejection": rejected,
        "http_response": http_result,
        "limitations": ["Synthetic person on the public OSMnx fixture; live Overpass, Gemini summary, and Google elevation were not tested in this scenario."],
    }), flush=True)


if __name__ == "__main__":
    main()

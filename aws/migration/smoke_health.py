"""Test Health's real Redis/HTTP interfaces with its built-in mock model."""

import json
import os
import time
from urllib.request import Request, urlopen
import uuid

from shared import RedisBus, parse_message_from_stream, wrap_envelope


def main():
    started = time.monotonic()
    base_url = os.environ.get("AGENT_HTTP_URL", "http://127.0.0.1:8002")
    assert not os.environ.get("GOOGLE_API_KEY"), "This verifier is for mock mode only"
    deadline = started + 120
    while time.monotonic() < deadline:
        try:
            bus = RedisBus(os.environ["REDIS_URL"])
            assert bus.client.xinfo_groups("health.assess.raw")
            with urlopen(base_url + "/.well-known/agent.json", timeout=3) as response:
                card = json.load(response)
            assert card["name"] == "health-agent"
            break
        except Exception:
            time.sleep(1)
    else:
        raise RuntimeError("Health Redis consumer and HTTP server did not become ready")

    evidence = []
    checks = ["Redis query consumer and HTTP agent card ready"]
    run_id = "synthetic-health-" + uuid.uuid4().hex
    person = {"name": "Synthetic Migration Subject", "age": 40,
              "known_conditions": [], "time_missing": "2 hours"}

    def publish(stream, payload):
        bus.publish(wrap_envelope(payload=payload, source_name="migration-verifier",
                    source_version="1.0", target_stream=stream))

    def find(stream, predicate):
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            for entry_id, raw in bus.client.xrange(stream):
                parsed = parse_message_from_stream({k.decode(): v.decode() for k, v in raw.items()})
                if parsed and predicate(parsed.payload):
                    message = parsed.model_dump()
                    assert message["envelope"]["target_stream"] == stream
                    evidence.append({"redis_entry_id": entry_id.decode(), "message": message})
                    return parsed.payload
            time.sleep(0.25)
        raise AssertionError(f"Expected correlated message not found in {stream}")

    publish("mission.new", {"person": person, "mission_id": run_id})
    publish("weather.forecast.raw", {"forecasts": [{"temperature": 65, "temperature_unit": "F",
            "wind_speed": "5 mph", "precipitation_probability": 0, "short_forecast": "Synthetic clear conditions"}]})
    publish("field.observation.raw", {"observation": {"report": "Synthetic test observation", "location": "Test location"}})
    correlation = {"task_id": run_id + "-task", "mission_id": run_id + "-mission",
                   "session_id": run_id + "-session", "turn_id": run_id + "-turn"}
    publish("health.assess.raw", {**correlation, "person_info": person})
    result = find("health.assessment.raw", lambda payload: payload.get("task_id") == correlation["task_id"])
    assert all(result.get(k) == v for k, v in correlation.items()), "Query correlation fields lost"
    assert result["assessment"]["risk_level"] == "MEDIUM"
    assert result["assessment"]["logistics_request_needed"] is True
    checks.append("Redis query produces built-in mock assessment with task, mission, session, and turn correlation")

    supplies = find("logistics.requests.raw", lambda p: p.get("metadata", {}).get("request_type") == "medical_supplies")
    assert supplies["supplies_needed"], "No supplies in generated logistics request"
    checks.append("Health publishes a medical-supplies logistics request")

    http_session = run_id + "-http"
    data = json.dumps({"person_info": person, "session_id": http_session, "turn_id": "http-turn"}).encode()
    request = Request(base_url + "/analyze", data=data, headers={"Content-Type": "application/json"}, method="POST")
    with urlopen(request, timeout=25) as response:
        http_result = json.load(response)
    assert http_result["agent"] == "health-agent" and http_result["status"] == "success"
    assert http_result["result"]["risk_level"] == "MEDIUM"
    http_message = find("health.assessment.raw", lambda p: p.get("session_id") == http_session)
    assert http_message["turn_id"] == "http-turn"
    checks.append("HTTP analyze endpoint returns mock assessment and publishes correlated Redis output")
    assert bus.client.xlen("system.dead_letter") == 0
    checks.append("no dead-letter messages")

    print("MIGRATION_RESULT " + json.dumps({
        "agent": "health", "status": "passed", "test_mode": "mock_model",
        "data": "synthetic mission, person, weather, and observation",
        "elapsed_seconds": round(time.monotonic() - started, 2),
        "checks": checks, "http_agent_card": card, "http_response": http_result, "evidence": evidence,
        "limitations": ["No Gemini request was made; model response quality was not tested."],
    }), flush=True)


if __name__ == "__main__":
    main()

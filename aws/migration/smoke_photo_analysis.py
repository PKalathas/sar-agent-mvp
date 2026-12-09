"""Verify real YOLOv8m inference against the public Ultralytics bus fixture."""

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import threading
import time
from urllib.request import Request, urlopen
import uuid

from shared import RedisBus, parse_message_from_stream, wrap_envelope


def main():
    started = time.monotonic()
    server = ThreadingHTTPServer(("0.0.0.0", 8009), partial(SimpleHTTPRequestHandler, directory="/workspace/test_assets"))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    deadline = started + 120
    while time.monotonic() < deadline:
        try:
            bus = RedisBus(os.environ["REDIS_URL"])
            with urlopen(os.environ["AGENT_HTTP_URL"] + "/.well-known/agent.json", timeout=3) as response:
                assert json.load(response)["name"] == "photo-analysis-agent"
            break
        except Exception:
            time.sleep(1)
    else:
        raise RuntimeError("Photo Redis connection and HTTP server did not become ready")
    run_id = "public-photo-" + uuid.uuid4().hex
    url = os.environ["TEST_ASSET_BASE_URL"] + "/bus.jpg"
    correlation = {"task_id": run_id, "mission_id": run_id + "-mission",
                   "session_id": run_id + "-session", "turn_id": "redis-turn"}
    bus.publish(wrap_envelope(payload={**correlation, "image_url": url, "filename": "bus.jpg"},
                source_name="migration-verifier", source_version="1.0", target_stream="photo.task.raw"))

    def find(task_id):
        deadline = time.monotonic() + 100
        while time.monotonic() < deadline:
            for _, raw in bus.client.xrange("photo.analysis.raw"):
                parsed = parse_message_from_stream({k.decode(): v.decode() for k, v in raw.items()})
                if parsed and parsed.payload.get("task_id") == task_id:
                    assert parsed.envelope.source_agent.name == "photo-analysis-agent"
                    return parsed.model_dump()
            time.sleep(0.5)
        raise AssertionError("Expected photo analysis did not arrive")

    def validate(payload):
        assert "error" not in payload, payload.get("error")
        detections = payload["detections"]
        assert any(x["class"] == "person" for x in detections), "No person detected in the reference image"
        assert any(x["class"] == "bus" for x in detections), "No bus detected in the reference image"
        assert all(0 <= x["confidence"] <= 1 and len(x["bbox"]) == 4 for x in detections)
        assert payload["person_analysis"]["total_people"] >= 1
        assert payload["person_analysis"]["total_people"] == sum(x["class"] == "person" for x in detections)
        assert payload["sar_context"]["sar_metrics"]["people_count"] == payload["person_analysis"]["total_people"]

    redis_result = find(run_id)
    validate(redis_result["payload"])
    assert all(redis_result["payload"][k] == v for k, v in correlation.items())
    # Stream processing also stores a retrievable task result.
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if bus.client.hget(f"task:{run_id}", "status") == b"completed":
            break
        time.sleep(0.25)
    else:
        raise AssertionError("Photo task status was not stored as completed")

    http_id = run_id + "-http"
    data = json.dumps({"image_url": url, "task_id": http_id,
                       "session_id": http_id + "-session", "turn_id": "http-turn"}).encode()
    request = Request(os.environ["AGENT_HTTP_URL"] + "/analyze", data=data,
                      headers={"Content-Type": "application/json"}, method="POST")
    with urlopen(request, timeout=100) as response:
        http_result = json.load(response)
    assert http_result["status"] == "success"
    validate(http_result["result"])
    http_message = find(http_id)
    assert http_message["payload"]["session_id"] == http_id + "-session"
    assert http_message["payload"]["turn_id"] == "http-turn"
    assert bus.client.xlen("system.dead_letter") == 0
    server.shutdown()
    print("MIGRATION_RESULT " + json.dumps({"agent": "photo_analysis", "status": "passed",
          "test_mode": "real_yolov8m_public_fixture", "elapsed_seconds": round(time.monotonic() - started, 2),
          "checks": ["Model and HTTP agent ready", "Redis task downloads public fixture over internal HTTP",
                     "Actual YOLOv8m inference detects a bus and people with valid confidence and boxes",
                     "Task result storage and task, mission, session, turn correlation",
                     "HTTP analyze performs inference and publishes correlated output; no dead-letter messages"],
          "evidence": [redis_result, http_message],
          "limitations": ["Public reference photo only; MinIO, face recognition, and optional image defenses were not tested."]}), flush=True)


if __name__ == "__main__":
    main()

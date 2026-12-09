"""Verify mission routing using a synthetic mission through real Redis streams."""

import json
import os
import time
import uuid
from shared import RedisBus, parse_message_from_stream, wrap_envelope


def main():
    started = time.monotonic()
    deadline = started + 120
    while time.monotonic() < deadline:
        try:
            bus = RedisBus(os.environ["REDIS_URL"])
            break
        except Exception:
            time.sleep(1)
    else:
        raise RuntimeError("Redis did not become ready")
    mission_id = "synthetic-mission-" + uuid.uuid4().hex
    mission = {"id": mission_id, "type": "missing_person",
               "person": {"name": "Synthetic Test Subject", "age": 40, "health_conditions": []},
               "location": {"name": "Test Trail", "terrain": "forest", "coordinates": {"lat": 37.77, "lon": -122.42}},
               "witnesses": [{"name": "Synthetic Witness"}], "interview_notes": "Synthetic test statement."}
    bus.publish(wrap_envelope(payload=mission, source_name="migration-verifier",
                source_version="1.0", target_stream="mission.new"))
    expected = ["history.in.raw", "interview.in.raw", "field.observation.raw"]
    outputs = {}
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        for stream in expected:
            if stream in outputs:
                continue
            for _, raw in bus.client.xrange(stream):
                parsed = parse_message_from_stream({k.decode(): v.decode() for k, v in raw.items()})
                if parsed and parsed.payload.get("mission_id") == mission_id:
                    assert parsed.envelope.source_agent.name == "mission-controller"
                    assert parsed.envelope.target_stream == stream
                    outputs[stream] = parsed.model_dump()
        if len(outputs) == 3:
            break
        time.sleep(0.25)
    assert len(outputs) == 3, f"Missing routed streams: {set(expected) - outputs.keys()}"
    assert "40 year old" in outputs["history.in.raw"]["payload"]["query"]
    assert outputs["interview.in.raw"]["payload"]["interview_notes"] == mission["interview_notes"]
    assert outputs["interview.in.raw"]["payload"]["transcript_text"] == mission["interview_notes"]
    assert outputs["field.observation.raw"]["payload"]["subject"]["name"] == mission["person"]["name"]
    assert bus.client.xlen("system.dead_letter") == 0
    print("MIGRATION_RESULT " + json.dumps({"agent": "mission_controller", "status": "passed",
          "test_mode": "synthetic_mission_routing", "elapsed_seconds": round(time.monotonic() - started, 2),
          "checks": ["Mission routed to History, Interview, and Field Observation streams", "Mission identity and source envelopes preserved",
                     "History query includes mission context", "Interview notes and field subject preserved", "No dead-letter messages"],
          "evidence": outputs}), flush=True)


if __name__ == "__main__":
    main()

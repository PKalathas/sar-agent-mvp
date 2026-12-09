"""Exercise the running logistics agent through its real Redis message interface."""

import json
import os
import time
import uuid

from shared import RedisBus, parse_message_from_stream, wrap_envelope


def main():
    started = time.monotonic()
    deadline = started + 120
    bus = None
    while time.monotonic() < deadline:
        try:
            bus = RedisBus(os.environ["REDIS_URL"])
            if bus.client.xinfo_groups("logistics.query.raw"):
                break
        except Exception:
            pass
        time.sleep(1)
    else:
        raise RuntimeError("Logistics query consumer did not become ready within 120 seconds")

    def messages():
        result = []
        for entry_id, data in bus.client.xrange("logistics.status.raw"):
            parsed = parse_message_from_stream({k.decode(): v.decode() for k, v in data.items()})
            if parsed is not None:
                result.append((entry_id.decode(), parsed.model_dump()))
        return result

    checks = []
    evidence = []
    mission_id = "synthetic-migration-" + uuid.uuid4().hex

    def query(text, query_type=None):
        task_id = "migration-" + uuid.uuid4().hex
        bus.publish(wrap_envelope(
            payload={"query": text, "query_type": query_type,
                     "task_id": task_id, "mission_id": mission_id},
            source_name="migration-verifier", source_version="1.0",
            target_stream="logistics.query.raw",
        ))
        response_deadline = time.monotonic() + 20
        while time.monotonic() < response_deadline:
            for entry_id, message in messages():
                if message["payload"].get("task_id") == task_id:
                    assert message["envelope"]["source_agent"]["name"] == "logistics-agent"
                    assert message["envelope"]["target_stream"] == "logistics.status.raw"
                    evidence.append({"redis_entry_id": entry_id, "message": message})
                    return message["payload"]
            time.sleep(0.25)
        raise AssertionError(f"No correlated response to {text!r}")

    inventory = query("inventory")
    assert len(inventory["equipment"]["items"]) == 10, "Sample equipment missing from image"
    assert len(inventory["personnel"]["teams"]) == 10, "Sample personnel missing from image"
    assert {v["item_id"] for v in inventory["equipment"]["status"]["out_of_stock"]} == {"EQ007"}
    assert {v["item_id"] for v in inventory["equipment"]["status"]["low_stock"]} == {"EQ003"}
    checks.append("inventory: 10 equipment records, 10 teams, correct stock flags")

    equipment = query("water_bottle", "equipment")
    assert equipment["mission_id"] == mission_id
    assert [(x["item_id"], x["qty_available"]) for x in equipment["results"]["equipment"]] == [("EQ006", 150)]
    checks.append("equipment query: water bottles, 150 available, task and mission correlation")

    personnel = query("medic", "personnel")
    assert personnel["mission_id"] == mission_id
    assert {x["team_id"] for x in personnel["results"]["personnel"]} == {"T001", "T004", "T008"}
    checks.append("personnel query: all three medic teams returned")

    absent = query("synthetic-item-that-does-not-exist", "all")
    assert absent["results"] == {"equipment": [], "personnel": []}
    checks.append("unknown item: empty results")
    assert bus.client.xlen("system.dead_letter") == 0, "Agent published a dead letter"
    checks.append("no dead-letter messages")

    print("MIGRATION_RESULT " + json.dumps({
        "agent": "logistics", "status": "passed", "data": "public repository sample inventory",
        "elapsed_seconds": round(time.monotonic() - started, 2),
        "checks": checks, "evidence": evidence,
    }), flush=True)


if __name__ == "__main__":
    main()

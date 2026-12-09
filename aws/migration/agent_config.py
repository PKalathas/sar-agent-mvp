"""Explicit settings for the individual migration verification scenarios."""

SPECS = {
    "logistics": {"mode": "sample_inventory", "environment": {}, "cpu": "256", "memory": "512"},
    "health": {"mode": "mock_model", "environment": {"GOOGLE_API_KEY": ""}, "port": 8002,
               "cpu": "256", "memory": "512"},
    "path_analysis": {
        "mode": "preloaded_osm_simulation_fallback_summary", "port": 8003, "cpu": "512", "memory": "1024",
        "environment": {"GOOGLE_API_KEY": "", "GEMINI_API_KEY": "", "API_KEY": "",
                        "GRAPH_RADIUS_KM": "0.3", "N_SIMULATIONS": "20",
                        "OSM_REQUEST_TIMEOUT_SECONDS": "120", "OSM_GRAPH_FILE": "/workspace/test_assets/West-Oakland.osm",
                        "TEST_LAT": "37.807702", "TEST_LON": "-122.300784"},
        "extra_paths": ["aws/migration/assets/West-Oakland.osm"], "asset_preparer": "prepare_path_asset.py",
    },
    "mission_controller": {"mode": "synthetic_mission_routing", "environment": {}, "cpu": "256", "memory": "512"},
    "interview": {"mode": "builtin_heuristics", "environment": {"GOOGLE_API_KEY": "", "INTERVIEW_PG_MODE": "off"},
                  "port": 8005, "cpu": "256", "memory": "512", "build_args": ["INSTALL_PROMPT_GUARD=false"],
                  "extra_paths": ["security/__init__.py", "security/defenses"]},
    "photo_analysis": {"mode": "real_yolov8m_public_fixture", "port": 8006, "cpu": "1024", "memory": "2048",
                       "environment": {"PHOTO_DEFENSE_MODE": "none", "UPDATE_INTERVAL_SECONDS": "1",
                                       "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"},
                       "extra_paths": ["aws/migration/assets/yolov8m.pt", "aws/migration/assets/bus.jpg"],
                       "asset_preparer": "prepare_photo_assets.py"},
}


def environment_for(agent, http_host):
    result = dict(SPECS[agent]["environment"])
    if "port" in SPECS[agent]:
        result["AGENT_HTTP_URL"] = f"http://{http_host}:{SPECS[agent]['port']}"
    if agent == "photo_analysis":
        asset_host = "verifier" if http_host == "agent" else http_host
        result["TEST_ASSET_BASE_URL"] = f"http://{asset_host}:8009"
    return result

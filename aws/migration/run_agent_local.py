"""Build and test one agent in isolated containers; save evidence before cleanup."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import uuid
import sys

from agent_config import SPECS, environment_for

ROOT = Path(__file__).resolve().parents[2]


def run(args, **kwargs):
    return subprocess.run(args, cwd=ROOT, check=True, text=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", choices=list(SPECS), default="logistics")
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument("--build-only", action="store_true", help="Package the image without running agent tests")
    options = parser.parse_args()
    agent = options.agent
    image_tag = "intellisar-migration:" + agent
    smoke = Path(__file__).with_name(f"smoke_{agent}.py")
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    output = Path(__file__).with_name("runs") / (run_id + f"-{agent}-local")
    output.mkdir(parents=True)
    network = "intellisar-test-" + run_id.lower()
    redis_name = network + "-redis"
    agent_name = network + "-agent"
    verifier_name = network + "-verifier"
    created = []
    network_created = False
    result = {"agent": agent, "environment": "local", "status": "failed", "run_id": run_id,
              "test_mode": SPECS[agent]["mode"], "scenario_spec": SPECS[agent]}
    extra_environment = []
    for key, value in environment_for(agent, "agent").items():
        extra_environment += ["-e", f"{key}={value}"]
    print(f"Evidence: {output}", flush=True)
    try:
        if not options.skip_build:
            if SPECS[agent].get("asset_preparer"):
                run([sys.executable, str(Path(__file__).with_name(SPECS[agent]["asset_preparer"]))])
            # The legacy Docker builder ignores Dockerfile-specific ignore files.
            # Stage only this agent and its sample data for either builder.
            with tempfile.TemporaryDirectory(prefix=f"intellisar-{agent}-build-") as temporary:
                context = Path(temporary)
                shutil.copytree(ROOT / "agents" / agent, context / "agents" / agent,
                                ignore=shutil.ignore_patterns(".env*", "*.env", "__pycache__", "*.pyc"))
                shutil.copy2(ROOT / "agents/base_agent.py", context / "agents/base_agent.py")
                for relative in SPECS[agent].get("extra_paths", []):
                    source, target = ROOT / relative, context / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if source.is_dir():
                        shutil.copytree(source, target, ignore=shutil.ignore_patterns(".env*", "*.env", "__pycache__", "*.pyc"))
                    else:
                        shutil.copy2(source, target)
                if agent == "logistics":
                    (context / "data").mkdir()
                    for name in ["inventory_equipment.csv", "inventory_personnel.csv"]:
                        shutil.copy2(ROOT / "data" / name, context / "data" / name)
                with (output / "build.log").open("w") as handle:
                    build_args = []
                    for value in SPECS[agent].get("build_args", []):
                        build_args += ["--build-arg", value]
                    run(["docker", "build", "--platform", "linux/arm64", "-f",
                         str(context / "agents" / agent / "Dockerfile"), "-t", image_tag] + build_args + [str(context)],
                        stdout=handle, stderr=subprocess.STDOUT)
        if options.build_only:
            result["image"] = json.loads(run(["docker", "image", "inspect", image_tag], capture_output=True).stdout)[0]["Id"]
            result["status"] = "built"
            return
        run(["docker", "pull", "redis:7-alpine"], capture_output=True)
        result["image"] = json.loads(run(["docker", "image", "inspect", image_tag], capture_output=True).stdout)[0]["Id"]
        result["redis_image"] = json.loads(run(["docker", "image", "inspect", "redis:7-alpine"], capture_output=True).stdout)[0]["Id"]
        result["source_commit"] = run(["git", "rev-parse", "HEAD"], capture_output=True).stdout.strip()
        result["smoke_sha256"] = hashlib.sha256(smoke.read_bytes()).hexdigest()
        result["source_diff"] = run(["git", "diff", "--", f"agents/{agent}"], capture_output=True).stdout
        run(["docker", "network", "create", network], capture_output=True)
        network_created = True
        run(["docker", "run", "-d", "--name", redis_name, "--network", network,
             "--network-alias", "redis", "redis:7-alpine", "redis-server", "--save", "", "--appendonly", "no"], capture_output=True)
        created.append(redis_name)
        # Wait for Redis without exposing any host ports.
        for _ in range(30):
            probe = subprocess.run(["docker", "exec", redis_name, "redis-cli", "ping"], capture_output=True, text=True)
            if probe.returncode == 0 and "PONG" in probe.stdout:
                break
            time.sleep(1)
        else:
            raise RuntimeError("Redis did not become ready")
        run(["docker", "run", "-d", "--name", agent_name, "--network", network,
             "--network-alias", "agent", "-e", "REDIS_URL=redis://redis:6379"] + extra_environment + [image_tag], capture_output=True)
        created.append(agent_name)
        created.append(verifier_name)
        completed = run(["docker", "run", "-i", "--name", verifier_name, "--network", network,
                         "--network-alias", "verifier",
                         "-e", "REDIS_URL=redis://redis:6379"] + extra_environment + [image_tag, "python", "-u", "-"],
                        input=smoke.read_text(), capture_output=True, timeout=400)
        (output / "verifier.stdout.log").write_text(completed.stdout)
        (output / "verifier.stderr.log").write_text(completed.stderr)
        marker = next(line.removeprefix("MIGRATION_RESULT ") for line in completed.stdout.splitlines()
                      if line.startswith("MIGRATION_RESULT "))
        result["verification"] = json.loads(marker)
        assert result["verification"]["status"] == "passed"
        result["status"] = "passed"
    except Exception as exc:
        result["error"] = str(exc)
        raise
    finally:
        cleanup = []
        for name in reversed(created):
            logs = subprocess.run(["docker", "logs", name], capture_output=True, text=True)
            (output / (name.rsplit("-", 1)[-1] + ".log")).write_text(logs.stdout + logs.stderr)
            removed = subprocess.run(["docker", "rm", "-f", name], capture_output=True, text=True)
            cleanup.append({"container": name, "removed": removed.returncode == 0, "error": removed.stderr.strip()})
        if network_created:
            removed = subprocess.run(["docker", "network", "rm", network], capture_output=True, text=True)
            cleanup.append({"network": network, "removed": removed.returncode == 0, "error": removed.stderr.strip()})
        result["cleanup"] = cleanup
        (output / "result.json").write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps({"status": result["status"], "evidence": str(output / "result.json")}), flush=True)


if __name__ == "__main__":
    main()

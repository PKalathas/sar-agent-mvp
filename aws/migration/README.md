# IntelliSAR component migration tests

This folder contains the repeatable local Docker and AWS Fargate component-test harness created from the `dev` branch at commit `02237d1e8b60b760ca043d5de00b7e20c166b6ed`. It verifies individual agents in bounded synthetic or public-fixture scenarios. It is not an integrated production deployment.

## Current scope

Local and AWS component tests passed for Logistics, Health messaging in mock mode, Path Analysis with a preloaded public OSM map, Interview using built-in heuristics, Mission Controller routing, and Photo Analysis using real YOLOv8m inference. The earlier Weather test is documented separately and was not rerun by this harness.

History and Command Agent remain deferred until a Gemini key and their supporting services are available. ClueMeister also needs `agents/MAKE2026/data/processed/probability_kg.json`, which is absent from this checkout. Full API integration depends on those agents, Redis, MinIO, and reachable specialist endpoints. See `agent_inventory.json` for the exact status and evidence paths.

## Local test

Prerequisites are Git, Python 3, Docker-compatible ARM64 container support, and internet access for image and package downloads. On the original Apple Silicon test machine, Docker was provided by Colima. The harness creates an isolated Docker network, exposes no host ports, saves evidence, and removes its test containers and network.

```bash
cd /path/to/sar-agent-mvp
python3 aws/migration/run_agent_local.py --agent mission_controller
```

Supported values are `logistics`, `health`, `path_analysis`, `mission_controller`, `interview`, and `photo_analysis`. Path and Photo download checksummed public assets into the ignored `aws/migration/assets/` directory. Run output is written under the ignored `aws/migration/runs/` directory.

## AWS test

AWS tests are constrained to the named `intellisar` profile, project `509608278374`, and selected Region `us-east-2`. Run a successful local test first, then pass its `result.json` path to the AWS runner. The runner validates the AWS project and local image and verifier hashes before launching a bounded Fargate task.

```bash
python3 aws/migration/run_agent_aws.py run \
  --profile intellisar \
  --region us-east-2 \
  --expected-project 509608278374 \
  --repository intellisar-logistics-20261119t022526z-537477 \
  --local-result /absolute/path/to/result.json
```

Do not commit `.env` files, credentials, private datasets, `aws/migration/assets/`, or `aws/migration/runs/`. Provide model credentials through a local ignored file or a scoped secret service rather than chat or source control.

## Evidence and retained resources

The ignored run folders contain local results and AWS state, task definitions, deployment inputs, verification records, and archived logs. Preserve and share those files separately from Git after reviewing them for restricted information. AWS images and deployment configuration were retained for reuse by request; the Fargate test tasks were stopped.

`pause_state.json` records the resume point, `toolkit_setup.json` records the local AWS tooling, and `agent_inventory.json` is the authoritative package-status index.

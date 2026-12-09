"""Run one locally verified agent image on Fargate, archiving evidence locally.

Run: python3 aws/migration/run_agent_aws.py run --expected-project PROJECT_ID --local-result PATH
Cleanup: python3 aws/migration/run_agent_aws.py cleanup --run-dir PATH
All AWS operations use the selected named profile and Region. No host ports are opened.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import uuid

from agent_config import SPECS, environment_for

ROOT = Path(__file__).resolve().parents[2]


def command(args, **kwargs):
    result = subprocess.run(args, cwd=ROOT, text=True, capture_output=True, **kwargs)
    if result.returncode:
        raise RuntimeError(f"{' '.join(args[:3])}: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout


class Migration:
    def __init__(self, directory, profile, region):
        self.directory = directory
        self.profile = profile
        self.region = region
        self.state = {}

    def aws(self, service, operation, payload=None, *, text=False):
        args = ["aws", service, operation, "--profile", self.profile,
                "--region", self.region, "--no-cli-pager", "--output", "text" if text else "json"]
        if payload is not None:
            args += ["--cli-input-json", json.dumps(payload)]
        value = command(args)
        return value if text else (json.loads(value) if value.strip() else {})

    def save(self):
        self.write("state.json", self.state)

    def write(self, name, value):
        (self.directory / name).write_text(json.dumps(value, indent=2, default=str) + "\n")

    def remember(self, key, value):
        self.state[key] = value
        self.save()
        return value

    def archive_logs(self):
        if "task_arn" not in self.state:
            return []
        task_id = self.state["task_arn"].rsplit("/", 1)[-1]
        messages = []
        errors = []
        for container in ["redis", self.state.get("agent", "logistics"), "verifier"]:
            stream = f"test/{container}/{task_id}"
            try:
                logs = self.aws("logs", "get-log-events", {
                    "logGroupName": self.state["log_group"], "logStreamName": stream,
                    "startFromHead": True,
                })
                self.write(container + "-cloudwatch.json", logs)
                lines = [event["message"] for event in logs["events"]]
                (self.directory / (container + ".log")).write_text("\n".join(lines) + "\n")
                messages.extend(lines if container == "verifier" else [])
            except RuntimeError as exc:
                errors.append({"container": container, "error": str(exc)})
        self.write("log-archive-errors.json", errors)
        self.remember("logs_archived", not errors)
        return messages

    def stop_task(self):
        if "task_arn" not in self.state:
            return
        task = self.aws("ecs", "describe-tasks", {
            "cluster": self.state["cluster_arn"], "tasks": [self.state["task_arn"]],
        })["tasks"][0]
        if task["lastStatus"] != "STOPPED":
            self.aws("ecs", "stop-task", {"cluster": self.state["cluster_arn"],
                     "task": self.state["task_arn"], "reason": "Bounded IntelliSAR migration test completed"})
            deadline = time.monotonic() + 100
            while time.monotonic() < deadline:
                task = self.aws("ecs", "describe-tasks", {
                    "cluster": self.state["cluster_arn"], "tasks": [self.state["task_arn"]],
                })["tasks"][0]
                if task["lastStatus"] == "STOPPED":
                    break
                time.sleep(5)
            else:
                raise RuntimeError("Task has not stopped; inspect task.json before cleanup")
        self.write("task.json", task)

    def deploy(self, local_path, expected_project, repository_name=None):
        local = json.loads(local_path.read_text())
        agent = local["agent"]
        assert agent in SPECS, "Agent has no migration verifier"
        assert local.get("test_mode", "sample_inventory") == SPECS[agent]["mode"], "Verification mode changed since local test"
        if "scenario_spec" in local:
            assert local["scenario_spec"] == SPECS[agent], "Scenario configuration changed since local test"
        smoke = Path(__file__).with_name(f"smoke_{agent}.py")
        image_tag = "intellisar-migration:" + agent
        assert local["status"] == "passed", "Run the local integration test first"
        assert local["smoke_sha256"] == hashlib.sha256(smoke.read_bytes()).hexdigest(), "Verifier changed since local test"
        images = {}
        for name, source, expected in [(agent, image_tag, local["image"]),
                                       ("redis", "redis:7-alpine", local["redis_image"])]:
            image = json.loads(command(["docker", "image", "inspect", source]))[0]
            assert image["Id"] == expected, f"{name} image changed since local test"
            assert image["Architecture"] == "arm64", "This task definition targets ARM64"
            images[name] = source
        identity = self.aws("sts", "get-caller-identity")
        assert identity["Account"] == expected_project, "AWS project does not match --expected-project"
        run_name = f"intellisar-{agent}-" + datetime.now(timezone.utc).strftime("%Y%m%dt%H%M%Sz") + "-" + uuid.uuid4().hex[:6]
        self.state = {"name": run_name, "agent": agent, "test_mode": local.get("test_mode", "sample_inventory"),
                      "project": expected_project, "profile": self.profile,
                      "region": self.region, "status": "preparing", "local_result": str(local_path.resolve()),
                      "local_image": local["image"], "verifier_sha256": local["smoke_sha256"]}
        self.save()
        self.write("identity.json", identity)
        self.write("plan.json", self.aws("freetier", "get-account-plan-state"))
        vpcs = self.aws("ec2", "describe-vpcs", {"Filters": [{"Name": "is-default", "Values": ["true"]}]})["Vpcs"]
        assert len(vpcs) == 1, "A default VPC is required for this isolated test"
        vpc = vpcs[0]["VpcId"]
        subnets = self.aws("ec2", "describe-subnets", {"Filters": [{"Name": "vpc-id", "Values": [vpc]},
                          {"Name": "default-for-az", "Values": ["true"]}]})["Subnets"]
        available = [s for s in subnets if s["State"] == "available" and s["AvailableIpAddressCount"] > 0]
        assert available, "No available default subnet"
        subnet = sorted(available, key=lambda s: s["AvailabilityZone"])[0]["SubnetId"]
        self.remember("network", {"vpc": vpc, "subnet": subnet, "inbound_rules": []})

        if repository_name:
            repo = self.aws("ecr", "describe-repositories", {"repositoryNames": [repository_name]})["repositories"][0]
        else:
            repo = self.aws("ecr", "create-repository", {"repositoryName": run_name,
                            "imageTagMutability": "IMMUTABLE", "imageScanningConfiguration": {"scanOnPush": True}})["repository"]
        self.remember("repository", repo["repositoryName"])
        self.remember("repository_created", not bool(repository_name))
        self.remember("repository_uri", repo["repositoryUri"])
        host = repo["repositoryUri"].split("/", 1)[0]
        docker_host = json.loads(command(["docker", "context", "inspect"]))[0]["Endpoints"]["docker"]["Host"]
        with tempfile.TemporaryDirectory(prefix="intellisar-docker-auth-") as auth:
            docker = ["docker", "--config", auth, "--host", docker_host]
            password = self.aws("ecr", "get-login-password", text=True)
            command(docker + ["login", "--username", "AWS", "--password-stdin", host], input=password)
            image_tags = {}
            for name, source in images.items():
                tag = name + "-" + uuid.uuid4().hex[:12] if repository_name else name
                image_tags[name] = tag
                target = f"{repo['repositoryUri']}:{tag}"
                command(["docker", "tag", source, target])
                push_log = self.directory / (name + "-push.log")
                with push_log.open("w") as handle:
                    pushed = subprocess.run(docker + ["push", target], cwd=ROOT, text=True,
                                            stdout=handle, stderr=subprocess.STDOUT, timeout=900)
                if pushed.returncode:
                    raise RuntimeError(f"Image push failed; inspect {push_log}")
        image_refs = {}
        for name in images:
            details = self.aws("ecr", "describe-images", {"repositoryName": repo["repositoryName"],
                               "imageIds": [{"imageTag": image_tags[name]}]})["imageDetails"][0]
            image_refs[name] = repo["repositoryUri"] + "@" + details["imageDigest"]
        self.remember("images", image_refs)
        self.remember("image_tags", image_tags)

        cluster = self.aws("ecs", "create-cluster", {"clusterName": run_name})["cluster"]
        self.remember("cluster_arn", cluster["clusterArn"])
        group = self.aws("ec2", "create-security-group", {"GroupName": run_name,
                         "Description": "IntelliSAR bounded migration test; no inbound access", "VpcId": vpc})
        self.remember("security_group", group["GroupId"])
        log_group = "/intellisar/migration/" + run_name
        self.aws("logs", "create-log-group", {"logGroupName": log_group})
        self.remember("log_group", log_group)
        self.aws("logs", "put-retention-policy", {"logGroupName": log_group, "retentionInDays": 7})
        trust = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow",
                 "Principal": {"Service": "ecs-tasks.amazonaws.com"}, "Action": "sts:AssumeRole",
                 "Condition": {"StringEquals": {"aws:SourceAccount": expected_project},
                               "ArnLike": {"aws:SourceArn": f"arn:aws:ecs:{self.region}:{expected_project}:*"}}}]}
        role = self.aws("iam", "create-role", {"RoleName": run_name, "AssumeRolePolicyDocument": json.dumps(trust)})["Role"]
        self.remember("role_name", run_name)
        self.remember("role_arn", role["Arn"])
        policy = {"Version": "2012-10-17", "Statement": [
            {"Effect": "Allow", "Action": "ecr:GetAuthorizationToken", "Resource": "*"},
            {"Effect": "Allow", "Action": ["ecr:BatchCheckLayerAvailability", "ecr:GetDownloadUrlForLayer", "ecr:BatchGetImage"], "Resource": repo["repositoryArn"]},
            {"Effect": "Allow", "Action": ["logs:CreateLogStream", "logs:PutLogEvents"], "Resource": f"arn:aws:logs:{self.region}:{expected_project}:log-group:{log_group}:*"},
        ]}
        self.aws("iam", "put-role-policy", {"RoleName": run_name, "PolicyName": "PullTestImagesAndWriteLogs", "PolicyDocument": json.dumps(policy)})
        self.remember("role_policy", "PullTestImagesAndWriteLogs")
        logging = {"logDriver": "awslogs", "options": {"awslogs-group": log_group,
                   "awslogs-region": self.region, "awslogs-stream-prefix": "test", "mode": "blocking"}}
        environment = [{"name": "REDIS_URL", "value": "redis://127.0.0.1:6379"}]
        environment += [{"name": key, "value": value}
                        for key, value in environment_for(agent, "127.0.0.1").items()]
        assert local["smoke_sha256"] == hashlib.sha256(smoke.read_bytes()).hexdigest(), "Verifier changed during upload"
        definition = {
            "family": run_name, "networkMode": "awsvpc", "requiresCompatibilities": ["FARGATE"],
            "cpu": SPECS[agent]["cpu"], "memory": SPECS[agent]["memory"], "executionRoleArn": role["Arn"],
            "runtimePlatform": {"cpuArchitecture": "ARM64", "operatingSystemFamily": "LINUX"},
            "containerDefinitions": [
                {"name": "redis", "image": image_refs["redis"], "essential": True, "stopTimeout": 5,
                 "command": ["redis-server", "--save", "", "--appendonly", "no"], "logConfiguration": logging,
                 "healthCheck": {"command": ["CMD", "redis-cli", "ping"], "interval": 5, "timeout": 2, "retries": 3, "startPeriod": 5}},
                {"name": agent, "image": image_refs[agent], "essential": True, "stopTimeout": 5,
                 "dependsOn": [{"containerName": "redis", "condition": "HEALTHY"}],
                 "environment": environment, "logConfiguration": logging},
                {"name": "verifier", "image": image_refs[agent], "essential": True, "stopTimeout": 5,
                 "dependsOn": [{"containerName": agent, "condition": "START"}],
                 "environment": environment,
                 "command": ["python", "-u", "-c", smoke.read_text()], "logConfiguration": logging},
            ],
        }
        self.write("task-definition-input.json", definition)
        task_definition = self.aws("ecs", "register-task-definition", definition)["taskDefinition"]
        self.remember("task_definition", task_definition["taskDefinitionArn"])
        print(f"Prepared AWS resources: {self.directory / 'state.json'}", flush=True)
        # New execution-role policies can need a brief propagation interval.
        time.sleep(10)
        run_input = {
            "cluster": cluster["clusterArn"], "taskDefinition": task_definition["taskDefinitionArn"],
            "launchType": "FARGATE", "platformVersion": "LATEST", "count": 1,
            "networkConfiguration": {"awsvpcConfiguration": {"subnets": [subnet],
               "securityGroups": [group["GroupId"]], "assignPublicIp": "ENABLED"}},
        }
        self.write("run-task-input.json", run_input)
        response = self.aws("ecs", "run-task", {**run_input, "clientToken": run_name})
        self.write("run-task.json", response)
        assert not response.get("failures"), response.get("failures")
        task_arn = self.remember("task_arn", response["tasks"][0]["taskArn"])
        self.remember("status", "running")
        print(f"Running {task_arn}", flush=True)
        deadline = time.monotonic() + 600
        previous = None
        while time.monotonic() < deadline:
            task = self.aws("ecs", "describe-tasks", {"cluster": cluster["clusterArn"], "tasks": [task_arn]})["tasks"][0]
            self.write("task.json", task)
            if task["lastStatus"] != previous:
                print("Task " + task["lastStatus"], flush=True)
                previous = task["lastStatus"]
            if task["lastStatus"] == "STOPPED":
                break
            time.sleep(5)
        else:
            raise TimeoutError("Fargate task exceeded the 10-minute limit")
        for _ in range(5):
            logs = self.archive_logs()
            markers = [line.removeprefix("MIGRATION_RESULT ") for line in logs if line.startswith("MIGRATION_RESULT ")]
            if markers and self.state["logs_archived"]:
                break
            time.sleep(3)
        exits = {c["name"]: c.get("exitCode") for c in task["containers"]}
        self.remember("container_exit_codes", exits)
        assert exits.get("verifier") == 0, f"Verifier failed: {exits}; inspect saved logs"
        assert markers, "No verification result in CloudWatch logs"
        verification = json.loads(markers[-1])
        assert verification["status"] == "passed"
        self.write("verification.json", verification)
        self.remember("status", "passed")
        print(json.dumps({"status": "passed", "evidence": str(self.directory / 'verification.json')}), flush=True)

    def cleanup(self):
        if self.state.get("cleanup_status") == "complete":
            print("Cleanup already complete", flush=True)
            return
        identity = self.aws("sts", "get-caller-identity")
        assert identity["Account"] == self.state["project"], "Refusing cleanup in a different AWS project"
        self.stop_task()
        if "task_arn" in self.state and not self.state.get("logs_archived"):
            self.archive_logs()
            assert self.state.get("logs_archived"), "Preserve CloudWatch logs until they have been archived"
        operations = [
            ("task_definition", "ecs", "deregister-task-definition", lambda x: {"taskDefinition": x}),
            ("cluster_arn", "ecs", "delete-cluster", lambda x: {"cluster": x}),
            ("security_group", "ec2", "delete-security-group", lambda x: {"GroupId": x}),
            ("role_policy", "iam", "delete-role-policy", lambda x: {"RoleName": self.state["role_name"], "PolicyName": x}),
            ("role_name", "iam", "delete-role", lambda x: {"RoleName": x}),
            ("repository", "ecr", "delete-repository", lambda x: {"repositoryName": x, "force": True}),
            ("log_group", "logs", "delete-log-group", lambda x: {"logGroupName": x}),
        ]
        completed = self.state.setdefault("cleanup_completed", [])
        for key, service, operation, payload in operations:
            if key not in self.state or key in completed:
                continue
            if key == "repository" and not self.state.get("repository_created", True):
                print("Kept reused repository " + self.state[key], flush=True)
                continue
            for attempt in range(15):
                try:
                    self.aws(service, operation, payload(self.state[key]))
                    break
                except RuntimeError as exc:
                    if key == "security_group" and "DependencyViolation" in str(exc) and attempt < 14:
                        time.sleep(5)
                    else:
                        raise
            completed.append(key)
            self.save()
            print("Removed " + key, flush=True)
        self.remember("cleanup_status", "complete")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["run", "cleanup"])
    parser.add_argument("--profile", default="intellisar")
    parser.add_argument("--region", default="us-east-2", choices=["us-east-2"])
    parser.add_argument("--expected-project")
    parser.add_argument("--local-result", type=Path)
    parser.add_argument("--repository", help="Reuse an existing ECR repository; cleanup will preserve it")
    parser.add_argument("--run-dir", type=Path)
    options = parser.parse_args()
    # Prefer the toolkit-enabled user-local CLI installed during setup.
    os.environ["PATH"] = str(Path.home() / ".local/bin") + os.pathsep + os.environ.get("PATH", "")
    if options.action == "cleanup":
        if options.run_dir is None:
            parser.error("cleanup requires --run-dir")
        state = json.loads((options.run_dir / "state.json").read_text())
        migration = Migration(options.run_dir, state["profile"], state["region"])
        migration.state = state
        migration.cleanup()
        return
    if options.local_result is None or options.expected_project is None:
        parser.error("run requires --local-result and --expected-project")
    agent = json.loads(options.local_result.read_text())["agent"]
    directory = Path(__file__).with_name("runs") / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + f"-{agent}-aws")
    directory.mkdir(parents=True)
    migration = Migration(directory, options.profile, options.region)
    print(f"Evidence: {directory}", flush=True)
    try:
        migration.deploy(options.local_result, options.expected_project, options.repository)
    except Exception as exc:
        migration.remember("status", "failed")
        migration.remember("error", str(exc))
        raise
    finally:
        migration.stop_task()
        if migration.state.get("task_arn") and not migration.state.get("logs_archived"):
            migration.archive_logs()


if __name__ == "__main__":
    main()

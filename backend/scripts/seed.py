"""Seed the environment: AWS resources (local emulator only; SAM owns them in the cloud) and test users.

  MYNER_ENV=local  creates buckets, table, queue, bus + rule, scheduler role and secret (idempotent),
                   then syncs every fixture user's bank data into their agent.db
  MYNER_ENV=cloud  only syncs fixture users (resources come from template.yaml)

--connect also publishes bank.connected for each user, which wakes their agent (uses the LLM).
"""

from __future__ import annotations

import argparse
import json
import os
import sys

import boto3

from myner.api import memory as memory_routes
from myner.config import Settings
from myner.container import build

ALLOW_SEND = {
    "Version": "2012-10-17",
    "Statement": [
        {
            "Effect": "Allow",
            "Principal": {"Service": ["events.amazonaws.com", "scheduler.amazonaws.com"]},
            "Action": "sqs:SendMessage",
            "Resource": "{arn}",
        }
    ],
}


def ensure_resources(s: Settings) -> list[tuple[str, str]]:
    session = boto3.Session(region_name=s.region)
    log: list[tuple[str, str]] = []

    s3 = session.client("s3")
    existing = {b["Name"] for b in s3.list_buckets().get("Buckets", [])}
    for label, bucket in (("s3 bucket", s.bucket), ("s3 memory bucket", s.memory_bucket)):
        if bucket in existing:
            log.append((label, "exists"))
        else:
            s3.create_bucket(Bucket=bucket)
            log.append((label, "created"))
        s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})

    ddb = session.client("dynamodb")
    if s.table in ddb.list_tables()["TableNames"]:
        log.append(("dynamodb table", "exists"))
    else:
        ddb.create_table(
            TableName=s.table,
            AttributeDefinitions=[
                {"AttributeName": "pk", "AttributeType": "S"},
                {"AttributeName": "sk", "AttributeType": "S"},
            ],
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
            BillingMode="PAY_PER_REQUEST",
        )
        ddb.get_waiter("table_exists").wait(TableName=s.table)
        log.append(("dynamodb table", "created"))
    ttl = ddb.describe_time_to_live(TableName=s.table)["TimeToLiveDescription"]
    if ttl.get("TimeToLiveStatus") not in ("ENABLED", "ENABLING"):
        ddb.update_time_to_live(
            TableName=s.table, TimeToLiveSpecification={"Enabled": True, "AttributeName": "expires_at"}
        )

    sqs = session.client("sqs")
    urls = sqs.list_queues(QueueNamePrefix=s.wake_queue).get("QueueUrls", [])
    url = next((u for u in urls if u.endswith("/" + s.wake_queue)), None)
    log.append(("sqs queue", "exists" if url else "created"))
    url = url or sqs.create_queue(QueueName=s.wake_queue, Attributes={"VisibilityTimeout": "900"})["QueueUrl"]
    arn = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    sqs.set_queue_attributes(QueueUrl=url, Attributes={"Policy": json.dumps(ALLOW_SEND).replace("{arn}", arn)})

    events = session.client("events")
    if s.event_bus in {b["Name"] for b in events.list_event_buses()["EventBuses"]}:
        log.append(("eventbridge bus", "exists"))
    else:
        events.create_event_bus(Name=s.event_bus)
        log.append(("eventbridge bus", "created"))
    events.put_rule(
        Name="wake-on-bank-events",
        EventBusName=s.event_bus,
        EventPattern=json.dumps({"source": ["myner.bank"]}),
        State="ENABLED",
    )
    events.put_targets(Rule="wake-on-bank-events", EventBusName=s.event_bus, Targets=[{"Id": "agent-wake", "Arn": arn}])

    iam = session.client("iam")
    trust = {
        "Version": "2012-10-17",
        "Statement": [
            {"Effect": "Allow", "Principal": {"Service": "scheduler.amazonaws.com"}, "Action": "sts:AssumeRole"}
        ],
    }
    try:
        iam.get_role(RoleName=s.scheduler_role)
        log.append(("scheduler role", "exists"))
    except iam.exceptions.NoSuchEntityException:
        iam.create_role(RoleName=s.scheduler_role, AssumeRolePolicyDocument=json.dumps(trust))
        log.append(("scheduler role", "created"))
    iam.put_role_policy(
        RoleName=s.scheduler_role,
        PolicyName="send-to-agent-wake",
        PolicyDocument=json.dumps(
            {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "sqs:SendMessage", "Resource": arn}]}
        ),
    )

    sm = session.client("secretsmanager")
    key = os.environ.get("DEEPSEEK_API_KEY") or "placeholder-set-DEEPSEEK_API_KEY"
    try:
        sm.describe_secret(SecretId=s.deepseek_secret)
        sm.put_secret_value(SecretId=s.deepseek_secret, SecretString=key)
        log.append(("deepseek secret", "updated"))
    except sm.exceptions.ResourceNotFoundException:
        sm.create_secret(Name=s.deepseek_secret, SecretString=key)
        log.append(("deepseek secret", "created"))
    return log


def seed_users(s: Settings, *, connect: bool) -> list[tuple[str, str]]:
    c = build(s)
    log = []
    for user in c.bank.users():
        co = c.agent_dbs.checkout(user)
        try:
            conn = co.connect()
            result = c.broker.sync(user, conn)
            conn.close()
            c.agent_dbs.commit(co)
        finally:
            c.agent_dbs.release(co)
        name = c.bank.display_name(user)
        if name:  # the pseudonymiser masks it before any text reaches an LLM
            memory_routes.write(c, user, lambda m, n=name: m.set_setting("display_name", n))
        log.append((f"user {user}", f"{len(result.new)} new transactions"))
        if connect:
            c.bus.publish("myner.bank", "bank.connected", {"user_id": user, "transactions": len(result.new)})
    return log


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--connect", action="store_true", help="publish bank.connected to wake each agent")
    args = p.parse_args()
    s = Settings.from_env()
    if s.env == "memory":
        sys.exit("seed.py targets MYNER_ENV=local or cloud; memory mode needs no seeding")
    log = ensure_resources(s) if s.env == "local" else []
    log += seed_users(s, connect=args.connect)
    for name, state in log:
        print(f"{name:18} {state}")


if __name__ == "__main__":
    main()

"""boto3 adapters, used unchanged for MYNER_ENV=local (AWS Emulator) and MYNER_ENV=cloud (real AWS).

Local vs cloud differ only in environment: scripts/emulator_env.sh sets AWS_ENDPOINT_URL, the
emulator's rotating credentials and its CA bundle, and boto3 picks them up by itself.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from functools import cached_property
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from myner.models import WakeMessage, parse_wake
from myner.ports import ConflictError, Received

_CONFIG = Config(retries={"max_attempts": 3, "mode": "standard"})


def _code(err: ClientError) -> str:
    return err.response.get("Error", {}).get("Code", "")


class S3BlobStore:
    def __init__(self, session: boto3.Session, bucket: str) -> None:
        self.s3 = session.client("s3", config=_CONFIG)
        self.bucket = bucket

    def get(self, key: str) -> tuple[bytes, str] | None:
        try:
            obj = self.s3.get_object(Bucket=self.bucket, Key=key)
        except ClientError as e:
            if _code(e) in ("NoSuchKey", "404"):
                return None
            raise
        return obj["Body"].read(), obj["ETag"]

    def etag(self, key: str) -> str | None:
        try:
            return self.s3.head_object(Bucket=self.bucket, Key=key)["ETag"]
        except ClientError as e:
            if _code(e) in ("NoSuchKey", "404", "NotFound"):
                return None
            raise

    def put(self, key: str, data: bytes, *, if_match: str | None = None, if_absent: bool = False) -> str:
        kwargs: dict[str, Any] = {"Bucket": self.bucket, "Key": key, "Body": data}
        if if_match is not None:
            kwargs["IfMatch"] = if_match
        if if_absent:
            kwargs["IfNoneMatch"] = "*"
        try:
            return self.s3.put_object(**kwargs)["ETag"]
        except ClientError as e:
            if _code(e) in ("PreconditionFailed", "ConditionalRequestConflict", "412", "409"):
                raise ConflictError(key) from e
            raise

    def list(self, prefix: str) -> list[str]:
        keys: list[str] = []
        for page in self.s3.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix):
            keys += [o["Key"] for o in page.get("Contents", [])]
        return sorted(keys)

    def delete(self, key: str) -> None:
        self.s3.delete_object(Bucket=self.bucket, Key=key)


def _plain(value: Any) -> Any:
    """DynamoDB returns numbers as Decimal; hand the core plain ints and floats."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def _dynamo(value: Any) -> Any:
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: _dynamo(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_dynamo(v) for v in value]
    return value


class DynamoStateStore:
    """Expiry is checked on read: DynamoDB TTL deletes lag by minutes to days."""

    def __init__(self, session: boto3.Session, table: str) -> None:
        self.table = session.resource("dynamodb", config=_CONFIG).Table(table)

    @staticmethod
    def _live(item: dict | None) -> dict | None:
        if not item:
            return None
        exp = item.get("expires_at")
        if exp is not None and float(exp) <= datetime.now(UTC).timestamp():
            return None
        return _plain(item)

    def get(self, pk: str, sk: str) -> dict[str, Any] | None:
        return self._live(self.table.get_item(Key={"pk": pk, "sk": sk}, ConsistentRead=True).get("Item"))

    def put(self, item: dict[str, Any], *, if_absent: bool = False) -> None:
        kwargs: dict[str, Any] = {"Item": _dynamo(item)}
        if if_absent:
            # An expired-but-not-yet-deleted item counts as absent.
            kwargs["ConditionExpression"] = "attribute_not_exists(pk) OR expires_at < :now"
            kwargs["ExpressionAttributeValues"] = {":now": int(datetime.now(UTC).timestamp())}
        try:
            self.table.put_item(**kwargs)
        except ClientError as e:
            if _code(e) == "ConditionalCheckFailedException":
                raise ConflictError(f"{item['pk']}/{item['sk']}") from e
            raise

    def query(self, pk: str, sk_prefix: str = "", *, limit: int = 100, newest_first: bool = True) -> list[dict]:
        from boto3.dynamodb.conditions import Key

        cond = Key("pk").eq(pk)
        if sk_prefix:
            cond = cond & Key("sk").begins_with(sk_prefix)
        resp = self.table.query(KeyConditionExpression=cond, ScanIndexForward=not newest_first, Limit=limit)
        return [i for i in (self._live(x) for x in resp.get("Items", [])) if i]

    def delete(self, pk: str, sk: str) -> None:
        self.table.delete_item(Key={"pk": pk, "sk": sk})

    def increment(self, pk: str, sk: str, *, by: int = 1, expires_at: int | None = None) -> int:
        expr, values = "ADD n :by", {":by": by}
        if expires_at is not None:
            expr += " SET expires_at = :exp"
            values[":exp"] = expires_at
        resp = self.table.update_item(
            Key={"pk": pk, "sk": sk},
            UpdateExpression=expr,
            ExpressionAttributeValues=values,
            ReturnValues="UPDATED_NEW",
        )
        return int(resp["Attributes"]["n"])


class SqsWakeQueue:
    def __init__(self, session: boto3.Session, queue_name: str) -> None:
        self.sqs = session.client("sqs", config=_CONFIG)
        self.queue_name = queue_name

    @cached_property
    def url(self) -> str:
        return self.sqs.get_queue_url(QueueName=self.queue_name)["QueueUrl"]

    @cached_property
    def arn(self) -> str:
        attrs = self.sqs.get_queue_attributes(QueueUrl=self.url, AttributeNames=["QueueArn"])
        return attrs["Attributes"]["QueueArn"]

    def send(self, message: WakeMessage, *, delay_s: int = 0) -> None:
        self.sqs.send_message(QueueUrl=self.url, MessageBody=message.model_dump_json(), DelaySeconds=min(delay_s, 900))

    def receive(self, *, max_messages: int = 1, wait_s: int = 10) -> list[Received]:
        resp = self.sqs.receive_message(QueueUrl=self.url, MaxNumberOfMessages=max_messages, WaitTimeSeconds=wait_s)
        return [Received(parse_wake(m["Body"]), m["ReceiptHandle"]) for m in resp.get("Messages", [])]

    def ack(self, receipt: str) -> None:
        self.sqs.delete_message(QueueUrl=self.url, ReceiptHandle=receipt)


class EventBridgeBus:
    def __init__(self, session: boto3.Session, bus_name: str) -> None:
        self.events = session.client("events", config=_CONFIG)
        self.bus_name = bus_name

    def publish(self, source: str, detail_type: str, detail: dict[str, Any]) -> None:
        resp = self.events.put_events(
            Entries=[
                {
                    "Source": source,
                    "DetailType": detail_type,
                    "Detail": json.dumps(detail, default=str),
                    "EventBusName": self.bus_name,
                }
            ]
        )
        if resp.get("FailedEntryCount"):
            raise RuntimeError(f"put_events failed: {resp['Entries']}")


class EventBridgeScheduler:
    """One-shot at() schedules that put the WakeMessage on the wake queue, then delete themselves."""

    def __init__(self, session: boto3.Session, queue: SqsWakeQueue, role: str, group: str = "default") -> None:
        self.scheduler = session.client("scheduler", config=_CONFIG)
        self.iam = session.client("iam", config=_CONFIG)
        self.queue = queue
        self.role = role
        self.group = group

    @cached_property
    def role_arn(self) -> str:
        if self.role.startswith("arn:"):
            return self.role
        return self.iam.get_role(RoleName=self.role)["Role"]["Arn"]

    def schedule_once(self, name: str, at: datetime, message: WakeMessage) -> None:
        when = at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")
        try:
            self.scheduler.create_schedule(
                Name=name,
                GroupName=self.group,
                ScheduleExpression=f"at({when})",
                ScheduleExpressionTimezone="UTC",
                FlexibleTimeWindow={"Mode": "OFF"},
                ActionAfterCompletion="DELETE",
                Target={"Arn": self.queue.arn, "RoleArn": self.role_arn, "Input": message.model_dump_json()},
            )
        except ClientError as e:
            if _code(e) == "ConflictException":
                raise ConflictError(name) from e
            raise

    def cancel(self, name: str) -> None:
        try:
            self.scheduler.delete_schedule(Name=name, GroupName=self.group)
        except ClientError as e:
            if _code(e) != "ResourceNotFoundException":
                raise


class SecretsManagerStore:
    def __init__(self, session: boto3.Session) -> None:
        self.sm = session.client("secretsmanager", config=_CONFIG)

    def get(self, name: str) -> str | None:
        try:
            return self.sm.get_secret_value(SecretId=name).get("SecretString")
        except ClientError as e:
            if _code(e) == "ResourceNotFoundException":
                return None
            raise

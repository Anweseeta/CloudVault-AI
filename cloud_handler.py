"""AWS Lambda entry points. One private, IAM-authenticated project workspace."""
import json
import logging
import os
import time
from pathlib import Path
from urllib.parse import unquote_plus
from uuid import uuid4

import boto3
from botocore.exceptions import ClientError
from intelligence import extract, analyze, sensitive, TEXT_TYPES

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
s3 = boto3.client("s3")
table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
bucket = os.environ["BUCKET_NAME"]
MAX_BYTES = 12 * 1024 * 1024


def response(status, body):
    return {"statusCode": status, "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
            "body": json.dumps(body, default=str)}


def api(event, context):
    route = event.get("routeKey")
    try:
        if route == "GET /files":
            items = table.scan(Limit=100)["Items"]
            return response(200, {"files": items})
        if route == "POST /files":
            body = json.loads(event.get("body") or "{}")
            name = Path(str(body.get("name", ""))).name[:180]
            if Path(name).suffix.lower() not in TEXT_TYPES | {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
                return response(400, {"error": "Unsupported file type"})
            file_id = uuid4().hex
            key = f"documents/{file_id}"
            table.put_item(Item={"id": file_id, "name": name, "key": key, "status": "Pending",
                                "created": int(time.time()), "size": 0, "consent": body.get("consent") is True})
            post = s3.generate_presigned_post(bucket, key, Conditions=[["content-length-range", 1, MAX_BYTES]], ExpiresIn=300)
            return response(201, {"id": file_id, "upload": post})
        if route == "GET /files/{id}/download":
            file_id = event["pathParameters"]["id"]
            item = table.get_item(Key={"id": file_id}).get("Item")
            if not item or not item.get("version_id"):
                return response(404, {"error": "File unavailable"})
            url = s3.generate_presigned_url("get_object", Params={"Bucket": bucket, "Key": item["key"],
                "VersionId": item["version_id"], "ResponseContentDisposition": "attachment"}, ExpiresIn=300)
            return response(200, {"url": url, "name": item["name"]})
        return response(404, {"error": "Unknown route"})
    except (ValueError, TypeError):
        return response(400, {"error": "Invalid request"})
    except ClientError:
        logger.exception("AWS operation failed")
        return response(500, {"error": "Cloud operation failed"})


def process(event, context):
    for entry in event["Records"]:
        key = unquote_plus(entry["s3"]["object"]["key"])
        file_id = key.split("/")[-1]
        item = table.get_item(Key={"id": file_id}, ConsistentRead=True).get("Item")
        if not item or item["key"] != key:
            continue
        # Conditional transition prevents duplicate S3 events from processing twice.
        try:
            table.update_item(Key={"id": file_id}, UpdateExpression="SET #s=:processing",
                ConditionExpression="#s=:pending OR #s=:failed",
                ExpressionAttributeNames={"#s":"status"},
                ExpressionAttributeValues={":processing":"Processing",":pending":"Pending",":failed":"Failed"})
        except ClientError as err:
            if err.response["Error"]["Code"] == "ConditionalCheckFailedException":
                continue
            raise
        start = time.monotonic()
        try:
            version = entry["s3"]["object"]["versionId"]
            obj = s3.get_object(Bucket=bucket, Key=key, VersionId=version)
            if obj["ContentLength"] > MAX_BYTES:
                raise ValueError("File too large")
            with obj["Body"] as stream:
                data = stream.read(MAX_BYTES + 1)
            if Path(item["name"]).suffix.lower() in TEXT_TYPES:
                chunks = extract(item["name"], data)
                flags = sensitive(chunks)
                result = analyze(chunks) if item.get("consent") and not flags and os.getenv("GROQ_API_KEY") else {}
            else:
                flags, result = [], {}
            table.update_item(Key={"id":file_id},UpdateExpression="SET #s=:s, #z=:z, analysis=:a, flags=:f, duration_ms=:d, version_id=:v",
                ExpressionAttributeNames={"#s":"status","#z":"size"},
                ExpressionAttributeValues={":s":"Completed",":z":len(data),":a":result,":f":flags,":d":int((time.monotonic()-start)*1000),":v":version})
            logger.info("Processed %s", file_id)
        except Exception:
            logger.exception("Processing failed for %s",file_id)
            table.update_item(Key={"id":file_id},UpdateExpression="SET #s=:s",ExpressionAttributeNames={"#s":"status"},
                              ExpressionAttributeValues={":s":"Failed"})
            raise

import importlib
import io
import json
import sys
from unittest.mock import MagicMock, patch


def test_cloud_event_pipeline(monkeypatch):
    monkeypatch.setenv("TABLE_NAME", "test-table")
    monkeypatch.setenv("BUCKET_NAME", "test-bucket")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    s3, table = MagicMock(), MagicMock()
    with patch("boto3.client", return_value=s3), patch("boto3.resource") as resource:
        resource.return_value.Table.return_value = table
        sys.modules.pop("cloud_handler", None)
        handler = importlib.import_module("cloud_handler")
    s3.generate_presigned_post.return_value = {"url":"https://example.invalid","fields":{}}
    result = handler.api({"routeKey":"POST /files","body":json.dumps({"name":"notes.txt"})}, None)
    assert result["statusCode"] == 201
    file_id = json.loads(result["body"])["id"]
    item = table.put_item.call_args.kwargs["Item"]
    assert item["status"] == "Pending"
    table.get_item.return_value = {"Item":item}
    s3.get_object.return_value = {"ContentLength":9,"Body":io.BytesIO(b"AWS notes")}
    handler.process({"Records":[{"s3":{"object":{"key":"documents/"+file_id,"versionId":"v1"}}}]},None)
    values = table.update_item.call_args.kwargs["ExpressionAttributeValues"]
    assert values[":s"] == "Completed"
    assert values[":v"] == "v1"
    assert values[":z"] == 9

import io
import json
import os
import tempfile
from unittest.mock import patch

import pytest

data_dir = tempfile.TemporaryDirectory()
os.environ["CLOUDVAULT_DATA"] = data_dir.name
from app import app, database
from intelligence import extract, retrieve, sensitive


def test_retrieval():
    chunks = extract("notes.txt", b"Lambda is serverless. S3 stores objects.")
    assert retrieve("What stores objects?", chunks)
    assert sensitive([{"text":"Contact test@example.com"}])
    assert not retrieve("unrelated", chunks)


def test_workspace():
    client = app.test_client()
    assert client.get("/").status_code == 200
    assert client.get("/cloud").status_code == 200
    response = client.post("/upload", data={"file":(io.BytesIO(b"Lambda is serverless."),"notes.txt")}, follow_redirects=True)
    assert b"notes.txt" in response.data
    with database() as db:
        file_id = db.execute("SELECT id FROM files").fetchone()["id"]
    assert client.get("/files/"+file_id).data == b"Lambda is serverless."
    assert client.get("/files/"+file_id+"/detail").status_code == 200
    with patch("app.analyze",return_value={"summary":"AWS notes","category":"Technical","keywords":["Lambda"]}):
        assert b"AWS notes" in client.post("/files/"+file_id+"/summarize",data={"consent":"yes"},follow_redirects=True).data
    with patch("intelligence.groq_json",return_value={"answer":"Serverless","citations":[1]}):
        response = client.post("/assistant",data={"question":"What is Lambda?","ids":file_id,"consent":"yes"})
        assert b"Serverless" in response.data and b"notes.txt" in response.data
    client.post("/files/"+file_id+"/manage",data={"action":"delete"})
    assert client.get("/files/"+file_id).status_code == 404
    client.post("/files/"+file_id+"/manage",data={"action":"restore"})
    assert client.get("/files/"+file_id).status_code == 200
    with patch.dict(os.environ,{"CLOUDVAULT_API_URL":"https://example.invalid"}), patch("cloud_client.call",return_value={"files":[{"name":"cloud.pdf","status":"Completed","size":10,"id":"test"}]}):
        assert b"cloud.pdf" in client.get("/cloud").data

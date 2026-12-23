"""IAM-signed API requests using the local AWS credential provider chain."""
import json
import os

import boto3
import httpx
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest


def call(method, path, body=None):
    endpoint = os.environ["CLOUDVAULT_API_URL"].rstrip("/")
    session = boto3.Session(region_name=os.getenv("AWS_REGION", "ap-south-1"))
    credentials = session.get_credentials()
    if credentials is None:
        raise ValueError("Configure AWS CLI credentials first.")
    raw = json.dumps(body).encode() if body else None
    request = AWSRequest(method=method, url=endpoint+path, data=raw, headers={"Content-Type":"application/json"})
    SigV4Auth(credentials.get_frozen_credentials(), "execute-api", session.region_name).add_auth(request)
    response = httpx.request(method, request.url, content=raw, headers=dict(request.headers), timeout=30)
    response.raise_for_status()
    return response.json()


def upload(name, data, consent=False):
    result = call("POST", "/files", {"name":name, "consent":consent})
    post = result["upload"]
    response = httpx.post(post["url"], data=post["fields"], files={"file":(name,data)}, timeout=60)
    response.raise_for_status()
    return result["id"]

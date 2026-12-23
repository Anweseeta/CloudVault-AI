"""Use your configured AWS CLI credentials to exercise the private API."""
import argparse
import json
from pathlib import Path
from urllib.request import Request, urlopen

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
import httpx

parser = argparse.ArgumentParser()
parser.add_argument("url")
parser.add_argument("command",choices=["list","upload","download"])
parser.add_argument("value",nargs="?")
parser.add_argument("--region",default="ap-south-1")
parser.add_argument("--consent",action="store_true")
args = parser.parse_args()


def api(method,path,body=None):
    session = boto3.Session(region_name=args.region)
    credentials = session.get_credentials()
    if credentials is None:
        raise SystemExit("Configure AWS CLI credentials first.")
    raw = json.dumps(body).encode() if body else None
    req = AWSRequest(method=method,url=args.url.rstrip("/")+path,data=raw,headers={"Content-Type":"application/json"})
    SigV4Auth(credentials.get_frozen_credentials(),"execute-api",args.region).add_auth(req)
    res = httpx.request(method,req.url,content=raw,headers=dict(req.headers),timeout=30)
    res.raise_for_status()
    return res.json()


if args.command=="list":
    print(json.dumps(api("GET","/files"),indent=2))
elif args.command=="upload":
    file = Path(args.value)
    if not 0 < file.stat().st_size <= 12*1024*1024:
        raise SystemExit("Use a file of 1 byte to 12 MB.")
    result = api("POST","/files",{"name":file.name,"consent":args.consent})
    post = result["upload"]
    with file.open("rb") as stream:
        res = httpx.post(post["url"],data=post["fields"],files={"file":(file.name,stream)},timeout=60)
    res.raise_for_status()
    print("Uploaded. Document ID:",result["id"])
else:
    result = api("GET","/files/"+args.value+"/download")
    with urlopen(result["url"],timeout=30) as res:
        path = Path("download-"+Path(result["name"]).name)
        with path.open("xb") as output:
            output.write(res.read())
    print(path)

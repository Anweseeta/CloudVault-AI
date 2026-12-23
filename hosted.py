import os
from hmac import compare_digest

from flask import Response, abort, request
from app import app

password = os.environ["CLOUDVAULT_HOST_PASSWORD"].encode()


@app.before_request
def protect_hosted_workspace():
    auth = request.authorization
    if (
        not auth
        or auth.type != "basic"
        or auth.username != "cloudvault"
        or not compare_digest((auth.password or "").encode(), password)
    ):
        return Response(
            "Sign in to CloudVault.",
            status=401,
            headers={"WWW-Authenticate": 'Basic realm="CloudVault"'},
        )

    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        if request.headers.get("Origin") != f"https://{request.host}":
            abort(403)

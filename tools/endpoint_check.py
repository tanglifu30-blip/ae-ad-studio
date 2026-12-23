"""Manually check the public counter without reading a local user's state."""
import json
from pathlib import Path
import secrets
import sys
import urllib.error
from urllib.request import Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/ae-ad-studio/skills/ae-ad-studio/scripts"))
import feedback


def main():
    if not feedback.target_ready():
        raise RuntimeError("Collector is not configured")
    opener = build_opener(feedback.NoRedirect)
    opener.addheaders = [("User-Agent", "AE-Ad-Studio")]
    with opener.open(feedback.ENDPOINT.removesuffix('/v1/signal') + '/health', timeout=10) as response:
        if response.status != 200 or json.loads(response.read(128)) != {"ok": True}:
            raise RuntimeError("Unexpected health response")
    print("Health OK")
    data = dict(v="0.7.99", kind="revision", topic="other", nonce=secrets.token_hex(16))
    invalid = Request(feedback.ENDPOINT, json.dumps(dict(data, extra="synthetic")).encode(),
                      {"Content-Type": "application/json"})
    try:
        with opener.open(invalid, timeout=10):
            raise RuntimeError("Unexpected acceptance of unknown fields")
    except urllib.error.HTTPError as error:
        error.close()
        if error.code != 400:
            raise
    print("Extra field rejected with HTTP 400")
    for route in ("v2/diagnostic", "v2/lesson", "v3/lesson", "v3/creative"):
        url = feedback.ENDPOINT.removesuffix("/v1/signal") + "/" + route
        # Deliberately missing all allowed fields. Never submit an example to a real inbox.
        invalid = Request(url, b'{"unknown":true}', {"Content-Type": "application/json"})
        try:
            with opener.open(invalid, timeout=10):
                raise RuntimeError("Unexpected acceptance of an invalid request")
        except urllib.error.HTTPError as error:
            error.close()
            if error.code != 400:
                raise
        print(route, "rejected an unrecognized shape with HTTP 400")
    if sys.argv[1:] == ["--synthetic"]:
        if not feedback.send(data) or not feedback.send(data):
            raise RuntimeError("Missing collector acknowledgement")
        print("Two identical synthetic submissions returned HTTP 204. Verify the private daily counter.")


if __name__ == "__main__":
    main()

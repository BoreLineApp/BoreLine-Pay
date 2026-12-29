"""Verify a BoreLine webhook before acting on it.

BoreLine signs every webhook so you can confirm it genuinely came from BoreLine
and not an impostor. The pattern below is standard HMAC-SHA256: compute an HMAC
of the RAW request body with your webhook secret, then compare it in constant
time against the signature in the request headers.

Your Webhook Secret is on the dashboard Settings page (separate from your API
key). BoreLine sends the signature in X-BoreLine-Sig.

Replays: a valid signature alone does not stop someone who captured a real
webhook from sending it to you again. So this example also
  1. rejects a webhook whose SIGNED timestamp (the "timestamp" field in the
     body) is more than 5 minutes from your clock. Do not use the
     X-BoreLine-Time header for this: it is not covered by the signature.
     Every delivery attempt, retries included, is signed with a fresh time.
  2. handles each (invoice_id, event) pair once. Use your database for this in
     production; the in-memory set below is only for the example.

This example uses only the standard library (http.server) so it runs as-is.
In production use your real web framework (Flask, Django, FastAPI, ...).

    BORELINE_WEBHOOK_SECRET=your_webhook_secret python verify_webhook.py
"""

import hmac
import hashlib
import json
import os
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

WEBHOOK_SECRET = os.environ.get("BORELINE_WEBHOOK_SECRET", "").encode()  # "Webhook Secret" from the dashboard
SIGNATURE_HEADER = "X-BoreLine-Sig"   # BoreLine sends the HMAC here
MAX_AGE_SECONDS = 5 * 60

handled = set()  # production: a table with a unique (invoice_id, event) key


def is_valid_signature(raw_body: bytes, provided_signature: str) -> bool:
    if not WEBHOOK_SECRET or not provided_signature:
        return False
    expected = hmac.new(WEBHOOK_SECRET, raw_body, hashlib.sha256).hexdigest()
    # compare_digest is constant time, which avoids timing attacks.
    return hmac.compare_digest(expected, provided_signature)


class WebhookHandler(BaseHTTPRequestHandler):
    def reply(self, code, text):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(text)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(length)  # verify against the raw bytes
        signature = self.headers.get(SIGNATURE_HEADER, "")

        if not is_valid_signature(raw_body, signature):
            print("Rejected webhook: bad signature")
            return self.reply(401, b"invalid signature")

        event = json.loads(raw_body.decode("utf-8"))

        # The timestamp is inside the signed body, so it cannot be altered.
        try:
            age = abs(int(time.time()) - int(event.get("timestamp")))
        except (TypeError, ValueError):
            age = None
        if age is None or age > MAX_AGE_SECONDS:
            print("Rejected webhook: too old or bad timestamp")
            return self.reply(401, b"stale webhook")

        key = (event.get("invoice_id"), event.get("event"))
        if key in handled:
            # Already processed (for example a retry after a timeout). Answer
            # 200 so BoreLine stops retrying, but do not fulfil twice.
            return self.reply(200, b"ok")

        # Now it is safe to act on the event, for example fulfil the order.
        # event["event"] is payment.confirmed, payment.late or payment.reversed.
        print("Verified webhook:", event.get("event"), event.get("invoice_id"))
        # fulfil_order(event) ...

        # Mark it handled only after it succeeded. If fulfilling fails, the
        # error answer makes BoreLine retry, and the retry is not skipped.
        handled.add(key)
        return self.reply(200, b"ok")


if __name__ == "__main__":
    print("Listening for BoreLine webhooks on :3000")
    HTTPServer(("", 3000), WebhookHandler).serve_forever()

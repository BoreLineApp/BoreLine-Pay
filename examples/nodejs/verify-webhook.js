// Verify a BoreLine webhook before acting on it.
//
// BoreLine signs every webhook so you can confirm it genuinely came from
// BoreLine and not an impostor. The pattern below is standard HMAC-SHA256:
// compute an HMAC of the RAW request body with your webhook secret, then
// compare it in constant time against the signature in the request headers.
//
// Your Webhook Secret is on the dashboard Settings page (separate from your API
// key). BoreLine sends the signature in the X-BoreLine-Sig header.
//
// Replays: a valid signature alone does not stop someone who captured a real
// webhook from sending it to you again. So this example also
//   1. rejects a webhook whose SIGNED timestamp (the "timestamp" field in the
//      body) is more than 5 minutes from your clock. Do not use the
//      X-BoreLine-Time header for this: it is not covered by the signature.
//      Every delivery attempt, retries included, is signed with a fresh time.
//   2. handles each (invoice_id, event) pair once. Use your database for this
//      in production; the in-memory Set below is only for the example.

const crypto = require('crypto');
const express = require('express');

const WEBHOOK_SECRET = process.env.BORELINE_WEBHOOK_SECRET; // "Webhook Secret" from the dashboard
const SIGNATURE_HEADER = 'x-boreline-sig';                  // BoreLine sends the HMAC here
const MAX_AGE_SECONDS = 5 * 60;

const handled = new Set(); // production: a table with a unique (invoice_id, event) key

const app = express();

// Capture the RAW body. Signatures are computed over exact bytes, so you must
// verify against the raw payload, not a re-serialized JSON object.
app.use(express.raw({ type: '*/*' }));

function isValidSignature(rawBody, providedSignature) {
  if (!WEBHOOK_SECRET || !providedSignature) return false;
  const expected = crypto
    .createHmac('sha256', WEBHOOK_SECRET)
    .update(rawBody)
    .digest('hex');

  const a = Buffer.from(expected);
  const b = Buffer.from(providedSignature);
  // Lengths must match for timingSafeEqual, and matching guards against timing attacks.
  return a.length === b.length && crypto.timingSafeEqual(a, b);
}

app.post('/webhooks/boreline', (req, res) => {
  const signature = req.get(SIGNATURE_HEADER);

  if (!isValidSignature(req.body, signature)) {
    console.warn('Rejected webhook: bad signature');
    return res.status(401).send('invalid signature');
  }

  const event = JSON.parse(req.body.toString('utf8'));

  // The timestamp is inside the signed body, so it cannot be altered.
  const age = Math.abs(Math.floor(Date.now() / 1000) - Number(event.timestamp));
  if (!Number.isFinite(age) || age > MAX_AGE_SECONDS) {
    console.warn('Rejected webhook: too old or bad timestamp');
    return res.status(401).send('stale webhook');
  }

  const key = event.invoice_id + ':' + event.event;
  if (handled.has(key)) {
    // Already processed (for example a retry after a timeout). Answer 200 so
    // BoreLine stops retrying, but do not fulfil the order twice.
    return res.status(200).send('ok');
  }

  // Now it is safe to act on the event, for example fulfil the order.
  // event.event is payment.confirmed, payment.late or payment.reversed.
  console.log('Verified webhook:', event.event, event.invoice_id);
  // fulfilOrder(event) ...

  // Mark it handled only after it succeeded. If fulfilling throws, Express
  // answers 500, BoreLine retries, and the retry is not skipped.
  handled.add(key);
  res.status(200).send('ok');
});

app.listen(3000, () => console.log('Listening for BoreLine webhooks on :3000'));

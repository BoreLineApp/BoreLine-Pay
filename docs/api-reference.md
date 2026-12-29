# API reference

The BoreLine API is small on purpose: create an invoice, then receive a signed webhook when it is paid. This mirrors the public [integration guide](https://boreline.app/integrate).

Base URL: `https://api.borelinepay.uk`

> **Always call the API from your backend.** Your API key is a secret and must never be shipped to the browser, a mobile app, or any code a visitor can inspect. A leaked key lets a stranger create invoices on your account.

> **API access is on the paid plans.** The free Genesis tier is no-code (hosted payment links). Create an API key on Starter, Pro, or Business to use the endpoints and webhooks below.

---

## Create an invoice

```
POST /api/invoice
```

**Headers**

| Header | Value |
|--------|-------|
| `X-API-Key` | your secret API key |
| `Content-Type` | `application/json` |

**Body**

| Field | Required | Description |
|-------|----------|-------------|
| `tier` | yes | The product key you set in your dashboard, for example `starter` or `pro`. |
| `email` | no | A label to tie the payment to a customer or order on your side. BoreLine never emails anyone. |
| `months` | no | Defaults to `1`. Useful if you sell access in multiples. |
| `note` | no | A free-text note you attach to the invoice. |
| `metadata` | no | A JSON object to carry your own order id or any reference. |
| `expiry_minutes` | no | How long the customer has to pay, from 15 to 2880 minutes. Defaults to your dashboard setting. |
| `test` | no | Set to `true` to create a test invoice with no payment address. See [Testing your integration](#testing-your-integration). |

**Example request**

```json
{
  "tier": "starter",
  "email": "customer@example.com",
  "months": 1,
  "metadata": { "order_id": "A-1042" }
}
```

**Example response**

```json
{
  "invoice_url": "https://api.borelinepay.uk/pay/INV-...",
  "amount_sats": 51275,
  "fiat_amount": 29.00,
  "currency": "EUR",
  "expires_at": "2026-06-17T12:00:00Z"
}
```

| Field | Description |
|-------|-------------|
| `invoice_url` | The hosted payment page. Redirect the customer here. It shows the exact amount, a QR code, the address, an **Open in wallet** button and copy buttons, a countdown, and collects shipping details if the product has **Ship** enabled. If the customer pays only part, the page asks for the rest. Once the full amount is seen, or the invoice is paid or expired, it stops showing the address so nobody pays twice. |
| `amount_sats` | The amount due, in satoshis. |
| `fiat_amount` / `currency` | The fiat value the amount was priced at. |
| `expires_at` | When the invoice expires (ISO 8601, UTC). |

A `btc_address` is also returned for merchants who build a fully custom payment screen instead of using the hosted page. Most integrations should just redirect to `invoice_url`.

---

## Webhook: payment confirmed

Set a webhook URL in your dashboard settings. When a payment confirms on chain, BoreLine sends a request to that URL containing the product, the invoice id, and any reference you attached (such as `email` or your `metadata`). Your site reacts however you need: mark the order paid, send a download, or grant access.

- An invoice is marked paid at the first confirmation. In rare cases the network then drops that transaction in a chain reorganisation, before it is final. BoreLine keeps checking until the payment is final, and if the transaction disappears you receive a `payment.reversed` alert so you can hold the order or undo access. Nobody takes the money back: the payment simply did not happen. If the same transaction is mined again, the invoice turns paid again and you receive `payment.confirmed` again.
- If your site is briefly down when an alert is sent, BoreLine **retries automatically**.

### Verifying the webhook signature

Every webhook is cryptographically signed so you can confirm it truly came from BoreLine. **Verify the signature before acting on the payload.**

Compute `HMAC-SHA256(raw_body)` keyed with your **Webhook Secret** (shown on the dashboard Settings page, separate from your API key), and compare it in constant time against the header BoreLine sends. Headers on every webhook:

| Header | Meaning |
|--------|---------|
| `X-BoreLine-Sig` | the HMAC-SHA256 signature, hex |
| `X-BoreLine-Time` | unix seconds when sent. A copy of the `timestamp` field in the body, for logging. It is **not** covered by the signature, so use the `timestamp` field for replay checks (see below). |
| `X-BoreLine-Event` | `payment.confirmed`, `payment.late`, or `payment.reversed` |

### Rejecting replays

The signature proves a webhook came from BoreLine, but on its own it does not stop someone who captured a real webhook from sending the same bytes to you again. Do both of these:

1. **Check the signed time.** After the signature verifies, read the `timestamp` field from the JSON body (unix seconds) and reject the webhook if it is more than 5 minutes away from your server's clock. Use the body field, not the `X-BoreLine-Time` header: the header is not signed, so an attacker can set it to anything. Every delivery attempt, retries included, is signed fresh with the current time, so a 5 minute window never rejects a genuine retry.
2. **Act once per event.** Record each `invoice_id` and `event` pair you have handled, and ignore a repeat. A retry after your site timed out can deliver an event you already processed.

### Double check high value orders

A webhook is only as safe as your webhook secret. Anyone who can sign in to your dashboard can read that secret, so for orders where a mistake would really hurt, confirm the payment with BoreLine before you ship:

```
GET https://api.borelinepay.uk/api/invoice/{invoice_id}
```

No API key is needed, and the answer comes from BoreLine, not from whoever sent the webhook. Fulfil only if `status` is `paid` or `paid_late` and `amount_sats` is what you expect. If you ever suspect the secret leaked, replace it from the dashboard Settings page. Replacing needs a signature from your wallet, so someone who only has your sign in cannot do it.

See [`../examples/`](../examples/) for a worked example in Node.js and Python.

Never trust a webhook whose signature does not verify, and always compare using a constant-time comparison to avoid timing attacks.

---

## Testing your integration

A test invoice has no payment address, so nobody can pay it with real Bitcoin and no wallet address is used up. You move it through each state yourself, and your webhook receives the same request a real payment sends.

**From the dashboard:** open **Products**, then **Test checkout**. Pick a product, create a test invoice, and use the buttons on it: **Mark paid**, **Late payment**, **Network dropped it** and **Mark expired**.

**From the API:** add `"test": true` to the [create an invoice](#create-an-invoice) body. The answer has `"test": true`, an `invoice_id` that starts with `TEST-`, and no real address. Then move it to a new state:

```
POST /api/invoice/test/simulate
```

Same headers as creating an invoice. Body:

| Field | Description |
|-------|-------------|
| `invoice_id` | The `TEST-` invoice id. |
| `outcome` | `paid`, `late`, `reversed` or `expired`. |

| Outcome | Allowed when the test invoice is | Webhook event |
|---------|----------------------------------|---------------|
| `paid` | waiting | `payment.confirmed` |
| `late` | waiting or expired | `payment.late` |
| `reversed` | paid or paid late | `payment.reversed` |
| `expired` | waiting | none |

A test webhook is signed the same way as a real one. Its body has `"test": true` and it carries an extra `X-BoreLine-Test: 1` header, so make sure your server never ships a real order for it. You can make 100 test invoices a day and 20 test state changes a minute. Test invoices are deleted after 7 days.

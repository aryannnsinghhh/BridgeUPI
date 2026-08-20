# BridgeUPI - mesh-routed deferred settlement

A FastAPI backend that demonstrates **offline UPI payments routed through a Bluetooth-style mesh network**. You're in a basement with zero connectivity. You send your friend ₹500. Your phone encrypts the payment, broadcasts it to nearby phones, and the packet hops device-to-device until *some* phone walks outside, gets 4G, and silently uploads it to this backend. The backend decrypts, deduplicates, and settles.

This repo is the **server side** of that system, plus a software simulator of the mesh so you can demo the whole flow on a single laptop without any real Bluetooth hardware.

---

## Table of Contents

1. [What this demo proves](#what-this-demo-proves)
2. [How to run it](#how-to-run-it)
3. [The demo flow (step by step)](#the-demo-flow-step-by-step)
4. [Architecture](#architecture)
5. [The three hard problems and how they're solved](#the-three-hard-problems-and-how-theyre-solved)
6. [File-by-file walkthrough](#file-by-file-walkthrough)
7. [API reference](#api-reference)
8. [Tests](#tests)
9. [What's NOT real (and what would change for production)](#whats-not-real-and-what-would-change-for-production)
10. [Honest limitations of the concept](#honest-limitations-of-the-concept)

---

## What this demo proves

The system shows three things working end to end:

1. **A payment can travel from sender to backend through untrusted intermediaries** without any of them being able to read or tamper with it. (Hybrid RSA + AES-GCM encryption.)
2. **Even if the same payment reaches the backend simultaneously through multiple bridge nodes, it settles exactly once.** (Idempotency via a database unique constraint on the ciphertext hash.)
3. **A tampered or replayed packet is rejected** before it touches the ledger.

You'll see all three in the dashboard.

---

## How to run it

### Prerequisites

- **Python 3.10 or newer** installed. Check with `py --version` on Windows or `python3 --version` on Mac/Linux.
- That's it. No external database, no Redis, no Docker. The demo uses a local SQLite file.

### Run on Windows

Open PowerShell in the project folder and run:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install -r requirements.txt
py -m uvicorn app.main:app --reload --workers 1 --port 8080
```

The `--workers 1` flag is intentional for the laptop demo: the mesh simulator is in-process and SQLite is file-based.

### Run on Mac/Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload --workers 1 --port 8080
```

### Open the dashboard

Once Uvicorn is running, open:

**http://localhost:8080**

You'll get a dark dashboard with everything you need to drive the demo.

### Stop the server

`Ctrl+C` in the terminal.

### Run the tests

```cmd
py -m pytest -q
```

On Mac/Linux:

```bash
pytest -q
```

The interesting one is `test_single_packet_delivered_by_three_bridges_settles_exactly_once` — it fires three threads delivering the same packet simultaneously and asserts that exactly one settles.

---

## The demo flow (step by step)

The dashboard has four buttons that walk through the full pipeline. The intended sequence:

### Step 1 — Compose a payment

Choose sender, receiver, amount, PIN. Click **"📤 Inject into Mesh"**.

**What actually happens on the backend:**
- The server pretends to be the sender's phone.
- It builds a `PaymentInstruction` with a unique nonce and current timestamp.
- It encrypts that with the server's RSA public key (using hybrid encryption — see below).
- It wraps the ciphertext in a `MeshPacket` with a TTL of 5.
- It hands the packet to `phone-sender`, an offline virtual device.

You'll see `phone-sender` now holds 1 packet.

### Step 2 — Run gossip rounds

Click **"🔄 Run Gossip Round"**. Then click it again.

Each round, every device that holds a packet broadcasts it to every other device within "Bluetooth range" (which, in our simulator, means everyone). TTL decrements per hop.

After 1 round: every device holds the packet. After 2 rounds: still every device — TTL is just lower.

In the real system this would happen organically as people walk past each other in the basement.

### Step 3 — Bridge node walks outside

Click **"📡 Run Staggered Upload"**.

Every phone starts underground with no signal. The dashboard nominates three of them as bridges that surface at different times (`phone-stranger1` at 0s, `phone-stranger2` at 3s, `phone-stranger4` at 7s). As each one gets a signal it POSTs every packet it holds to `/api/bridge/ingest`, and the dashboard timeline fills in live.

The backend pipeline runs:
1. Decode the base64 ciphertext and hash the ciphertext bytes (`SHA-256`).
2. Check whether that packet hash is already in the transaction ledger.
3. If not already seen: decrypt with the server's RSA private key.
4. Verify freshness (signedAt within 24 hours).
5. Run the debit/credit and ledger insert in a single DB transaction.

Watch the **Account Balances** table — money has moved. Watch the **Transaction Ledger** — a new row appears.

### Step 4 — Demonstrate idempotency (the killer feature)

Reset the mesh. Inject a single packet. Run gossip 2 times. Now **all 5 devices hold the same packet**.

To really see idempotency in action:

1. Click "Inject" once.
2. Click "Gossip" twice.
3. Click "Run Staggered Upload" — the three bridges surface at 0s, 3s and 7s. The first settles, the other two are dropped as duplicates.

To exercise the *concurrent duplicate* case properly, run the test:
```cmd
py -m pytest -q -s tests/test_ingest_idempotency_concurrency.py
```

This test creates one packet, fires 3 threads at `/api/bridge/ingest` simultaneously, and verifies that exactly one settles, two are dropped as duplicates, and the sender is debited exactly once.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         SENDER PHONE (offline)                          │
│  PaymentInstruction { sender, receiver, amount, pinHash, nonce, time }  │
│              │                                                          │
│              ▼ encrypt with server's RSA public key                     │
│   MeshPacket { packetId, ttl, createdAt, ciphertext }                   │
└──────────────────────────────────────┬──────────────────────────────────┘
                                       │ Bluetooth gossip
                                       ▼
        ┌─────────┐  hop   ┌─────────┐  hop   ┌─────────┐
        │stranger1│ ─────▶ │stranger2│ ─────▶ │stranger4│ ◀── walks outside
        └─────────┘        └─────────┘        └────┬────┘     gets 4G
                                                   │
                                                   ▼ HTTPS POST
┌─────────────────────────────────────────────────────────────────────────┐
│                       FASTAPI BACKEND (this project)                    │
│                                                                         │
│  /api/bridge/ingest                                                     │
│       │                                                                 │
│       ▼                                                                 │
│  [1] decode base64, hash ciphertext bytes (SHA-256)                     │
│       │                                                                 │
│       ▼                                                                 │
│  [2] Check transaction ledger + DB unique packet_hash                   │
│       │       Duplicates are rejected before decrypt; concurrent        │
│       │       duplicates are stopped by SQLite UNIQUE(packet_hash).     │
│       ▼                                                                 │
│  [3] decrypt ciphertext                                                 │
│       │       (RSA-OAEP unwraps AES key, AES-GCM decrypts payload       │
│       │        AND verifies the auth tag — tampering = exception)       │
│       ▼                                                                 │
│  [4] Freshness check: signedAt within last 24h                          │
│       │                                                                 │
│       ▼                                                                 │
│  [5] settle() inside one SQLAlchemy transaction                         │
│       atomic debit (UPDATE .. WHERE balance >= amt), credit, ledger     │
│       packet_hash UNIQUE constraint = defense in depth                  │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## The three hard problems and how they're solved

### Problem 1: Untrusted intermediates

A random stranger's phone is carrying your transaction. How do you stop them from reading the amount or changing it?

**Solution: Hybrid encryption (RSA-OAEP + AES-GCM).**

The sender encrypts the payload with the server's public key. Only the server holds the private key, so intermediates see opaque ciphertext.

But RSA can only encrypt small data (~245 bytes for a 2048-bit key), and our payload is JSON that could exceed that. So we use the standard hybrid pattern:

1. Generate a fresh AES-256 key for *this packet*.
2. Encrypt the JSON with **AES-256-GCM** (fast + authenticated).
3. Encrypt just the AES key with **RSA-OAEP**.
4. Concatenate: `[256 bytes RSA-encrypted AES key][12 bytes IV][AES ciphertext + 16-byte GCM tag]`.

**Why GCM specifically?** It's authenticated encryption. If an intermediate flips one bit anywhere in the ciphertext, decryption throws an exception — the GCM tag won't verify. The server cannot be tricked into processing tampered data.

This is the same scheme TLS uses. See `app/core/crypto.py`.

### Problem 2: The duplicate-storm

Three bridge nodes hold the same packet. They all walk outside at the same instant. They all POST to `/api/bridge/ingest` within milliseconds of each other. If you naively process all three, the sender is debited ₹1500 instead of ₹500.

**Solution: Database-enforced idempotency on the ciphertext hash.**

The very first thing the server does on receiving a packet is decode the base64 ciphertext and compute `SHA-256(ciphertext_bytes)`. It then checks whether that hash is already in the transaction ledger before decrypting. The ledger also has a database `UNIQUE` constraint on `packet_hash`, so concurrent duplicate inserts cannot both succeed:

```python
__table_args__ = (UniqueConstraint("packet_hash", name="uq_transactions_packet_hash"),)
```

Even if 100 bridge uploads arrive at the same instant, exactly one transaction row for that packet hash can be inserted. The rest are converted to `DUPLICATE_DROPPED`.

**The constraint only serialises copies of the *same* packet.** Two genuinely different payments from one account can still settle at the same instant, and nothing about the packet hash protects them. So the debit itself is atomic:

```sql
UPDATE accounts SET balance_paise = balance_paise - :amt
WHERE vpa = :sender AND balance_paise >= :amt
```

The affected row count decides `SETTLED` vs `REJECTED`. Reading the balance into Python and writing back a computed number would let two concurrent settlements read the same starting balance and clobber each other — two ledger rows, one debit.

**Why hash the ciphertext, not the packetId or the cleartext?**
- `packetId` can be rewritten by a malicious intermediate. Two copies of the same payment could have different packetIds. Bad key.
- The cleartext requires decryption first. We want to dedupe *before* spending CPU on RSA.
- The ciphertext is authenticated by GCM, so any tampering is detectable on decrypt. Two legitimate deliveries of the same payment have byte-identical ciphertexts (AES is deterministic for a given key+IV+plaintext, and the same packet means the same key+IV+plaintext).

In production you might add Redis `SET key NX EX 86400` as a fast distributed pre-check, but the database unique constraint remains the correctness backstop.

### Problem 3: Replay attacks

An attacker who captured a ciphertext weeks ago could replay it whenever convenient.

**Solution: Two layers.**

1. **Inside the encrypted payload**, the sender includes `signedAt` (epoch millis). The server rejects any packet older than 24 hours. The attacker can't change `signedAt` without breaking the GCM tag.
2. **Inside the encrypted payload**, the sender includes a **nonce** (UUID). Even if Alice legitimately sends Bob ₹100 twice, the nonces differ → ciphertexts differ → hashes differ → both settle. But a *replay* of one specific signed packet is byte-identical, so the packet-hash dedupe catches it.

See `app/core/ingestion.py` for the freshness check.

---

## File-by-file walkthrough

```
upi-offline-mesh/
├── requirements.txt                         Python dependencies
├── README.md                                this file
├── app/
│   ├── main.py                              FastAPI app + dashboard route
│   ├── api/routes.py                        All REST endpoints
│   ├── core/
│   │   ├── crypto.py                        RSA-OAEP + AES-256-GCM encrypt/decrypt + ciphertext hash
│   │   ├── demo.py                          Simulates sender phone packet creation
│   │   ├── ingestion.py                     THE pipeline: decode → hash → dedupe → decrypt → freshness → settle
│   │   └── mesh.py                          Gossip protocol + which phones surface, and when
│   └── db/
│       ├── models.py                        SQLite models; Transaction.packet_hash is UNIQUE
│       ├── repositories.py                  Seeds demo accounts
│       └── session.py                       SQLAlchemy session/engine setup
├── templates/dashboard.html                 The interactive demo UI
└── tests/                                   pytest coverage for crypto, tamper, rejection, concurrency, staggered flow
```

---

## API reference

| Method | Path | What it does |
|---|---|---|
| GET | `/` | Dashboard HTML |
| GET | `/api/server-key` | Server's RSA public key (base64) |
| GET | `/api/accounts` | All accounts and balances |
| GET | `/api/transactions` | Last 20 transactions |
| GET | `/api/mesh/state` | Current state of every virtual device |
| POST | `/api/demo/send` | Simulate sender phone — encrypt + inject packet |
| POST | `/api/mesh/gossip` | Run one round of gossip across the mesh |
| POST | `/api/mesh/flush` | Nominated bridges all upload at once (parallel). Not used by the dashboard |
| POST | `/api/mesh/bridges` | Set which phones surface, and how many seconds in |
| GET | `/api/mesh/flush-staggered` | SSE stream: each bridge uploads when it gets a signal |
| POST | `/api/mesh/reset` | Clear mesh + idempotency cache |
| POST | `/api/bridge/ingest` | **The production endpoint.** Real bridges POST here |

### Request format for `/api/bridge/ingest`

```http
POST /api/bridge/ingest
Content-Type: application/json
X-Bridge-Node-Id: phone-bridge-42
X-Hop-Count: 3

{
  "packetId": "550e8400-e29b-41d4-a716-446655440000",
  "ttl": 2,
  "createdAt": 1730000000000,
  "ciphertext": "base64-encoded-RSA-and-AES-blob"
}
```

Response:
```json
{
  "outcome": "SETTLED",                     // or "REJECTED", "DUPLICATE_DROPPED", "INVALID"
  "packetHash": "a3f8c9...",
  "reason": null,                            // "insufficient_funds" on REJECTED; populated on INVALID
  "transactionId": 42                        // populated on SETTLED or REJECTED
}
```

---

## Tests

Run all tests:
```cmd
py -m pytest -q
```

On Mac/Linux:

```bash
pytest -q
```

The included tests:

- **`test_encrypt_decrypt_round_trip`** — sanity-check that hybrid encryption is symmetric.
- **`test_tampered_ciphertext_is_rejected_and_does_not_settle`** — flip a byte in the ciphertext, verify that `/api/bridge/ingest` returns `INVALID` instead of crashing or settling.
- **`test_single_packet_delivered_by_three_bridges_settles_exactly_once`** — the headline test. Three threads, one packet, simultaneous delivery. Asserts exactly one `SETTLED`, two `DUPLICATE_DROPPED`, and that the sender's balance changed by exactly the amount once.
- **`test_insufficient_funds_returns_rejected_and_records_ledger`** — valid packet but insufficient funds returns `REJECTED` with reason `"insufficient_funds"`, leaves balances unchanged, and records a ledger row.
- **`test_three_bridges_surfacing_at_different_times_settle_exactly_once`** — the staggered flow. Three bridges surface at different moments; asserts one `SETTLED` then two `DUPLICATE_DROPPED`, all carrying the same ciphertext hash.
- **`test_concurrent_distinct_payments_from_one_account_all_debit`** — four *different* payments delivered simultaneously. The packet-hash constraint does not serialise these, so this is what catches a lost update in the debit.
- **`test_concurrent_payments_cannot_overdraw`** — six concurrent ₹100 payments against a ₹500 balance settle exactly five times.

---

## What's NOT real (and what would change for production)

This is a teaching demo. To make it production-grade you'd swap these things:

| What's in the demo | What it would be in production |
|---|---|
| SQLite file DB | PostgreSQL / MySQL with replicas |
| DB unique constraint for idempotency | Redis `SET NX EX` as a fast pre-check, plus DB uniqueness |
| RSA keypair regenerated on every startup | Private key in HSM (AWS KMS, HashiCorp Vault). Public key cached on devices. |
| Server-side `create_packet()` | Same code running on Android, in a Kotlin port |
| Software-simulated mesh (`MeshSimulator`) | Real BLE GATT or Wi-Fi Direct between phones |
| One settlement service that owns the ledger | Integration with NPCI / a real bank core |
| No auth on `/api/bridge/ingest` | Mutual TLS or signed bridge-node certificates |
| In-memory accounts seeded on startup | Real KYC'd users, real VPAs, real PIN verification against the bank |
| No rate limiting | Per-bridge-node rate limit, per-sender velocity check |
| Logs to console | Structured logs to a SIEM, alerts on `INVALID` spikes |

The cryptography and idempotency code is essentially production-shaped. The infrastructure around it is what changes.

---

## Honest limitations of the concept

I want this README to be useful to you when someone reviews the project, so let's be straight about what this design **does not** solve. These are not implementation bugs — they're inherent to "no internet, anywhere in the chain":

1. **The receiver has no way to verify the sender has the funds.** When sender hands receiver a phone showing "₹500 sent," it's an IOU, not a settled payment. If the sender's account is empty when the packet finally reaches the backend, the settlement will be `REJECTED` and the receiver is out ₹500 with no recourse. *This is why real offline UPI (UPI Lite) uses a pre-funded hardware-backed wallet* — to give cryptographic proof of available funds offline.
2. **A malicious sender can double-spend offline.** With ₹500 in their account, they could send a packet to Bob in basement A, walk to basement B, and send another ₹500 to Carol. Whichever packet hits the backend first wins; the other gets `REJECTED`. Same root cause as #1.
3. **Bluetooth in real life is hard.** Background BLE on Android is heavily throttled since Android 8. iOS peripheral mode is locked down. Two strangers' phones reliably forming a GATT connection while the apps aren't actively open is genuinely difficult and a lot of energy. This demo skips that problem entirely by simulating the mesh.
4. **Privacy / liability.** A stranger carries your encrypted transaction packet on their phone. They can't read it, but its existence is metadata. In a real deployment you'd want to think about regulatory disclosures and what happens if a device is seized.

Name the concept honestly as **"mesh-routed deferred settlement"** rather than "real-time offline UPI," and you'll have a much stronger pitch. The cryptography and idempotency work here is real engineering and worth showing off.

---

## Troubleshooting

**`py: command not found` / `python3: command not found`** — Install Python 3.10+ and reopen your terminal.

**Port 8080 already in use** — Start Uvicorn with another port, for example `--port 8081`.

**`uvicorn : The term 'uvicorn' is not recognized`** — Activate the virtual environment first, or run `py -m uvicorn app.main:app --reload --workers 1 --port 8080`.

**`pytest : The term 'pytest' is not recognized`** — Use `py -m pytest -q` on Windows, or activate the virtual environment first.

**Tests fail intermittently** — The concurrency test is timing-sensitive. If it ever flakes, run it 3x; if it consistently fails on your hardware, file the actual failure output.

---

## License

Demo code, no license. Use it however you want for learning.

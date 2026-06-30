# Order Management Service

A backend service for a small e-commerce platform. It exposes a minimal but production-minded
order API: place an order, fetch an order, list a customer's orders, and cancel an order. Along the
way it picks the right warehouse to ship from, coordinates with an external payment provider, and
keeps inventory and money consistent even when things fail partway through.

Built with **FastAPI** (Python) on top of **PostgreSQL + PostGIS** (Postgres with geospatial
superpowers). Geocoding and payments are external services, accessed through thin, swappable clients.

This repo can be found at https://github.com/mrangellopez/orders-platform/
---

## Running it

You only need Docker installed.

```bash
docker compose up --build
```

This starts two containers:

- **`orders-service`** — the API, available at `http://localhost:80`
- **`postgis-db`** — a PostGIS-enabled Postgres database

On startup the API waits for the database to report healthy, then creates its schema automatically
before accepting traffic. No manual migration step is required.

Configuration is read from a `.env` file (database credentials and the geocoding service host). The
relevant variables are `POSTGRES_HOST`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`,
`POSTGRES_PORT`, and `GEOCODING_SERVICE_HOST`.

> **Demo video:** a recorded walkthrough is included in the project zip. It shows real requests
> hitting the API — different delivery addresses resolving to different warehouses, how a scarce
> product narrows down which warehouses can fulfill an order, and cancellations succeeding or being
> rejected depending on the order's state.

---

## The API

| Method & path | What it does |
|---|---|
| `POST /orders` | Create an order: choose a warehouse, reserve stock, and charge the card. |
| `GET /orders/{order_id}` | Fetch a single order, including its line items. |
| `GET /customers/{customer_id}/orders` | List a customer's orders, newest first, paginated. |
| `POST /orders/{order_id}/cancel` | Cancel an order and unwind its payment and inventory. |

There are intentionally **no** endpoints for managing customers, warehouses, or products — that data
is assumed to already exist (and is pre-seeded for the demo), as the assignment scopes this service
to order operations only.

---

## How the pieces fit together

```
                        ┌──────────────────────────┐
        HTTP request →  │   FastAPI Orders Service │
                        │   (validation + logic)   │
                        └────┬──────────┬───────┬──┘
                             │          │       │
                ┌────────────▼──┐  ┌────▼─────┐ ┌▼──────────────┐
                │  PostgreSQL   │  │ Geocoding│ │  Payments     │
                │  + PostGIS    │  │  service │ │  service      │
                │  (the source  │  │ (address │ │ (authorize/   │
                │   of truth)   │  │ → coords)│ │  settle/      │
                └───────────────┘  └──────────┘ │  cancel/refund)│
                                                 └───────────────┘
```

- **PostgreSQL + PostGIS** is the system of record for orders, payments, inventory, and the
  geographic locations of customers and warehouses. PostGIS lets the database answer "which warehouse
  is nearest?" directly, instead of pulling everything into the app and computing distances by hand.
- **Geocoding service** turns a free-text delivery address into longitude/latitude coordinates. It's
  accessed through a small client (Nominatim/OpenStreetMap-compatible) and is easy to swap for any
  provider.
- **Payments service** is the external card processor. It's accessed through a client that mimics a
  real provider's lifecycle (authorize → settle, plus cancel and refund).

Each server worker process keeps its own pool of database connections (opened once, reused across
requests, and recycled when idle or too old), so the service isn't paying the cost of opening a fresh
connection on every request.

---

## Data model

Six tables, all keyed by UUIDs:

- **`customers`** — name, a default address, and its location (a geographic point).
- **`warehouses`** — address and location (a geographic point).
- **`inventory`** — per warehouse, per product: quantity on hand and unit price.
- **`orders`** — customer, delivery address + coordinates, chosen warehouse, total amount, status, and
  a link to the payment.
- **`order_items`** — the products and quantities that make up an order.
- **`payments`** — amount, status, and the payment provider's external reference.

A handful of indexes back the hot paths: a spatial (GIST) index on warehouse locations for
nearest-warehouse lookups, an index on product IDs for inventory lookups, and a composite index on
`(customer_id, created_at, order_id)` that powers the order-listing query end to end.

---

## Key design decisions

### 1. Picking the warehouse (PostGIS)

An order must ship from a **single** warehouse that stocks **every** item in the requested quantities.
If more than one warehouse qualifies, we ship from the one **closest to the delivery address**.

The database does the heavy lifting:

1. The delivery address is converted to coordinates via the geocoding service (a customer's saved
   address skips this and reuses its stored coordinates).
2. A single query finds warehouses that can cover the *entire* order and returns them already sorted
   by real-world distance to the delivery point.

Because warehouse and delivery locations are stored as true geographic points, "distance" is genuine
distance on the globe, not a naive flat-plane approximation. A spatial index keeps the
nearest-first ordering fast even with many warehouses.

> This is the behavior the demo highlights: the same order shipped to two different addresses can be
> filled by two different warehouses, and adding a product that only one warehouse stocks (e.g. coal,
> carried only at the West Virginia location) shrinks the set of warehouses that can fulfill the whole
> order — sometimes to just one, sometimes to none.

### 2. Reserving inventory atomically (no overselling)

Reserving stock is the most concurrency-sensitive step, because two customers can race for the last
unit of a product. The reservation runs inside a single database transaction and does three things
that matter:

- **Locks** the candidate warehouse's relevant inventory rows, so a second order can't read the same
  stock at the same moment.
- **Re-checks** quantities *after* taking the lock. Stock could have changed between "find candidate
  warehouses" and "lock this one," so if the nearest warehouse no longer has enough, the logic falls
  through to the next-nearest candidate.
- Commits **all or nothing**: either stock is decremented *and* the warehouse and order total are
  written to the order, or none of it happens.

A short retry loop wraps this so brief contention spikes resolve themselves instead of failing the
request outright.

### 3. Coordinating the order and the payment

This is the core of order creation. The catch: the payment provider is a separate system, so we can't
wrap "charge the card" and "decrement inventory" inside one database transaction. Instead the steps
are sequenced, and if a later step fails we **undo** the earlier ones — a pattern often called a
*saga* with *compensating actions*.

```
POST /orders
  │
  ▼
[1] Validate customer ─────────────► unknown customer → 400
  │
  ▼
[2] Resolve delivery address → coordinates
  │                                  can't resolve → 404
  ▼
[3] Create PENDING order + record its line items
  │
  ▼
[4] Reserve & lock inventory (atomic) ─► nothing fits → order FAILED → 422
  │
  ▼
[5] Create PENDING payment, link it to the order
  │
  ▼
[6] Authorize payment (place a hold) ──► declined/failed → restock, fail → 400/422
  │
  ▼
[7] Order → CONFIRMED
  │
  ▼
[8] Settle payment (capture the funds) ─► failed → restock, order CANCELLED → 4xx
  │
  ▼
201  Order (CONFIRMED, paid)
```

The compensation arrows are the important part: if authorization or settlement fails after stock has
been reserved, the service **restocks the inventory** and marks the payment and order failed. We never
leave stock stranded against an order that didn't go through, and we never capture money for an order
we couldn't fulfill.

**Why authorize, then settle, instead of one charge?** It mirrors how real card processing works. An
*authorization* is a reversible hold on the funds; *settlement* is the actual capture. Splitting them
means a failure before settlement can be undone cheaply (release the hold) rather than requiring a
full refund after the fact.

### 4. Cancelling an order (and refunds)

Cancellation is the mirror image of creation — it unwinds whatever the create flow did — and the way
it unwinds the payment depends on how far that payment got:

- Payment **authorized but not yet captured** → cancel/void the hold (no money ever moved).
- Payment **already settled** → issue a **refund**.

After the payment side is resolved, the inventory is restocked and the order is marked **CANCELLED**.

**Idempotent re-drive.** A cancellation can itself fail partway (say the refund call errors out). To
handle that safely, an already-cancelled order can be sent through cancellation *again*: the service
re-checks the payment and finishes any leftover refund/void work without double-acting. This means a
client (or an operator) can simply retry until everything is fully settled.

**What can't be cancelled:** a **COMPLETED** order (already fulfilled/delivered) or a **FAILED** one.
**PENDING** and **CONFIRMED** orders can be cancelled. The demo shows exactly this: cancelling a
PENDING and a CONFIRMED order succeeds, while cancelling a COMPLETED order is rejected.

### 5. Listing a customer's orders (keyset pagination)

A long-time customer can have a lot of orders, so the list endpoint returns them a page at a time,
newest first.

It uses **keyset pagination** (a cursor), not the more familiar `OFFSET`. Each page hands the client
back an opaque token that encodes "the last order you saw" (its timestamp and ID). The next request
asks the database for orders *older than that point*.

Why this matters:

- **`OFFSET` gets slower the deeper you page** — the database has to scan and throw away every row
  before the offset. Keyset jumps straight to where the last page left off, so page 100 is as fast as
  page 1.
- **`OFFSET` can skip or duplicate rows** if new orders arrive between page loads. Keyset is stable
  against that.

The order ID is used as a tiebreaker alongside the timestamp, so two orders created in the same
instant still page cleanly. The composite index on `(customer_id, created_at, order_id)` serves the
filter, the sort, and the cursor comparison in a single index read. The token is also tied to the
customer it was issued for, so it can't be replayed against someone else's orders.

---

## Order lifecycle

```
        create flow                       external delivery service
PENDING ───────────────► CONFIRMED ───────────────────────────► COMPLETED
   │                         │
   │ payment / inventory     │ cancel (void or refund)
   │ failure                 │
   ▼                         ▼
 FAILED                  CANCELLED  ◄── cancel (also reachable from PENDING)

cancellable:     PENDING, CONFIRMED   (and safely re-drivable from CANCELLED)
not cancellable: COMPLETED, FAILED
```

This service drives an order from **PENDING** to **CONFIRMED** once payment settles. It deliberately
does **not** mark orders **COMPLETED** — in a real system a downstream delivery/fulfillment service
owns that transition once the package actually ships. That separation is why a COMPLETED order is
out of this API's hands to cancel.

---

## Other production-minded details

- **Connection pooling per worker** — pooled, recycled connections; a connection's transaction state
  is checked and reset before it goes back to the pool, so a half-finished transaction never leaks
  into the next request.
- **Geography and UUID handling is automatic** — the database layer inspects column types and
  transparently converts PostGIS points to/from `(longitude, latitude)` pairs and UUIDs to/from
  strings, so the rest of the code works with plain Python values and never hand-writes geospatial
  SQL.
- **Safe schema setup** — schema creation runs under a Postgres advisory lock, so if several workers
  boot at once they don't trip over each other trying to create the same tables.
- **Injection-safe queries** — all SQL is built with parameterized values and quoted identifiers, not
  string concatenation.
- **Compressed responses** — large responses are gzipped automatically.

---

## Trade-offs and what I'd add next

A few things I'd reach for if this were carrying real traffic:

- **Idempotency keys on `POST /orders`.** Today a client retry after a network blip could create a
  duplicate order. An idempotency key would let the server recognize the retry and return the original
  result.
- **An outbox / reconciliation job for compensation.** The saga's "undo" steps (restock, mark failed)
  assume those writes themselves succeed. In production I'd record the intent durably and have a
  background job guarantee every compensation eventually completes, so no undo is ever silently lost.
- **Observability** — structured metrics and tracing around the payment and inventory steps, since
  those are where money and stock can drift if something goes wrong.

The geocoding and payment integrations sit behind clean client interfaces, so swapping the mocks for
real providers is a localized change rather than a rewrite.

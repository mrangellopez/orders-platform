-- recreate table each time we bootstrap
DROP SCHEMA public CASCADE; CREATE SCHEMA public;
CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE IF NOT EXISTS customers (
    -- IRL this would be PII data, needs encryption and other restrictions
    customer_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL CHECK(name != ''),
    address TEXT NOT NULL CHECK(address != ''),  -- must have an address on file
    location geography(Point, 4326) NOT NULL
);

CREATE TABLE IF NOT EXISTS warehouses (
    -- IRL this would be PII data, needs encryption and other restrictions
    warehouse_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    address TEXT NOT NULL CHECK(address != ''),  -- must have an address on file
    location geography(Point, 4326) NOT NULL
);

CREATE TABLE IF NOT EXISTS payments (
    payment_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    external_payment_id TEXT,
    customer_id uuid NOT NULL REFERENCES customers(customer_id),
    status TEXT NOT NULL CHECK(status IN ('PENDING', 'AUTHORIZED', 'REJECTED', 'CANCELLED', 'SETTLED', 'FAILED', 'REFUNDED')),
    amount NUMERIC(12, 2) NOT NULL CHECK(amount >= 0),
    description TEXT NOT NULL CHECK(description != ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS orders (
    order_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id uuid NOT NULL REFERENCES customers(customer_id),
    amount NUMERIC(12, 2),  -- populated after inventory reserved
    status TEXT NOT NULL CHECK (status IN ('PENDING','CONFIRMED', 'COMPLETED', 'CANCELLED','FAILED')),
    warehouse_id uuid REFERENCES warehouses(warehouse_id),  -- chosen at fulfillment
    payment_id uuid REFERENCES payments(payment_id),
    delivery_address TEXT NOT NULL,
    delivery_coordinates geography(Point, 4326) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

create TABLE IF NOT EXISTS order_items (
    order_id uuid REFERENCES orders(order_id),
    product_id TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK(quantity > 0),
    PRIMARY KEY (order_id, product_id)
);

CREATE TABLE IF NOT EXISTS inventory (
    warehouse_id uuid NOT NULL REFERENCES warehouses(warehouse_id),
    product_id TEXT NOT NULL,
    product_description TEXT,
    quantity INTEGER NOT NULL CHECK(quantity >= 0),
    individual_price NUMERIC(12, 2) NOT NULL CHECK(individual_price >= 0),
    PRIMARY KEY(warehouse_id, product_id)
);

-- reserve_order_inventory joins order_items.product_id = inventory.product_id.
-- inventory PK is (warehouse_id, product_id), so product_id-only lookups can't use it.
CREATE INDEX IF NOT EXISTS idx_inventory_product_id ON inventory (product_id);

-- list_orders filters by customer_id and keyset/orders on (created_at, order_id) DESC.
-- This serves the WHERE + ORDER BY + keyset in one index;.
CREATE INDEX IF NOT EXISTS idx_orders_customer_created
    ON orders (customer_id, created_at DESC, order_id DESC);

-- Create index on warehouse locations to sort warehouses by distance to delivery address.
CREATE INDEX IF NOT EXISTS idx_warehouses_location
    ON warehouses USING GIST(location);

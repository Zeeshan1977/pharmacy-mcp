PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE branches (
    branch_id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    address TEXT
);

CREATE TABLE staff (
    staff_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('stock_clerk', 'cashier', 'expiry_checker', 'manager')),
    branch_id INTEGER REFERENCES branches(branch_id),
    pin_hash TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    CHECK (role = 'manager' OR branch_id IS NOT NULL)
);

CREATE TABLE suppliers (
    supplier_id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    phone TEXT
);

CREATE TABLE products (
    product_id INTEGER PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    category TEXT NOT NULL,
    sell_price_paisa INTEGER NOT NULL CHECK (sell_price_paisa > 0),
    reorder_level INTEGER NOT NULL CHECK (reorder_level >= 0),
    max_discount_pct INTEGER NOT NULL CHECK (max_discount_pct BETWEEN 0 AND 30),
    needs_prescription INTEGER NOT NULL CHECK (needs_prescription IN (0, 1)),
    is_controlled INTEGER NOT NULL CHECK (is_controlled IN (0, 1)),
    CHECK (is_controlled = 0 OR needs_prescription = 1)
);

CREATE TABLE customers (
    customer_id INTEGER PRIMARY KEY,
    name TEXT,
    phone TEXT UNIQUE
);

CREATE TABLE batches (
    batch_id INTEGER PRIMARY KEY,
    product_id INTEGER NOT NULL REFERENCES products(product_id),
    branch_id INTEGER NOT NULL REFERENCES branches(branch_id),
    batch_no TEXT NOT NULL,
    expiry_date TEXT NOT NULL,
    qty_on_hand INTEGER NOT NULL CHECK (qty_on_hand >= 0),
    cost_paisa INTEGER NOT NULL CHECK (cost_paisa > 0),
    UNIQUE (product_id, branch_id, batch_no)
);

CREATE TABLE purchase_orders (
    po_id INTEGER PRIMARY KEY,
    supplier_id INTEGER NOT NULL REFERENCES suppliers(supplier_id),
    branch_id INTEGER NOT NULL REFERENCES branches(branch_id),
    status TEXT NOT NULL CHECK (status IN ('ordered', 'received', 'cancelled')),
    created_at TEXT NOT NULL,
    received_at TEXT,
    received_by INTEGER REFERENCES staff(staff_id),
    request_key TEXT UNIQUE NOT NULL
);

CREATE TABLE purchase_order_items (
    po_item_id INTEGER PRIMARY KEY,
    po_id INTEGER NOT NULL REFERENCES purchase_orders(po_id),
    product_id INTEGER NOT NULL REFERENCES products(product_id),
    qty INTEGER NOT NULL CHECK (qty > 0),
    unit_cost_paisa INTEGER NOT NULL CHECK (unit_cost_paisa > 0)
);

CREATE TABLE sales (
    sale_id INTEGER PRIMARY KEY,
    branch_id INTEGER NOT NULL REFERENCES branches(branch_id),
    staff_id INTEGER NOT NULL REFERENCES staff(staff_id),
    customer_id INTEGER REFERENCES customers(customer_id),
    prescription_ref TEXT,
    created_at TEXT NOT NULL,
    request_key TEXT UNIQUE NOT NULL
);

CREATE TABLE sale_items (
    sale_item_id INTEGER PRIMARY KEY,
    sale_id INTEGER NOT NULL REFERENCES sales(sale_id),
    batch_id INTEGER NOT NULL REFERENCES batches(batch_id),
    qty INTEGER NOT NULL CHECK (qty > 0),
    unit_price_paisa INTEGER NOT NULL CHECK (unit_price_paisa > 0),
    discount_pct INTEGER NOT NULL CHECK (discount_pct BETWEEN 0 AND 100)
);

CREATE TABLE returns (
    return_id INTEGER PRIMARY KEY,
    sale_id INTEGER NOT NULL REFERENCES sales(sale_id),
    staff_id INTEGER NOT NULL REFERENCES staff(staff_id),
    reason TEXT,
    created_at TEXT NOT NULL,
    request_key TEXT UNIQUE NOT NULL
);

CREATE TABLE return_items (
    return_item_id INTEGER PRIMARY KEY,
    return_id INTEGER NOT NULL REFERENCES returns(return_id),
    sale_item_id INTEGER NOT NULL REFERENCES sale_items(sale_item_id),
    qty INTEGER NOT NULL CHECK (qty > 0),
    resellable INTEGER NOT NULL CHECK (resellable IN (0, 1))
);

CREATE TABLE stock_transfers (
    transfer_id INTEGER PRIMARY KEY,
    batch_id INTEGER NOT NULL REFERENCES batches(batch_id),
    from_branch_id INTEGER NOT NULL REFERENCES branches(branch_id),
    to_branch_id INTEGER NOT NULL REFERENCES branches(branch_id),
    staff_id INTEGER NOT NULL REFERENCES staff(staff_id),
    qty INTEGER NOT NULL CHECK (qty > 0),
    created_at TEXT NOT NULL,
    request_key TEXT UNIQUE NOT NULL,
    CHECK (from_branch_id <> to_branch_id)
);

CREATE TABLE stock_movements (
    movement_id INTEGER PRIMARY KEY,
    batch_id INTEGER NOT NULL REFERENCES batches(batch_id),
    staff_id INTEGER NOT NULL REFERENCES staff(staff_id),
    change_qty INTEGER NOT NULL CHECK (change_qty <> 0),
    qty_after INTEGER NOT NULL CHECK (qty_after >= 0),
    reason TEXT NOT NULL CHECK (reason IN ('receipt', 'sale', 'return', 'transfer_in', 'transfer_out', 'write_off', 'correction')),
    ref_id INTEGER,
    created_at TEXT NOT NULL
);

CREATE TABLE pending_actions (
    token TEXT PRIMARY KEY,
    action_type TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT
);

CREATE TRIGGER movement_role_check
BEFORE INSERT ON stock_movements
FOR EACH ROW
BEGIN
    SELECT
        CASE
            WHEN (SELECT is_active FROM staff WHERE staff_id = NEW.staff_id) IS NOT 1
                THEN RAISE(ABORT, 'staff member is not active')
            WHEN NEW.reason = 'receipt'
                AND (SELECT role FROM staff WHERE staff_id = NEW.staff_id) <> 'stock_clerk'
                THEN RAISE(ABORT, 'only a stock_clerk can log a receipt')
            WHEN NEW.reason = 'sale'
                AND (SELECT role FROM staff WHERE staff_id = NEW.staff_id) <> 'cashier'
                THEN RAISE(ABORT, 'only a cashier can log a sale')
            WHEN NEW.reason = 'write_off'
                AND (SELECT role FROM staff WHERE staff_id = NEW.staff_id) <> 'expiry_checker'
                THEN RAISE(ABORT, 'only an expiry_checker can log a write_off')
            WHEN NEW.reason IN ('return', 'transfer_in', 'transfer_out', 'correction')
                AND (SELECT role FROM staff WHERE staff_id = NEW.staff_id) <> 'manager'
                THEN RAISE(ABORT, 'only a manager can log this movement type')
        END;
END;

CREATE INDEX idx_batches_product_branch_expiry ON batches(product_id, branch_id, expiry_date);
CREATE INDEX idx_sale_items_batch ON sale_items(batch_id);
CREATE INDEX idx_stock_movements_batch_created ON stock_movements(batch_id, created_at);
CREATE INDEX idx_stock_movements_staff_created ON stock_movements(staff_id, created_at);
CREATE INDEX idx_sales_branch_created ON sales(branch_id, created_at);
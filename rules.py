import sqlite3
from contextlib import contextmanager
from datetime import date

import db
from auth import verify_pin


class RuleError(Exception):
    """Raised when an action breaks one of the shop's business rules
    (not a database error — a deliberate refusal, like 'not enough stock')."""
    pass


@contextmanager
def _write_transaction():
    """
    Open a connection and take the write lock IMMEDIATELY, before any
    checks run.

    Why this matters: imagine two cashiers both try to sell the very
    last strip of a medicine at the exact same moment. Without this,
    both could check stock, both see "1 left", and both think it's
    fine to sell — overselling by one. BEGIN IMMEDIATE grabs the lock
    up front, so the second cashier's transaction simply waits until
    the first one finishes and commits, then re-checks and correctly
    sees zero stock left.
    """
    conn = db.connect()
    conn.isolation_level = None  # we control BEGIN/COMMIT/ROLLBACK ourselves
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def _run(action_name, fn):
    """
    Run a rule function and always return a plain dict — never let a
    business refusal (RuleError) or a database constraint violation
    (IntegrityError) crash the caller with a raw traceback.
    """
    try:
        result = fn()
        return {"ok": True, **result} if isinstance(result, dict) else {"ok": True, "result": result}
    except RuleError as e:
        return {"ok": False, "error": str(e)}
    except sqlite3.IntegrityError as e:
        return {"ok": False, "error": f"{action_name} failed a database rule: {e}"}


def _article(word):
    """Return 'a' or 'an' depending on the word that follows — used so
    error messages read naturally ('an expiry_checker' vs 'a cashier')."""
    return "an" if word[0].lower() in "aeiou" else "a"


def _staff(conn, staff_id, role):
    """
    Confirm this staff member exists, is active, and holds the exact
    role required for the action being attempted. Returns the staff
    row on success; raises RuleError with a clear message otherwise.
    """
    row = conn.execute(
        "SELECT * FROM staff WHERE staff_id = ?", (staff_id,)
    ).fetchone()
    if row is None:
        raise RuleError("no such staff member")
    if not row["is_active"]:
        raise RuleError(f"{row['name']} is not an active staff member")
    if row["role"] != role:
        raise RuleError(
            f"{row['name']} is {_article(row['role'])} {row['role']}, "
            f"not {_article(role)} {role}"
        )
    return row


def login(staff_id, pin):
    """
    Check a staff_id + PIN combination. Does not require a specific
    role — anyone active with the right PIN can log in; the POS then
    routes them to their role's screen.
    """
    def _do():
        conn = db.connect()
        try:
            row = conn.execute(
                "SELECT * FROM staff WHERE staff_id = ?", (staff_id,)
            ).fetchone()
            if row is None:
                raise RuleError("no such staff member")
            if not row["is_active"]:
                raise RuleError(f"{row['name']} is not an active staff member")
            if not verify_pin(pin, row["pin_hash"]):
                raise RuleError("incorrect PIN")
            return {
                "staff_id": row["staff_id"],
                "name": row["name"],
                "role": row["role"],
                "branch_id": row["branch_id"],
            }
        finally:
            conn.close()

    return _run("login", _do)
def receive_stock(staff_id, supplier_id, items, request_key):
    """
    A stock clerk records a delivery arriving at their own branch.

    items: list of dicts, each with
        product_id, batch_no, expiry_date (YYYY-MM-DD), qty, unit_cost_paisa
    """
    def _do():
        with _write_transaction() as conn:
            staff = _staff(conn, staff_id, "stock_clerk")
            branch_id = staff["branch_id"]

            existing_po = conn.execute(
                "SELECT po_id FROM purchase_orders WHERE request_key = ?",
                (request_key,),
            ).fetchone()
            if existing_po is not None:
                return {"status": "already_done", "po_id": existing_po["po_id"]}

            if not items:
                raise RuleError("a delivery must have at least one item")

            warnings = []
            today_str = date.today().isoformat()

            for item in items:
                if not item.get("batch_no"):
                    raise RuleError("every item needs a batch number")
                if item.get("qty", 0) <= 0:
                    raise RuleError(f"quantity must be positive for batch {item.get('batch_no')}")
                if item.get("unit_cost_paisa", 0) <= 0:
                    raise RuleError(f"cost must be positive for batch {item.get('batch_no')}")
                expiry = item.get("expiry_date")
                if not expiry or expiry <= today_str:
                    raise RuleError(
                        f"batch {item.get('batch_no')} expiry date must be after today"
                    )
                days_until_expiry = (date.fromisoformat(expiry) - date.today()).days
                if days_until_expiry < 90:
                    warnings.append(
                        f"batch {item['batch_no']} expires in only {days_until_expiry} days"
                    )

            po_id = conn.execute(
                """INSERT INTO purchase_orders
                   (supplier_id, branch_id, status, created_at, received_at, received_by, request_key)
                   VALUES (?, ?, 'received', ?, ?, ?, ?)""",
                (supplier_id, branch_id, today_str, today_str, staff_id, request_key),
            ).lastrowid

            for item in items:
                conn.execute(
                    """INSERT INTO purchase_order_items (po_id, product_id, qty, unit_cost_paisa)
                       VALUES (?, ?, ?, ?)""",
                    (po_id, item["product_id"], item["qty"], item["unit_cost_paisa"]),
                )

                existing_batch = conn.execute(
                    """SELECT * FROM batches
                       WHERE product_id = ? AND branch_id = ? AND batch_no = ?""",
                    (item["product_id"], branch_id, item["batch_no"]),
                ).fetchone()

                if existing_batch is not None:
                    if existing_batch["expiry_date"] != item["expiry_date"]:
                        raise RuleError(
                            f"batch {item['batch_no']} already exists with a different "
                            f"expiry date — check the label"
                        )
                    new_qty = existing_batch["qty_on_hand"] + item["qty"]
                    conn.execute(
                        "UPDATE batches SET qty_on_hand = ? WHERE batch_id = ?",
                        (new_qty, existing_batch["batch_id"]),
                    )
                    batch_id = existing_batch["batch_id"]
                    qty_after = new_qty
                else:
                    batch_id = conn.execute(
                        """INSERT INTO batches
                           (product_id, branch_id, batch_no, expiry_date, qty_on_hand, cost_paisa)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        (item["product_id"], branch_id, item["batch_no"],
                         item["expiry_date"], item["qty"], item["unit_cost_paisa"]),
                    ).lastrowid
                    qty_after = item["qty"]

                conn.execute(
                    """INSERT INTO stock_movements
                       (batch_id, staff_id, change_qty, qty_after, reason, ref_id, created_at)
                       VALUES (?, ?, ?, ?, 'receipt', ?, ?)""",
                    (batch_id, staff_id, item["qty"], qty_after, po_id, today_str),
                )

            return {"po_id": po_id, "warnings": warnings}

    return _run("receive_stock", _do)


def sell(staff_id, items, request_key, customer_phone=None, prescription_ref=None):
    """
    A cashier sells one or more products at their own branch.

    items: list of dicts, each with product_id, qty, discount_pct
    Allocates stock from the earliest-expiring sellable batch(es) first
    (FEFO — First Expired, First Out), splitting across batches if one
    batch alone doesn't have enough.
    """
    def _do():
        with _write_transaction() as conn:
            staff = _staff(conn, staff_id, "cashier")
            branch_id = staff["branch_id"]

            existing_sale = conn.execute(
                "SELECT sale_id FROM sales WHERE request_key = ?", (request_key,)
            ).fetchone()
            if existing_sale is not None:
                return {"status": "already_done", "sale_id": existing_sale["sale_id"]}

            if not items:
                raise RuleError("a sale must have at least one item")

            today_str = date.today().isoformat()
            customer_id = None
            needs_prescription_item = False
            needs_controlled_item = False
            receipt_lines = []
            allocations = []  # (product_id, batch_id, qty, unit_price_paisa, discount_pct)
            total_paisa = 0

            for item in items:
                product = conn.execute(
                    "SELECT * FROM products WHERE product_id = ?", (item["product_id"],)
                ).fetchone()
                if product is None:
                    raise RuleError(f"no such product: {item['product_id']}")

                qty_needed = item.get("qty", 0)
                if qty_needed <= 0:
                    raise RuleError(f"quantity must be positive for {product['name']}")

                discount_pct = item.get("discount_pct", 0)
                if discount_pct > product["max_discount_pct"]:
                    raise RuleError(
                        f"{product['name']} allows at most {product['max_discount_pct']}% discount"
                    )

                if product["needs_prescription"]:
                    needs_prescription_item = True
                if product["is_controlled"]:
                    needs_controlled_item = True

                sellable_batches = conn.execute(
                    """SELECT * FROM batches
                       WHERE product_id = ? AND branch_id = ? AND expiry_date > ? AND qty_on_hand > 0
                       ORDER BY expiry_date ASC""",
                    (item["product_id"], branch_id, today_str),
                ).fetchall()

                available = sum(b["qty_on_hand"] for b in sellable_batches)
                if available < qty_needed:
                    raise RuleError(
                        f"not enough in-date stock of {product['name']} "
                        f"(have {available}, need {qty_needed})"
                    )

                remaining = qty_needed
                for batch in sellable_batches:
                    if remaining <= 0:
                        break
                    take = min(batch["qty_on_hand"], remaining)
                    allocations.append(
                        (item["product_id"], batch["batch_id"], take,
                         product["sell_price_paisa"], discount_pct)
                    )
                    remaining -= take

                line_total = qty_needed * product["sell_price_paisa"] * (100 - discount_pct) // 100
                total_paisa += line_total
                receipt_lines.append({
                    "product_name": product["name"],
                    "qty": qty_needed,
                    "unit_price_paisa": product["sell_price_paisa"],
                    "discount_pct": discount_pct,
                    "line_total_paisa": line_total,
                })

            if needs_prescription_item and not prescription_ref:
                raise RuleError("a prescription reference is required for this sale")

            if needs_controlled_item:
                if not customer_phone:
                    raise RuleError(
                        "a registered customer phone is required for a controlled item"
                    )
                customer_row = conn.execute(
                    "SELECT customer_id FROM customers WHERE phone = ?", (customer_phone,)
                ).fetchone()
                if customer_row is None:
                    raise RuleError(
                        "customer phone is not registered — a controlled item "
                        "requires an existing, registered customer"
                    )
                customer_id = customer_row["customer_id"]
            elif customer_phone:
                customer_row = conn.execute(
                    "SELECT customer_id FROM customers WHERE phone = ?", (customer_phone,)
                ).fetchone()
                customer_id = customer_row["customer_id"] if customer_row else None

            sale_id = conn.execute(
                """INSERT INTO sales
                   (branch_id, staff_id, customer_id, prescription_ref, created_at, request_key)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (branch_id, staff_id, customer_id, prescription_ref, today_str, request_key),
            ).lastrowid

            for product_id, batch_id, qty, unit_price_paisa, discount_pct in allocations:
                conn.execute(
                    """INSERT INTO sale_items
                       (sale_id, batch_id, qty, unit_price_paisa, discount_pct)
                       VALUES (?, ?, ?, ?, ?)""",
                    (sale_id, batch_id, qty, unit_price_paisa, discount_pct),
                )
                new_qty = conn.execute(
                    "SELECT qty_on_hand FROM batches WHERE batch_id = ?", (batch_id,)
                ).fetchone()["qty_on_hand"] - qty
                conn.execute(
                    "UPDATE batches SET qty_on_hand = ? WHERE batch_id = ?",
                    (new_qty, batch_id),
                )
                conn.execute(
                    """INSERT INTO stock_movements
                       (batch_id, staff_id, change_qty, qty_after, reason, ref_id, created_at)
                       VALUES (?, ?, ?, ?, 'sale', ?, ?)""",
                    (batch_id, staff_id, -qty, new_qty, sale_id, today_str),
                )

            return {
                "sale_id": sale_id,
                "items": receipt_lines,
                "total_paisa": total_paisa,
            }

    return _run("sell", _do)


def write_off_expired(staff_id, batch_id):
    """An expiry checker removes an expired batch's remaining stock."""
    def _do():
        with _write_transaction() as conn:
            staff = _staff(conn, staff_id, "expiry_checker")

            batch = conn.execute(
                "SELECT * FROM batches WHERE batch_id = ?", (batch_id,)
            ).fetchone()
            if batch is None:
                raise RuleError("no such batch")
            if batch["branch_id"] != staff["branch_id"]:
                raise RuleError("that batch is not at your branch")

            today_str = date.today().isoformat()
            if batch["expiry_date"] > today_str:
                raise RuleError("that batch has not expired yet")
            if batch["qty_on_hand"] == 0:
                return {"status": "already_done", "batch_id": batch_id}

            old_qty = batch["qty_on_hand"]
            conn.execute(
                "UPDATE batches SET qty_on_hand = 0 WHERE batch_id = ?", (batch_id,)
            )
            conn.execute(
                """INSERT INTO stock_movements
                   (batch_id, staff_id, change_qty, qty_after, reason, ref_id, created_at)
                   VALUES (?, ?, ?, 0, 'write_off', ?, ?)""",
                (batch_id, staff_id, -old_qty, batch_id, today_str),
            )
            return {"batch_id": batch_id, "qty_written_off": old_qty}

    return _run("write_off_expired", _do)


def add_product(staff_id, name, category, price_paisa, reorder_level,
                 max_discount_pct, needs_prescription, is_controlled):
    """A stock clerk adds a brand-new product to the catalogue."""
    def _do():
        with _write_transaction() as conn:
            _staff(conn, staff_id, "stock_clerk")

            existing = conn.execute(
                "SELECT product_id FROM products WHERE LOWER(name) = LOWER(?)", (name,)
            ).fetchone()
            if existing is not None:
                raise RuleError(f"a product named '{name}' already exists")

            if is_controlled and not needs_prescription:
                raise RuleError("a controlled product must also need a prescription")

            product_id = conn.execute(
                """INSERT INTO products
                   (name, category, sell_price_paisa, reorder_level,
                    max_discount_pct, needs_prescription, is_controlled)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (name, category, price_paisa, reorder_level,
                 max_discount_pct, int(needs_prescription), int(is_controlled)),
            ).lastrowid

            return {"product_id": product_id, "name": name}

    return _run("add_product", _do)
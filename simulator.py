import random
import sys
import time
import uuid
from datetime import date, timedelta

import db
import queries
import rules

DEFAULT_INTERVAL_SECONDS = 5


def get_staff_by_role(branch_id, role):
    """Return the active staff member at this branch with this role."""
    conn = db.connect_readonly()
    try:
        row = conn.execute(
            "SELECT staff_id, name FROM staff WHERE branch_id = ? AND role = ? AND is_active = 1",
            (branch_id, role),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def do_random_sale(branch_id, branch_name, tick):
    cashier = get_staff_by_role(branch_id, "cashier")
    if cashier is None:
        print(f"[{branch_name}] no cashier found, skipping sale")
        return

    products = queries.sellable_products(branch_id)
    # Controlled items need a registered customer phone we don't have here,
    # so the simulator skips them entirely rather than faking one.
    sellable = [p for p in products if not p["is_controlled"] and p["sellable_qty"] > 0]
    if not sellable:
        print(f"[{branch_name}] no sellable non-controlled stock, skipping sale")
        return

    num_items = random.randint(1, min(3, len(sellable)))
    chosen = random.sample(sellable, num_items)

    items = []
    needs_prescription = False
    for product in chosen:
        max_qty = min(product["sellable_qty"], 5)
        qty = random.randint(1, max_qty)
        discount_pct = random.choice([0, 0, 0, 5, 10])
        discount_pct = min(discount_pct, product["max_discount_pct"])
        items.append({
            "product_id": product["product_id"],
            "qty": qty,
            "discount_pct": discount_pct,
        })
        if product["needs_prescription"]:
            needs_prescription = True

    prescription_ref = f"SIM-RX-{tick}" if needs_prescription else None
    request_key = str(uuid.uuid4())

    result = rules.sell(
        cashier["staff_id"], items, request_key,
        prescription_ref=prescription_ref,
    )

    if result["ok"]:
        names = ", ".join(f"{i['qty']}x product#{i['product_id']}" for i in items)
        total_rs = result.get("total_paisa", 0) / 100
        print(
            f"[{branch_name}] {cashier['name']} sold {names} "
            f"— Sale #{result.get('sale_id')}, Rs {total_rs:.2f}"
        )
    else:
        print(f"[{branch_name}] {cashier['name']} tried a sale but it was refused: {result['error']}")


def do_restock(branch_id, branch_name):
    clerk = get_staff_by_role(branch_id, "stock_clerk")
    if clerk is None:
        print(f"[{branch_name}] no stock clerk found, skipping restock")
        return

    low = queries.low_stock(branch_id)["low_stock"]
    if not low:
        print(f"[{branch_name}] nothing below reorder level, skipping restock")
        return

    # Most urgent = lowest sellable_qty relative to its reorder level.
    most_urgent = min(low, key=lambda p: p["sellable_qty"] - p["reorder_level"])

    all_products = {p["product_id"]: p for p in queries.all_products()}
    product = None
    for p in queries.all_products():
        if p["name"] == most_urgent["product_name"]:
            product = p
            break
    if product is None:
        print(f"[{branch_name}] could not find product details for restock, skipping")
        return

    suppliers = queries.suppliers()
    if not suppliers:
        print(f"[{branch_name}] no suppliers found, skipping restock")
        return
    supplier = random.choice(suppliers)

    qty_to_order = max(product["reorder_level"] * 2, 20)
    expiry = (date.today() + timedelta(days=180)).isoformat()
    cost_paisa = round(product["sell_price_paisa"] * 0.7)
    batch_no = f"SIM-{product['product_id']}-{int(time.time())}"

    result = rules.receive_stock(
        clerk["staff_id"], supplier["supplier_id"],
        [{
            "product_id": product["product_id"],
            "batch_no": batch_no,
            "expiry_date": expiry,
            "qty": qty_to_order,
            "unit_cost_paisa": cost_paisa,
        }],
        str(uuid.uuid4()),
    )

    if result["ok"]:
        print(
            f"[{branch_name}] {clerk['name']} restocked {product['name']} "
            f"x{qty_to_order} (PO #{result.get('po_id')})"
        )
    else:
        print(f"[{branch_name}] {clerk['name']} tried to restock but it was refused: {result['error']}")


def main():
    interval = DEFAULT_INTERVAL_SECONDS
    if len(sys.argv) > 1:
        try:
            interval = int(sys.argv[1])
        except ValueError:
            print(f"Ignoring invalid interval '{sys.argv[1]}', using default {DEFAULT_INTERVAL_SECONDS}s")

    branches = queries.branches()
    if not branches:
        print("No branches found. Has seed.py been run?")
        return

    print(f"Starting pharmacy simulator (interval: {interval}s). Press Ctrl+C to stop.")

    tick = 0
    try:
        while True:
            tick += 1
            branch = random.choice(branches)

            do_random_sale(branch["branch_id"], branch["name"], tick)

            if tick % 8 == 0:
                do_restock(branch["branch_id"], branch["name"])

            time.sleep(interval)
    except KeyboardInterrupt:
        print("\nSimulator stopped.")


if __name__ == "__main__":
    main()
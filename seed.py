import csv
import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import db
from auth import hash_pin

CSV_PATH = Path(__file__).parent / "products.csv"

BRANCHES = ["Clifton", "Gulshan"]

SUPPLIERS = [
    ("MediPlus Distributors", "021-34567890"),
    ("Karachi Pharma Supplies", "021-35678901"),
    ("National Drug House", "021-36789012"),
]

CUSTOMERS = [
    ("Ahmed Hassan", "0300-1234567"),
    ("Fatima Noor", "0301-2345678"),
    ("Bilal Chaudhry", "0302-3456789"),
    ("Sana Iqbal", "0333-4567890"),
    ("Omar Farooq", "0334-5678901"),
    ("Mehak Riaz", "0321-6789012"),
    ("Hassan Abidi", "0322-7890123"),
    ("Nida Shaikh", "0345-8901234"),
    ("Tariq Mehmood", "0346-9012345"),
    ("Sobia Anwar", "0300-9988776"),
    ("Kashif Nawaz", "0301-8877665"),
    ("Rabia Sultan", "0302-7766554"),
    ("Junaid Aslam", "0333-6655443"),
    ("Mariam Yousuf", "0334-5544332"),
    ("Asad Jamil", "0321-4433221"),
]

# (name, role, branch_index or None for manager, pin)
# branch_index 0 = Clifton, 1 = Gulshan
STAFF = [
    ("Ali Raza", "stock_clerk", 0, "1111"),
    ("Sara Malik", "cashier", 0, "1212"),
    ("Bilal Ahmed", "cashier", 0, "1313"),
    ("Hina Qureshi", "expiry_checker", 0, "1414"),
    ("Usman Tariq", "stock_clerk", 1, "2111"),
    ("Ayesha Khan", "cashier", 1, "2212"),
    ("Fahad Siddiqui", "cashier", 1, "2313"),
    ("Zara Hussain", "expiry_checker", 1, "2414"),
    ("Imran Sheikh", "manager", None, "9999"),
]

VALID_ROLES = {"stock_clerk", "cashier", "expiry_checker", "manager"}


def load_and_validate_products():
    """
    Read products.csv and check every row before trusting any of it.
    Returns a list of clean product dicts. Raises ValueError (listing
    every problem found, by row number) if anything is wrong.
    """
    errors = []
    products = []
    seen_names = set()

    with open(CSV_PATH, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader, start=2):  # row 1 is the header
            name = row.get("name", "").strip()
            category = row.get("category", "").strip()

            if not name:
                errors.append(f"row {i}: name is empty")
                continue
            if name.lower() in seen_names:
                errors.append(f"row {i}: duplicate product name '{name}'")
                continue
            seen_names.add(name.lower())

            if not category:
                errors.append(f"row {i}: category is empty for '{name}'")

            try:
                price_pkr = float(row["price_pkr"])
                if price_pkr <= 0:
                    errors.append(f"row {i}: price_pkr must be positive for '{name}'")
            except (ValueError, KeyError):
                errors.append(f"row {i}: price_pkr is not a valid number for '{name}'")
                continue

            try:
                reorder_level = int(row["reorder_level"])
                if reorder_level < 0:
                    errors.append(f"row {i}: reorder_level must be >= 0 for '{name}'")
            except (ValueError, KeyError):
                errors.append(f"row {i}: reorder_level is not a valid integer for '{name}'")
                continue

            try:
                max_discount_pct = int(row["max_discount_pct"])
                if not (0 <= max_discount_pct <= 30):
                    errors.append(f"row {i}: max_discount_pct must be 0-30 for '{name}'")
            except (ValueError, KeyError):
                errors.append(f"row {i}: max_discount_pct is not a valid integer for '{name}'")
                continue

            try:
                needs_prescription = int(row["needs_prescription"])
                if needs_prescription not in (0, 1):
                    errors.append(f"row {i}: needs_prescription must be 0 or 1 for '{name}'")
            except (ValueError, KeyError):
                errors.append(f"row {i}: needs_prescription is not 0 or 1 for '{name}'")
                continue

            try:
                is_controlled = int(row["is_controlled"])
                if is_controlled not in (0, 1):
                    errors.append(f"row {i}: is_controlled must be 0 or 1 for '{name}'")
            except (ValueError, KeyError):
                errors.append(f"row {i}: is_controlled is not 0 or 1 for '{name}'")
                continue

            if is_controlled == 1 and needs_prescription != 1:
                errors.append(
                    f"row {i}: '{name}' is_controlled=1 but needs_prescription is not 1"
                )

            products.append(
                {
                    "name": name,
                    "category": category,
                    "sell_price_paisa": round(price_pkr * 100),
                    "reorder_level": reorder_level,
                    "max_discount_pct": max_discount_pct,
                    "needs_prescription": needs_prescription,
                    "is_controlled": is_controlled,
                }
            )

    if errors:
        raise ValueError(
            f"{len(errors)} problem(s) found in products.csv — nothing was saved:\n"
            + "\n".join(errors)
        )

    return products


def pick_expiry(today):
    """
    Decide a batch's expiry date, matching the spread the spec asks for:
    8% already expired, 12% expiring within 30 days, 80% comfortably fine.
    """
    r = random.random()
    if r < 0.08:
        return today - timedelta(days=random.randint(1, 60))
    elif r < 0.20:
        return today + timedelta(days=random.randint(1, 30))
    else:
        return today + timedelta(days=random.randint(90, 600))


def main():
    today = date.today()
    today_str = today.isoformat()
    now_str = today.isoformat() + " 00:00:00"

    conn = db.connect()

    existing = conn.execute("SELECT COUNT(*) AS n FROM branches").fetchone()["n"]
    if existing > 0:
        print("branches already has rows — refusing to run (the shop is already stocked).")
        conn.close()
        return

    print("Validating products.csv ...")
    products = load_and_validate_products()
    print(f"  {len(products)} products OK")

    try:
        branch_ids = {}
        for name in BRANCHES:
            cur = conn.execute("INSERT INTO branches (name) VALUES (?)", (name,))
            branch_ids[name] = cur.lastrowid

        staff_ids = []  # parallel to STAFF, so STAFF[i] -> staff_ids[i]
        clerk_by_branch = {}  # branch_id -> staff_id of its stock_clerk
        for name, role, branch_idx, pin in STAFF:
            branch_id = branch_ids[BRANCHES[branch_idx]] if branch_idx is not None else None
            cur = conn.execute(
                "INSERT INTO staff (name, role, branch_id, pin_hash) VALUES (?, ?, ?, ?)",
                (name, role, branch_id, hash_pin(pin)),
            )
            staff_ids.append(cur.lastrowid)
            if role == "stock_clerk":
                clerk_by_branch[branch_id] = cur.lastrowid

        supplier_ids = []
        for name, phone in SUPPLIERS:
            cur = conn.execute(
                "INSERT INTO suppliers (name, phone) VALUES (?, ?)", (name, phone)
            )
            supplier_ids.append(cur.lastrowid)

        for name, phone in CUSTOMERS:
            conn.execute(
                "INSERT INTO customers (name, phone) VALUES (?, ?)", (name, phone)
            )

        product_ids = []
        for p in products:
            cur = conn.execute(
                """INSERT INTO products
                   (name, category, sell_price_paisa, reorder_level,
                    max_discount_pct, needs_prescription, is_controlled)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    p["name"], p["category"], p["sell_price_paisa"],
                    p["reorder_level"], p["max_discount_pct"],
                    p["needs_prescription"], p["is_controlled"],
                ),
            )
            product_ids.append(cur.lastrowid)

        batch_count = 0
        low_stock_pairs = 0
        for product, product_id in zip(products, product_ids):
            for branch_name in BRANCHES:
                branch_id = branch_ids[branch_name]
                clerk_id = clerk_by_branch[branch_id]
                is_low_pair = random.random() < 0.20
                if is_low_pair:
                    low_stock_pairs += 1
                num_batches = random.randint(2, 3)

                for i in range(num_batches):
                    qty = random.randint(1, 4) if is_low_pair else random.randint(10, 60)
                    expiry = pick_expiry(today)
                    cost_paisa = round(
                        product["sell_price_paisa"] * random.uniform(0.65, 0.80)
                    )
                    batch_no = f"B{product_id:04d}-{branch_id}-{i + 1}"

                    cur = conn.execute(
                        """INSERT INTO batches
                           (product_id, branch_id, batch_no, expiry_date,
                            qty_on_hand, cost_paisa)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        (product_id, branch_id, batch_no, expiry.isoformat(), qty, cost_paisa),
                    )
                    batch_id = cur.lastrowid
                    batch_count += 1

                    conn.execute(
                        """INSERT INTO stock_movements
                           (batch_id, staff_id, change_qty, qty_after, reason, ref_id, created_at)
                           VALUES (?, ?, ?, ?, 'receipt', ?, ?)""",
                        (batch_id, clerk_id, qty, qty, batch_id, now_str),
                    )

        conn.commit()

    except (sqlite3.IntegrityError, sqlite3.OperationalError) as e:
        conn.rollback()
        print(f"Something went wrong, nothing was saved: {e}")
        conn.close()
        return

    # ---- Summary ----
    print()
    print("Seed complete:")
    print(f"  branches: {len(BRANCHES)}")
    print(f"  staff: {len(STAFF)}")
    print(f"  suppliers: {len(SUPPLIERS)}")
    print(f"  customers: {len(CUSTOMERS)}")
    print(f"  products: {len(products)}")
    print(f"  batches: {batch_count}")

    print()
    print("Traps per branch (as of today, sellable stock only):")
    for branch_name in BRANCHES:
        branch_id = branch_ids[branch_name]
        expired = conn.execute(
            "SELECT COUNT(*) AS n FROM batches WHERE branch_id = ? AND expiry_date <= ? AND qty_on_hand > 0",
            (branch_id, today_str),
        ).fetchone()["n"]
        expiring_soon = conn.execute(
            "SELECT COUNT(*) AS n FROM batches WHERE branch_id = ? AND expiry_date > ? AND expiry_date <= ? AND qty_on_hand > 0",
            (branch_id, today_str, (today + timedelta(days=30)).isoformat()),
        ).fetchone()["n"]
        below_reorder = conn.execute(
            """SELECT COUNT(*) AS n FROM (
                 SELECT p.product_id, p.reorder_level,
                        COALESCE(SUM(CASE WHEN b.expiry_date > ? THEN b.qty_on_hand ELSE 0 END), 0) AS sellable_qty
                 FROM products p
                 LEFT JOIN batches b ON b.product_id = p.product_id AND b.branch_id = ?
                 GROUP BY p.product_id, p.reorder_level
                 HAVING sellable_qty < p.reorder_level
               )""",
            (today_str, branch_id),
        ).fetchone()["n"]
        print(
            f"  {branch_name}: {expired} expired batches, "
            f"{expiring_soon} expiring within 30 days, "
            f"{below_reorder} products below reorder level"
        )

    print()
    print("Demo logins (staff_id, name, role, branch, PIN):")
    for (name, role, branch_idx, pin), staff_id in zip(STAFF, staff_ids):
        branch_name = BRANCHES[branch_idx] if branch_idx is not None else "-"
        print(f"  {staff_id}  {name:16s} {role:16s} {branch_name:10s} PIN {pin}")

    conn.close()


if __name__ == "__main__":
    main()
from datetime import date, timedelta

import db


def branch_id_for(name):
    """
    Turn a branch name typed by a person (POS dropdown, or the manager
    asking Claude a question) into a branch_id, or None meaning "all
    branches combined".

    Accepts "Clifton" or "Gulshan" case-insensitively. An empty string,
    "all", or "both" means no filter (both branches). Anything else is
    a typo or made-up branch name, so we raise a clear error naming the
    real options instead of silently returning nothing.
    """
    conn = db.connect_readonly()
    try:
        if name is None or name.strip() == "" or name.strip().lower() in ("all", "both"):
            return None

        row = conn.execute(
            "SELECT branch_id FROM branches WHERE LOWER(name) = LOWER(?)",
            (name.strip(),),
        ).fetchone()
        if row is None:
            valid = [r["name"] for r in conn.execute("SELECT name FROM branches ORDER BY name")]
            raise ValueError(f"unknown branch '{name}' — valid branches are: {', '.join(valid)}")
        return row["branch_id"]
    finally:
        conn.close()


def branch_name(branch_id):
    """The reverse of branch_id_for: branch_id -> its name."""
    conn = db.connect_readonly()
    try:
        row = conn.execute(
            "SELECT name FROM branches WHERE branch_id = ?", (branch_id,)
        ).fetchone()
        return row["name"] if row else None
    finally:
        conn.close()


def branches():
    """List all branches, for POS dropdowns."""
    conn = db.connect_readonly()
    try:
        rows = conn.execute("SELECT branch_id, name FROM branches ORDER BY name").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def period_range(period):
    """
    Turn a plain-English period name into a (start_date, end_date)
    pair of date objects, inclusive.

    Valid: today, yesterday, last_7_days, last_30_days, this_month.
    Anything else raises ValueError naming the valid options — the
    same pattern as branch_id_for, so a manager's typo (or Claude's
    own mistaken guess) teaches the correct options instead of
    silently returning the wrong data.
    """
    today = date.today()
    if period == "today":
        return today, today
    elif period == "yesterday":
        y = today - timedelta(days=1)
        return y, y
    elif period == "last_7_days":
        return today - timedelta(days=6), today
    elif period == "last_30_days":
        return today - timedelta(days=29), today
    elif period == "this_month":
        return today.replace(day=1), today
    else:
        raise ValueError(
            "unknown period '" + str(period) + "' — valid periods are: "
            "today, yesterday, last_7_days, last_30_days, this_month"
        )


def staff_list(branch_id=None):
    """All active staff, optionally filtered to one branch. Used by the
    POS login screen to populate the 'select your name' list."""
    conn = db.connect_readonly()
    try:
        if branch_id is None:
            rows = conn.execute(
                """SELECT s.staff_id, s.name, s.role, s.branch_id, b.name AS branch_name
                   FROM staff s LEFT JOIN branches b ON b.branch_id = s.branch_id
                   WHERE s.is_active = 1
                   ORDER BY s.name"""
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT s.staff_id, s.name, s.role, s.branch_id, b.name AS branch_name
                   FROM staff s LEFT JOIN branches b ON b.branch_id = s.branch_id
                   WHERE s.is_active = 1 AND (s.branch_id = ? OR s.role = 'manager')
                   ORDER BY s.name""",
                (branch_id,),
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def suppliers():
    """All suppliers, for the 'receive a delivery' dropdown."""
    conn = db.connect_readonly()
    try:
        rows = conn.execute("SELECT supplier_id, name, phone FROM suppliers ORDER BY name").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def categories():
    """Distinct product categories, for filters/dropdowns."""
    conn = db.connect_readonly()
    try:
        rows = conn.execute("SELECT DISTINCT category FROM products ORDER BY category").fetchall()
        return [r["category"] for r in rows]
    finally:
        conn.close()


def all_products():
    """Every product in the catalogue, for the stock clerk's product picker."""
    conn = db.connect_readonly()
    try:
        rows = conn.execute(
            """SELECT product_id, name, category, sell_price_paisa, reorder_level,
                      max_discount_pct, needs_prescription, is_controlled
               FROM products ORDER BY name"""
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def expired_batches(branch_id):
    """Batches at this branch that are expired and still have stock to
    write off. Used by the expiry checker's screen."""
    conn = db.connect_readonly()
    try:
        today_str = date.today().isoformat()
        rows = conn.execute(
            """SELECT b.batch_id, b.batch_no, b.expiry_date, b.qty_on_hand,
                      p.name AS product_name
               FROM batches b JOIN products p ON p.product_id = b.product_id
               WHERE b.branch_id = ? AND b.expiry_date <= ? AND b.qty_on_hand > 0
               ORDER BY b.expiry_date ASC
               LIMIT 50""",
            (branch_id, today_str),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def sellable_products(branch_id):
    """Products at this branch with in-date stock available, with their
    total sellable quantity. Used by the cashier's sell screen."""
    conn = db.connect_readonly()
    try:
        today_str = date.today().isoformat()
        rows = conn.execute(
            """SELECT p.product_id, p.name, p.sell_price_paisa, p.max_discount_pct,
                      p.needs_prescription, p.is_controlled,
                      SUM(b.qty_on_hand) AS sellable_qty
               FROM products p
               JOIN batches b ON b.product_id = p.product_id
               WHERE b.branch_id = ? AND b.expiry_date > ? AND b.qty_on_hand > 0
               GROUP BY p.product_id
               ORDER BY p.name""",
            (branch_id, today_str),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _as_of():
    """Every manager-facing query includes this, so when the manager
    asks the same question a minute later and gets a different number,
    it's clear that's because the shop is live, not a bug."""
    return date.today().isoformat() + " " + __import__("datetime").datetime.now().strftime("%H:%M:%S")


def shop_overview():
    """A one-screen snapshot of both branches — call this first for
    any 'how's the shop doing' type question."""
    conn = db.connect_readonly()
    try:
        today_str = date.today().isoformat()
        result = {"as_of": _as_of(), "branches": []}

        for b in conn.execute("SELECT branch_id, name FROM branches ORDER BY name").fetchall():
            branch_id = b["branch_id"]

            sales_today = conn.execute(
                """SELECT COUNT(*) AS n, COALESCE(SUM(si.qty * si.unit_price_paisa * (100 - si.discount_pct) / 100), 0) AS revenue_paisa
                   FROM sales s JOIN sale_items si ON si.sale_id = s.sale_id
                   WHERE s.branch_id = ? AND s.created_at = ?""",
                (branch_id, today_str),
            ).fetchone()

            expired = conn.execute(
                "SELECT COUNT(*) AS n FROM batches WHERE branch_id = ? AND expiry_date <= ? AND qty_on_hand > 0",
                (branch_id, today_str),
            ).fetchone()["n"]

            expiring_30 = conn.execute(
                "SELECT COUNT(*) AS n FROM batches WHERE branch_id = ? AND expiry_date > ? AND expiry_date <= ? AND qty_on_hand > 0",
                (branch_id, today_str, (date.today() + timedelta(days=30)).isoformat()),
            ).fetchone()["n"]

            low_stock_n = conn.execute(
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

            result["branches"].append({
                "branch_id": branch_id,
                "name": b["name"],
                "sales_today_count": sales_today["n"],
                "revenue_today_paisa": sales_today["revenue_paisa"],
                "expired_batches_on_shelf": expired,
                "expiring_within_30_days": expiring_30,
                "products_below_reorder": low_stock_n,
            })

        return result
    finally:
        conn.close()


def check_stock(product_query, branch_id=None):
    """Search for a product by (partial) name and show in-date stock
    per branch, plus any expired stock sitting on the shelf."""
    conn = db.connect_readonly()
    try:
        today_str = date.today().isoformat()
        like = f"%{product_query}%"

        if branch_id is None:
            branch_filter = ""
            params = (like,)
        else:
            branch_filter = "AND b.branch_id = ?"
            params = (like, branch_id)

        rows = conn.execute(
            f"""SELECT p.name AS product_name, br.name AS branch_name,
                       SUM(CASE WHEN b.expiry_date > ? THEN b.qty_on_hand ELSE 0 END) AS sellable_qty,
                       SUM(CASE WHEN b.expiry_date <= ? THEN b.qty_on_hand ELSE 0 END) AS expired_qty
                FROM products p
                JOIN batches b ON b.product_id = p.product_id
                JOIN branches br ON br.branch_id = b.branch_id
                WHERE p.name LIKE ? {branch_filter}
                GROUP BY p.product_id, b.branch_id
                ORDER BY p.name, br.name
                LIMIT 50""",
            (today_str, today_str, *params),
        ).fetchall()

        return {"as_of": _as_of(), "results": [dict(r) for r in rows]}
    finally:
        conn.close()


def low_stock(branch_id=None):
    """Products whose SELLABLE (non-expired) quantity is below their
    reorder level. Expired stock never counts toward 'in stock'."""
    conn = db.connect_readonly()
    try:
        today_str = date.today().isoformat()
        branch_filter = "AND b.branch_id = ?" if branch_id is not None else ""
        params = (today_str, branch_id) if branch_id is not None else (today_str,)

        rows = conn.execute(
            f"""SELECT p.name AS product_name, b.branch_id, br.name AS branch_name,
                       p.reorder_level,
                       COALESCE(SUM(CASE WHEN b.expiry_date > ? THEN b.qty_on_hand ELSE 0 END), 0) AS sellable_qty
                FROM products p
                LEFT JOIN batches b ON b.product_id = p.product_id {branch_filter}
                LEFT JOIN branches br ON br.branch_id = b.branch_id
                GROUP BY p.product_id, b.branch_id
                HAVING sellable_qty < p.reorder_level
                ORDER BY sellable_qty ASC
                LIMIT 50""",
            params,
        ).fetchall()

        return {"as_of": _as_of(), "low_stock": [dict(r) for r in rows]}
    finally:
        conn.close()


def expiring_soon(days=30, branch_id=None):
    """Batches expiring within N days, with the sale value at risk if
    they're not sold or written off in time."""
    conn = db.connect_readonly()
    try:
        today_str = date.today().isoformat()
        cutoff = (date.today() + timedelta(days=days)).isoformat()
        branch_filter = "AND b.branch_id = ?" if branch_id is not None else ""
        params = (today_str, cutoff, branch_id) if branch_id is not None else (today_str, cutoff)

        rows = conn.execute(
            f"""SELECT p.name AS product_name, br.name AS branch_name, b.batch_no,
                       b.expiry_date, b.qty_on_hand,
                       (b.qty_on_hand * p.sell_price_paisa) AS value_at_risk_paisa
                FROM batches b
                JOIN products p ON p.product_id = b.product_id
                JOIN branches br ON br.branch_id = b.branch_id
                WHERE b.expiry_date > ? AND b.expiry_date <= ? AND b.qty_on_hand > 0 {branch_filter}
                ORDER BY b.expiry_date ASC
                LIMIT 50""",
            params,
        ).fetchall()

        total_value = sum(r["value_at_risk_paisa"] for r in rows)
        return {"as_of": _as_of(), "expiring_soon": [dict(r) for r in rows], "total_value_at_risk_paisa": total_value}
    finally:
        conn.close()


def expired_on_shelf(branch_id=None):
    """Already-expired batches still sitting on the shelf, with their
    cost value (what the shop lost, not what it would have sold for)."""
    conn = db.connect_readonly()
    try:
        today_str = date.today().isoformat()
        branch_filter = "AND b.branch_id = ?" if branch_id is not None else ""
        params = (today_str, branch_id) if branch_id is not None else (today_str,)

        rows = conn.execute(
            f"""SELECT p.name AS product_name, br.name AS branch_name, b.batch_no,
                       b.expiry_date, b.qty_on_hand,
                       (b.qty_on_hand * b.cost_paisa) AS cost_value_paisa
                FROM batches b
                JOIN products p ON p.product_id = b.product_id
                JOIN branches br ON br.branch_id = b.branch_id
                WHERE b.expiry_date <= ? AND b.qty_on_hand > 0 {branch_filter}
                ORDER BY b.expiry_date ASC
                LIMIT 50""",
            params,
        ).fetchall()

        total_cost = sum(r["cost_value_paisa"] for r in rows)
        return {"as_of": _as_of(), "expired_on_shelf": [dict(r) for r in rows], "total_cost_value_paisa": total_cost}
    finally:
        conn.close()


def sales_summary(period, branch_id=None):
    """Revenue and gross profit by branch and category for a period.
    Gross profit = revenue after discount minus the cost of the exact
    batches sold."""
    conn = db.connect_readonly()
    try:
        start, end = period_range(period)
        branch_filter = "AND s.branch_id = ?" if branch_id is not None else ""
        params = (start.isoformat(), end.isoformat(), branch_id) if branch_id is not None else (start.isoformat(), end.isoformat())

        rows = conn.execute(
            f"""SELECT br.name AS branch_name, p.category,
                       COUNT(DISTINCT s.sale_id) AS sale_count,
                       SUM(si.qty * si.unit_price_paisa * (100 - si.discount_pct) / 100) AS revenue_paisa,
                       SUM(si.qty * si.unit_price_paisa * (100 - si.discount_pct) / 100 - si.qty * b.cost_paisa) AS gross_profit_paisa
                FROM sales s
                JOIN sale_items si ON si.sale_id = s.sale_id
                JOIN batches b ON b.batch_id = si.batch_id
                JOIN products p ON p.product_id = b.product_id
                JOIN branches br ON br.branch_id = s.branch_id
                WHERE s.created_at >= ? AND s.created_at <= ? {branch_filter}
                GROUP BY br.name, p.category
                ORDER BY br.name, revenue_paisa DESC""",
            params,
        ).fetchall()

        return {"as_of": _as_of(), "period": period, "summary": [dict(r) for r in rows]}
    finally:
        conn.close()


def top_products(period, branch_id=None, limit=10):
    """Best-selling products by quantity sold in a period."""
    conn = db.connect_readonly()
    try:
        start, end = period_range(period)
        branch_filter = "AND s.branch_id = ?" if branch_id is not None else ""
        params = (start.isoformat(), end.isoformat(), branch_id, limit) if branch_id is not None else (start.isoformat(), end.isoformat(), limit)

        rows = conn.execute(
            f"""SELECT p.name AS product_name, SUM(si.qty) AS qty_sold,
                       SUM(si.qty * si.unit_price_paisa * (100 - si.discount_pct) / 100) AS revenue_paisa
                FROM sales s
                JOIN sale_items si ON si.sale_id = s.sale_id
                JOIN batches b ON b.batch_id = si.batch_id
                JOIN products p ON p.product_id = b.product_id
                WHERE s.created_at >= ? AND s.created_at <= ? {branch_filter}
                GROUP BY p.product_id
                ORDER BY qty_sold DESC
                LIMIT ?""",
            params,
        ).fetchall()

        return {"as_of": _as_of(), "period": period, "top_products": [dict(r) for r in rows]}
    finally:
        conn.close()


def staff_activity(period, branch_id=None):
    """Sales count and revenue per staff member for a period — purely
    activity volume, not a performance judgement."""
    conn = db.connect_readonly()
    try:
        start, end = period_range(period)
        branch_filter = "AND s.branch_id = ?" if branch_id is not None else ""
        params = (start.isoformat(), end.isoformat(), branch_id) if branch_id is not None else (start.isoformat(), end.isoformat())

        rows = conn.execute(
            f"""SELECT st.name AS staff_name, st.role, br.name AS branch_name,
                       COUNT(DISTINCT s.sale_id) AS sale_count,
                       COALESCE(SUM(si.qty * si.unit_price_paisa * (100 - si.discount_pct) / 100), 0) AS revenue_paisa
                FROM sales s
                JOIN staff st ON st.staff_id = s.staff_id
                JOIN branches br ON br.branch_id = s.branch_id
                JOIN sale_items si ON si.sale_id = s.sale_id
                WHERE s.created_at >= ? AND s.created_at <= ? {branch_filter}
                GROUP BY st.staff_id
                ORDER BY revenue_paisa DESC""",
            params,
        ).fetchall()

        return {"as_of": _as_of(), "period": period, "staff_activity": [dict(r) for r in rows]}
    finally:
        conn.close()


def trace_batch(batch_no):
    """
    Trace a batch's movement history by its batch number — COUNTS only.
    Deliberately never returns customer names or phone numbers: the
    manager can see how many units moved and why, never who bought
    them from a batch trace.
    """
    conn = db.connect_readonly()
    try:
        rows = conn.execute(
            """SELECT b.batch_id, p.name AS product_name, br.name AS branch_name,
                      b.expiry_date, b.qty_on_hand, m.reason, COUNT(*) AS movement_count,
                      SUM(ABS(m.change_qty)) AS total_qty
               FROM batches b
               JOIN products p ON p.product_id = b.product_id
               JOIN branches br ON br.branch_id = b.branch_id
               LEFT JOIN stock_movements m ON m.batch_id = b.batch_id
               WHERE b.batch_no = ?
               GROUP BY b.batch_id, m.reason
               LIMIT 50""",
            (batch_no,),
        ).fetchall()

        return {"as_of": _as_of(), "batch_no": batch_no, "movements": [dict(r) for r in rows]}
    finally:
        conn.close()


def product_history(product_query, branch_id=None, limit=20):
    """Recent stock movements for a product, across all reasons."""
    conn = db.connect_readonly()
    try:
        like = f"%{product_query}%"
        branch_filter = "AND b.branch_id = ?" if branch_id is not None else ""
        params = (like, branch_id, limit) if branch_id is not None else (like, limit)

        rows = conn.execute(
            f"""SELECT p.name AS product_name, br.name AS branch_name, b.batch_no,
                       m.reason, m.change_qty, m.qty_after, m.created_at
                FROM stock_movements m
                JOIN batches b ON b.batch_id = m.batch_id
                JOIN products p ON p.product_id = b.product_id
                JOIN branches br ON br.branch_id = b.branch_id
                WHERE p.name LIKE ? {branch_filter}
                ORDER BY m.created_at DESC
                LIMIT ?""",
            params,
        ).fetchall()

        return {"as_of": _as_of(), "history": [dict(r) for r in rows]}
    finally:
        conn.close()
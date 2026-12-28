import datetime
import uuid

import streamlit as st

import queries
import rules

st.set_page_config(page_title="Pharmacy POS", layout="centered")


if "staff" not in st.session_state:
    st.session_state.staff = None
if "flash" not in st.session_state:
    st.session_state.flash = None
if "cart" not in st.session_state:
    st.session_state.cart = []
if "receipt" not in st.session_state:
    st.session_state.receipt = None
if "request_key" not in st.session_state:
    st.session_state.request_key = str(uuid.uuid4())


def flash(message, kind="success"):
    st.session_state.flash = (kind, message)


def show_flash():
    if st.session_state.flash:
        kind, message = st.session_state.flash
        getattr(st, kind)(message)
        st.session_state.flash = None


def login_screen():
    st.title("Pharmacy POS — Login")
    staff = queries.staff_list()
    if not staff:
        st.error("No active staff found. Has seed.py been run?")
        return

    options = {
        f"{s['name']} — {s['role']} — {s['branch_name'] or 'no branch'}": s
        for s in staff
    }
    choice = st.selectbox("Select your name", list(options.keys()), index=None,
                           placeholder="Choose your name...")
    pin = st.text_input("PIN", type="password")

    if st.button("Log in", type="primary"):
        if choice is None:
            st.error("Please select your name.")
            return
        selected = options[choice]
        result = rules.login(selected["staff_id"], pin)
        if result["ok"]:
            st.session_state.staff = result
            flash(f"Welcome, {result['name']}!")
            st.rerun()
        else:
            st.error(result["error"])


def header():
    staff = st.session_state.staff
    branch_label = queries.branch_name(staff["branch_id"]) if staff["branch_id"] else "All branches"
    col1, col2 = st.columns([4, 1])
    with col1:
        st.subheader(f"{staff['name']} — {staff['role']} — {branch_label}")
    with col2:
        if st.button("Log out"):
            st.session_state.staff = None
            st.session_state.cart = []
            st.session_state.receipt = None
            st.rerun()
    st.divider()
    show_flash()


def show_receipt():
    receipt = st.session_state.receipt
    if not receipt:
        return

    st.subheader(f"Receipt — Sale #{receipt['sale_id']}")
    for line in receipt["items"]:
        col1, col2 = st.columns([3, 2])
        with col1:
            st.write(
                f"{line['product_name']} x{line['qty']} "
                f"@ Rs {line['unit_price_paisa'] / 100:.2f} "
                f"(-{line['discount_pct']}%)"
            )
        with col2:
            st.write(f"Rs {line['line_total_paisa'] / 100:.2f}")
    st.write(f"**Total: Rs {receipt['total_paisa'] / 100:.2f}**")
    if st.button("Close receipt"):
        st.session_state.receipt = None
        st.rerun()
    st.divider()


def sell_screen(branch_id, staff_id):
    show_receipt()

    products = queries.sellable_products(branch_id)
    if not products:
        st.warning("No sellable stock at this branch.")
        return

    product_options = {
        f"{p['name']} — Rs {p['sell_price_paisa'] / 100:.2f} — "
        f"{p['sellable_qty']} in stock"
        + (" [Rx]" if p["needs_prescription"] else "")
        + (" [Controlled]" if p["is_controlled"] else ""): p
        for p in products
    }

    st.subheader("Add to cart")
    choice = st.selectbox(
        "Product", list(product_options.keys()), index=None,
        placeholder="Search for a product...",
    )

    if choice:
        product = product_options[choice]
        col1, col2 = st.columns(2)
        with col1:
            qty = st.number_input(
                "Quantity", min_value=1, max_value=product["sellable_qty"], value=1
            )
        with col2:
            discount_pct = st.number_input(
                "Discount %", min_value=0, max_value=product["max_discount_pct"],
                value=0,
            )

        if st.button("Add to cart"):
            st.session_state.cart.append({
                "product_id": product["product_id"],
                "name": product["name"],
                "qty": qty,
                "discount_pct": discount_pct,
                "unit_price_paisa": product["sell_price_paisa"],
                "needs_prescription": bool(product["needs_prescription"]),
                "is_controlled": bool(product["is_controlled"]),
            })
            st.rerun()

    st.divider()
    st.subheader("Cart")

    if not st.session_state.cart:
        st.write("Cart is empty.")
        return

    cart_needs_prescription = False
    cart_needs_controlled = False
    running_total = 0

    for i, item in enumerate(st.session_state.cart):
        line_total = (
            item["qty"] * item["unit_price_paisa"] * (100 - item["discount_pct"]) // 100
        )
        running_total += line_total
        if item["needs_prescription"]:
            cart_needs_prescription = True
        if item["is_controlled"]:
            cart_needs_controlled = True

        col1, col2, col3 = st.columns([3, 2, 1])
        with col1:
            st.write(f"{item['name']} x{item['qty']} (-{item['discount_pct']}%)")
        with col2:
            st.write(f"Rs {line_total / 100:.2f}")
        with col3:
            if st.button("Remove", key=f"remove_{i}"):
                st.session_state.cart.pop(i)
                st.rerun()

    st.write(f"**Total: Rs {running_total / 100:.2f}**")

    prescription_ref = None
    customer_phone = None

    if cart_needs_prescription:
        prescription_ref = st.text_input("Prescription reference (required)")

    if cart_needs_controlled:
        customer_phone = st.text_input(
            "Customer phone (required — must be a registered customer)"
        )

    if st.button("Complete sale", type="primary"):
        items = [
            {"product_id": item["product_id"], "qty": item["qty"],
             "discount_pct": item["discount_pct"]}
            for item in st.session_state.cart
        ]
        result = rules.sell(
            staff_id, items, st.session_state.request_key,
            customer_phone=customer_phone or None,
            prescription_ref=prescription_ref or None,
        )
        if result["ok"]:
            st.session_state.request_key = str(uuid.uuid4())
            st.session_state.cart = []
            if result.get("status") == "already_done":
                flash(
                    f"This sale was already recorded (Sale #{result.get('sale_id')}). "
                    "Nothing was charged twice.",
                    "info",
                )
            else:
                st.session_state.receipt = {
                    "sale_id": result["sale_id"],
                    "items": result["items"],
                    "total_paisa": result["total_paisa"],
                }
            st.rerun()
        else:
            st.error(result["error"])


def expiry_checker_screen(branch_id, staff_id):
    expired = queries.expired_batches(branch_id)
    if not expired:
        st.success("No expired stock on the shelf right now.")
        return

    st.subheader(f"Expired batches ({len(expired)})")
    for batch in expired:
        col1, col2 = st.columns([4, 1])
        with col1:
            st.write(
                f"{batch['product_name']} — batch {batch['batch_no']} — "
                f"qty {batch['qty_on_hand']} — expired {batch['expiry_date']}"
            )
        with col2:
            if st.button("Write off", key=f"writeoff_{batch['batch_id']}"):
                result = rules.write_off_expired(staff_id, batch["batch_id"])
                if result["ok"]:
                    flash(f"Wrote off {batch['product_name']} (batch {batch['batch_no']})")
                    st.rerun()
                else:
                    st.error(result["error"])


def stock_clerk_screen(branch_id, staff_id):
    tab1, tab2 = st.tabs(["Receive a delivery", "Add a new product"])

    with tab1:
        suppliers = queries.suppliers()
        if not suppliers:
            st.warning("No suppliers found.")
        else:
            supplier_options = {s["name"]: s["supplier_id"] for s in suppliers}
            supplier_choice = st.selectbox("Supplier", list(supplier_options.keys()))

            if "delivery_lines" not in st.session_state:
                st.session_state.delivery_lines = []
            if "delivery_request_key" not in st.session_state:
                st.session_state.delivery_request_key = str(uuid.uuid4())

            products = queries.all_products()
            product_options = {p["name"]: p for p in products}

            st.subheader("Add a line")
            product_choice = st.selectbox(
                "Product", list(product_options.keys()), index=None,
                placeholder="Search for a product...", key="receive_product",
            )
            batch_no = st.text_input("Batch number", key="receive_batch_no")

            min_date = datetime.date.today() + datetime.timedelta(days=1)
            expiry = st.date_input("Expiry date", min_value=min_date, key="receive_expiry")
            qty = st.number_input("Quantity", min_value=1, value=1, key="receive_qty")
            cost_rs = st.number_input("Cost per unit (Rs)", min_value=0.01, value=1.00, step=0.01, key="receive_cost")

            if st.button("Add line"):
                if product_choice and batch_no:
                    st.session_state.delivery_lines.append({
                        "product_id": product_options[product_choice]["product_id"],
                        "product_name": product_choice,
                        "batch_no": batch_no,
                        "expiry_date": expiry.isoformat(),
                        "qty": qty,
                        "unit_cost_paisa": round(cost_rs * 100),
                    })
                    st.rerun()
                else:
                    st.error("Product and batch number are required.")

            st.divider()
            st.subheader("Delivery so far")
            if not st.session_state.delivery_lines:
                st.write("No lines added yet.")
            else:
                for i, line in enumerate(st.session_state.delivery_lines):
                    col1, col2 = st.columns([4, 1])
                    with col1:
                        st.write(
                            f"{line['product_name']} — batch {line['batch_no']} — "
                            f"qty {line['qty']} — expires {line['expiry_date']}"
                        )
                    with col2:
                        if st.button("Remove", key=f"remove_delivery_{i}"):
                            st.session_state.delivery_lines.pop(i)
                            st.rerun()

                if st.button("Save delivery", type="primary"):
                    result = rules.receive_stock(
                        staff_id, supplier_options[supplier_choice],
                        st.session_state.delivery_lines,
                        st.session_state.delivery_request_key,
                    )
                    if result["ok"]:
                        st.session_state.delivery_request_key = str(uuid.uuid4())
                        st.session_state.delivery_lines = []
                        if result.get("status") == "already_done":
                            flash(
                                f"This delivery was already saved (PO #{result.get('po_id')}). "
                                "Nothing was added twice.",
                                "info",
                            )
                        else:
                            warnings = result.get("warnings", [])
                            msg = f"Delivery saved (PO #{result.get('po_id')})."
                            if warnings:
                                msg += " Warnings: " + "; ".join(warnings)
                            flash(msg)
                        st.rerun()
                    else:
                        st.error(result["error"])

    with tab2:
        st.subheader("Add a new product")
        name = st.text_input("Product name", key="new_product_name")
        category = st.text_input("Category", key="new_product_category")
        price_rs = st.number_input("Sell price (Rs)", min_value=0.01, value=1.00, step=0.01, key="new_product_price")
        reorder_level = st.number_input("Reorder level", min_value=0, value=10, key="new_product_reorder")
        max_discount_pct = st.number_input("Max discount %", min_value=0, max_value=30, value=10, key="new_product_discount")
        needs_prescription = st.checkbox("Needs prescription", key="new_product_rx")
        is_controlled = st.checkbox("Is controlled", key="new_product_controlled")

        if st.button("Add product", type="primary"):
            result = rules.add_product(
                staff_id, name, category, round(price_rs * 100),
                reorder_level, max_discount_pct, needs_prescription, is_controlled,
            )
            if result["ok"]:
                flash(f"Added product: {result['name']}")
                st.rerun()
            else:
                st.error(result["error"])


if st.session_state.staff is None:
    login_screen()
else:
    header()
    staff = st.session_state.staff
    role = staff["role"]
    if role == "cashier":
        sell_screen(staff["branch_id"], staff["staff_id"])
    elif role == "expiry_checker":
        expiry_checker_screen(staff["branch_id"], staff["staff_id"])
    elif role == "stock_clerk":
        stock_clerk_screen(staff["branch_id"], staff["staff_id"])
    elif role == "manager":
        st.info("Managers use Claude Desktop to ask questions about the shop. "
                "There is no screen for managers here.")
    else:
        st.info(f"No screen is set up for the role: {role}")
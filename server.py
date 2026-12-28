import queries
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("Pharmacy")


@mcp.tool()
def shop_overview() -> dict:
    """High-level overview of both branches: stock health, sales today, low-stock count."""
    return queries.shop_overview()


@mcp.tool()
def branches() -> list:
    """List all pharmacy branches with their IDs and names."""
    return queries.branches()


@mcp.tool()
def low_stock(branch_id: int) -> dict:
    """Products below reorder level at a branch. Pass the branch_id integer."""
    return queries.low_stock(branch_id)


@mcp.tool()
def expiring_soon(branch_id: int, days: int = 90) -> dict:
    """Batches expiring within `days` days at a branch. Defaults to 90 days."""
    return queries.expiring_soon(branch_id, days)


@mcp.tool()
def sales_summary(branch_id: int, days: int = 7) -> dict:
    """Revenue and gross profit for a branch over the last `days` days."""
    return queries.sales_summary(branch_id, days)


@mcp.tool()
def top_products(branch_id: int, days: int = 7, limit: int = 10) -> list:
    """Top-selling products by quantity at a branch over the last `days` days."""
    return queries.top_products(branch_id, days, limit)


@mcp.tool()
def check_stock(branch_id: int, product_name: str) -> dict:
    """Check current stock level for a named product at a branch."""
    return queries.check_stock(branch_id, product_name)


@mcp.tool()
def expired_on_shelf(branch_id: int) -> dict:
    """Expired batches still sitting on shelves at a branch."""
    return queries.expired_on_shelf(branch_id)


@mcp.tool()
def staff_activity(branch_id: int, days: int = 7) -> dict:
    """Staff actions and sales volumes at a branch over the last `days` days."""
    return queries.staff_activity(branch_id, days)


if __name__ == "__main__":
    mcp.run()
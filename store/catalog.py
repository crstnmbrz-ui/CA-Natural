"""Server-owned checkout catalog, matching the current storefront.

The existing Product admin is not connected to the storefront yet. Until that
migration is made, change prices here; the browser receives this same catalog.
No inventory counts are invented or decremented by this first payment version.
"""

CATALOG = {
    "shampoo": {"name": "CA Natural Shampoo", "unit_amount": 1400, "image": "ca-logos/CA logos/Products phtotos/shampoo.png"},
    "soap-small": {"name": "CA Natural Soap - Small", "unit_amount": 800, "image": "ca-logos/CA logos/Products phtotos/soaps.png"},
    "soap-large": {"name": "CA Natural Soap - Large", "unit_amount": 1000, "image": "ca-logos/CA logos/Products phtotos/soaps.png"},
    "conditioner": {"name": "CA Natural Honey Conditioner", "unit_amount": 1400, "image": "ca-logos/CA logos/Products phtotos/conditioner white background.png"},
    "hair-balm": {"name": "CA Natural Anti-Dandruff Hair Balm", "unit_amount": 1000, "image": "ca-logos/CA logos/Products phtotos/hair balm.png"},
}


def resolve_cart(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise ValueError("Please send a valid cart.")
    rows = payload["items"]
    if not rows or len(rows) > len(CATALOG):
        raise ValueError("Please add products to your cart, with one entry per product.")
    items, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid cart item.")
        sku, quantity = row.get("sku"), row.get("quantity")
        if not isinstance(sku, str) or sku not in CATALOG or sku in seen:
            raise ValueError("A product in your cart is unavailable or duplicated.")
        if type(quantity) is not int or not 1 <= quantity <= 20:
            raise ValueError("Choose between 1 and 20 of each product.")
        seen.add(sku)
        product = CATALOG[sku]
        items.append({"sku": sku, "name": product["name"], "unit_amount": product["unit_amount"], "quantity": quantity})
    return items

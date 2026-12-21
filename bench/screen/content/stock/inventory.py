"""Warehouse stock report."""
import json

LOW_STOCK_LIMIT = 5


def load_items(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def average_price(items):
    total = sum(item["price"] for item in items)
    return total / len(items)


def low_stock(items):
    return [item["name"] for item in items if item["qty"] < LOW_STOCK_LIMIT]


def main():
    items = load_items("stock.json")
    print("Items:", len(items))
    print("Average price:", average_price(items))
    print("Low stock:", ", ".join(low_stock(items)))


if __name__ == "__main__":
    main()

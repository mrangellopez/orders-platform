from collections import defaultdict
import json

warehouse_addresses = {}
with open('warehouses.json', 'r') as f:
    warehouses = json.load(f)

for warehouse in warehouses:
    warehouse_addresses[warehouse['warehouse_id']] = warehouse['address']

warehouse_products = defaultdict(set)
product_carriers = defaultdict(set)
product_descriptions = defaultdict(set)
with open(f'inventory.json', 'r') as f:
    inventory = json.load(f)

for row in inventory:
    warehouse_products[row['warehouse_id']].add((row['product_id'], row['product_description']))
    product_carriers[row['product_id']].add(row['warehouse_id'])
    product_descriptions[row['product_id']].add(row['product_description'])

descriptive_warehouse_inventory_lines = []
for warehouse_id, warehouse_items in warehouse_products.items():
    if warehouse_id not in warehouse_addresses:
        continue
    descriptive_warehouse_inventory_lines.append(f'Warehouse {warehouse_id} @ {warehouse_addresses[warehouse_id]}\n')
    for product_id, description in warehouse_items:
        descriptive_warehouse_inventory_lines.append(f'\t{product_id}: \t{description}\n')
    descriptive_warehouse_inventory_lines.append('\n')

with open('descriptive_warehouse_inventory.txt', 'w') as f:
    f.writelines(descriptive_warehouse_inventory_lines)

multi_warehouse_products_lines = []
for product_id, warehouses in product_carriers.items():
    if len(warehouses) <= 1 or product_id not in product_descriptions:
        continue
    product_description = list(product_descriptions[product_id])[0]
    multi_warehouse_products_lines.append(f'{product_id}: \t{product_description}\n')
    for warehouse_id in warehouses:
        multi_warehouse_products_lines.append(f'\t{warehouse_id}: \t{warehouse_addresses[warehouse_id]}\n')
    multi_warehouse_products_lines.append('\n')
with open('multi_warehouse_products.txt', 'w') as f:
    f.writelines(multi_warehouse_products_lines)

from typing import Optional

def validate_coordinates(coordinates: tuple[float, float]) -> tuple[float, float]:
    lon, lat = coordinates
    if not (-180 <= lon <= 180):
        raise ValueError(f"Invalid longitude {lon}; must be between -180 and 180")
    if not (-90 <= lat <= 90):
        raise ValueError(f"Invalid latitude {lat}; must be between -90 and 90")
    return coordinates

def validate_order_items(order_items: Optional[dict[str, int]]) -> Optional[dict[str, int]]:
    if order_items is None:
        return order_items

    if not order_items:
        raise ValueError(f'Order items must contain at least one item/product')

    for product_id, quantity in order_items.items():
        if quantity is None or not isinstance(quantity, int) or isinstance(quantity, bool) or quantity <= 0:
            raise ValueError(f'Order items quantity must be a positive integer')

    return order_items

def validate_card_number(card_number: str) -> str:
    card_number = card_number.strip()
    if not card_number:
        raise ValueError("Card number cannot be empty")
    elif not card_number.isdigit():
        raise ValueError("Card number must only contain digits")
    elif len(card_number) != 16:
        raise ValueError("Card number must have 16 digits")

    return card_number

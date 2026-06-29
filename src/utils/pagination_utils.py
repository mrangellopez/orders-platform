from datetime import datetime
import base64
import json
from typing import Tuple, Dict, Any


from src.config.exceptions import InvalidOrdersPaginationTokenException

def get_payload_from_pagination_token(pagination_token: str) -> dict[str, Any]:
    try:
        json_bytes = base64.urlsafe_b64decode(pagination_token.encode('utf-8'))
        payload = json.loads(json_bytes.decode('utf-8'))
        return payload
    except Exception:
        raise InvalidOrdersPaginationTokenException


def get_pagination_token_from_payload(payload: dict[str, Any]) -> str:
    # Convert dict to JSON string, encode as bytes, then Base64 encode
    json_bytes = json.dumps(payload).encode('utf-8')
    return base64.urlsafe_b64encode(json_bytes).decode('utf-8')

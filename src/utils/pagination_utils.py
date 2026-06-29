from datetime import datetime
import base64
import json
from typing import Tuple, Dict, Any


from src.config.exceptions import InvalidOrdersPaginationTokenException

def pagination_token_to_timestamptz(pagination_token: str) -> tuple[str, datetime]:
    try:
        json_bytes = base64.urlsafe_b64decode(pagination_token.encode('utf-8'))
        data = json.loads(json_bytes.decode('utf-8'))

        # Parse the ISO format string back into a datetime object
        dt_obj = datetime.fromisoformat(data["ts"])

        return data["pk"], dt_obj
    except Exception:
        raise InvalidOrdersPaginationTokenException


def timestamptz_to_pagination_token(primary_key: str, timestamp: datetime) -> str:
    data: dict[str, Any] = {
        "pk": primary_key,
        "ts": timestamp.isoformat()
    }
    # Convert dict to JSON string, encode as bytes, then Base64 encode
    json_bytes = json.dumps(data).encode('utf-8')
    return base64.urlsafe_b64encode(json_bytes).decode('utf-8')

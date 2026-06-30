from fastapi import APIRouter, HTTPException, Request, status
from typing import Optional

from src.config import exceptions as EXCEPTIONS
from src.config.config import get_logger
from src.schemas.models.order import Order
from src.schemas.api.orders import (
    CreateOrderRequest,
    ListOrdersResponse,
)
from src.services import orders_service as OrdersService

LOGGER = get_logger(__name__)
router = APIRouter(prefix='')


@router.post("/orders")
async def create_order(
    request_body: CreateOrderRequest,
    request: Request
) -> Order:
    raised_exception = None
    try:
        orders_service: OrdersService = request.app.state.orders_service
        order = await orders_service.create_order(
            customer_id=request_body.customer_id,
            delivery_address=request_body.delivery_address,
            order_items=request_body.order_items,
            card_number=request_body.card_number,
        )
        if not order:
            raised_exception = HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f'Order for customer {request_body.customer_id} was None/Empty'
            )
        return order
    except EXCEPTIONS.UnrecognizedCustomerException:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f'Unrecognized customer {request_body.customer_id}'
        )
    except EXCEPTIONS.InvalidPaymentMethod:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f'Invalid payment credentials'
        )
    except EXCEPTIONS.PaymentDeclinedException:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f'Payment declined'
        )
    except EXCEPTIONS.PaymentFailureException:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f'Payment failed'
        )
    except EXCEPTIONS.UnresolvedDeliveryAddressException:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f'Delivery Address could not be resolved'
        )
    except EXCEPTIONS.InsufficientInventoryException:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f'Insufficient inventory to fulfill order'
        )
    except EXCEPTIONS.FailedInventoryCheckException:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f'Insufficient inventory to fulfill order'
        )
    except Exception:
        LOGGER.error(f'Failed to create order', exc_info=True)
        if raised_exception:
            raise raised_exception
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

@router.get("/orders/{order_id}")
async def get_order(
    order_id: str,
    request: Request,
) -> Order:
    raised_exception = None
    try:
        orders_service: OrdersService = request.app.state.orders_service
        order = await orders_service.get_order(order_id)
        if not order:
            raised_exception = HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f'Order {order_id} was None/Empty'
            )
            raise raised_exception
        return order
    except EXCEPTIONS.UnrecognizedOrderException:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f'Order {order_id} could not be found'
        )
    except Exception:
        LOGGER.error(f'Failed to get order {order_id}', exc_info=True)
        if raised_exception:
            raise raised_exception
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

@router.get("/customers/{customer_id}/orders")
async def list_orders(
    customer_id: str,
    request: Request,
    pagination_token: Optional[str] = None,
    page_size: int = 80,
) -> ListOrdersResponse:
    raised_exception = None
    try:
        orders_service: OrdersService = request.app.state.orders_service
        orders, next_pagination_token = await orders_service.list_orders(customer_id, pagination_token, page_size)
        if orders is None:
            raised_exception = HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f'Orders for customer {customer_id} and pagination token {pagination_token} was None/Empty'
            )
            raise raised_exception

        return ListOrdersResponse(
            customer_id=customer_id,
            orders=orders,
            pagination_token=next_pagination_token
        )
    except EXCEPTIONS.InvalidOrdersPageSizeException:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid Page size param: {page_size}"
        )
    except EXCEPTIONS.InvalidOrdersPaginationTokenException:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid Pagination Token: {pagination_token}"
        )
    except EXCEPTIONS.UnrecognizedOrdersCustomerException:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Customer {customer_id} could not be found"
        )
    except Exception:
        LOGGER.error(f'Failed to list orders for customer {customer_id}, pagination token "{pagination_token}"', exc_info=True)
        if raised_exception:
            raise raised_exception
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

@router.post("/orders/{order_id}/cancel")
async def cancel_order(
    order_id: str,
    request: Request,
) -> Order:
    raised_exception = None
    try:
        orders_service: OrdersService = request.app.state.orders_service
        order = await orders_service.cancel_order(order_id)
        if order is None:
            raised_exception = HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f'Order {order_id} was None/Empty'
            )
            raise raised_exception
        return order
    except EXCEPTIONS.UnrecognizedOrderCancellationException:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Order {order_id} could not be found"
        )
    except EXCEPTIONS.OrderCancellationPaymentNotResolvableException:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Payment for order Order {order_id} could not be found"
        )
    except EXCEPTIONS.OrderCancellationPaymentNotCancellableException:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Payment for Order {order_id} could not be cancelled"
        )
    except EXCEPTIONS.OrderCancellationPaymentNotRefundableException:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Payment for Order {order_id} could not be refunded"
        )
    except EXCEPTIONS.OrderNotCancellableException:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Order {order_id} could not be cancelled"
        )
    except Exception:
        LOGGER.error(f'Failed to cancel order {order_id}', exc_info=True)
        if raised_exception:
            raise raised_exception
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

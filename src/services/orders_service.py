import asyncio
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from src.config import exceptions as EXCEPTIONS
from src.config.config import get_logger
from src.config.constants import OrderStatus, PaymentStatus
from src.clients.geocoding_service_client import GeocodingServiceClient
from src.clients.payments_service_client import (
    PaymentsServiceClient,
    AuthorizePaymentResponse,
    SettlePaymentResponse,
    CancelPaymentResponse,
    RefundPaymentResponse,
)
from src.db.postgis_db import PostgisDB, Tables
from src.schemas.models.order import Order
from src.schemas.models.payment import Payment
from src.schemas.models.customer import Customer
from src.schemas.api.orders import ListOrdersOrder
from src.utils.pagination_utils import (
    get_payload_from_pagination_token,
    get_pagination_token_from_payload,
)

LOGGER = get_logger(__name__)

MAX_NUM_INVENTORY_CHECKS = 5
MAX_PAGE_SIZE = 1000


class OrdersService:
    def __init__(
        self,
        postgisdb: PostgisDB,
        geocoding_service_client: GeocodingServiceClient,
        payments_service_client: PaymentsServiceClient,
    ):
        self.postgisdb = postgisdb
        self.geocoding_service_client = geocoding_service_client
        self.payments_service_client = payments_service_client

    async def create_order(
        self,
        customer_id: str,
        delivery_address: str,
        order_items: dict[str, int],
        card_number: str,
    ) -> Optional[Order]:

        # Validate customer
        customer_row = await self.postgisdb.get_row(
            table=Tables.CUSTOMERS,
            pk_col='customer_id',
            pk=customer_id,
        )
        if not customer_row:
            raise EXCEPTIONS.UnrecognizedCustomerException
        customer: Customer = Customer.model_validate(customer_row)

        # Validate customer and address
        delivery_coordinates = None
        if not delivery_address:
            delivery_address = customer.address
            delivery_coordinates = customer.location

        # Try to resolve delivery coordinates
        if not delivery_coordinates:
            try:
                delivery_coordinates = await self.geocoding_service_client.get_address_coordinates(delivery_address)
                if delivery_coordinates is None:
                    raise EXCEPTIONS.UnresolvedDeliveryAddressException
            except Exception as e:
                raise EXCEPTIONS.UnresolvedDeliveryAddressException

        # First try to Create a pending order
        order_row = await self.postgisdb.upsert_row(
            table=Tables.ORDERS,
            pk_col='order_id',
            payload={
                'customer_id': customer_id,
                'status': OrderStatus.PENDING,
                'delivery_address': delivery_address,
                'delivery_coordinates': delivery_coordinates,
            },
        )
        order: Order = Order.model_validate(order_row)

        # add order items from order into order_items table
        try:
            await self.postgisdb.upsert_rows_atomic([{
                'table': Tables.ORDER_ITEMS,
                'pk_col': 'order_id,product_id',
                'payload': {
                    'order_id': order.order_id,
                    'product_id': product_id,
                    'quantity': quantity
                }
            } for product_id, quantity in order_items.items()])
            order.order_items = order_items
        except Exception :
            LOGGER.error(f'Failed to create order items for customer {customer_id}', exc_info=True)
            order.status = OrderStatus.CANCELLED
            await self.postgisdb.upsert_row(
                table=Tables.ORDERS,
                pk_col='order_id',
                payload={'order_id': order.order_id, 'status': OrderStatus.FAILED},
            )
            raise

        # Then check and lock inventory
        warehouse_id: str = None
        order_amount: Decimal = Decimal(0.0)
        err = None
        for _ in range(MAX_NUM_INVENTORY_CHECKS):
            try:
                warehouse_id, order_amount = await self.postgisdb.reserve_order_inventory(order.order_id)
                if warehouse_id:
                    break
            except Exception as e:
                err = e
            await asyncio.sleep(3)  # wait 3 seconds per inventory check

        if not warehouse_id:
            await self.postgisdb.upsert_row(
                table=Tables.ORDERS,
                pk_col='order_id',
                payload={'order_id': order.order_id, 'status': OrderStatus.FAILED},
            )
            order.status = OrderStatus.FAILED
            if err:
                raise EXCEPTIONS.FailedInventoryCheckException
            raise EXCEPTIONS.InsufficientInventoryException

        order.warehouse_id = warehouse_id
        order.amount = order_amount

        # Then create a payment row
        try:
            payment_row = await self.postgisdb.upsert_row(
                table=Tables.PAYMENTS,
                pk_col='payment_id',
                payload={
                    'customer_id': customer_id,
                    'status': PaymentStatus.PENDING,
                    'amount': order.amount,
                    'description': f'Payment for customer {customer_id} for order {order.order_id}'
                }
            )
        except Exception as e:
            LOGGER.error(f'Failed to create payment for customer {customer_id} on order {order.order_id}', exc_info=True)
            try:
                await self.postgisdb.restock_order_inventory(order.order_id, OrderStatus.FAILED)
            except Exception as e:
                LOGGER.error(f'Failed to restock inventory for order {order.order_id} to warehouse {warehouse_id}')
            raise e

        payment = Payment.model_validate(payment_row)
        await self.postgisdb.upsert_row(
            table=Tables.ORDERS,
            pk_col='order_id',
            payload={
                'order_id': order.order_id,
                'payment_id': payment.payment_id,
            }
        )
        order.payment_id = payment.payment_id

        # Then authorize a payment
        raised_exception = None
        exception_reason = None
        try:
            auth_payment_response: AuthorizePaymentResponse = await self.payments_service_client.authorize_payment(card_number)
            payment.external_payment_id = auth_payment_response.external_payment_id
            payment.status = auth_payment_response.payment_status
            payment.description = auth_payment_response.reason

            if payment.status == PaymentStatus.REJECTED:
                raised_exception = EXCEPTIONS.PaymentDeclinedException
                exception_reason = auth_payment_response.reason
                raise raised_exception
            if payment.status == PaymentStatus.FAILED or payment.status != PaymentStatus.AUTHORIZED:
                raised_exception = EXCEPTIONS.PaymentFailureException
                exception_reason = auth_payment_response.reason
                raise raised_exception
            await self.postgisdb.upsert_row(
                table=Tables.PAYMENTS,
                pk_col='payment_id',
                payload={
                    'payment_id': payment.payment_id,
                    'status': PaymentStatus.AUTHORIZED,
                    'external_payment_id': payment.external_payment_id,
                },
            )
        except Exception as e:
            description = '; '.join([_ for _ in [payment.description, exception_reason] if _])
            payload = {
                'payment_id': payment.payment_id,
            }
            if description:
                payload['description'] = description
            try:
                payment_status = PaymentStatus.FAILED
                if payment.status:
                    payment_status = payment.status
                payload['status'] = payment_status
                await self.postgisdb.upsert_row(
                    table=Tables.PAYMENTS,
                    pk_col='payment_id',
                    payload=payload,
                )
            except Exception:
                LOGGER.error(f'Failed to set payment status for payment on order {order.order_id}')
            try:
                await self.postgisdb.restock_order_inventory(order.order_id, OrderStatus.FAILED)
            except Exception as e:
                LOGGER.error(f'Failed to restock inventory for order {order.order_id} to warehouse {warehouse_id}')
            if raised_exception:
                raise raised_exception
            raise e

        # Then mark order as confirmed
        await self.postgisdb.upsert_row(
            table=Tables.ORDERS,
            pk_col='order_id',
            payload={'order_id': order.order_id, 'status': OrderStatus.CONFIRMED},
        )
        order.status = OrderStatus.CONFIRMED

        # Then settle the payment
        raised_exception = None
        exception_reason = None
        payment_status = None
        try:
            settle_payment_response: SettlePaymentResponse = await self.payments_service_client.settle_payment(payment.external_payment_id)
            payment.status = settle_payment_response.payment_status
            payment.description = settle_payment_response.reason
            payment_status = payment.status
            if payment_status == PaymentStatus.REJECTED:
                raised_exception = EXCEPTIONS.PaymentDeclinedException
                exception_reason = settle_payment_response.reason
                raise raised_exception
            if payment_status == PaymentStatus.FAILED or payment_status != PaymentStatus.SETTLED:
                raised_exception = EXCEPTIONS.PaymentFailureException
                exception_reason = settle_payment_response.reason
                raise raised_exception
            await self.postgisdb.upsert_row(
                table=Tables.PAYMENTS,
                pk_col='payment_id',
                payload={'payment_id': payment.payment_id, 'status': PaymentStatus.SETTLED},
            )

        except Exception as e:
            description = '; '.join([_ for _ in [payment.description, exception_reason] if _])
            payload = {
                'payment_id': payment.payment_id,
            }
            if description:
                payload['description'] = description
            try:
                if not payment_status:
                    payment_status = PaymentStatus.FAILED
                payload['status'] = payment_status
                await self.postgisdb.upsert_row(
                    table=Tables.PAYMENTS,
                    pk_col='payment_id',
                    payload=payload,
                )
            except Exception:
                LOGGER.error(f'Failed to set payment status for payment on order {order.order_id}')
            try:
                await self.postgisdb.restock_order_inventory(order.order_id, OrderStatus.CANCELLED)
            except Exception:
                LOGGER.error(f'Failed to restock inventory for order {order.order_id} to warehouse {warehouse_id}')
            if raised_exception:
                raise raised_exception
            raise e

        return order


    async def get_order(
        self,
        order_id: str
    ) -> Order:
        order_row = await self.postgisdb.get_row(
            table=Tables.ORDERS,
            pk_col='order_id',
            pk=order_id
        )

        if not order_row:
            raise EXCEPTIONS.UnrecognizedOrderException

        order: Order = Order.model_validate(order_row)

        order_items = {}
        pagination_limit = 500
        last_product_id = None
        where = {
            'order_id': ('=', order_id),
        }
        while True:
            composite_key_cols = None
            composite_key_vals = None
            if last_product_id:
                composite_key_cols = ['product_id']
                composite_key_vals = [last_product_id]

            next_order_items = await self.postgisdb.get_rows_composite(
                table=Tables.ORDER_ITEMS,
                where=where,
                limit=pagination_limit + 1,
                composite_key_cols=composite_key_cols,
                composite_key_vals=composite_key_vals,
                composite_key_operator='>' if composite_key_cols and composite_key_vals else None,
                order_by=['product_id ASC'],
            )
            order_items.update({
                noi['product_id']: noi['quantity'] for noi in next_order_items
            })
            if not next_order_items or len(next_order_items) < pagination_limit + 1:
                break
            next_order_items.pop()
            if order_items:
                product_ids = list(order_items.keys())
                last_product_id = sorted(product_ids)[-1]

        order.order_items = order_items
        return order


    async def list_orders(
        self,
        customer_id: str,
        pagination_token: Optional[str] = None,
        page_size: int = 80,
    ) -> tuple[list[ListOrdersOrder], Optional[str]]:
        if page_size > MAX_PAGE_SIZE or page_size < 1:
            raise EXCEPTIONS.InvalidOrdersPageSizeException
        resolved_order_id = None
        if not pagination_token:
            up_to_timestamp: datetime = datetime.now(timezone.utc)
        else:
            data = get_payload_from_pagination_token(pagination_token)
            resolved_customer_id = data.get('cid', None)
            resolved_order_id = data.get('oid', None)
            if resolved_customer_id != customer_id:
                raise EXCEPTIONS.InvalidOrdersPaginationTokenException
            try:
                up_to_timestamp = datetime.fromisoformat(data.get('ts', ''))
            except Exception:
                raise EXCEPTIONS.InvalidOrdersPaginationTokenException

        try:
            composite_key_cols = ['created_at']
            composite_key_vals = [up_to_timestamp]
            order_bys = ['created_at DESC']
            if resolved_order_id:
                composite_key_cols.append('order_id')
                composite_key_vals.append(resolved_order_id)
                order_bys.append('order_id DESC')

            orders_rows = await self.postgisdb.get_rows_composite(
                table=Tables.ORDERS,
                where={
                    'customer_id': ('=', customer_id),
                },
                composite_key_cols=composite_key_cols,
                composite_key_vals=composite_key_vals,
                composite_key_operator='<',
                order_by=order_bys,
                limit=page_size + 1,
            )
        except Exception:
            raise EXCEPTIONS.UnrecognizedOrdersCustomerException

        orders: list[ListOrdersOrder] = [
            ListOrdersOrder.model_validate(o) for o in orders_rows
        ]

        if not orders or len(orders) < page_size + 1:
            return orders, None
        orders.pop()
        next_pagination_token = get_pagination_token_from_payload({
            'cid': customer_id,
            'oid': orders[-1].order_id,
            'ts': orders[-1].created_at.isoformat()
        })
        return orders, next_pagination_token


    async def cancel_order(
        self,
        order_id: str
    ) -> Order:
        try:
            order: Order = await self.get_order(order_id)
        except EXCEPTIONS.UnrecognizedOrderException:
            raise EXCEPTIONS.UnrecognizedOrderCancellationException

        # include Cancelled so this API can redrive any payment cancellations/refunds in case of errors.
        if order.status not in (OrderStatus.PENDING, OrderStatus.CONFIRMED, OrderStatus.CANCELLED):
            raise EXCEPTIONS.OrderNotCancellableException

        payment_row = await self.postgisdb.get_row(
            table=Tables.PAYMENTS,
            pk_col='payment_id',
            pk=order.payment_id
        )
        if not payment_row and order.status != OrderStatus.PENDING:
            LOGGER.error(f'Failed to find payment {order.payment_id} for order {order_id}')
            raise EXCEPTIONS.OrderCancellationPaymentNotResolvableException

        payment: Payment = Payment.model_validate(payment_row) if payment_row is not None else None

        if payment is not None and payment.status == PaymentStatus.UNKNOWN:
            LOGGER.error(f'Failed to resolve payment status for payment {order.payment_id} on order {order_id}')
            raise EXCEPTIONS.OrderCancellationPaymentNotResolvableException

        original_payment_status = payment.status if payment is not None else None
        final_payment_status = None
        if payment is not None and payment.status in (PaymentStatus.PENDING, PaymentStatus.AUTHORIZED):
            # Try to cancel payment
            cancel_payment_response: CancelPaymentResponse = await self.payments_service_client.cancel_payment(
                payment.external_payment_id
            )
            if cancel_payment_response.payment_status != PaymentStatus.CANCELLED:
                description = '; '.join([_ for _ in [payment.description, cancel_payment_response.reason] if _])
                payload = {
                    'payment_id': payment.payment_id,
                    'status': payment.status,
                }
                if description:
                    payload['description'] = description
                await self.postgisdb.upsert_row(
                    table=Tables.PAYMENTS,
                    pk_col='payment_id',
                    payload=payload,
                )
                raise EXCEPTIONS.OrderCancellationPaymentNotCancellableException

            final_payment_status = cancel_payment_response.payment_status
        elif payment is not None and payment.status == PaymentStatus.SETTLED:
            # Try to refund payment
            refund_payment_response: RefundPaymentResponse = await self.payments_service_client.refund_payment(
                payment.external_payment_id
            )
            if refund_payment_response.payment_status != PaymentStatus.REFUNDED:
                description = '; '.join([_ for _ in [payment.description, refund_payment_response.reason] if _])
                payload = {
                    'payment_id': payment.payment_id,
                    'status': payment.status,
                }
                if description:
                    payload['description'] = description
                await self.postgisdb.upsert_row(
                    table=Tables.PAYMENTS,
                    pk_col='payment_id',
                    payload=payload,
                )
                raise EXCEPTIONS.OrderCancellationPaymentNotRefundableException
            final_payment_status = refund_payment_response.payment_status

        if payment is not None and final_payment_status is not None and original_payment_status != final_payment_status:
            await self.postgisdb.upsert_row(
                table=Tables.PAYMENTS,
                pk_col='payment_id',
                payload={'payment_id': payment.payment_id, 'status': final_payment_status},
            )

        # Don't rewrite the order status if it's already been cancelled.
        if order.status != OrderStatus.CANCELLED:
            order.status = OrderStatus.CANCELLED
            await self.postgisdb.upsert_row(
                table=Tables.ORDERS,
                pk_col='order_id',
                payload={'order_id': order.order_id, 'status': order.status},
            )

        return order

from collections.abc import Callable
from fastapi import status
import random
import uuid
from typing import Optional, Self, TypeVar

from src.config.constants import PaymentStatus
from src.utils.validation_utils import validate_card_number

def _chance(percentage) -> bool:
    return random.random() < (percentage / 100)

class PaymentServiceResponse:
    def __init__(
        self,
        external_payment_id: str,
        payment_status: PaymentStatus,
        reason: Optional[str],
        status_code: status
    ):
        self.external_payment_id = external_payment_id
        self.payment_status = payment_status
        self.reason = reason
        self.status_code = status_code


PaymentServiceResponseType = TypeVar("PaymentServiceResponseType", bound="PaymentServiceResponse")

class AuthorizePaymentResponse(PaymentServiceResponse):
    pass

class SettlePaymentResponse(PaymentServiceResponse):
    pass

class CancelPaymentResponse(PaymentServiceResponse):
    pass

class RefundPaymentResponse(PaymentServiceResponse):
    pass


class PaymentsServiceClient:
    def __init__(self):
        self._payment_creation_success_rate = 80
        self._payment_settlement_rejected_rate = 5
        self._payment_settlement_failure_rate = 1
        self._payment_cancellation_rejected_rate = 30
        self._payment_cancellation_failure_rate = 10
        self._payment_refund_rejected_rate = 30
        self._payment_refund_failure_rate = 10

        self.payment_status = {}

    async def open(self):
        pass

    async def close(self):
        pass

    def _check_for_invalid_or_noop_request(
        self,
        external_payment_id: str,
        calling_func: Callable,
        response_class_type: type[PaymentServiceResponseType]
    ) -> Optional[PaymentServiceResponse]:
        if external_payment_id not in self.payment_status:
            return response_class_type(
                external_payment_id,
                PaymentStatus.UNKNOWN,
                'Payment not found',
                status.HTTP_404_NOT_FOUND
            )

        payment_status = self.payment_status[external_payment_id]
        if ((calling_func == self.settle_payment and payment_status != PaymentStatus.AUTHORIZED)
            or (calling_func == self.cancel_payment and payment_status != PaymentStatus.AUTHORIZED)
            or (calling_func == self.refund_payment and payment_status != PaymentStatus.SETTLED)):
            return response_class_type(
                external_payment_id,
                payment_status,
                f'Cannot transition payment status to {payment_status} from current status',
                status.HTTP_409_CONFLICT
            )

        if ((calling_func == self.settle_payment and payment_status == PaymentStatus.SETTLED)
            or (calling_func == self.cancel_payment and payment_status == PaymentStatus.CANCELLED)
            or (calling_func == self.refund_payment and payment_status == PaymentStatus.REFUNDED)):
            return response_class_type(
                external_payment_id,
                payment_status,
                f'Payment state already set to {payment_status}',
                status.HTTP_200_OK
            )

        return None


    async def authorize_payment(self, card_number: str) -> AuthorizePaymentResponse:
        external_payment_id = str(uuid.uuid4())
        payment_status, reason, status_code = PaymentStatus.REJECTED, '', status.HTTP_422_UNPROCESSABLE_ENTITY

        try:
            card_number = validate_card_number(card_number)
        except ValueError as e:
            reason = str(e)

        if reason:
            self.payment_status[external_payment_id] = payment_status
            return AuthorizePaymentResponse(
                external_payment_id,
                payment_status,
                reason,
                status_code
            )

        if _chance(self._payment_creation_success_rate):
            payment_status = PaymentStatus.AUTHORIZED
            status_code = status.HTTP_201_CREATED
        else:
            payment_status = PaymentStatus.FAILED
            reason = 'Payment creation failed'
            status_code = status.HTTP_500_INTERNAL_SERVER_ERROR

        self.payment_status[external_payment_id] = payment_status

        return AuthorizePaymentResponse(
            external_payment_id,
            payment_status,
            reason,
            status_code
        )

    async def settle_payment(self, external_payment_id: str) -> SettlePaymentResponse:
        invalid_request_check_response = self._check_for_invalid_or_noop_request(
            external_payment_id,
            self.settle_payment,
            SettlePaymentResponse,
        )

        if invalid_request_check_response is not None:
            return invalid_request_check_response

        reason = None
        payment_status = PaymentStatus.SETTLED
        status_code = status.HTTP_200_OK

        if _chance(self._payment_settlement_rejected_rate):
            reason = 'Payment settlement rejected'
            payment_status = PaymentStatus.REJECTED
            status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
        elif _chance(self._payment_settlement_failure_rate):
            reason = 'Payment settlement failed'
            payment_status = PaymentStatus.FAILED
            status_code = status.HTTP_500_INTERNAL_SERVER_ERROR

        self.payment_status[external_payment_id] = payment_status
        return SettlePaymentResponse(
            external_payment_id,
            payment_status,
            reason,
            status_code
        )

    async def cancel_payment(self, external_payment_id: str) -> CancelPaymentResponse:
        invalid_request_check_response = self._check_for_invalid_or_noop_request(
            external_payment_id,
            self.cancel_payment,
            CancelPaymentResponse,
        )

        if invalid_request_check_response is not None:
            return invalid_request_check_response

        reason = None
        payment_status = self.payment_status[external_payment_id]
        status_code = status.HTTP_200_OK

        if _chance(self._payment_cancellation_rejected_rate):
            reason = 'Payment cancellation rejected'
            status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
        elif _chance(self._payment_cancellation_failure_rate):
            reason = 'Payment cancellation failed'
            status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
        else:
            payment_status = PaymentStatus.CANCELLED

        self.payment_status[external_payment_id] = payment_status
        return CancelPaymentResponse(
            external_payment_id,
            payment_status,
            reason,
            status_code
        )


    async def refund_payment(self, external_payment_id: str) -> RefundPaymentResponse:
        invalid_request_check_response = self._check_for_invalid_or_noop_request(
            external_payment_id,
            self.refund_payment,
            RefundPaymentResponse,
        )

        if invalid_request_check_response is not None:
            return invalid_request_check_response

        reason = None
        payment_status = self.payment_status[external_payment_id]
        status_code = status.HTTP_200_OK

        if _chance(self._payment_refund_rejected_rate):
            reason = 'Payment refund rejected'
            status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
        elif _chance(self._payment_refund_failure_rate):
            reason = 'Payment refund failed'
            status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
        else:
            payment_status = PaymentStatus.REFUNDED

        self.payment_status[external_payment_id] = payment_status
        return RefundPaymentResponse(
            external_payment_id,
            payment_status,
            reason,
            status_code
        )
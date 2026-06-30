
# ====== base exceptions ======
class CreateOrderException(Exception):
    pass

class GetOrderException(Exception):
    pass

class ListOrdersException(Exception):
    pass

class CancelOrderException(Exception):
    pass

# ====== Create Order exceptions ======

class UnrecognizedCustomerException(CreateOrderException):
    pass

class InvalidPaymentMethod(CreateOrderException):
    pass

class PaymentDeclinedException(CreateOrderException):
    pass

class PaymentFailureException(CreateOrderException):
    pass

class UnresolvedDeliveryAddressException(CreateOrderException):
    pass

class InsufficientInventoryException(CreateOrderException):
    pass

class FailedInventoryCheckException(CreateOrderException):
    pass

# ====== Get Order exceptions ======
class UnrecognizedOrderException(GetOrderException):
    pass

# ====== List Orders exceptions ======
class InvalidOrdersPageSizeException(ListOrdersException):
    pass

class InvalidOrdersPaginationTokenException(ListOrdersException):
    pass

class UnrecognizedOrdersCustomerException(ListOrdersException):
    pass

# ====== Cancel Order exceptions ======
class UnrecognizedOrderCancellationException(CancelOrderException):
    pass

class OrderCancellationPaymentNotResolvableException(CancelOrderException):
    pass

class OrderCancellationPaymentNotCancellableException(CancelOrderException):
    pass

class OrderCancellationPaymentNotRefundableException(CancelOrderException):
    pass

class OrderNotCancellableException(CancelOrderException):
    pass

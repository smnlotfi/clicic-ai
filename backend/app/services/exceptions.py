class DomainError(Exception):
    code: str = "domain_error"
    status_code: int = 400

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotFoundError(DomainError):
    code = "not_found"
    status_code = 404


class SlotTakenError(DomainError):
    code = "slot_taken"
    status_code = 409


class PastBookingError(DomainError):
    code = "past_booking"
    status_code = 400


class DoctorUnavailableError(DomainError):
    code = "doctor_unavailable"
    status_code = 409


class CancellationPolicyError(DomainError):
    code = "cancellation_policy"
    status_code = 400


class BookingHorizonError(DomainError):
    code = "booking_horizon"
    status_code = 400


class ConflictError(DomainError):
    code = "conflict"
    status_code = 409

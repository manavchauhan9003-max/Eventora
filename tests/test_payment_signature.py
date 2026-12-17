import hashlib
import hmac

import pytest
import razorpay

from app.services.payment_gateway import verify_payment_signature

SECRET = "unit-test-key-secret"
ORDER, PAY = "order_ABC123", "pay_XYZ789"


def sign(order: str = ORDER, pay: str = PAY, secret: str = SECRET) -> str:
    return hmac.new(secret.encode(), f"{order}|{pay}".encode(), hashlib.sha256).hexdigest()


def test_a_correct_signature_is_accepted() -> None:
    assert verify_payment_signature(ORDER, PAY, sign(), SECRET) is True


@pytest.mark.parametrize("bad", [None, "", "  ", "0" * 64, "caf\u00e9" * 16, "\u2713"])
def test_wrong_or_odd_signatures_are_rejected_without_crashing(bad) -> None:
    assert verify_payment_signature(ORDER, PAY, bad, SECRET) is False


def test_the_signature_is_bound_to_both_ids_and_the_secret() -> None:
    good = sign()
    assert verify_payment_signature("order_OTHER", PAY, good, SECRET) is False
    assert verify_payment_signature(ORDER, "pay_OTHER", good, SECRET) is False
    assert verify_payment_signature(ORDER, PAY, good, "another-secret") is False


def test_swapping_the_ids_does_not_verify() -> None:
    assert verify_payment_signature(PAY, ORDER, sign(), SECRET) is False


def test_our_check_agrees_with_the_official_sdk() -> None:
    """Independent cross-check of the 'order_id|payment_id' formula (tell me if the SDK call errors)."""
    sdk = razorpay.Client(auth=("rzp_test_abc", SECRET)).utility

    def sdk_accepts(signature: str) -> bool:
        try:
            return sdk.verify_payment_signature(
                {"razorpay_order_id": ORDER, "razorpay_payment_id": PAY, "razorpay_signature": signature}
            ) is not False
        except Exception:
            return False

    assert sdk_accepts(sign()) is True and verify_payment_signature(ORDER, PAY, sign(), SECRET) is True
    assert sdk_accepts("0" * 64) is False and verify_payment_signature(ORDER, PAY, "0" * 64, SECRET) is False
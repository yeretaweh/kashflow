"""Account, transfer, flag, balance, and status types for Cashflow.

Integer widths (`u128`, `u64`, `u32`, `u16`) are enforced on construction so values stay
within their declared ranges.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum

U16_MAX = (1 << 16) - 1
U32_MAX = (1 << 32) - 1
U63_MAX = (1 << 63) - 1
U64_MAX = (1 << 64) - 1
U128_MAX = (1 << 128) - 1

NS_PER_SECOND = 1_000_000_000


def _check_uint(value: int, bits: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an int")
    if not 0 <= value <= (1 << bits) - 1:
        raise ValueError(f"{name} out of u{bits} range: {value}")
    return value


class CreateAccountStatus(IntEnum):
    """Status codes returned by account creation."""

    DEPRECATED_OK = 0
    LINKED_EVENT_FAILED = 1
    LINKED_EVENT_CHAIN_OPEN = 2
    TIMESTAMP_MUST_BE_ZERO = 3
    RESERVED_FIELD = 4
    RESERVED_FLAG = 5
    ID_MUST_NOT_BE_ZERO = 6
    ID_MUST_NOT_BE_INT_MAX = 7
    FLAGS_ARE_MUTUALLY_EXCLUSIVE = 8
    DEBITS_PENDING_MUST_BE_ZERO = 9
    DEBITS_POSTED_MUST_BE_ZERO = 10
    CREDITS_PENDING_MUST_BE_ZERO = 11
    CREDITS_POSTED_MUST_BE_ZERO = 12
    LEDGER_MUST_NOT_BE_ZERO = 13
    CODE_MUST_NOT_BE_ZERO = 14
    EXISTS_WITH_DIFFERENT_FLAGS = 15
    EXISTS_WITH_DIFFERENT_USER_DATA_128 = 16
    EXISTS_WITH_DIFFERENT_USER_DATA_64 = 17
    EXISTS_WITH_DIFFERENT_USER_DATA_32 = 18
    EXISTS_WITH_DIFFERENT_LEDGER = 19
    EXISTS_WITH_DIFFERENT_CODE = 20
    EXISTS = 21
    IMPORTED_EVENT_EXPECTED = 22
    IMPORTED_EVENT_NOT_EXPECTED = 23
    IMPORTED_EVENT_TIMESTAMP_OUT_OF_RANGE = 24
    IMPORTED_EVENT_TIMESTAMP_MUST_NOT_ADVANCE = 25
    IMPORTED_EVENT_TIMESTAMP_MUST_NOT_REGRESS = 26
    CREATED = U32_MAX


class CreateTransferStatus(IntEnum):
    """Status codes returned by transfer creation."""

    DEPRECATED_OK = 0
    LINKED_EVENT_FAILED = 1
    LINKED_EVENT_CHAIN_OPEN = 2
    TIMESTAMP_MUST_BE_ZERO = 3
    RESERVED_FLAG = 4
    ID_MUST_NOT_BE_ZERO = 5
    ID_MUST_NOT_BE_INT_MAX = 6
    FLAGS_ARE_MUTUALLY_EXCLUSIVE = 7
    DEBIT_ACCOUNT_ID_MUST_NOT_BE_ZERO = 8
    DEBIT_ACCOUNT_ID_MUST_NOT_BE_INT_MAX = 9
    CREDIT_ACCOUNT_ID_MUST_NOT_BE_ZERO = 10
    CREDIT_ACCOUNT_ID_MUST_NOT_BE_INT_MAX = 11
    ACCOUNTS_MUST_BE_DIFFERENT = 12
    PENDING_ID_MUST_BE_ZERO = 13
    PENDING_ID_MUST_NOT_BE_ZERO = 14
    PENDING_ID_MUST_NOT_BE_INT_MAX = 15
    PENDING_ID_MUST_BE_DIFFERENT = 16
    TIMEOUT_RESERVED_FOR_PENDING_TRANSFER = 17
    DEPRECATED_18 = 18
    LEDGER_MUST_NOT_BE_ZERO = 19
    CODE_MUST_NOT_BE_ZERO = 20
    DEBIT_ACCOUNT_NOT_FOUND = 21
    CREDIT_ACCOUNT_NOT_FOUND = 22
    ACCOUNTS_MUST_HAVE_THE_SAME_LEDGER = 23
    TRANSFER_MUST_HAVE_THE_SAME_LEDGER_AS_ACCOUNTS = 24
    PENDING_TRANSFER_NOT_FOUND = 25
    PENDING_TRANSFER_NOT_PENDING = 26
    PENDING_TRANSFER_HAS_DIFFERENT_DEBIT_ACCOUNT_ID = 27
    PENDING_TRANSFER_HAS_DIFFERENT_CREDIT_ACCOUNT_ID = 28
    PENDING_TRANSFER_HAS_DIFFERENT_LEDGER = 29
    PENDING_TRANSFER_HAS_DIFFERENT_CODE = 30
    EXCEEDS_PENDING_TRANSFER_AMOUNT = 31
    PENDING_TRANSFER_HAS_DIFFERENT_AMOUNT = 32
    PENDING_TRANSFER_ALREADY_POSTED = 33
    PENDING_TRANSFER_ALREADY_VOIDED = 34
    PENDING_TRANSFER_EXPIRED = 35
    EXISTS_WITH_DIFFERENT_FLAGS = 36
    EXISTS_WITH_DIFFERENT_DEBIT_ACCOUNT_ID = 37
    EXISTS_WITH_DIFFERENT_CREDIT_ACCOUNT_ID = 38
    EXISTS_WITH_DIFFERENT_AMOUNT = 39
    EXISTS_WITH_DIFFERENT_PENDING_ID = 40
    EXISTS_WITH_DIFFERENT_USER_DATA_128 = 41
    EXISTS_WITH_DIFFERENT_USER_DATA_64 = 42
    EXISTS_WITH_DIFFERENT_USER_DATA_32 = 43
    EXISTS_WITH_DIFFERENT_TIMEOUT = 44
    EXISTS_WITH_DIFFERENT_CODE = 45
    EXISTS = 46
    OVERFLOWS_DEBITS_PENDING = 47
    OVERFLOWS_CREDITS_PENDING = 48
    OVERFLOWS_DEBITS_POSTED = 49
    OVERFLOWS_CREDITS_POSTED = 50
    OVERFLOWS_DEBITS = 51
    OVERFLOWS_CREDITS = 52
    OVERFLOWS_TIMEOUT = 53
    EXCEEDS_CREDITS = 54
    EXCEEDS_DEBITS = 55
    IMPORTED_EVENT_EXPECTED = 56
    IMPORTED_EVENT_NOT_EXPECTED = 57
    IMPORTED_EVENT_TIMESTAMP_OUT_OF_RANGE = 58
    IMPORTED_EVENT_TIMESTAMP_MUST_NOT_ADVANCE = 59
    IMPORTED_EVENT_TIMESTAMP_MUST_NOT_REGRESS = 60
    IMPORTED_EVENT_TIMESTAMP_MUST_POSTDATE_DEBIT_ACCOUNT = 61
    IMPORTED_EVENT_TIMESTAMP_MUST_POSTDATE_CREDIT_ACCOUNT = 62
    IMPORTED_EVENT_TIMEOUT_MUST_BE_ZERO = 63
    CLOSING_TRANSFER_MUST_BE_PENDING = 64
    DEBIT_ACCOUNT_ALREADY_CLOSED = 65
    CREDIT_ACCOUNT_ALREADY_CLOSED = 66
    EXISTS_WITH_DIFFERENT_LEDGER = 67
    ID_ALREADY_FAILED = 68
    CREATED = U32_MAX


@dataclass(frozen=True)
class AccountFlags:
    """Bit layout mirrors `tb.AccountFlags` (packed struct u16)."""

    linked: bool = False
    debits_must_not_exceed_credits: bool = False
    credits_must_not_exceed_debits: bool = False
    history: bool = False
    imported: bool = False
    closed: bool = False

    def to_u16(self) -> int:
        return (
            int(self.linked)
            | (int(self.debits_must_not_exceed_credits) << 1)
            | (int(self.credits_must_not_exceed_debits) << 2)
            | (int(self.history) << 3)
            | (int(self.imported) << 4)
            | (int(self.closed) << 5)
        )

    @classmethod
    def from_u16(cls, bits: int) -> AccountFlags:
        _check_uint(bits, 16, "flags")
        if bits >> 6:
            raise ValueError("reserved flag bits set")
        return cls(
            linked=bool(bits & 1 << 0),
            debits_must_not_exceed_credits=bool(bits & 1 << 1),
            credits_must_not_exceed_debits=bool(bits & 1 << 2),
            history=bool(bits & 1 << 3),
            imported=bool(bits & 1 << 4),
            closed=bool(bits & 1 << 5),
        )


@dataclass(frozen=True)
class TransferFlags:
    """Bit layout mirrors `tb.TransferFlags` (packed struct u16)."""

    linked: bool = False
    pending: bool = False
    post_pending_transfer: bool = False
    void_pending_transfer: bool = False
    balancing_debit: bool = False
    balancing_credit: bool = False
    closing_debit: bool = False
    closing_credit: bool = False
    imported: bool = False

    def to_u16(self) -> int:
        return sum(int(flag) << index for index, flag in enumerate(self._fields()))

    def _fields(self) -> tuple[bool, ...]:
        return (
            self.linked,
            self.pending,
            self.post_pending_transfer,
            self.void_pending_transfer,
            self.balancing_debit,
            self.balancing_credit,
            self.closing_debit,
            self.closing_credit,
            self.imported,
        )

    @classmethod
    def from_u16(cls, bits: int) -> TransferFlags:
        _check_uint(bits, 16, "flags")
        if bits >> 9:
            raise ValueError("reserved flag bits set")
        return cls(*(bool(bits & 1 << index) for index in range(9)))


@dataclass
class Account:
    id: int
    ledger: int
    code: int
    user_data_128: int = 0
    user_data_64: int = 0
    user_data_32: int = 0
    reserved: int = 0
    flags: AccountFlags = field(default_factory=AccountFlags)
    timestamp: int = 0
    debits_pending: int = 0
    debits_posted: int = 0
    credits_pending: int = 0
    credits_posted: int = 0

    def __post_init__(self) -> None:
        for name in (
            "id",
            "debits_pending",
            "debits_posted",
            "credits_pending",
            "credits_posted",
            "user_data_128",
        ):
            _check_uint(getattr(self, name), 128, name)
        _check_uint(self.user_data_64, 64, "user_data_64")
        _check_uint(self.user_data_32, 32, "user_data_32")
        _check_uint(self.reserved, 32, "reserved")
        _check_uint(self.ledger, 32, "ledger")
        _check_uint(self.code, 16, "code")
        _check_uint(self.timestamp, 64, "timestamp")

    def debits_exceed_credits(self, amount: int) -> bool:
        return (
            self.flags.debits_must_not_exceed_credits
            and self.debits_pending + self.debits_posted + amount > self.credits_posted
        )

    def credits_exceed_debits(self, amount: int) -> bool:
        return (
            self.flags.credits_must_not_exceed_debits
            and self.credits_pending + self.credits_posted + amount > self.debits_posted
        )

    def copy(self) -> Account:
        return Account(**vars(self))


@dataclass
class Transfer:
    id: int
    debit_account_id: int
    credit_account_id: int
    amount: int
    ledger: int
    code: int
    pending_id: int = 0
    user_data_128: int = 0
    user_data_64: int = 0
    user_data_32: int = 0
    timeout: int = 0
    flags: TransferFlags = field(default_factory=TransferFlags)
    timestamp: int = 0

    def __post_init__(self) -> None:
        for name in (
            "id",
            "debit_account_id",
            "credit_account_id",
            "amount",
            "pending_id",
            "user_data_128",
        ):
            _check_uint(getattr(self, name), 128, name)
        _check_uint(self.user_data_64, 64, "user_data_64")
        _check_uint(self.user_data_32, 32, "user_data_32")
        _check_uint(self.timeout, 32, "timeout")
        _check_uint(self.ledger, 32, "ledger")
        _check_uint(self.code, 16, "code")
        _check_uint(self.timestamp, 64, "timestamp")

    def timeout_ns(self) -> int:
        return self.timeout * NS_PER_SECOND


class TransferPendingStatus(IntEnum):
    NONE = 0
    PENDING = 1
    POSTED = 2
    VOIDED = 3
    EXPIRED = 4


@dataclass
class TransferPending:
    timestamp: int
    status: TransferPendingStatus


@dataclass(frozen=True)
class AccountBalance:
    debits_pending: int
    debits_posted: int
    credits_pending: int
    credits_posted: int
    timestamp: int


@dataclass(frozen=True)
class AccountEvent:
    timestamp: int
    debit_account_id: int
    credit_account_id: int
    amount: int
    transfer_id: int
    transfer_flags: TransferFlags
    pending_status: TransferPendingStatus = TransferPendingStatus.NONE


@dataclass(frozen=True)
class Result:
    """Result of an account or transfer operation: a status plus an optional timestamp."""

    status: int
    timestamp: int = 0

    @property
    def created(self) -> bool:
        return self.status in (CreateAccountStatus.CREATED, CreateTransferStatus.CREATED)

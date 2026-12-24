"""In-memory port of the stripped-down `src/state_machine.zig`.

INCOMPLETE / WORK IN PROGRESS.
This port deliberately preserves the four omissions of the Zig tree:
  1. No double-spending prevention (`debits_exceed_credits` / `credits_exceed_debits`).
  2. No transaction deduplication / idempotency (duplicate transfer IDs are applied again).
  3. No balance consistency invariants (balances may drift / go negative).
  4. No transaction recovery (all state is in memory and lost on restart).

Additionally, pending transfers (post/void/expire) and linked-event chains are not ported.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from dataclasses import replace

from .model import (
    U63_MAX,
    U128_MAX,
    Account,
    AccountBalance,
    AccountEvent,
    CreateAccountStatus,
    CreateTransferStatus,
    Result,
    Transfer,
    TransferFlags,
)


def _sum_overflows(a: int, b: int, max_value: int = U128_MAX) -> bool:
    """Mirrors Zig's `sum_overflows` without relying on integer wrapping."""
    return a + b > max_value


class StateMachine:
    """Minimal, non-durable state machine with the same validation order as the Zig port."""

    def __init__(self, *, now_ns: Callable[[], int] | None = None) -> None:
        self._now_ns = now_ns or time.time_ns
        self.accounts: dict[int, Account] = {}
        self.transfers: list[Transfer] = []
        self.account_events: list[AccountEvent] = []
        self.commit_timestamp: int = 0

    # ------------------------------------------------------------------
    # Accounts
    # ------------------------------------------------------------------

    def create_accounts(self, batch: Iterable[Account]) -> list[Result]:
        return [self._create_account(account) for account in batch]

    def _create_account(self, a: Account) -> Result:
        if a.reserved != 0:
            return Result(CreateAccountStatus.RESERVED_FIELD)
        if a.flags.to_u16() >> 6:
            return Result(CreateAccountStatus.RESERVED_FLAG)

        if a.id == 0:
            return Result(CreateAccountStatus.ID_MUST_NOT_BE_ZERO)
        if a.id == U128_MAX:
            return Result(CreateAccountStatus.ID_MUST_NOT_BE_INT_MAX)

        if (existing := self.accounts.get(a.id)) is not None:
            return self._create_account_exists(a, existing)

        if a.flags.debits_must_not_exceed_credits and a.flags.credits_must_not_exceed_debits:
            return Result(CreateAccountStatus.FLAGS_ARE_MUTUALLY_EXCLUSIVE)
        if a.debits_pending != 0:
            return Result(CreateAccountStatus.DEBITS_PENDING_MUST_BE_ZERO)
        if a.debits_posted != 0:
            return Result(CreateAccountStatus.DEBITS_POSTED_MUST_BE_ZERO)
        if a.credits_pending != 0:
            return Result(CreateAccountStatus.CREDITS_PENDING_MUST_BE_ZERO)
        if a.credits_posted != 0:
            return Result(CreateAccountStatus.CREDITS_POSTED_MUST_BE_ZERO)
        if a.ledger == 0:
            return Result(CreateAccountStatus.LEDGER_MUST_NOT_BE_ZERO)
        if a.code == 0:
            return Result(CreateAccountStatus.CODE_MUST_NOT_BE_ZERO)

        # TODO(WIP): no AOF / VSR recovery; imported-event regression checks against
        # historical LSM keys are not available in this in-memory port.
        if a.flags.imported:
            if a.timestamp == 0 or a.timestamp <= self.commit_timestamp:
                return Result(CreateAccountStatus.IMPORTED_EVENT_TIMESTAMP_MUST_NOT_REGRESS)
            timestamp_actual = a.timestamp
        else:
            if a.timestamp != 0:
                return Result(CreateAccountStatus.TIMESTAMP_MUST_BE_ZERO)
            timestamp_actual = self._next_timestamp()

        self.accounts[a.id] = Account(
            id=a.id,
            debits_pending=0,
            debits_posted=0,
            credits_pending=0,
            credits_posted=0,
            user_data_128=a.user_data_128,
            user_data_64=a.user_data_64,
            user_data_32=a.user_data_32,
            reserved=0,
            ledger=a.ledger,
            code=a.code,
            flags=a.flags,
            timestamp=timestamp_actual,
        )
        self.commit_timestamp = timestamp_actual
        return Result(CreateAccountStatus.CREATED, timestamp_actual)

    @staticmethod
    def _create_account_exists(a: Account, e: Account) -> Result:
        if a.flags != e.flags:
            return Result(CreateAccountStatus.EXISTS_WITH_DIFFERENT_FLAGS)
        if a.user_data_128 != e.user_data_128:
            return Result(CreateAccountStatus.EXISTS_WITH_DIFFERENT_USER_DATA_128)
        if a.user_data_64 != e.user_data_64:
            return Result(CreateAccountStatus.EXISTS_WITH_DIFFERENT_USER_DATA_64)
        if a.user_data_32 != e.user_data_32:
            return Result(CreateAccountStatus.EXISTS_WITH_DIFFERENT_USER_DATA_32)
        if a.ledger != e.ledger:
            return Result(CreateAccountStatus.EXISTS_WITH_DIFFERENT_LEDGER)
        if a.code != e.code:
            return Result(CreateAccountStatus.EXISTS_WITH_DIFFERENT_CODE)
        return Result(CreateAccountStatus.EXISTS, e.timestamp)

    # ------------------------------------------------------------------
    # Transfers
    # ------------------------------------------------------------------

    def create_transfers(self, batch: Iterable[Transfer]) -> list[Result]:
        return [self._create_transfer(transfer) for transfer in batch]

    def _create_transfer(self, t: Transfer) -> Result:
        timestamp_event = self._next_timestamp()
        assert timestamp_event > self.commit_timestamp

        if t.flags.to_u16() >> 9:
            return Result(CreateTransferStatus.RESERVED_FLAG)
        if t.id == 0:
            return Result(CreateTransferStatus.ID_MUST_NOT_BE_ZERO)
        if t.id == U128_MAX:
            return Result(CreateTransferStatus.ID_MUST_NOT_BE_INT_MAX)

        # TODO(WIP): transaction deduplication / idempotency is not implemented.
        # Duplicate transfer IDs are accepted and applied more than once. The Zig
        # `self.forest.grooves.transfers.get(t.id)` lookup and `create_transfer_exists`
        # comparison were removed.

        if t.flags.post_pending_transfer or t.flags.void_pending_transfer:
            raise NotImplementedError("post/void pending transfers are not ported")

        if t.debit_account_id == 0:
            return Result(CreateTransferStatus.DEBIT_ACCOUNT_ID_MUST_NOT_BE_ZERO)
        if t.debit_account_id == U128_MAX:
            return Result(CreateTransferStatus.DEBIT_ACCOUNT_ID_MUST_NOT_BE_INT_MAX)
        if t.credit_account_id == 0:
            return Result(CreateTransferStatus.CREDIT_ACCOUNT_ID_MUST_NOT_BE_ZERO)
        if t.credit_account_id == U128_MAX:
            return Result(CreateTransferStatus.CREDIT_ACCOUNT_ID_MUST_NOT_BE_INT_MAX)
        if t.credit_account_id == t.debit_account_id:
            return Result(CreateTransferStatus.ACCOUNTS_MUST_BE_DIFFERENT)

        if t.pending_id != 0:
            raise NotImplementedError("pending transfers are not ported")
        if not t.flags.pending:
            if t.timeout != 0:
                return Result(CreateTransferStatus.TIMEOUT_RESERVED_FOR_PENDING_TRANSFER)
            if t.flags.closing_debit or t.flags.closing_credit:
                return Result(CreateTransferStatus.CLOSING_TRANSFER_MUST_BE_PENDING)

        if t.ledger == 0:
            return Result(CreateTransferStatus.LEDGER_MUST_NOT_BE_ZERO)
        if t.code == 0:
            return Result(CreateTransferStatus.CODE_MUST_NOT_BE_ZERO)

        dr_account = self.accounts.get(t.debit_account_id)
        if dr_account is None:
            return Result(CreateTransferStatus.DEBIT_ACCOUNT_NOT_FOUND)
        cr_account = self.accounts.get(t.credit_account_id)
        if cr_account is None:
            return Result(CreateTransferStatus.CREDIT_ACCOUNT_NOT_FOUND)

        if dr_account.ledger != cr_account.ledger:
            return Result(CreateTransferStatus.ACCOUNTS_MUST_HAVE_THE_SAME_LEDGER)
        if t.ledger != dr_account.ledger:
            return Result(CreateTransferStatus.TRANSFER_MUST_HAVE_THE_SAME_LEDGER_AS_ACCOUNTS)

        if t.flags.imported:
            if t.timestamp == 0 or t.timestamp <= timestamp_event:
                return Result(CreateTransferStatus.IMPORTED_EVENT_TIMESTAMP_MUST_NOT_REGRESS)
            if t.timestamp <= dr_account.timestamp:
                return Result(
                    CreateTransferStatus.IMPORTED_EVENT_TIMESTAMP_MUST_POSTDATE_DEBIT_ACCOUNT
                )
            if t.timestamp <= cr_account.timestamp:
                return Result(
                    CreateTransferStatus.IMPORTED_EVENT_TIMESTAMP_MUST_POSTDATE_CREDIT_ACCOUNT
                )
            if t.timeout != 0:
                return Result(CreateTransferStatus.IMPORTED_EVENT_TIMEOUT_MUST_BE_ZERO)
            timestamp_actual = t.timestamp
        else:
            if t.timestamp != 0:
                return Result(CreateTransferStatus.TIMESTAMP_MUST_BE_ZERO)
            timestamp_actual = timestamp_event

        if dr_account.flags.closed:
            return Result(CreateTransferStatus.DEBIT_ACCOUNT_ALREADY_CLOSED)
        if cr_account.flags.closed:
            return Result(CreateTransferStatus.CREDIT_ACCOUNT_ALREADY_CLOSED)

        amount_actual = t.amount
        if t.flags.balancing_debit:
            dr_balance = dr_account.debits_posted + dr_account.debits_pending
            amount_actual = min(amount_actual, dr_account.credits_posted - dr_balance)
        if t.flags.balancing_credit:
            cr_balance = cr_account.credits_posted + cr_account.credits_pending
            amount_actual = min(amount_actual, cr_account.debits_posted - cr_balance)
        amount_actual = max(0, amount_actual)  # Zig uses saturating subtraction (`-|`).

        if t.flags.pending:
            if _sum_overflows(amount_actual, dr_account.debits_pending):
                return Result(CreateTransferStatus.OVERFLOWS_DEBITS_PENDING)
            if _sum_overflows(amount_actual, cr_account.credits_pending):
                return Result(CreateTransferStatus.OVERFLOWS_CREDITS_PENDING)
        if _sum_overflows(amount_actual, dr_account.debits_posted):
            return Result(CreateTransferStatus.OVERFLOWS_DEBITS_POSTED)
        if _sum_overflows(amount_actual, cr_account.credits_posted):
            return Result(CreateTransferStatus.OVERFLOWS_CREDITS_POSTED)
        if _sum_overflows(amount_actual, dr_account.debits_pending + dr_account.debits_posted):
            return Result(CreateTransferStatus.OVERFLOWS_DEBITS)
        if _sum_overflows(amount_actual, cr_account.credits_pending + cr_account.credits_posted):
            return Result(CreateTransferStatus.OVERFLOWS_CREDITS)

        if timestamp_actual > U63_MAX or t.timeout > U63_MAX // 1_000_000_000:
            return Result(CreateTransferStatus.OVERFLOWS_TIMEOUT)
        if timestamp_actual + t.timeout_ns() > U63_MAX:
            return Result(CreateTransferStatus.OVERFLOWS_TIMEOUT)

        # TODO(WIP): double-spending and balance consistency checks are not implemented.
        # `debits_exceed_credits` / `credits_exceed_debits` (the Zig equivalents of
        # `EXCEEDS_CREDITS` and `EXCEEDS_DEBITS`) are intentionally never enforced.
        # Balances may become negative/inconsistent and funds may be double spent.

        stored = Transfer(
            id=t.id,
            debit_account_id=t.debit_account_id,
            credit_account_id=t.credit_account_id,
            amount=amount_actual,
            ledger=t.ledger,
            code=t.code,
            pending_id=t.pending_id,
            user_data_128=t.user_data_128,
            user_data_64=t.user_data_64,
            user_data_32=t.user_data_32,
            timeout=t.timeout,
            flags=t.flags,
            timestamp=timestamp_actual,
        )
        self.transfers.append(stored)  # Append-only: duplicate IDs are stored again.

        dr_new = dr_account.copy()
        cr_new = cr_account.copy()
        if t.flags.pending:
            dr_new.debits_pending += amount_actual
            cr_new.credits_pending += amount_actual
        else:
            dr_new.debits_posted += amount_actual
            cr_new.credits_posted += amount_actual

        if t.flags.closing_debit:
            dr_new.flags = replace(dr_new.flags, closed=True)
        if t.flags.closing_credit:
            cr_new.flags = replace(cr_new.flags, closed=True)

        self.accounts[dr_account.id] = dr_new
        self.accounts[cr_account.id] = cr_new
        self.account_events.append(
            AccountEvent(
                timestamp=timestamp_actual,
                debit_account_id=dr_account.id,
                credit_account_id=cr_account.id,
                amount=amount_actual,
                transfer_id=t.id,
                transfer_flags=t.flags,
            )
        )
        self.commit_timestamp = timestamp_actual
        return Result(CreateTransferStatus.CREATED, timestamp_actual)

    # ------------------------------------------------------------------
    # Queries (in-memory equivalents; no LSM index)
    # ------------------------------------------------------------------

    def lookup_accounts(self, ids: Iterable[int]) -> list[Account | None]:
        return [self.accounts.get(account_id) for account_id in ids]

    def get_account_balances(self, account_id: int) -> AccountBalance | None:
        account = self.accounts.get(account_id)
        if account is None:
            return None
        return AccountBalance(
            debits_pending=account.debits_pending,
            debits_posted=account.debits_posted,
            credits_pending=account.credits_pending,
            credits_posted=account.credits_posted,
            timestamp=account.timestamp,
        )

    def get_account_transfers(self, account_id: int) -> list[Transfer]:
        return [
            transfer
            for transfer in self.transfers
            if transfer.debit_account_id == account_id
            or transfer.credit_account_id == account_id
        ]

    def _next_timestamp(self) -> int:
        timestamp = self._now_ns()
        return max(timestamp, self.commit_timestamp + 1)

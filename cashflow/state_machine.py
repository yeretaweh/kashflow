"""In-memory ledger state machine for Cashflow.

Handles account and transfer creation, idempotency, balance-bound flags, pending
transfers (post/void/expire), and account/transfer queries.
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
    TransferPending,
    TransferPendingStatus,
)

_EXISTS_STATUSES = frozenset(
    status
    for status in CreateTransferStatus
    if status.name == "EXISTS" or status.name.startswith("EXISTS_WITH_DIFFERENT_")
)


def _sum_overflows(a: int, b: int, max_value: int = U128_MAX) -> bool:
    """Return True when adding `a` and `b` would exceed `max_value`."""
    return a + b > max_value


class StateMachine:
    """In-memory account and transfer state machine."""

    def __init__(self, *, now_ns: Callable[[], int] | None = None) -> None:
        self._now_ns = now_ns or time.time_ns
        self.accounts: dict[int, Account] = {}
        self.transfers: list[Transfer] = []
        self.transfers_by_id: dict[int, Transfer] = {}
        self.failed_transfer_ids: set[int] = set()
        self.pending_transfers: dict[int, TransferPending] = {}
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
        results = []
        for transfer in batch:
            result = self._create_transfer(transfer)
            if not result.created and result.status not in _EXISTS_STATUSES:
                self.failed_transfer_ids.add(transfer.id)
            results.append(result)
        return results

    def _create_transfer(self, t: Transfer) -> Result:
        timestamp_event = self._next_timestamp()
        assert timestamp_event > self.commit_timestamp

        if t.flags.to_u16() >> 9:
            return Result(CreateTransferStatus.RESERVED_FLAG)
        if t.id == 0:
            return Result(CreateTransferStatus.ID_MUST_NOT_BE_ZERO)
        if t.id == U128_MAX:
            return Result(CreateTransferStatus.ID_MUST_NOT_BE_INT_MAX)

        if (existing := self.transfers_by_id.get(t.id)) is not None:
            return self._create_transfer_exists(t, existing)
        if t.id in self.failed_transfer_ids:
            return Result(CreateTransferStatus.ID_ALREADY_FAILED)

        if t.flags.post_pending_transfer or t.flags.void_pending_transfer:
            return self._post_or_void_pending_transfer(t)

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
            return Result(CreateTransferStatus.PENDING_ID_MUST_BE_ZERO)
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
        amount_actual = max(0, amount_actual)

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

        if dr_account.debits_exceed_credits(amount_actual):
            return Result(CreateTransferStatus.EXCEEDS_CREDITS)
        if cr_account.credits_exceed_debits(amount_actual):
            return Result(CreateTransferStatus.EXCEEDS_DEBITS)

        stored = replace(t, amount=amount_actual, timestamp=timestamp_actual)
        self.transfers.append(stored)
        self.transfers_by_id[stored.id] = stored

        dr_new = dr_account.copy()
        cr_new = cr_account.copy()
        pending_status = TransferPendingStatus.NONE
        if t.flags.pending:
            dr_new.debits_pending += amount_actual
            cr_new.credits_pending += amount_actual
            pending_status = TransferPendingStatus.PENDING
            self.pending_transfers[stored.id] = TransferPending(timestamp_actual, pending_status)
        else:
            dr_new.debits_posted += amount_actual
            cr_new.credits_posted += amount_actual

        if not t.flags.pending and (t.flags.closing_debit or t.flags.closing_credit):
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
                transfer_id=stored.id,
                transfer_flags=stored.flags,
                pending_status=pending_status,
            )
        )
        self.commit_timestamp = timestamp_actual
        self._verify_balance_consistency(t.ledger)
        return Result(CreateTransferStatus.CREATED, timestamp_actual)

    def _create_transfer_exists(self, t: Transfer, e: Transfer) -> Result:
        if t.flags != e.flags:
            return Result(CreateTransferStatus.EXISTS_WITH_DIFFERENT_FLAGS)
        if t.pending_id != e.pending_id:
            return Result(CreateTransferStatus.EXISTS_WITH_DIFFERENT_PENDING_ID)
        if t.timeout != e.timeout:
            return Result(CreateTransferStatus.EXISTS_WITH_DIFFERENT_TIMEOUT)

        if t.flags.post_pending_transfer or t.flags.void_pending_transfer:
            pending = self.transfers_by_id.get(t.pending_id)
            if pending is None:
                return Result(CreateTransferStatus.PENDING_TRANSFER_NOT_FOUND)
            if t.debit_account_id != e.debit_account_id or t.debit_account_id != pending.debit_account_id:
                return Result(CreateTransferStatus.EXISTS_WITH_DIFFERENT_DEBIT_ACCOUNT_ID)
            if t.credit_account_id != e.credit_account_id or t.credit_account_id != pending.credit_account_id:
                return Result(CreateTransferStatus.EXISTS_WITH_DIFFERENT_CREDIT_ACCOUNT_ID)
            t_amount = pending.amount if t.flags.post_pending_transfer and t.amount == 0 else t.amount
            if t_amount != e.amount:
                return Result(CreateTransferStatus.EXISTS_WITH_DIFFERENT_AMOUNT)
        else:
            if t.debit_account_id != e.debit_account_id:
                return Result(CreateTransferStatus.EXISTS_WITH_DIFFERENT_DEBIT_ACCOUNT_ID)
            if t.credit_account_id != e.credit_account_id:
                return Result(CreateTransferStatus.EXISTS_WITH_DIFFERENT_CREDIT_ACCOUNT_ID)
            if t.flags.balancing_debit or t.flags.balancing_credit:
                if t.amount < e.amount:
                    return Result(CreateTransferStatus.EXISTS_WITH_DIFFERENT_AMOUNT)
            elif t.amount != e.amount:
                return Result(CreateTransferStatus.EXISTS_WITH_DIFFERENT_AMOUNT)

        if t.user_data_128 != e.user_data_128:
            return Result(CreateTransferStatus.EXISTS_WITH_DIFFERENT_USER_DATA_128)
        if t.user_data_64 != e.user_data_64:
            return Result(CreateTransferStatus.EXISTS_WITH_DIFFERENT_USER_DATA_64)
        if t.user_data_32 != e.user_data_32:
            return Result(CreateTransferStatus.EXISTS_WITH_DIFFERENT_USER_DATA_32)
        if t.ledger != e.ledger:
            return Result(CreateTransferStatus.EXISTS_WITH_DIFFERENT_LEDGER)
        if t.code != e.code:
            return Result(CreateTransferStatus.EXISTS_WITH_DIFFERENT_CODE)
        return Result(CreateTransferStatus.EXISTS, e.timestamp)

    # ------------------------------------------------------------------
    # Pending transfers
    # ------------------------------------------------------------------

    def _post_or_void_pending_transfer(self, t: Transfer) -> Result:
        if t.flags.post_pending_transfer and t.flags.void_pending_transfer:
            return Result(CreateTransferStatus.FLAGS_ARE_MUTUALLY_EXCLUSIVE)
        if t.flags.pending or t.flags.balancing_debit or t.flags.balancing_credit or t.flags.imported:
            return Result(CreateTransferStatus.FLAGS_ARE_MUTUALLY_EXCLUSIVE)
        if t.timeout != 0:
            return Result(CreateTransferStatus.TIMEOUT_RESERVED_FOR_PENDING_TRANSFER)
        if t.pending_id == 0:
            return Result(CreateTransferStatus.PENDING_ID_MUST_NOT_BE_ZERO)
        if t.pending_id == U128_MAX:
            return Result(CreateTransferStatus.PENDING_ID_MUST_NOT_BE_INT_MAX)
        if t.pending_id == t.id:
            return Result(CreateTransferStatus.PENDING_ID_MUST_BE_DIFFERENT)

        pending = self.transfers_by_id.get(t.pending_id)
        if pending is None:
            return Result(CreateTransferStatus.PENDING_TRANSFER_NOT_FOUND)
        entry = self.pending_transfers.get(pending.id)
        if entry is None or entry.status == TransferPendingStatus.NONE:
            return Result(CreateTransferStatus.PENDING_TRANSFER_NOT_PENDING)
        if entry.status == TransferPendingStatus.POSTED:
            return Result(CreateTransferStatus.PENDING_TRANSFER_ALREADY_POSTED)
        if entry.status == TransferPendingStatus.VOIDED:
            return Result(CreateTransferStatus.PENDING_TRANSFER_ALREADY_VOIDED)
        if entry.status == TransferPendingStatus.EXPIRED:
            return Result(CreateTransferStatus.PENDING_TRANSFER_EXPIRED)

        if t.debit_account_id != pending.debit_account_id:
            return Result(CreateTransferStatus.PENDING_TRANSFER_HAS_DIFFERENT_DEBIT_ACCOUNT_ID)
        if t.credit_account_id != pending.credit_account_id:
            return Result(CreateTransferStatus.PENDING_TRANSFER_HAS_DIFFERENT_CREDIT_ACCOUNT_ID)
        if t.ledger != pending.ledger:
            return Result(CreateTransferStatus.PENDING_TRANSFER_HAS_DIFFERENT_LEDGER)
        if t.code != pending.code:
            return Result(CreateTransferStatus.PENDING_TRANSFER_HAS_DIFFERENT_CODE)

        if t.ledger == 0:
            return Result(CreateTransferStatus.LEDGER_MUST_NOT_BE_ZERO)
        if t.code == 0:
            return Result(CreateTransferStatus.CODE_MUST_NOT_BE_ZERO)
        if t.flags.closing_debit or t.flags.closing_credit:
            return Result(CreateTransferStatus.CLOSING_TRANSFER_MUST_BE_PENDING)

        if t.flags.void_pending_transfer:
            if t.amount != 0:
                return Result(CreateTransferStatus.PENDING_TRANSFER_HAS_DIFFERENT_AMOUNT)
            amount_actual = 0
        else:
            amount_actual = pending.amount if t.amount == 0 else t.amount
            if amount_actual > pending.amount:
                return Result(CreateTransferStatus.EXCEEDS_PENDING_TRANSFER_AMOUNT)

        timestamp_actual = self._next_timestamp()
        dr_account = self.accounts[pending.debit_account_id]
        cr_account = self.accounts[pending.credit_account_id]
        if dr_account.flags.closed:
            return Result(CreateTransferStatus.DEBIT_ACCOUNT_ALREADY_CLOSED)
        if cr_account.flags.closed:
            return Result(CreateTransferStatus.CREDIT_ACCOUNT_ALREADY_CLOSED)

        dr_new = dr_account.copy()
        cr_new = cr_account.copy()
        dr_new.debits_pending -= pending.amount
        cr_new.credits_pending -= pending.amount
        if t.flags.post_pending_transfer:
            if _sum_overflows(amount_actual, dr_new.debits_posted):
                return Result(CreateTransferStatus.OVERFLOWS_DEBITS_POSTED)
            if _sum_overflows(amount_actual, cr_new.credits_posted):
                return Result(CreateTransferStatus.OVERFLOWS_CREDITS_POSTED)
            dr_new.debits_posted += amount_actual
            cr_new.credits_posted += amount_actual

        if dr_new.debits_exceed_credits(0):
            return Result(CreateTransferStatus.EXCEEDS_CREDITS)
        if cr_new.credits_exceed_debits(0):
            return Result(CreateTransferStatus.EXCEEDS_DEBITS)

        if t.flags.post_pending_transfer:
            pending_status = TransferPendingStatus.POSTED
        else:
            pending_status = TransferPendingStatus.VOIDED
        entry.timestamp = timestamp_actual
        entry.status = pending_status

        if pending.flags.closing_debit:
            dr_new.flags = replace(dr_new.flags, closed=True)
        if pending.flags.closing_credit:
            cr_new.flags = replace(cr_new.flags, closed=True)

        stored = replace(t, amount=amount_actual, timestamp=timestamp_actual)
        self.transfers.append(stored)
        self.transfers_by_id[stored.id] = stored
        self.accounts[dr_account.id] = dr_new
        self.accounts[cr_account.id] = cr_new
        self.account_events.append(
            AccountEvent(
                timestamp=timestamp_actual,
                debit_account_id=dr_account.id,
                credit_account_id=cr_account.id,
                amount=amount_actual,
                transfer_id=stored.id,
                transfer_flags=stored.flags,
                pending_status=pending_status,
            )
        )
        self.commit_timestamp = timestamp_actual
        self._verify_balance_consistency(pending.ledger)
        return Result(CreateTransferStatus.CREATED, timestamp_actual)

    def expire_pending_transfers(self, *, now_ns: int | None = None) -> int:
        """Expire pending transfers whose timeout has elapsed. Returns the number expired."""
        now = now_ns if now_ns is not None else self._now_ns()
        expired = [
            (transfer_id, entry)
            for transfer_id, entry in self.pending_transfers.items()
            if entry.status == TransferPendingStatus.PENDING
            and (transfer := self.transfers_by_id[transfer_id]).timeout > 0
            and transfer.timestamp + transfer.timeout_ns() <= now
        ]
        for transfer_id, entry in sorted(expired, key=lambda item: item[1].timestamp):
            transfer = self.transfers_by_id[transfer_id]
            dr_account = self.accounts[transfer.debit_account_id]
            cr_account = self.accounts[transfer.credit_account_id]
            dr_new = dr_account.copy()
            cr_new = cr_account.copy()
            dr_new.debits_pending -= transfer.amount
            cr_new.credits_pending -= transfer.amount
            if transfer.flags.closing_debit:
                dr_new.flags = replace(dr_new.flags, closed=True)
            if transfer.flags.closing_credit:
                cr_new.flags = replace(cr_new.flags, closed=True)

            timestamp = self._next_timestamp()
            entry.timestamp = timestamp
            entry.status = TransferPendingStatus.EXPIRED
            self.accounts[dr_account.id] = dr_new
            self.accounts[cr_account.id] = cr_new
            self.account_events.append(
                AccountEvent(
                    timestamp=timestamp,
                    debit_account_id=dr_account.id,
                    credit_account_id=cr_account.id,
                    amount=transfer.amount,
                    transfer_id=transfer.id,
                    transfer_flags=transfer.flags,
                    pending_status=TransferPendingStatus.EXPIRED,
                )
            )
            self.commit_timestamp = timestamp
            self._verify_balance_consistency(transfer.ledger)
        return len(expired)

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    def lookup_accounts(self, ids: Iterable[int]) -> list[Account | None]:
        return [self.accounts.get(account_id) for account_id in ids]

    def lookup_transfers(self, ids: Iterable[int]) -> list[Transfer | None]:
        return [self.transfers_by_id.get(transfer_id) for transfer_id in ids]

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

    def _verify_balance_consistency(self, ledger: int) -> None:
        debit_total = 0
        credit_total = 0
        for account in self.accounts.values():
            if account.ledger != ledger:
                continue
            assert min(
                account.debits_pending,
                account.debits_posted,
                account.credits_pending,
                account.credits_posted,
            ) >= 0
            debit_total += account.debits_pending + account.debits_posted
            credit_total += account.credits_pending + account.credits_posted
        assert debit_total == credit_total

    def _next_timestamp(self) -> int:
        timestamp = self._now_ns()
        return max(timestamp, self.commit_timestamp + 1)

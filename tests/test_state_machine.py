"""Tests for the incomplete Python core port.

These tests intentionally document both the working baseline validations and the
missing guarantees (double spending, deduplication, balance consistency, recovery).
"""

from __future__ import annotations

import unittest

from cashflow import (
    Account,
    AccountFlags,
    CreateAccountStatus,
    CreateTransferStatus,
    StateMachine,
    Transfer,
    TransferFlags,
)


def make_sm() -> StateMachine:
    clock = iter(range(1, 1_000_000))
    return StateMachine(now_ns=lambda: next(clock))


class AccountTests(unittest.TestCase):
    def test_create_and_lookup(self) -> None:
        sm = make_sm()
        result = sm.create_accounts([Account(id=1, ledger=700, code=10)])[0]
        self.assertEqual(result.status, CreateAccountStatus.CREATED)
        account = sm.lookup_accounts([1])[0]
        assert account is not None
        self.assertEqual((account.debits_posted, account.credits_posted), (0, 0))
        self.assertEqual(account.timestamp, result.timestamp)

    def test_duplicate_account_is_idempotent(self) -> None:
        sm = make_sm()
        sm.create_accounts([Account(id=1, ledger=700, code=10)])
        result = sm.create_accounts([Account(id=1, ledger=700, code=10)])[0]
        self.assertEqual(result.status, CreateAccountStatus.EXISTS)

    def test_validation(self) -> None:
        sm = make_sm()
        self.assertEqual(
            sm.create_accounts([Account(id=0, ledger=700, code=10)])[0].status,
            CreateAccountStatus.ID_MUST_NOT_BE_ZERO,
        )
        self.assertEqual(
            sm.create_accounts([Account(id=1, ledger=0, code=10)])[0].status,
            CreateAccountStatus.LEDGER_MUST_NOT_BE_ZERO,
        )
        self.assertEqual(
            sm.create_accounts(
                [
                    Account(
                        id=1,
                        ledger=700,
                        code=10,
                        flags=AccountFlags(
                            debits_must_not_exceed_credits=True,
                            credits_must_not_exceed_debits=True,
                        ),
                    )
                ]
            )[0].status,
            CreateAccountStatus.FLAGS_ARE_MUTUALLY_EXCLUSIVE,
        )


class TransferTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sm = make_sm()
        self.sm.create_accounts(
            [Account(id=1, ledger=700, code=10), Account(id=2, ledger=700, code=10)]
        )

    def transfer(self, *, id: int = 1, amount: int = 10) -> Transfer:
        return Transfer(
            id=id,
            debit_account_id=1,
            credit_account_id=2,
            amount=amount,
            ledger=700,
            code=10,
        )

    def test_normal_transfer(self) -> None:
        result = self.sm.create_transfers([self.transfer()])[0]
        self.assertEqual(result.status, CreateTransferStatus.CREATED)
        dr, cr = self.sm.lookup_accounts([1, 2])
        assert dr is not None and cr is not None
        self.assertEqual((dr.debits_posted, cr.credits_posted), (10, 10))

    def test_missing_deduplication(self) -> None:
        """WIP: the same transfer ID can be applied repeatedly."""
        first = self.sm.create_transfers([self.transfer(id=42)])[0]
        second = self.sm.create_transfers([self.transfer(id=42)])[0]
        self.assertEqual(first.status, CreateTransferStatus.CREATED)
        self.assertEqual(second.status, CreateTransferStatus.CREATED)
        dr = self.sm.lookup_accounts([1])[0]
        assert dr is not None
        self.assertEqual(dr.debits_posted, 20)
        self.assertEqual(len(self.sm.transfers), 2)

    def test_missing_double_spend_and_balance_invariants(self) -> None:
        """WIP: balance-bound flags are ignored and balances become inconsistent."""
        self.sm.create_accounts(
            [
                Account(
                    id=3,
                    ledger=700,
                    code=10,
                    flags=AccountFlags(debits_must_not_exceed_credits=True),
                )
            ]
        )
        # Account 1 has no credits, yet debiting it succeeds.
        result = self.sm.create_transfers(
            [
                Transfer(
                    id=1,
                    debit_account_id=1,
                    credit_account_id=3,
                    amount=100,
                    ledger=700,
                    code=10,
                )
            ]
        )[0]
        self.assertEqual(result.status, CreateTransferStatus.CREATED)
        dr = self.sm.lookup_accounts([1])[0]
        assert dr is not None
        self.assertGreater(dr.debits_posted, dr.credits_posted)

    def test_validation_still_applies(self) -> None:
        self.assertEqual(
            self.sm.create_transfers([self.transfer(id=0)])[0].status,
            CreateTransferStatus.ID_MUST_NOT_BE_ZERO,
        )
        self.assertEqual(
            self.sm.create_transfers(
                [
                    Transfer(
                        id=7,
                        debit_account_id=1,
                        credit_account_id=1,
                        amount=10,
                        ledger=700,
                        code=10,
                    )
                ]
            )[0].status,
            CreateTransferStatus.ACCOUNTS_MUST_BE_DIFFERENT,
        )

    def test_missing_recovery(self) -> None:
        """WIP: no durable log; a fresh state machine starts empty."""
        self.sm.create_transfers([self.transfer()])
        fresh = make_sm()
        self.assertEqual(fresh.lookup_accounts([1]), [None])
        self.assertEqual(fresh.transfers, [])

    def test_flag_bit_layout(self) -> None:
        flags = TransferFlags(pending=True, closing_debit=True)
        self.assertEqual(TransferFlags.from_u16(flags.to_u16()), flags)


if __name__ == "__main__":
    unittest.main()

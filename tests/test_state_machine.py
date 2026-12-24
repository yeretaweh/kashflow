"""Unit tests for the Cashflow ledger state machine."""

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
    TransferPendingStatus,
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

    def transfer(self, *, id: int = 1, amount: int = 10, **kwargs: object) -> Transfer:
        return Transfer(
            id=id,
            debit_account_id=1,
            credit_account_id=2,
            amount=amount,
            ledger=700,
            code=10,
            **kwargs,
        )

    def assert_balanced(self, ledger: int = 700) -> None:
        debits = sum(
            a.debits_pending + a.debits_posted
            for a in self.sm.accounts.values()
            if a.ledger == ledger
        )
        credits = sum(
            a.credits_pending + a.credits_posted
            for a in self.sm.accounts.values()
            if a.ledger == ledger
        )
        self.assertEqual(debits, credits)

    def test_normal_transfer(self) -> None:
        result = self.sm.create_transfers([self.transfer()])[0]
        self.assertEqual(result.status, CreateTransferStatus.CREATED)
        dr, cr = self.sm.lookup_accounts([1, 2])
        assert dr is not None and cr is not None
        self.assertEqual((dr.debits_posted, cr.credits_posted), (10, 10))
        self.assert_balanced()

    def test_idempotent_retry(self) -> None:
        first = self.sm.create_transfers([self.transfer(id=42)])[0]
        second = self.sm.create_transfers([self.transfer(id=42)])[0]
        self.assertEqual(first.status, CreateTransferStatus.CREATED)
        self.assertEqual(second.status, CreateTransferStatus.EXISTS)
        self.assertEqual(second.timestamp, first.timestamp)
        dr = self.sm.lookup_accounts([1])[0]
        assert dr is not None
        self.assertEqual(dr.debits_posted, 10)
        self.assertEqual(len(self.sm.transfers), 1)

    def test_exists_with_different_amount(self) -> None:
        self.sm.create_transfers([self.transfer(id=42, amount=10)])
        result = self.sm.create_transfers([self.transfer(id=42, amount=20)])[0]
        self.assertEqual(result.status, CreateTransferStatus.EXISTS_WITH_DIFFERENT_AMOUNT)

    def test_id_already_failed(self) -> None:
        first = self.sm.create_transfers(
            [
                Transfer(
                    id=99,
                    debit_account_id=999,
                    credit_account_id=2,
                    amount=10,
                    ledger=700,
                    code=10,
                )
            ]
        )[0]
        self.assertEqual(first.status, CreateTransferStatus.DEBIT_ACCOUNT_NOT_FOUND)
        second = self.sm.create_transfers([self.transfer(id=99)])[0]
        self.assertEqual(second.status, CreateTransferStatus.ID_ALREADY_FAILED)

    def test_debits_exceed_credits(self) -> None:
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
        self.sm.create_transfers(
            [Transfer(id=1, debit_account_id=1, credit_account_id=3, amount=20, ledger=700, code=10)]
        )
        rejected = self.sm.create_transfers(
            [Transfer(id=2, debit_account_id=3, credit_account_id=1, amount=30, ledger=700, code=10)]
        )[0]
        self.assertEqual(rejected.status, CreateTransferStatus.EXCEEDS_CREDITS)
        accepted = self.sm.create_transfers(
            [Transfer(id=3, debit_account_id=3, credit_account_id=1, amount=10, ledger=700, code=10)]
        )[0]
        self.assertEqual(accepted.status, CreateTransferStatus.CREATED)
        self.assert_balanced()

    def test_credits_exceed_debits(self) -> None:
        self.sm.create_accounts(
            [
                Account(
                    id=3,
                    ledger=700,
                    code=10,
                    flags=AccountFlags(credits_must_not_exceed_debits=True),
                )
            ]
        )
        self.sm.create_transfers(
            [Transfer(id=1, debit_account_id=3, credit_account_id=1, amount=10, ledger=700, code=10)]
        )
        rejected = self.sm.create_transfers(
            [Transfer(id=2, debit_account_id=1, credit_account_id=3, amount=30, ledger=700, code=10)]
        )[0]
        self.assertEqual(rejected.status, CreateTransferStatus.EXCEEDS_DEBITS)
        self.assert_balanced()

    def test_pending_post_full(self) -> None:
        pending = self.sm.create_transfers(
            [self.transfer(id=10, amount=25, flags=TransferFlags(pending=True))]
        )[0]
        self.assertEqual(pending.status, CreateTransferStatus.CREATED)
        self.assertEqual(self.sm.pending_transfers[10].status, TransferPendingStatus.PENDING)
        posted = self.sm.create_transfers(
            [
                Transfer(
                    id=11,
                    debit_account_id=1,
                    credit_account_id=2,
                    amount=25,
                    pending_id=10,
                    ledger=700,
                    code=10,
                    flags=TransferFlags(post_pending_transfer=True),
                )
            ]
        )[0]
        self.assertEqual(posted.status, CreateTransferStatus.CREATED)
        self.assertEqual(self.sm.pending_transfers[10].status, TransferPendingStatus.POSTED)
        dr, cr = self.sm.lookup_accounts([1, 2])
        assert dr is not None and cr is not None
        self.assertEqual((dr.debits_pending, dr.debits_posted), (0, 25))
        self.assertEqual((cr.credits_pending, cr.credits_posted), (0, 25))
        self.assert_balanced()

    def test_pending_post_partial(self) -> None:
        self.sm.create_transfers(
            [self.transfer(id=10, amount=25, flags=TransferFlags(pending=True))]
        )
        posted = self.sm.create_transfers(
            [
                Transfer(
                    id=11,
                    debit_account_id=1,
                    credit_account_id=2,
                    amount=10,
                    pending_id=10,
                    ledger=700,
                    code=10,
                    flags=TransferFlags(post_pending_transfer=True),
                )
            ]
        )[0]
        self.assertEqual(posted.status, CreateTransferStatus.CREATED)
        dr, cr = self.sm.lookup_accounts([1, 2])
        assert dr is not None and cr is not None
        self.assertEqual((dr.debits_pending, dr.debits_posted), (0, 10))
        self.assertEqual((cr.credits_pending, cr.credits_posted), (0, 10))
        self.assert_balanced()

    def test_pending_void(self) -> None:
        self.sm.create_transfers(
            [self.transfer(id=10, amount=25, flags=TransferFlags(pending=True))]
        )
        voided = self.sm.create_transfers(
            [
                Transfer(
                    id=12,
                    debit_account_id=1,
                    credit_account_id=2,
                    amount=0,
                    pending_id=10,
                    ledger=700,
                    code=10,
                    flags=TransferFlags(void_pending_transfer=True),
                )
            ]
        )[0]
        self.assertEqual(voided.status, CreateTransferStatus.CREATED)
        self.assertEqual(self.sm.pending_transfers[10].status, TransferPendingStatus.VOIDED)
        dr, cr = self.sm.lookup_accounts([1, 2])
        assert dr is not None and cr is not None
        self.assertEqual((dr.debits_pending, dr.debits_posted), (0, 0))
        self.assertEqual((cr.credits_pending, cr.credits_posted), (0, 0))
        self.assert_balanced()

    def test_pending_expire(self) -> None:
        self.sm.create_transfers(
            [self.transfer(id=10, amount=25, timeout=1, flags=TransferFlags(pending=True))]
        )
        self.assertEqual(self.sm.expire_pending_transfers(now_ns=500_000_000), 0)
        self.assertEqual(self.sm.expire_pending_transfers(now_ns=2_000_000_000), 1)
        self.assertEqual(self.sm.pending_transfers[10].status, TransferPendingStatus.EXPIRED)
        dr, cr = self.sm.lookup_accounts([1, 2])
        assert dr is not None and cr is not None
        self.assertEqual((dr.debits_pending, dr.debits_posted), (0, 0))
        self.assertEqual((cr.credits_pending, cr.credits_posted), (0, 0))
        self.assert_balanced()

    def test_pending_errors(self) -> None:
        self.sm.create_transfers(
            [self.transfer(id=10, amount=25, flags=TransferFlags(pending=True))]
        )
        post = Transfer(
            id=11,
            debit_account_id=1,
            credit_account_id=2,
            amount=0,
            pending_id=10,
            ledger=700,
            code=10,
            flags=TransferFlags(post_pending_transfer=True),
        )
        too_large = self.sm.create_transfers(
            [Transfer(**{**vars(post), "id": 99, "amount": 30})]
        )[0]
        self.assertEqual(too_large.status, CreateTransferStatus.EXCEEDS_PENDING_TRANSFER_AMOUNT)
        first = self.sm.create_transfers([post])[0]
        self.assertEqual(first.status, CreateTransferStatus.CREATED)
        second = self.sm.create_transfers([post])[0]
        self.assertEqual(second.status, CreateTransferStatus.EXISTS)
        other_post = Transfer(**{**vars(post), "id": 12})
        duplicate_post = self.sm.create_transfers([other_post])[0]
        self.assertEqual(
            duplicate_post.status, CreateTransferStatus.PENDING_TRANSFER_ALREADY_POSTED
        )

    def test_transfer_validation(self) -> None:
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

    def test_new_instance_has_empty_state(self) -> None:
        self.sm.create_transfers([self.transfer()])
        fresh = make_sm()
        self.assertEqual(fresh.lookup_accounts([1]), [None])
        self.assertEqual(fresh.transfers, [])

    def test_flag_bit_layout(self) -> None:
        flags = TransferFlags(pending=True, closing_debit=True)
        self.assertEqual(TransferFlags.from_u16(flags.to_u16()), flags)


if __name__ == "__main__":
    unittest.main()

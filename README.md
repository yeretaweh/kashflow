# Cashflow

Cashflow is a lightweight Python ledger library for creating accounts, recording transfers,
and querying balances. State is held in memory with fixed-width integer validation on all
account and transfer fields.

## Features

- **Accounts and transfers** with `u128`/`u64`/`u32`/`u16` range checks and 16-bit flag
  conversion.
- **Idempotency**: resubmitting a transfer ID returns `EXISTS` (or an
  `EXISTS_WITH_DIFFERENT_*` status if fields differ); previously failed IDs return
  `ID_ALREADY_FAILED`.
- **Balance-bound flags**: `debits_must_not_exceed_credits` and
  `credits_must_not_exceed_debits` reject transfers with `EXCEEDS_CREDITS` /
  `EXCEEDS_DEBITS`.
- **Double-entry balance consistency**: pending and posted debit/credit totals are kept
  balanced per ledger and verified after every committed transfer.
- **Pending transfers**: create with `flags.pending` and optional `timeout` (seconds), then
  resolve with `post_pending_transfer`, `void_pending_transfer`, or
  `expire_pending_transfers()`.

## Layout

| Path | Description |
|---|---|
| `cashflow/model.py` | `Account`, `Transfer`, `AccountFlags`, `TransferFlags`, `AccountBalance`, `AccountEvent`, `TransferPending`, `TransferPendingStatus`, `CreateAccountStatus`, `CreateTransferStatus`, `Result` |
| `cashflow/state_machine.py` | `StateMachine`: account/transfer creation, idempotency, pending transfers, queries |
| `cashflow/__main__.py` | Command-line REPL |
| `tests/test_state_machine.py` | Unit tests |

## Usage

```python
from cashflow import Account, StateMachine, Transfer

sm = StateMachine()
sm.create_accounts([
    Account(id=1, ledger=700, code=10,
            flags=AccountFlags(debits_must_not_exceed_credits=True)),
    Account(id=2, ledger=700, code=10),
])
result = sm.create_transfers([
    Transfer(id=1, debit_account_id=1, credit_account_id=2,
             amount=10, ledger=700, code=10),
])[0]

print(result.status, result.timestamp)
print(sm.get_account_balances(1))
```

## REPL

```console
$ python -m cashflow
> create_account id=1 ledger=700 code=10
> create_account id=2 ledger=700 code=10
> create_transfer id=1 debit=1 credit=2 amount=10 ledger=700 code=10
> balances 1
> lookup_accounts id=1, id=2
```

Type `help` in the REPL for the full command list.

## Tests

```console
$ python -m unittest discover -s tests -v
```

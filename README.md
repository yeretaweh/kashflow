# Cashflow

Cashflow is a lightweight Python ledger library for creating accounts, recording transfers,
and querying balances. State is held in memory with fixed-width integer validation on all
account and transfer fields.

## Layout

| Path | Description |
|---|---|
| `cashflow/model.py` | `Account`, `Transfer`, `AccountFlags`, `TransferFlags`, `AccountBalance`, `AccountEvent`, `CreateAccountStatus`, `CreateTransferStatus`, `Result` |
| `cashflow/state_machine.py` | `StateMachine`: account/transfer creation and queries |
| `cashflow/__main__.py` | Command-line REPL |
| `tests/test_state_machine.py` | Unit tests |

## Usage

```python
from cashflow import Account, StateMachine, Transfer

sm = StateMachine()
sm.create_accounts([
    Account(id=1, ledger=700, code=10),
    Account(id=2, ledger=700, code=10),
])
result = sm.create_transfers([
    Transfer(id=1, debit_account_id=1, credit_account_id=2,
             amount=10, ledger=700, code=10),
])[0]

print(result.status, result.timestamp)
print(sm.get_account_balances(1))
```

Integer fields are checked against their declared widths (`u128`, `u64`, `u32`, `u16`) on
construction. `AccountFlags` and `TransferFlags` support conversion to and from their
16-bit representation.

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

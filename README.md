# Cashflow (INCOMPLETE)

> **INCOMPLETE — WORK IN PROGRESS.** Cashflow is now a pure-Python, in-memory ledger
> prototype. The original Zig codebase was deleted and replaced with this core port.
> Do not use it for real financial data.

## Package layout

- `cashflow/model.py` — `Account`, `Transfer`, `AccountFlags`, `TransferFlags`,
  `AccountBalance`, `AccountEvent`, `CreateAccountStatus`, `CreateTransferStatus`,
  `Result`. Field names, flag bit order, and numeric status codes follow the original
  data model; `u128`/`u64`/`u32`/`u16` bounds are checked on construction.
- `cashflow/state_machine.py` — `StateMachine`: account/transfer creation and queries
  backed by in-memory dictionaries and lists.
- `cashflow/__main__.py` — minimal command-line REPL.
- `tests/test_state_machine.py` — unit tests (including tests documenting the omissions).

## Intentionally missing

1. **Double-spending prevention** — balance-bound flags (`debits_must_not_exceed_credits`,
   `credits_must_not_exceed_debits`) are never enforced.
2. **Transaction deduplication / idempotency** — transfers are appended without a
   uniqueness check, so resubmitting a transfer ID applies it again. (Account creation
   still has its `exists` check.)
3. **Balance consistency** — no pending/posted invariant checks beyond `u128` overflow;
   balances can drift or exceed credits.
4. **Transaction recovery** — no append-only log, snapshots, or durable storage;
   restarting loses all state.

Also unimplemented: pending/post/void/expire transfers, linked-event chains, client SDKs,
and the LSM storage engine.

## Run

```console
$ python -m unittest discover -s tests -v
$ python -m cashflow
> create_account id=1 ledger=700 code=10
> create_account id=2 ledger=700 code=10
> create_transfer id=1 debit=1 credit=2 amount=10 ledger=700 code=10
> balances 1
```

## TODO

- [ ] Add pending / linked-event transfers or explicitly scope them out.
- [ ] Add a TypeScript port if needed (browser/Node consumers).
- [ ] Decide whether to reinstate the four safety guarantees.

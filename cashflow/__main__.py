"""Command-line REPL for Cashflow.

Run with: python -m cashflow
"""

from __future__ import annotations

import shlex

from .model import (
    Account,
    AccountFlags,
    CreateAccountStatus,
    CreateTransferStatus,
    Transfer,
    TransferFlags,
)
from .state_machine import StateMachine

HELP = """Commands:
  create_account id=<int> ledger=<int> code=<int> [debits_must_not_exceed_credits=1|0]
  create_transfer id=<int> debit=<int> credit=<int> amount=<int> ledger=<int> code=<int>
                 [pending=1|0] [post=1|0] [void=1|0] [pending_id=<int>] [timeout=<seconds>]
  lookup_accounts id=<int>[,id=...]
  lookup_transfers id=<int>[,id=...]
  balances <account_id>
  expire_pending [now_ns=<int>]
  quit
"""


def main() -> None:
    sm = StateMachine()
    print("Cashflow ledger - type 'help' for commands")
    while True:
        try:
            line = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not line:
            continue
        try:
            parts = shlex.split(line)
        except ValueError as error:
            print(f"parse error: {error}")
            continue
        cmd, args = parts[0].lower(), parts[1:]
        kv: dict[str, str] = {}
        for arg in args:
            if "=" not in arg:
                continue
            key, value = arg.split("=", 1)
            kv[key.lower()] = value

        try:
            if cmd in ("quit", "exit"):
                break
            elif cmd == "help":
                print(HELP, end="")
            elif cmd == "create_accounts" or cmd == "create_account":
                flags = AccountFlags(
                    debits_must_not_exceed_credits=bool(int(kv.get("debits_must_not_exceed_credits", "0"))),
                    credits_must_not_exceed_debits=bool(int(kv.get("credits_must_not_exceed_debits", "0"))),
                )
                result = sm.create_accounts(
                    [
                        Account(
                            id=int(kv["id"]),
                            ledger=int(kv["ledger"]),
                            code=int(kv["code"]),
                            flags=flags,
                        )
                    ]
                )[0]
                print(f"status={CreateAccountStatus(result.status).name} timestamp={result.timestamp}")
            elif cmd == "create_transfers" or cmd == "create_transfer":
                flags = TransferFlags(
                    pending=bool(int(kv.get("pending", "0"))),
                    post_pending_transfer=bool(int(kv.get("post", "0"))),
                    void_pending_transfer=bool(int(kv.get("void", "0"))),
                )
                result = sm.create_transfers(
                    [
                        Transfer(
                            id=int(kv["id"]),
                            debit_account_id=int(kv["debit"]),
                            credit_account_id=int(kv["credit"]),
                            amount=int(kv["amount"]),
                            ledger=int(kv["ledger"]),
                            code=int(kv["code"]),
                            pending_id=int(kv.get("pending_id", "0")),
                            timeout=int(kv.get("timeout", "0")),
                            flags=flags,
                        )
                    ]
                )[0]
                print(f"status={CreateTransferStatus(result.status).name} timestamp={result.timestamp}")
            elif cmd == "lookup_accounts":
                ids = [int(v) for k, v in kv.items() if k == "id"] or [int(a) for a in args]
                for account in sm.lookup_accounts(ids):
                    print(account)
            elif cmd == "lookup_transfers":
                ids = [int(v) for k, v in kv.items() if k == "id"] or [int(a) for a in args]
                for transfer in sm.lookup_transfers(ids):
                    print(transfer)
            elif cmd == "balances" and args:
                balance = sm.get_account_balances(int(args[0]))
                print(balance if balance is not None else "account not found")
            elif cmd == "expire_pending":
                now_ns = int(kv["now_ns"]) if "now_ns" in kv else None
                print(f"expired={sm.expire_pending_transfers(now_ns=now_ns)}")
            else:
                print("unknown command - type 'help'")
        except (KeyError, ValueError) as error:
            print(f"error: {error}")


if __name__ == "__main__":
    main()

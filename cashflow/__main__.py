"""Tiny REPL over the incomplete Python core.

Run with: python -m cashflow
"""

from __future__ import annotations

import shlex

from .model import (
    Account,
    CreateAccountStatus,
    CreateTransferStatus,
    Transfer,
)
from .state_machine import StateMachine

HELP = """Commands:
  create_account id=<int> ledger=<int> code=<int> [flags=...]
  create_transfer id=<int> debit=<int> credit=<int> amount=<int> ledger=<int> code=<int>
  lookup_accounts id=<int>[,id=...]
  balances <account_id>
  quit
"""


def main() -> None:
    sm = StateMachine()
    print("Cashflow (INCOMPLETE core port) - type 'help' for commands")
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
                result = sm.create_accounts(
                    [Account(id=int(kv["id"]), ledger=int(kv["ledger"]), code=int(kv["code"]))]
                )[0]
                print(f"status={CreateAccountStatus(result.status).name} timestamp={result.timestamp}")
            elif cmd == "create_transfers" or cmd == "create_transfer":
                result = sm.create_transfers(
                    [
                        Transfer(
                            id=int(kv["id"]),
                            debit_account_id=int(kv["debit"]),
                            credit_account_id=int(kv["credit"]),
                            amount=int(kv["amount"]),
                            ledger=int(kv["ledger"]),
                            code=int(kv["code"]),
                        )
                    ]
                )[0]
                print(f"status={CreateTransferStatus(result.status).name} timestamp={result.timestamp}")
            elif cmd == "lookup_accounts":
                ids = [int(v) for k, v in kv.items() if k == "id"] or [int(a) for a in args]
                for account in sm.lookup_accounts(ids):
                    print(account)
            elif cmd == "balances" and args:
                balance = sm.get_account_balances(int(args[0]))
                print(balance if balance is not None else "account not found")
            else:
                print("unknown command — type 'help'")
        except (KeyError, ValueError) as error:
            print(f"error: {error}")


if __name__ == "__main__":
    main()

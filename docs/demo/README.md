# Demonstration

`shop.py` starts AstraForge with an invented online shop: 17 tickets, a running sprint, two scans of a branch and its fix, test results and six weeks of history. **It is not part of the app.** Whoever installs AstraForge gets an empty workspace.

```sh
python docs/demo/shop.py                    # in a temporary folder that is removed when you stop
python docs/demo/shop.py --folder demo      # in a new folder that stays
```

It never opens your own workspace. The address is `http://127.0.0.1:7321`, so it can run beside your own AstraForge.

## With teams

`teams.py` starts the server edition with two invented teams and six people with different roles, so that you can see what each of them may see. It needs PostgreSQL 15 or newer on this computer and the packages of the server edition.

```sh
python -m pip install --require-hashes -r requirements-server.txt
export ASTRAFORGE_POSTGRES_ADMIN='host=127.0.0.1 user=postgres password=...'     # in PowerShell: $env:ASTRAFORGE_POSTGRES_ADMIN = '...'
python docs/demo/teams.py                                                         # shows the people and their passwords
python docs/demo/teams.py --code dev.patel                                        # a sign-in code, in a second window
python docs/demo/teams.py --remove                                                # removes the database and the folder
```

It makes its own database and refuses one that exists, so it never touches real work.

## A tour in five minutes

1. **Home:** what waits for you.
2. **Astra Orchestrator, Board:** the sprint "Holiday sale". Drag a ticket, or open "Pay with a voucher" and read the comment.
3. **Astra Cops, Compare branches:** `main` with `fix/search`. Two findings are fixed, one was only silenced, and one file was deleted.
4. **Astra Cops, Issues:** each one has a deadline and can become a ticket.
5. **Reports:** six weeks of numbers. Each chart says what it counts.

To ask questions in plain words, add a model under **Set up, AI models** first.

## Make your own

Change the lists at the top of `shop.py`: `TICKETS`, `FILES`, `FIXED` and `TESTS`. Do not put real names, code or customers in it.

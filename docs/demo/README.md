# Demonstration

`shop.py` starts AstraForge with an invented online shop: 17 tickets, a running sprint, two scans of a branch and its fix, test results and six weeks of history. **It is not part of the app.** Whoever installs AstraForge gets an empty workspace.

```sh
python docs/demo/shop.py                    # in a temporary folder that is removed when you stop
python docs/demo/shop.py --folder demo      # in a new folder that stays
```

It never opens your own workspace. The address is `http://127.0.0.1:7321`, so it can run beside your own AstraForge.

## A tour in five minutes

1. **Home:** what waits for you.
2. **Astra Orchestrator, Board:** the sprint "Holiday sale". Drag a ticket, or open "Pay with a voucher" and read the comment.
3. **Astra Cops, Compare branches:** `main` with `fix/search`. Two findings are fixed, one was only silenced, and one file was deleted.
4. **Astra Cops, Issues:** each one has a deadline and can become a ticket.
5. **Reports:** six weeks of numbers. Each chart says what it counts.

To ask questions in plain words, add a model under **Set up, AI models** first.

## Make your own

Change the lists at the top of `shop.py`: `TICKETS`, `FILES`, `FIXED` and `TESTS`. Do not put real names, code or customers in it.

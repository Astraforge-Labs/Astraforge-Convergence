# The security lab

The lab starts a copy of the server edition with invented people and work, cuts it off from every network, and attacks it over HTTP. It is optional and is not part of the installed app.

It finds mistakes in access checks, sign-in, input and headers. It does not replace a penetration test by people.

## Run it

On Linux, from the top folder, with the packages of the server edition:

```
python -m lab found.sarif
```

Anywhere else, use a container without a network:

```
docker build -f deploy/container/Dockerfile -t astraforge .
docker run --rm --network none --entrypoint python -v "$PWD/out:/out" astraforge -m lab --inside /out/found.sarif
```

The lab checks by itself that nothing outside answers. If it can reach a network, it does not start.

The exit code is 0 without findings, 1 with findings, and 2 when it could not run.

## Ideas from a model

The fixed attacks try what people thought of. A model can add unusual requests. On your server, an administrator turns on **Settings, Improve, On a schedule, Collect attack ideas**. Then:

```
python -m lab ideas ideas.json
python -m lab found.sarif ideas.json
```

You can also write such a file yourself: a JSON list of `{"who": "developer", "method": "GET", "path": "/api/tasks/{task}", "body": {}}`. `who` is nobody, developer, manager or auditor. All of them are strangers to the team that owns the records.

A model only proposes requests. The lab decides what is a weakness: an answer with private text of the other team, a changed record, an answer without signing in, or a server error. Up to 500 ideas are kept, so that an old weakness is tried again.

## Findings as tickets

```
astraforge login https://your-server
python -m lab send found.sarif
```

The server makes an issue from each finding, with a deadline. Open **Cops, Issues** and choose *Make a ticket*. When a later run no longer finds it, the issue closes itself. For the first run, choose `main` as the main branch of `astraforge/lab`.

## On a schedule

With cron on Linux, every night at 02:10:

```
10 2 * * * cd /opt/astraforge/source && python -m lab ideas /var/tmp/ideas.json; python -m lab /var/tmp/found.sarif /var/tmp/ideas.json; python -m lab send /var/tmp/found.sarif
```

## Add an attack

Write a function in `attacks.py`. Then plant a weakness for it in `tests/test_lab.py`, so that you know the attack can find something.

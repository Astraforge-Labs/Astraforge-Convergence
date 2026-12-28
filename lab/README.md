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

## Findings as tickets

```
astraforge login https://your-server
python -m lab send found.sarif
```

The server makes an issue from each finding, with a deadline. Open **Cops, Issues** and choose *Make a ticket*. When a later run no longer finds it, the issue closes itself. For the first run, choose `main` as the main branch of `astraforge/lab`.

## On a schedule

With cron on Linux, every night at 02:10:

```
10 2 * * * cd /opt/astraforge/source && python -m lab /var/tmp/found.sarif; python -m lab send /var/tmp/found.sarif
```

## Add an attack

Write a function in `attacks.py`. Then plant a weakness for it in `tests/test_lab.py`, so that you know the attack can find something.

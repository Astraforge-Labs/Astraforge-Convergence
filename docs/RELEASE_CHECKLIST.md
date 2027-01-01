# Release checklist

This list catches anything that would stop a person from using AstraForge for their own needs, or make it unsafe or unlawful to publish. A release needs every box ticked. An open box is a known gap, not a failure to hide.

Results below are for **1.0.0rc1**, checked on 1 January 2027 on Linux with Python 3.11 and 3.13, SQLite, PostgreSQL and Google Chrome. GitHub runs the tests on Windows and Linux.

## Anyone can start it

- [x] Starts from a clean folder whose name contains a space, with only Python installed
- [x] Installs as a package, with every connection and screen included
- [x] A second start does not damage the first
- [x] Works on Python 3.11, the oldest version supported
- [x] Data from 0.1 opens and keeps every record, tried with the real 0.1 program
- [x] The first result, following the README, takes less than ten minutes (a script does it in seconds)
- [ ] **A person who has never seen it follows the README**
- [ ] **Started and used on a real Windows PC**, including `Start-Astraforge.cmd`
- [ ] **Keys saved, read again after a restart, and refused for another Windows account**
- [ ] The Check workflow is green on GitHub for the commit that is released

## Anyone can use their own AI

- [x] Each provider type sends the documented request and reads the documented reply (simulated)
- [x] Errors for a wrong key, no credit, a long message and a dropped connection are clear, and never show the key
- [x] A long conversation keeps the last answer and stays inside the limit
- [x] ChatGPT sign-in checks the signature, address, expiry and one-time codes (simulated)
- [ ] **One real answer from each provider the README names**
- [ ] **One real ChatGPT plan sign-in and sign-out**

## The chat does what people ask

- [x] Everyday sentences start the right work, and sentences that only look like orders start none (stand-in for a model)
- [x] What a file or a pasted text says is never taken as an order of the person
- [x] It calls nothing done that is not, and goes on after a stop, a limit and a restart
- [x] Every change in the app is on the list of what the chat can do, and decisions stay with people
- [x] 200 ways to ask for 28 things lead to the same change, and none waits because of its words (stand-in for a model)
- [ ] **`python tools/try_model.py --all` with a strong model:** at least 9 of 10 sentences understood
- [ ] **The questions in the guide asked three times with a strong and with a small real model**

## Every feature works

- [x] Automated tests pass
- [x] The main task in every section completed in a real browser, against simulated services
- [x] Cards move by mouse and keyboard, Escape cancels, and a failed save puts the card back
- [x] Every role tries every request with records of another team, and gets the answer of a missing record
- [x] Totals are compared with a second calculation
- [ ] Cards move by touch on a real touch screen
- [x] Nothing is sent to an outside service before approval, and an approval works once
- [x] Branch comparison never says "fixed" after an incomplete scan
- [x] Every pipeline combination is valid YAML
- [x] The example policies pass their tests in Open Policy Agent
- [ ] A generated pipeline run on GitHub and on Azure DevOps
- [ ] The Bicep and Terraform examples validated with their own tools
- [ ] **Each connection tested with a real account.** Until then the app and README say it is not.

## Everyone can use the interface

- [x] No accessibility problems found by axe-core on every screen and dialog in the browser checks, light and dark
- [x] No sideways page scrolling at 1440, 1024 and 390 pixels wide
- [x] Any brand colour keeps text readable
- [ ] Used once with a screen reader

## It is safe

- [x] No keys, personal details or private paths in the files
- [x] AstraForge's own scan of its code finds nothing
- [x] Other websites, other addresses and requests without the launch key are refused
- [x] The page allows no outside scripts and never builds HTML from text
- [x] The security lab finds ten planted weaknesses, and none in the app
- [x] 253 points of OWASP ASVS 5.0 reviewed. The 10 gaps are listed
- [x] Two builds from the same source are equal, with a parts list, and a changed package is refused
- [ ] The release is signed with a key that is kept offline
- [ ] **A penetration test**
- [ ] Private vulnerability reporting switched on in the repository's Security settings
- [ ] Reviewed by a second person

## It is lawful to publish and reuse

- [x] LICENSE is the full text of the AGPL v3
- [x] Every included work allows redistribution and is listed in THIRD_PARTY_NOTICES.md
- [x] The running app offers its own source code, as the AGPL expects
- [x] Logos have a recorded source, and services without a usable logo show a letter
- [ ] **The owner's employment contract allows publishing it**
- [ ] The name is free to use as a trademark in the countries that matter
- [ ] A lawyer reviewed CLA.md before the first outside contribution, and the agreement before the first commercial sale

## The words are true

- [x] README steps were followed as written, except those that need Windows or a real account
- [x] Links between files work, and the connection example is a valid file
- [x] Limits and untested parts are stated where people decide to use them
- [x] The version is the same in `astraforge/__init__.py`, `pyproject.toml` and `CHANGELOG.md`
- [ ] The owner merges the branch, tags the release and publishes it

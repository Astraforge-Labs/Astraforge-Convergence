# Changelog

## Unreleased

- Every request now runs as a person with named permissions. The personal edition has one built-in person, so nothing changes there yet.
- The server edition can store data in PostgreSQL. Set `ASTRAFORGE_DATABASE` to turn it on.
- The server edition has its own web server, health pages and a clean stop. Nobody can sign in to it yet.
- The server edition runs scans in the background. A job continues on another worker if one stops, and failed jobs are listed.
- The server edition encrypts every saved key with AES-256-GCM and a master key file kept outside the database. `astraforge keys create`, `rotate` and `prune` manage it.
- ChatGPT plan sign-in is offered only in the personal edition.
- Unexpected errors are printed with their kind and place only, because a message can contain private text.

## 0.1.0

First version of AstraForge Convergence: Chat, Astra Orchestrator, Astra Workbench, Astra Cops, Astra Deploy, 45 connections and 11 ways to add an AI model.

# Start here

Pick the line that fits. The program is the same everywhere, and only the folder in `deploy` is different.

| You want | Go to | Takes about |
|---|---|---|
| To look at it on your own Windows, Mac or Linux computer | [README](../README.md#see-it-in-ten-minutes) | 2 minutes |
| To see it with invented work | [docs/demo](demo/README.md) | 2 minutes |
| A server for your teams on **Linux** | [deploy/linux](../deploy/linux/README.md) | 30 minutes |
| A server for your teams on **Windows Server** | [deploy/windows](../deploy/windows/README.md) | 30 minutes |
| A server with **containers** | [deploy/container](../deploy/container/README.md) | 20 minutes |
| A server in **Azure** | [deploy/azure](../deploy/azure/README.md) | 1 hour |
| Your own pipeline with development, test and production | [deploy/pipeline](../deploy/pipeline/README.md) | 1 hour |

After the start, open **Settings, First setup**. It shows what is done and what helps next: an AI model, your code, your calendar and your team.

## Which one for how many people?

- **One person:** the personal edition. It needs Python 3.11 or newer and nothing else, and your data stays on this computer.
- **A team or a company:** the server edition on Linux, Windows, containers or Azure. It adds sign-in, teams, roles and PostgreSQL. `astraforge move` brings the work of a personal copy with it.

## Questions that come up

- **Do I need an AI model?** No. Everything works without one. With one, you can ask in plain words.
- **Which AI model should I connect?** The strongest one you can. The whole app is built around asking, so the model decides how good it feels. In our own first use, OpenAI's GPT Sol understood far more than a small Qwen model on a PC. Use a model on your own machine when your organization does not let its data leave.
- **Does something leave my computer?** Only what you connect. [docs/SERVER.md](SERVER.md) and the README name each address.
- **I run Windows. Do I need Linux for anything?** No.

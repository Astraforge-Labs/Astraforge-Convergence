# Choose an installation

The application is the same everywhere. Only the folder in `deploy` differs.

| You want | Go to | Time |
|---|---|---|
| The personal edition on your own computer | [README](../README.md#start-the-personal-edition) | About 2 minutes |
| The same with sample data | [docs/demo](demo/README.md) | About 2 minutes |
| A trial of the server edition on your own computer | [README](../README.md#start-the-server-edition) | About 10 minutes |
| A server for your teams with **containers** | [deploy/container](../deploy/container/README.md) | About 20 minutes |
| A server for your teams on **Linux** | [deploy/linux](../deploy/linux/README.md) | About 30 minutes |
| A server for your teams on **Windows Server** | [deploy/windows](../deploy/windows/README.md) | About 30 minutes |
| A server in **Azure** | [deploy/azure](../deploy/azure/README.md) | About 1 hour |
| Your own pipeline with development, test and production | [deploy/pipeline](../deploy/pipeline/README.md) | About 1 hour |

After the start, open **Settings, First setup**. It shows what is done and what helps next: an AI model, your code, your calendar and your team.

## How people reach a server

The web pages and the API are one application at one address. Nobody installs anything: people open the address in a browser and sign in.

```
Browser  ->  https://astraforge.example.com  ->  TLS proxy  ->  AstraForge (port 8080)  ->  PostgreSQL
```

1. **DNS:** create a name such as `astraforge.example.com` that points to the server. AstraForge needs a name of its own. A path such as `example.com/astraforge` does not work.
2. **Address:** give this name to the installer. AstraForge answers only to names that it knows. More names go into `ASTRAFORGE_OTHER_NAMES`.
3. **Certificate:** Caddy, which the container setup brings along, obtains one for a public name. For an internal name, use a certificate of your own authority.
4. **Single sign-on:** register the application at your identity provider with the redirect address `https://astraforge.example.com/auth/sso/callback`. See [single sign-on and provisioning](PROVISIONING.md).
5. **Network:** start with your internal network or VPN. Publish it to the internet only behind a web application firewall with a request limit.

Test and production need a name, a server and a database each.

## Common questions

- **Do I need an AI model?** No. [AI models](MODELS.md) explains which ones work.
- **Can I start alone and move to a server later?** Yes. `astraforge move` copies the work of a personal edition into a team. [The server guide](SERVER.md#move-work-from-the-personal-edition) shows how.
- **Does data leave my computer?** Only to the services that you use. See [Your data](../README.md#your-data).
- **I run Windows. Do I need Linux for anything?** No. The container setup runs with Docker Desktop.

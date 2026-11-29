# NodeDeck

<img src="app/static/favicon.svg" width="56" height="56" alt="NodeDeck logo">

**NodeDeck brings your homelab services together and gives AI agents controlled access through MCP.** Find service addresses, track availability, and link service cards to encrypted vault entries in a self-hosted dashboard.

[Connect an agent](#mcp-for-agents) · [Install NodeDeck](#quick-start) · [Guides and contributions](#guides-and-contributions) · [Русский](README.md)

## MCP for agents

Give an agent a dedicated token so it can look up services in your NodeDeck catalog. Choose which cards it can access and which operations it can perform.

| Task | What the agent can do |
| :--- | :--- |
| Find a service by name, address, or ID | Read the service card and return its URL |
| List applications in a group | Read the cards and group information it can access |
| Update or move a card | Perform the operation when its token has the corresponding permission |

> **Example prompt:** “Find the Grafana card in NodeDeck and return its ID and URL.”

1. Go to **Settings → Integrations → MCP** and enable the server.
2. Create a dedicated token. For the Grafana example, grant `cards:read` and select the Grafana card.
3. Configure the client to use **Streamable HTTP** with your HTTPS endpoint ending in `/mcp/`. Store the token in the client's settings for the `Authorization: Bearer` header.

> [!NOTE]
> Card and vault entry access are configured separately per token. Reading a secret requires the entry to be selected, MCP access to be enabled on the entry, and the token to have `secrets:read`. Review calls in the MCP log and revoke tokens in settings.

Try the [MCP demo with two test cards](docs/mcp-demo.md#mcp-demo-with-test-data). See the [MCP guide](docs/mcp.md) for the full list of tools and permissions.

## Features

| Area | What it provides |
| :--- | :--- |
| **Catalog** | Groups, favorites, and service lookup by name, address, or ID |
| **Network** | Device discovery, availability checks, and Wake-on-LAN |
| **Vault** | Encrypted entries, links to service cards, and backups from your account |
| **Analytics** | Availability history, downtime, and monitoring coverage |
| **Chrome extension** | Sign in to web applications with saved credentials |

## UI demo

![NodeDeck service catalog with sample cards](docs/screenshots/catalog.webp)

<details>
<summary>Service card, vault, and MCP settings</summary>

### Service card

![Grafana Demo card showing its address, access section, and actions](docs/screenshots/service-card.webp)

### Vault

![NodeDeck vault with two fictional entries](docs/screenshots/vault.webp)

### MCP settings

![MCP server settings for connecting AI agents](docs/screenshots/mcp.webp)

</details>

Try the NodeDeck interface with sample service cards and vault entries. Run this in the repository root with Docker Compose v2 installed.

```sh
docker compose -f compose.demo.yml up -d --build
```

Open the [local demo](http://127.0.0.1:18792/ui/) and create a local account. If setup asks for a subnet, enter `192.0.2.0/24`.

Open **Grafana Demo** in the service catalog, try searching and switching groups, then find **Grafana API (demo)** and **Demo API (standalone)** in the vault. Their addresses and credentials are fictional.

The demo listens on `127.0.0.1` and starts with network scanning, background discovery, and availability checks disabled. Your demo account and edits live in a dedicated Docker volume. Run `docker compose -f compose.demo.yml down` to stop it. Add `--volumes` to reset the demo data.

## Quick start

On Linux x86-64, install Bash, `curl`, `flock`, Docker, and Compose v2 with `up --wait` support. The public image can be pulled anonymously.

For a fresh installation, download and run the script from the release.

```sh
curl -fL -o install.sh https://raw.githubusercontent.com/sergey-92G/nodedeck/v1.3.168/install.sh
bash install.sh "${XDG_DATA_HOME:-$HOME/.local/share}/nodedeck" ghcr.io/sergey-92g/nodedeck:v1.3.168
```

Open the [local dashboard](http://127.0.0.1:18787/ui/), create your local account, and add your first card. Check the container using the [health endpoint](http://127.0.0.1:18787/api/health).

See the [deployment guide](DEPLOYMENT.md) for installer options, upgrades, and rollback.

### Build from source

Run this in the repository root with Docker and Compose v2 installed.

```sh
docker compose up -d --build
```

The default deployment binds to loopback and disables network scanning and WAN lookups. The Compose volume stores the database and encryption key. Running `docker compose down` preserves the volume.

## Guides and contributions

| Guide | What it covers |
| :--- | :--- |
| [Deployment](DEPLOYMENT.md) | Setup, upgrades, and backups |
| [MCP](docs/mcp.md) | Agent setup and permissions |
| [Scanning and Wake-on-LAN](docs/SCANNING_AND_POWER.md) | Device discovery and management |
| [Analytics and Chrome](docs/analytics_browser.md) | Metrics and browser extension |
| [Contributing](CONTRIBUTING.md) | How to propose and validate changes in English or Russian |
| [Security reporting](SECURITY.md) | How to contact the maintainer about a vulnerability |

## License and credits

NodeDeck is developed and maintained by [Sergey_G (@sergey-92G)](https://github.com/sergey-92G).

Keep the copyright notices and the [MIT license](LICENSE) when redistributing the project. When creating a fork, please credit the author in your README and retain [NOTICE](NOTICE). See [licenses](licenses/) for third-party notices.

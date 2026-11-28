# NodeDeck

NodeDeck is a self-hosted dashboard for homelabs. Organize network services in groups, monitor availability, associate service cards with encrypted vault entries, and grant MCP clients access to selected records and operations.

## Quick start

To install the prebuilt image on Linux, run `bash install.sh` from the repository. Sign in to GHCR first while the package is private. See the [deployment guide](DEPLOYMENT.md) for installation and upgrade commands.

## Build from source

With Docker and Compose v2 installed, run this in the repository root:

```sh
docker compose up -d --build
```

Open [NodeDeck](http://127.0.0.1:18787/ui/) and create your local account. The default deployment binds to loopback and disables network scanning and WAN lookups. The Compose volume stores the database and encryption key.

## Contributing

Fork the repository, branch from `main` and run `python scripts/check-container.py` with Docker available. Open a pull request describing the change and its validation. Discuss new features and API changes in an issue first. Use sample data in reports and screenshots.

Contributions in English or Russian are welcome. See the [full contribution guide](CONTRIBUTING.md) and [security reporting](SECURITY.md). The [Russian README](README.md) links to the deployment and feature guides.

## License and credits

NodeDeck is developed and maintained by [@sergey-92G](https://github.com/sergey-92G).

Keep the copyright notices and the [MIT license](LICENSE) when redistributing the project. When creating a fork, please credit the author in your README and retain [NOTICE](NOTICE). See [licenses](licenses/) for third-party notices.

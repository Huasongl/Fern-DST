# DST Hierarchical Agent

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)

[中文版](README.md) · [Technical reference](docs/TECHNICAL.EN.md) · [Buy Me a Coffee](https://buymeacoffee.com/wjc1207) · [Afdian (爱发电)](https://afdian.com/a/wjc1207) · [GPL-3.0 License](LICENSE)

This repository contains two Don't Starve Together mods with a shared controller under `python/`.

| Mod | Type & Role | Setup |
| --- | --- | --- |
| DST Player Agent | **Client-only mod** · AI controls your player character; designed as an LLM Agent benchmark preserving real client network latency and fog of war | [Player control quick start](#player-control-quick-start) |
| Fern-DST: Team Capabilities | **Server mod** · Summon one or two AI companions for co-op play | [Companion setup](mods/team_capabilities/README.md) |

An experimental Don't Starve Together agent. DeepSeek maintains prioritized resource goals. The executor completes visible tasks and searches for missing resources using Klei room-generation priors and observed map memory. The MCP executor handles urgent safety actions. Lua executes native actions and verifies effects. The long-term goal is an Alchemy Engine; Science Machine construction is currently supported.

Previous milestones: [survive the first night](https://bilibili.com/video/BV1aehE6DEji) · [build a Science Machine](https://www.bilibili.com/video/BV1mFaV6aEQ2)

## Player control quick start

1. Copy `mods/dst_player_agent` from this repository into Don't Starve Together's `mods` directory. Enable **DST Player Agent** in the game's Mods menu and enter a local or private world.
2. Copy `.env.example` to `.env` and fill in `DEEPSEEK_API_KEY`. Do not share or commit `.env`.
3. Complete [MCP bridge setup](docs/MCP.EN.md), then open PowerShell in the project folder, check connectivity and start the loop:

```powershell
python.exe .\python\mcp_agent\mcp_probe.py
python.exe .\python\mcp_agent\mcp_agent.py --loop --execute
```

The last command sends real game inputs; press `Ctrl+C` to stop. Omit `--execute` to observe decisions without controlling the game.

## Execution mode

Priority goals use the DeepSeek autonomous loop over MCP, with native Lua
execution and effect verification instead of keyboard/mouse simulation. After
[configuring the bridge](docs/MCP.EN.md) and updating the Mod, run:

```powershell
python .\python\mcp_agent\mcp_agent.py --loop --execute
```

This starts its own MCP service. Stop `--bridge-only`, probes and Codex's DST MCP connection first. The new board scheduler requires this MCP loop.
See [MCP setup, goal format, navigation and limitations](docs/MCP.EN.md).

## Packaging

Run `python python/tools/package_mods.py` from the repository root to build `dist/dst_player_agent.zip` and `dist/team_capabilities.zip`. For a fresh install, extract the chosen archive into the game's `mods` directory and follow its setup guide. Run the Python controller from this repository.

When upgrading from the old mod names, copy `scripts/jev_bridge_config.lua` (player) or `scripts/jev_companion_config.lua` (buddy) from the old installed mod into the matching new `scripts/` directory to preserve its local token. Disable the old mod and enable the new one before loading your world.

## Tests and documentation

Run offline regression tests without launching the game:

```powershell
python.exe .\python\run_tests.py
```

See the [technical reference](docs/TECHNICAL.EN.md) for state data, action rules, candidate pruning, exploration and planning. Edit [DSTKnowledge.txt](data/DSTKnowledge.txt) to change the game knowledge supplied to the planner.

Inspired by [TerraBlind](https://github.com/Reisenbug/TerraBlind).

## Support This Project

This project is completely free and open-source. If the AI companions brought you fun or helped your research, consider supporting ongoing development and live LLM testing costs:

- 🌍 **[Buy Me a Coffee](https://buymeacoffee.com/wjc1207)**
- 🇨🇳 **[Afdian (爱发电)](https://afdian.com/a/wjc1207)**

## License & Asset Notice

The source code, scripts, and documentation in this repository are licensed under the **[GNU General Public License v3.0 (GPL-3.0)](LICENSE)** (Copyright © 2026 wjc1207):

- You may download, study, modify, and reuse the code to build derivative tools;
- If you distribute modified versions or derivative tools incorporating code from this repository, you must preserve the original copyright/license notices and release the derivative work under a compatible **GPL-3.0** license;
- For closed-source or commercial licensing inquiries, please contact the author separately.

**Artwork & Third-Party Assets**: The GPL-3.0 license applies **only to source code and documentation**. Character illustrations, skin textures, compiled animation bundles, and promotional media under `assets/`, `skins/`, `mods/team_capabilities/anim/`, and `promo-video/` are excluded and are not granted for commercial redistribution. *Don't Starve Together* and related game content/trademarks belong to Klei Entertainment; any referenced third-party characters or brand marks belong to their respective owners.

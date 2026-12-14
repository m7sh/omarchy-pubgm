# PUBG Mobile Esports (`mush.pubgm`)

An [Omarchy](https://omarchy.org/) shell bar widget and keyboard-driven panel for tracking ongoing, upcoming, and recent global **PUBG Mobile** (and **BGMI**) tournaments, stage points tables, participating teams, and full player lineups.

## Features

- **Global & Regional Coverage**: Browse ongoing, upcoming, and recent tournaments across S/A/B/C tiers via Liquipedia's MediaWiki API (`liquipedia.net/pubgmobile`).
- **Points Tables & Stage Switcher**: View ranked standings (`#`, `TEAM`, `MP`, `WWCD`, `PLC`, `ELM`, `PTS`) across tournament stages (`The Gauntlet`, `Group Stage`, `Grand Finals`, etc.).
- **Participants & Logos/Flags**: Shows participating teams while awaiting first match scores, displaying org/team logos for club events (with dark/light theme matching) and national flags for nation-based global championships.
- **Team Brief & Lineup**: Click any team in the standings or participants grid to inspect its qualification route, tournament score summary, and full player/staff roster with country flags.
- **Star to Follow**: Star any event (`S` or click `☆`) to track it. The bar trophy icon stays quiet when idle and lights up using your bar's active indicator color when a starred event is live.
- **Lightweight**: Zero background timers or processes run when no events are starred; data is cached locally and fetched via a one-shot Python stdlib helper (`scripts/pubgm_fetch.py`).

## Installation

```bash
omarchy plugin add https://github.com/m7sh/omarchy-pubgm --enable
```

Or place it explicitly on a bar section:

```bash
omarchy bar put mush.pubgm --section right
```

## Removal

```bash
omarchy plugin remove mush.pubgm --yes
```

To also remove cached tournament data and saved starred events:

```bash
rm -rf ~/.cache/omarchy/mush.pubgm ~/.local/state/omarchy/mush.pubgm-follows.json
```

## Dependencies

- **Omarchy Shell (`omarchy-shell`)** 4.5 / 4.6+ (Quickshell)
- **`python3`** (standard library only — used by `scripts/pubgm_fetch.py` to fetch and parse tournament data)
- **`xdg-open`** (optional — used when pressing `O` or clicking the external link button to open Liquipedia pages)
- **Network access** to `https://liquipedia.net/pubgmobile/api.php` and `https://liquipedia.net/commons/images/`

## Keyboard Shortcuts

| Key | Action |
|---|---|
| `↑` / `↓` or `j` / `k` | Switch tournament |
| `←` / `→` or `h` / `l` | Switch stage (`←`/`h` returns from Team Brief) |
| `[` / `]` | Cycle filter (`All`, `Starred`, `Live`, `Upcoming`, `Recent`) |
| `S` | Star / unstar selected tournament |
| `R` | Refresh tournament data |
| `O` | Open selected tournament or team on Liquipedia |
| `Esc` | Back from Team Brief, or close panel |
| `Tab` / `Shift+Tab` | Switch between adjacent bar panels |

## Settings

Configured via `shell.json` or the Omarchy bar settings UI:

- `autoRefresh` (`true`): Periodically check starred events in the background.
- `refreshMinutes` (`15`): Background refresh interval in minutes (`5–120`).
- `minTier` (`"All Tiers"`): Filter by `"All Tiers"`, `"B-Tier & Above"`, `"A-Tier & Above"`, or `"S-Tier Only"`.
- `includeBgmi` (`true`): Include BGMI tournaments alongside global PUBG Mobile events.
- `maxRows` (`16`): Maximum team rows displayed per stage table (`8–32`).

## Data Attribution

Tournament metadata, standings, logos, and rosters are sourced from [Liquipedia PUBG Mobile](https://liquipedia.net/pubgmobile/Main_Page).

## Development & Tests

```bash
omarchy plugin validate ~/.config/omarchy/plugins/mush.pubgm
python3 ~/.config/omarchy/plugins/mush.pubgm/tests/test_pubgm_fetch.py -v
node ~/.config/omarchy/plugins/mush.pubgm/tests/test_model.js
```

## License

MIT — see [LICENSE](LICENSE).

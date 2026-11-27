# Nekoro PoE2 Helper

A small helper for **Path of Exile 2** on Windows: price checks, currency rates, a stash search
regex builder and a Discord status. It is light on resources (about 60 MB of memory, close to 0% CPU
when idle) and has no ads.

> Not affiliated with or endorsed by Grinding Gear Games.

## Screenshots

<table>
  <tr>
    <td align="center"><img src="docs/screenshots/price.png" width="380" alt="Price check of a rare ring"><br>Price check of a rare item</td>
    <td align="center"><img src="docs/screenshots/unique.png" width="380" alt="Price check of a unique with roll percentages"><br>Uniques: how good each roll is</td>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/history.png" width="380" alt="Price history"><br>Price history (compare ritual rewards)</td>
    <td align="center"><img src="docs/screenshots/rates.png" width="380" alt="Currency rates"><br>Currency rates and converter</td>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/regex.png" width="380" alt="Stash search regex"><br>Stash and vendor search regex</td>
    <td align="center"><img src="docs/screenshots/search.png" width="380" alt="Search a price by name"><br>Search a price by name</td>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/settings.png" width="380" alt="Settings"><br>Settings and Discord status</td>
    <td align="center">Seller names in the pictures are made up.</td>
  </tr>
</table>

## A few words from me

I made this for myself. It helps me more than PoE Overlay did, because it uses far fewer resources
and my computer is fairly weak. It has only the things I want to use while I play. I am not sure it
is good enough for hardcore players.

The program's code was written with the help of AI (Claude). If that is a problem for you, it is better
that you know before you use it.

Questions, problems and ideas are welcome on GitHub (Issues) or on my
[Discord](https://discord.gg/QxRtHCJ57R). Many things cannot be added, because I want to be sure the
program is safe to use and keeps to GGG's rules. If you think something is done wrong, please explain
why: about some parts of the game I only know what I need to play, not always how much they matter.

If the program helps you and you want to, you can leave a tip for my stash tabs (I am a bit short of
them, hehe): [streamelements.com/alolanxardas/tip](https://streamelements.com/alolanxardas/tip).
The heart button in the program has the links to my Discord, this page and the tip page.

## Install

1. Download `Nekoro-PoE2-Helper-<version>.zip` from [Releases](../../releases).
2. Unpack the whole zip to a folder of your own, for example `Documents\Nekoro PoE2 Helper`.
3. Run `Install.cmd`. It adds **Nekoro PoE2 Helper** to the Start menu and starts the program.
   Windows may ask once whether to run a file from the internet: choose *More info*, then *Run anyway*.

You do not need to install Python: the zip carries the official Python from python.org (signed by the
Python Software Foundation). The program itself is plain, readable `.py` files, with no `.exe` of its
own, which is why antivirus programs leave it alone.

The program runs from the tray (the coin icon near the clock). Right click it for the menu.
To remove it: quit it, run `Uninstall.cmd`, delete the folder.

## Features

The panel opens next to the cursor. The square buttons on its right switch between the tools; rest the
mouse on one to see its name. New tools go there, not on new shortcuts.

- **Price check.** Hover an item in game and press **Ctrl+Alt+C** (Ctrl+C works too, without mod tiers).
  The program searches the official trade site, **instant buyout listings only**, and shows the
  typical price (median of the 5 cheapest), a quick-sale price you can type in game, the cheapest
  listings with their sellers, and warnings: one seller holding many of the cheapest listings
  (possible price fixing), a big price jump, few listings, "not worth listing".
  Tick or untick mods and change the minimum values to search again.
- **Uniques by their rolls.** Each roll shows how good it is (100% = best roll). Rolls of 75% or more are
  checked, so the price is that of copies about as good as yours, not of the worst one. Useful for
  ritual rewards.
- **Currency.** Currency, runes, omens, fragments and the like are priced from the in-game exchange
  rates on poe.ninja.
- **Search by name.** Press **Ctrl+C** in game where there is no item: a search box opens. Type part of
  the name of any currency or unique item.
- **Price history.** Everything priced since the program started, newest first or by price. Copy each
  ritual reward, then compare them here. A click shows a price again without a new search.
- **Currency rates.** 1 divine in exalted and chaos, a converter, and a table of every currency with its
  change over the last 7 days.
- **Stash search regex.** Tick mods (life, resistances, movement speed, skill levels...) and minimum
  values, press Copy, then paste with Ctrl+V into the search box of your stash or a vendor.
- **Discord status** (off by default, turn it on in Settings). Shows *Playing Path of Exile 2*, your
  class or ascendancy with its picture, level, and area (act, map, hideout). Your character name and
  your account name (so friends can add you) are shown only if you turn them on in Settings.
  The game's log does not say which character is logged in, so it shows your character that last
  levelled up or died. Two link buttons under the status (this program and its Discord) can be changed
  or turned off in Settings.
- **Settings.** League, roll and price thresholds, panel position, Start with Windows, and the above.

## Safety and GGG's rules

- It never reads the game's memory and never sends keys or clicks to the game.
- It reads only what the game itself puts in the clipboard when you press Ctrl+C on an item, and the
  game's own log file (`logs\Client.txt`) for the Discord status.
- The keyboard listener only notices Ctrl+C while the game window is in front, so it can open the search
  when nothing was copied. The key still goes to the game unchanged. Everywhere else it does nothing.
- Trade searches stay well under the trade site's limits, wait when asked to, and stop completely when
  the site pauses searches. Buying is done by you, on the trade site or in game.
- It connects only to: the official trade site (pathofexile.com), poe.ninja (currency prices) and,
  for the Discord status, the Discord app on your computer and discord.com (the list of class pictures).
  It collects and sends no data about you.

## Files it makes

`config.json` (settings), `cache\` (trade site data, refreshed daily) and `logs\` (what the program
did, useful when something goes wrong), all in the program's folder. If that folder cannot be written
to, they go to `%LOCALAPPDATA%\Nekoro PoE2 Helper` instead.

## For developers

Python 3.14 with tkinter, no other packages.

- Run from source: `pythonw "Nekoro PoE2 Helper.pyw"`
- Offline tests: `python tests/test_parser.py`, `python tests/test_regex.py`
- Build the zip: `python tools/build_release.py` (downloads the embeddable Python of the same version)

## License

MIT, see [LICENSE](LICENSE). Path of Exile is a trademark of Grinding Gear Games.

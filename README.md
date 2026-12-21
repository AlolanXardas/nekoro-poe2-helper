# Nekoro PoE2 Helper

A small helper for **Path of Exile 2** on Windows: price checks, a market search like the one in game
(with a note when a new listing appears), currency rates, a stash search regex builder and a Discord
status. It is light on resources (about 60 MB of memory, close to 0% CPU
when idle) and has no ads.

> Not affiliated with or endorsed by Grinding Gear Games.

## Screenshots

<table>
  <tr>
    <td align="center"><img src="docs/screenshots/price.png" width="380" alt="Price check of a rare ring"><br>Price check of a rare item</td>
    <td align="center"><img src="docs/screenshots/unique.png" width="380" alt="Price check of a unique with roll percentages"><br>Uniques: how good each roll is</td>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/market.png" width="380" alt="Market search with stat groups"><br>Market search, built like the one in game</td>
    <td align="center"><img src="docs/screenshots/market_saved.png" width="380" alt="Saved market searches with Watch"><br>Saved searches, watched for new listings</td>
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
    <td align="center"><img src="docs/screenshots/settings.png" width="380" alt="Settings"><br>Settings: keys and Discord status</td>
    <td align="center"><img src="docs/screenshots/loot_filter.png" width="380" alt="Loot filter: what to show, hide or highlight"><br>Loot filter: show, hide or highlight any item</td>
  </tr>
</table>

Seller names in the pictures are made up.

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

**Updating:** unpack the new version anywhere and run its `Install.cmd`. Your settings, loot filter looks and
saved searches stay. Coming from 1.3.2 or older, delete the old folder only after that.

To remove it: quit it, run `Uninstall.cmd`, delete the folder and `%LOCALAPPDATA%\Nekoro PoE2 Helper`.

## Features

The panel opens next to the cursor. The square buttons on its right switch between the tools; rest the
mouse on one to see its name. New tools go there, not on new shortcuts.

- **Price check.** Hover an item in game and press **Ctrl+Alt+C** (Ctrl+C works too, without mod tiers;
  in Settings you can limit price checks to one of the two, so copying an item with the other one
  does not search).
  The program searches the official trade site, **instant buyout listings only**, and shows the
  typical price (median of the 5 cheapest), a quick-sale price you can type in game, the cheapest
  listings with their sellers, and warnings: one seller holding many of the cheapest listings
  (possible price fixing), a big price jump, few listings, "not worth listing".
  Tick or untick mods and change the minimum values to search again.
- **Uniques by their rolls.** Each roll shows how good it is (100% = best roll). Rolls of 75% or more are
  ticked, so the price is that of copies about as good as yours, not of the worst one. Useful for
  ritual rewards.
- **Currency.** Currency, runes, omens, fragments and the like are priced from the in-game exchange
  rates on poe.ninja.
- **Search by name.** Press **Ctrl+C** in game where there is no item (or your own key, set in Settings):
  a search box opens. Type part of the name of any currency or unique item.
- **Market search.** Built like the Market in game, with the same names: Search Items, listing type,
  stat groups (And, Not, If, Count, Weighted Sum) and every filter group of the trade site. Paste a trade
  site link to load that search, or open yours in the browser. Save searches and run them again with
  one click (Saved tab). In a price check, *To market search* brings that item's search here. Weighted sums
  are allowed by the trade site only for logged-in searches, so those open in your browser.
- **Watch for new listings.** Tick *Watch* on up to 3 saved searches: each is searched again every 10
  minutes (you can change it), and a note pops up, with a sound if you like, when a listing appears that
  was not there before. Set a maximum price in the search to hear only about cheap ones. It searches only
  while the trade limit has plenty of room, so your own price checks always come first.
- **Price history.** Everything priced since the program started, newest first or by price. Copy each
  ritual reward, then compare them here. A click shows a price again without a new search.
- **Currency rates.** 1 divine in exalted and chaos, a converter, and a table of every currency with its
  change over the last 7 days.
- **Stash search regex.** Tick mods (life, resistances, movement speed, skill levels...) and minimum
  values, press Copy, then paste with Ctrl+V into the search box of your stash or a vendor. Save a regex
  under a name (also one you typed or found on a website) and copy it again with one click.
- **Loot filter.** Makes your own version of [NeverSink's filter](https://www.filterblade.xyz) and saves it straight
  into the game's filter folder, in all 7 strictness versions: *Nekoro 1 Soft* to *Nekoro 7 Uber plus*. The *Items*
  tab is a table of every kind of item, from currency to rings: each category with its classes, each class with its
  items (long ones like body armours through *Find*). Every row has an *Action*: *Default* (the strictness version
  decides), *Show*, *Highlight* (your own look, sound, beam and map icon) or *Hide*, and the most specific row wins,
  so you can hide all flasks and charms yet highlight every Ruby Charm. *Rarity* limits the action to some rarities,
  and *Except* lets a Hide leave items with quality or sockets in sight (to sell them for currency), for example
  only armour with quality. Items and stacks worth a lot are highlighted by their poe.ninja price at the moment you
  save, and hidden items can be shown in small text instead. The *Looks* tab has three presets (*Nekoro*,
  *NeverSink* and *PoE*, which looks like the game without a filter) where you change colours (text, background,
  border), text size and sound (the game's own, or an mp3 or wav file) of each group of items; one volume sets all
  sounds. Your other filters are not touched. In game, pick one in Options > Game > Item Filter, and press the
  reload button there after every change.
- **Discord status** (off by default, turn it on in Settings). Shows *Playing Path of Exile 2*, your
  class or ascendancy with its picture, level, and area (act, map, hideout). Your character name and
  your account name (so friends can add you) are shown only if you turn them on in Settings, after
  the area, in the order you choose (Discord's small card cuts long lines, so they go last).
  The game's log does not say which character is logged in, so it shows your character that last
  levelled up or died. If you play from Steam, tick *Use Steam for exact info* (off by default): the
  program then reads what Steam shows your friends (league, level, class, area) from your public Steam
  profile, so the right character is shown; your profile's game details must be public. Without Steam
  nothing changes. Two link buttons under the status (this program and its Discord) can be changed
  or turned off in Settings.
- **Settings.** In categories you open with a click: keys (which of the game's copy keys checks prices, your own key to open and close the
  panel), search pace (Safe or Fast, see below), text size, league (automatic: when a new league starts, the program moves to it by itself), roll and
  price thresholds, where the panel opens, Start with Windows, and the above.
- **Window colour.** Any colour: type its hex code or pick it (purple by default; very light colours are
  darkened so the text stays readable), with rows in lighter and darker stripes (the stripes can be
  turned off). The panel keeps one size for every tool (longer views scroll); drag any of its edges or
  corners to make it bigger or smaller, and grab it anywhere there is nothing to click to move it.

## Safety and GGG's rules

- It never reads the game's memory and never sends keys or clicks to the game.
- It reads only what the game itself puts in the clipboard when you press Ctrl+C on an item, and the
  game's own log file (`logs\Client.txt`) for the Discord status.
- The keyboard listener only notices Ctrl+C while the game window is in front, so it can open the search
  when nothing was copied, and your own panel key if you set one. Every key still goes to the game
  unchanged.
- Trade searches stay well under the trade site's limits. The site also pauses searches for 10 minutes
  well below the limits it states, so the program keeps its own, stricter pace: at most 10 searches in
  5 minutes (8 in a minute). It counts searches from your browser on the same connection and from before
  a restart, waits and shows how long, then searches the item by itself. If you prefer more searches,
  set *Search pace* to *Fast* in Settings: it then uses the limits the site states, like other price
  checkers, and the site will now and then pause all searches for 10 minutes. Buying is done by you, on the
  trade site or in game.
- It connects only to: the official trade site (pathofexile.com), poe.ninja (currency prices) and,
  for the Discord status, the Discord app on your computer and discord.com (the list of class pictures);
  with *Use Steam for exact info* on, also your public Steam profile on steamcommunity.com.
  It collects and sends no data about you.

## Files it makes

In `%LOCALAPPDATA%\Nekoro PoE2 Helper`: `config.json` (settings), `presets.json` (your saved market searches and
regexes), `cache\` (trade site data, refreshed daily) and `logs\` (what the program did, useful when something
goes wrong). Run from source, it keeps them in its own folder.

## For developers

Python 3.14 with tkinter, no other packages.

- Run from source: `pythonw "Nekoro PoE2 Helper.pyw"`
- Offline tests: `python tests/test_parser.py`, `python tests/test_regex.py`, `python tests/test_limiter.py`,
  `python tests/test_mod_query.py`, `python tests/test_market.py`, `python tests/test_watch.py`,
  `python tests/test_steam.py`
- Build the zip: `python tools/build_release.py` (downloads the embeddable Python of the same version)

## License

MIT, see [LICENSE](LICENSE). The loot filter files in `assets/filters` are NeverSink's, also MIT
(see [their licence](assets/filters/LICENSE)). Path of Exile is a trademark of Grinding Gear Games.

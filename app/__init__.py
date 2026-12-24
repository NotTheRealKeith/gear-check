"""Gear Check's window, popup and everything around them (the Python side).

What each file does:
    main_window.py     the control panel and the "check an item" flow; ties everything together
    popup.py           the result popup: verdict, As listed / Finished / Best case tabs, rune chips
    inventory_view.py  the inventory screen on the right of the control panel
    character_sheet.py your build's numbers (life, resistances, ...) laid out like PoE2's Character panel
    hotkey.py          the global hotkey (F7 by default) and "Change hotkey..."
    game_copy.py       copying the hovered item from the game, and giving keyboard focus back to it
    clipboard_watch.py noticing items you copy yourself (the Market's "Copy item" button), to check them
    market_flow.py     the popup's MARKET block: BUY or SELL mode, cached answers, running searches
    market_panel.py    drawing the MARKET block (teal, below the GEAR CHECK block)
    market.py          BUY: similar instant-buyout listings, scored on your build
    market_view.py     BUY "Show all": every listing, best value highlighted
    pricing.py         SELL: what an item would sell for (market value, not your build)
    trade_search.py    the one trade search builder, for both Market modes (BUY: your build's mods; SELL: key mods)
    price_view.py      SELL "Show details": the full price breakdown
    trade_api.py       talking to the trade site and poe.ninja (rate limits, cache, plain-language errors)
    trade_query.py     reading a copied item, and the trade site's stat ids
    trade_listing.py   a trade listing -> item text for PoB2, and its price
    settings.py        config.ini and gearcheck.log
    saved_equips.py    equipped.json: items you told Gear Check you put on ("I equipped it")
    find_pob.py        finding Path of Building 2 and your newest build on this PC
    wording.py         how numbers and names are written in the window ("+13.2%", "main hand (weapon set II)")
    colours.py         the colour scheme

The game maths lives in engine/ (Path of Building 2 running inside Gear Check; see engine/__init__.py).
"""

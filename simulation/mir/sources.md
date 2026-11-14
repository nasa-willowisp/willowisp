# Sources

Where every number in `geometry/parts.json` and `simulation/conditions.json` comes from.
Each value there carries a tag:

| Tag | Meaning |
|---|---|
| CONFIRMED | NASA, Energia or TsPK primary document |
| SECONDARY | encyclopedia, hobby or translated page |
| ESTIMATED | our choice, or a measurement from an unscaled drawing or photo; the reasoning is in the value's `source` text |

Some `source` texts name a research note (`kvant1.md`, `v2_kvant1_shape.md`, `fire_scene.md`,
`tgk.md`, `v2_tgk_scaled.md`, `connected_volumes.md`, `v2_soyuz_core.md`,
`v2_ventilation_layout.md`). Those were working notes; the sections below carry what they found.

No drawings of the Kvant-1 interior or of the TGK unit are public. Overall size and volume are
NASA numbers; the section split, panel depth and candle size are fitted estimates.

## The fire (Feb 1997)

- NASA History, *25 Years Ago: Fire Aboard Space Station Mir*:
  https://www.nasa.gov/history/25-years-ago-fire-aboard-space-station-mir/
  Six crew aboard; the candle sat at the lower left of Kvant-1; flame about 3 ft; it blocked the
  route to the Soyuz docked at Kvant-1's aft end; panels charred; smoke cleared over hours.
- NASA ASK Magazine, *International Life Support* (the 1999 NASA-Russia investigation, molten
  metal on the opposite bulkhead, candle "about the size of a fat spray can"):
  https://appel.nasa.gov/wp-content/uploads/2013/04/602090main_44s_international_life_support.pdf
- NASA Shuttle-Mir, Mir-23 summaries and crew interviews:
  https://www.nasa.gov/history/SP-4225/documentation/mir-summaries/mir23/interviews.htm ,
  https://www.nasa.gov/history/SP-4225/documentation/mir-summaries/mir23/wr.htm
- Burn-through of the thin stainless-steel candle wall: NTRS 20170002051,
  https://ntrs.nasa.gov/api/citations/20170002051/downloads/20170002051.pdf
- Duration is disputed: about 90 s in the early Russian account, about 14 min in Linenger's
  (e.g. https://www.sciencefocus.com/space/fire-in-space-jerry-linenger). Both are scenarios.
- Cabin reading closest in time (10 Apr 1997, not the fire day):
  https://nasawatch.com/russia/mir-status-report-11-april-1997/

## Kvant-1 module

- NASA RP-1357, *Mir Hardware Heritage* (Portree 1995), p.162: 5.8 m long, 4.15 m diameter,
  40 m³ sealed. https://ntrs.nasa.gov/citations/19950016829
- NASA SP-4225 labelled Kvant cutaway (hull profile: neck, cone, lab compartment, transfer chamber,
  airlock), measured at 5.9 mm/px against the 5.8 m length, ±4 %:
  https://www.nasa.gov/wp-content/uploads/static/history/SP-4225/imagery/diagrams/mir/kvant.pdf
- TsPK (cosmonaut training centre) Mir description, translated: lab compartment forward,
  transfer chamber aft, six gyrodynes on the ceiling: https://suzymchale.com/articles/tspkmir.html
- Overview pages: https://en.wikipedia.org/wiki/Kvant-1 ,
  https://rdataspace.github.io/station_mir/mir-tech-kvant-1.html , https://russianspaceweb.com/mir_kvant.html
- Hatches: SSVP docking system, 800 mm transfer tunnel: https://en.wikipedia.org/wiki/SSVP_docking_system

## Mir core module (aft end) and Soyuz TM

- Core module: https://en.wikipedia.org/wiki/Mir_Core_Module ,
  https://www.russianspaceweb.com/mir_core.html , https://space.jpl.nasa.gov/msl/QuickLooks/mircoreQL.html
  (working compartment 4.15 x 7.7 m; aft transfer chamber PrK 2.0 x 2.34 m, 7 m³ per TsPK)
- Soyuz TM orbital module (two spheroid caps and a 0.3 m belt, 2.2 m diameter):
  https://www.russianspaceweb.com/soyuz_bo.html , https://www.russianspaceweb.com/soyuztm.html ,
  https://en.wikipedia.org/wiki/Soyuz_(spacecraft)
- Soyuz TM-24 was at Kvant-1's aft port from 7 Feb 1997: https://orbitalfocus.uk/Diaries/StationsMir/1997.php

## TGK / Vika oxygen candle

- https://en.wikipedia.org/wiki/Vika_oxygen_generator : 600 L O₂ per cartridge, 5-20 min,
  450-500 °C, about 1 L of lithium perchlorate.
- NASA Lessons Learned 1143: https://llis.nasa.gov/lesson/1143
- Unit and cartridge size: scaled from NASA photos (ISS020-E-031133, and the ASK article images)
  against keyboards, heads and hands in frame. ±25-30 %. Result: unit about 190 x 190 mm, 400 mm
  along the cartridge axis; cartridge about 160 mm diameter x 240 mm.

## Ventilation and interior layout

- No Mir-specific fan positions or flow rates were found. The model uses the ISS Russian
  segment, which inherited Mir's design: fans push air through a duct laid through the open
  hatch; about 480 m³/h per fan; 0.1-0.4 m/s cabin air.
  https://suzymchale.com/articles/issrslss.html , https://suzymchale.com/articles/tspkissrs.html
- Usable work-space width in Mir-era modules (1.5-2.5 m): https://esa.int/esapub/bulletin/bullet88/reite88.htm
- Elektron and Vozdukh in Kvant-1: https://www.pbs.org/wgbh/nova/mir/kvant1.html

## Solver

- NIST Fire Dynamics Simulator 6.11.1: https://github.com/firemodels/fds/releases/tag/FDS-6.11.1 ,
  manuals at https://pages.nist.gov/fds-smv/

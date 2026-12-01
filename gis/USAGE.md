# Reading the SMRA coverage map

**File:** `data/smra_coverage.qgz` — open it by double-clicking, or from QGIS: *Project → Open
Project*. Nothing else needs to be installed or started. You can also just look at the printed
PNGs in `gis/proof/`.

## What is on the map

| What you see | What it is |
|---|---|
| Street / terrain background | Map tiles. Two layers: `98 - Open Street Map` (streets) and `99 - USGS Topo` (terrain). |
| Heavy dark outline around the 8 counties | The area we cover: Adams, Cumberland, Dauphin, Franklin, Juniata, Lancaster, Perry, York. |
| Thin grey lines inside, with a name in each | Every municipality (township, borough, city) — 308 of them. |
| Colour inside a municipality | How many licensed radio operators live there. |
| **Pale grey with diagonal hatching** | **Zero operators.** This is a finding, not missing data. The map never uses plain white for zero, so hatching always means "nobody registered here". |
| Dark red dots (`Operators` layer) | Where an individual operator lives. Tick the layer off to get a plain municipal map. |

## The red dots

Each dot is one operator whose home location we could place. **A bigger, paler dot means a less
exact position**, not a more important person:

| Dot | What it means |
|---|---|
| Small, solid | Street-level position (225 of 250) |
| Medium, slightly see-through | Placed at the ZIP-code centre (22) — the dot is in the right village, not the right street |
| Large, faint | Rough position (3) — treat the county as the useful part |

The name beside a dot is **call sign - first name** (`KG3SKY - Kim`). Click any dot with
*Identify Features* to get the same text plus county and precision.

Names are switched off automatically when they would pile up on each other, so at county-wide zoom
you will see fewer names than dots. **The dot is always drawn; a missing name never means a missing
operator.** At 1:100 000 most names in view are printed (measured: 95 of 107); by 1:25 000 **all** of
them are (`gis/proof/real_6_operators_southmiddleton_1to25k.png`: 10 dots, 10 names).

## What the municipality names mean

The municipality names are the **PennDOT / PASDA names** — the ones used by the Commonwealth and by
municipal emergency contacts — printed inside the census boundaries. Names ending in **Boro** or
**City** are small municipalities — a boro can be a square kilometre. Where a borough and the
township around it share a name, the suffix is what tells them apart (`Halifax Boro` inside `Halifax`);
the same name also appears in different counties (three `Conewago` — Adams, Dauphin, York; four `Penn`;
three `Jackson`), so read the county name with it. Every name is unique inside its own county.
A name is printed inside its own boundary, but in crowded places a short name may land partly on
the colour of its neighbour. Trust the boundary line, not the position of the text.

## Choosing how to shade the map

In the **Layers** panel (left side) open the folder **`60 - Townships`**, then the sub-folder
**`60 - Townships | cuts (tick one)`**. There is **one colour scheme** and **nine ways to look at
it**. Click the empty box beside one entry:

- **`cut B  all eight counties`** — the whole region in one picture. Start here.
- **`cut B  Adams`**, **`… Cumberland`**, **`… Dauphin`**, **`… Franklin`**, **`… Juniata`**,
  **`… Lancaster`**, **`… Perry`**, **`… York`** — the same map filtered to one county, so its
  municipalities fill the paper instead of sharing it with 270 others.

The colour bands are identical in all nine: **hatched grey = nobody**, then **1, 2, 3-5, 6-10,
11-20, 21+** operators, light to dark. A county view is a window, not a different scale —
**medium blue is 6 operators whether you are looking at Cumberland or at Juniata**. Seven of the
eight counties have at most five different non-zero values in them (Juniata has one staffed
municipality out of seventeen, Lancaster two out of sixty), so re-deriving the bands per county
would put the same colour on 2 operators in one county and 9 in another. That is the trap this
design avoids; do not "improve" it by re-classifying per county.

The nine are wired as an **either/or set**: switching one on switches the others off, so the canvas
can never carry two shadings at once. Untick all nine and you get clean outlines and names only —
the best version for a boundary or address-lookup map.

**The shading is deliberately see-through.** Coloured municipalities are painted at 40 % opacity,
so street names and the terrain underneath read through the fill — that is how you read an address
off this map. Two consequences worth knowing: a busy basemap makes the palest classes harder to
see (untick the tile layers if it gets noisy), and the hatched **zero** class is *not*
see-through. That one is solid on purpose: "no operators" must look the same with a road map under
it as without, and it was measured that way (84 % of the pixels inside a zero township are the same
grey with the street tiles underneath as on blank paper).

**County borders are dark grey dashes**, not a colour. The only loud colour on this map is the red
of an operator dot, and nothing competes with it.

The number of operators comes from a table (`data/mcd_operator_counts.csv`) attached to each
municipality by its census code. Each cut keeps its own key (legend) at the bottom of the Layers
panel and in a print layout, so what a colour means is always on screen with it.

**If the whole map is grey hatching, check which table is in the file.** An early placeholder table
was all zeros and carried a `STUB` marker. The real table landed on 2026-11-26, and it says something
important in its own right: **227 of the 308 municipalities genuinely have no registered operator**
(73.7 %), 38 have exactly one, and the largest single municipality has 19. Rebuild the project
(`python3 gis/wp5_build.py`) after any refresh of `data/mcd_operator_counts.csv` and the colours and
quartile breaks update by themselves.

## Internet needed / not needed

1. **`98 - Open Street Map`** — street tiles, downloaded live. Needs internet.
2. **`99 - USGS Topo`** — terrain tiles, downloaded live. Needs internet.
3. **Fresh operator numbers** — the count table is compiled by the project team from online
   sources and handed over as a file; the map file itself never goes online to fetch anything.

Everything else — county boundary, municipality outlines, all labels, all four shadings — lives
inside the `.qgz` and its two data files and **works with the network unplugged**. If you are
taking this to a call site with no connectivity, untick both tile layers *before* you leave the
network; the coverage map itself keeps working and won't show grey boxes.

## If something looks wrong

| Symptom | Cause |
|---|---|
| Whole area is grey hatching | Placeholder (all-zero) operator table, or genuinely zero operators everywhere. |
| No colour at all, only outlines | No shading is ticked. Tick one in `60 - Townships | cuts (tick one)`. |
| Counties outside the one I picked look unshaded | Normal. A county view draws only its own municipalities; the neighbours are out of view, not out of service. Tick `cut B  all eight counties` to see them. |
| Colours look washed out and the streets show through | Normal, and deliberate — 40 % fills. Untick `98 - Open Street Map` / `99 - USGS Topo` for a stronger print. |
| Two shadings on the map at once | Should be impossible: the nine views are one either/or set. Untick everything in `60 - Townships | cuts (tick one)` and tick a single entry. |
| Grey/blank rectangles instead of streets | Tiles: no internet. Untick the two tile layers, or wait for tiles to reload. |
| A municipality has no name | Report it — names are switched on for all 308, so a missing name is a bug, not a setting. |
| Names piled on top of each other | You are zoomed out. All 308 names are drawn at every zoom on purpose; at 1:100 000 or closer they separate cleanly (verified in `gis/proof/real_4_townships_100k_york.png`). |
| A municipality is a different colour than its count suggests | The colour comes from the count table, the dots from the operator list; refresh rebuilds both. See "More dots than shade" above. |
| A dot has no name next to it | Normal at county-wide zoom: names are dropped when they would collide, dots never are. Zoom in. |
| More dots than the colour implies in one county | The dots are individual people (250); the shading counts from `mcd_operator_counts.csv`. If those ever disagree, the counts file is the one the map colour follows — report it. |
| Two places with the same name | They are different municipalities in different counties, or a borough inside its township (`Mount Joy Boro` in Adams is not `Mount Joy` in Lancaster). |

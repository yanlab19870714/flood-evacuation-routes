# User guide

[Install and start the tool](../README.md) first, then open http://127.0.0.1:8000.

- [Steps](#steps)
- [The screen](#the-screen)
- [On a phone](#on-a-phone)
- [What the colors mean](#what-the-colors-mean)
- [How results are worked out](#how-results-are-worked-out)
- [Limits](#limits)
- [Settings we chose](#settings-we-chose)

## Steps

### Choose a study area

1. Under **Folder**, pick the flood map, for example `Fluvial/1in100`.
2. Search for a county or city at the top and choose a result. Or choose **Draw box** and drag on the map.
3. The roads load by themselves. The first load of an area downloads its roads from the internet. Monroe County took
   about 13 seconds, or 21 seconds with a 10 km margin.

Searching for a county by name works best. Its roads are saved on your computer, so the same search with the
same margin loads from the saved copy next time. A hand-drawn box is almost never exactly the same twice, so it downloads again.

### Find a route

1. On the right, type an address or place for **Start** and press Enter, then choose a match. Or choose **Map** and
   click the spot.
2. Do the same for **Destination**.
3. To go somewhere first, such as picking up children at school, choose **Add stop**. Stops are visited in the
   order listed.
4. Choose a route in the list to highlight it. **Streets on this route** lists its roads.
5. Drag any marker to try another spot. The routes update.

For a house address, include the city and state: `401 N Morton St, Bloomington, IN`.

### Try other flood conditions

Change **Impassable at** in the top bar, or use the 3, 6 and 12 inch buttons. The map and routes update.

## The screen

**Top bar**

| Control | Purpose |
|---|---|
| Search | Finds the study area. It does not set the start or destination. |
| Impassable at | Water depth, in inches, at which a road counts as closed. |

**Left panel**

| Control | Purpose |
|---|---|
| Folder | Which flood map to use. Changing it reloads the area with the new map. |
| Draw box | Draw the study area by hand. |
| Reload | Load the area again, for example after changing the margin. |
| Extra margin | Distance added around the study area, so roads just outside it can be used. |
| Layers | Show or hide each part of the map. |

**Right panel**

| Control | Purpose |
|---|---|
| Start, stops, Destination | Type an address, or choose **Map** to click a spot. |
| Add stop, Clear | Add a stop on the way, or remove all points. |
| Options | Treat bridges as flooded, set the safe distance from water, set how many routes to show. |
| Results | Destination safety, then routes with time and distance. |
| At 3 inches | How many roads are cut and how many pockets are cut off at the current depth. |

The small arrows at the inner edge of each panel hide or show it. The button at the lower right of the map
changes the background map.

## On a phone

On a small screen the same page switches to a phone layout. The map fills the screen, and the panels open from the
bottom through three tabs:

| Tab | What it holds |
|---|---|
| Route | Start, stops, destination, options and results. Swipe sideways to compare routes. |
| Layers | The impassable depth, and the parts of the map to show. |
| Area | The flood map, the study area and its margin. |

- Drag the handle at the top of the panel to resize it. Tap the open tab to hide the panel.
- The round target button next to Start uses your current location. It appears only where the browser allows it:
  on a secure (https) address, or on the computer running the tool.

For now the tool can be opened only on the computer that runs it. To preview the phone layout there in Chrome, press
Cmd+Option+I and then Cmd+Shift+M (Mac), or F12 and then Ctrl+Shift+M (Windows).

## What the colors mean

| On the map | Meaning |
|---|---|
| Blue area | Flood water. Darker is deeper. The palest blue is shallower than your limit. |
| Gray-blue area | Permanent water, such as a lake. |
| Thin gray road | Dry, connected, and away from water. |
| Yellow road | Dry and connected, but close to water (within 150 m unless changed). |
| Red road | Dry, but cut off. Every way out is flooded. |
| Blue road | Flooded section. |
| Purple road | Bridge over water deeper than your limit. Treated as open unless you change it. |
| Pale purple road | Unknown. It is not connected to the main roads here, usually because it leaves the loaded area. A larger margin often settles it. |
| Black line | The selected evacuation route. Other routes are light gray. |
| Dashed red line | No dry route exists. This is the way through with the shallowest water. **Do not drive it.** |

The message above the routes rates the destination:

| Rating | Meaning |
|---|---|
| Green | Connected to the main roads, and at least the safe distance from flood water. |
| Yellow | Connected, but closer to flood water than that. People may have to move again. |
| Gray | Dry, but its roads are not connected to the main roads on this map. |
| Red | Cut off by the flood. The tool will not route there. |

## How results are worked out

1. **Flooded roads.** Water depth is read every 10 m along each road. Any section at or above your limit is removed.
2. **Cut-off roads.** A road is red only if it was connected before the flood, is not connected now, and does not
   reach the edge of the loaded area.
3. **Points.** Each point moves to the nearest dry road, up to 5 km away. The tool tells you when the nearest road
   is flooded or the point is far from a road.
4. **Fastest route.** The first route is the fastest one on the remaining roads, using speed limits and one-way rules.
   Where OpenStreetMap has no speed limit, a typical one for that kind of road is used.
5. **Other routes.** The tool makes the roads already used more costly and searches again. It keeps a route only if it
   shares no more than 70% of its length with each route already kept, and takes no more than 1.5 times as long as the fastest.
   These are reasonable alternatives, not strictly the second and third fastest.

## Limits

**What the tool does not account for**

- **Traffic.** Times assume an empty road, so a real evacuation will take longer.
- **Timing.** The flood map is one picture of the flood at its deepest. It does not show when water arrives or leaves.
- **Current.** Only depth is considered. Fast shallow water can also be dangerous.
- **Other hazards**, such as washed-out roads, debris, closures, or bridges closed for safety.

**Where the data can mislead**

- **Small culverts.** The flood map has pixels of about 30 m and shows the water under a road. Bridges marked in
  OpenStreetMap stay open, but small culverts are rarely marked, so the road above looks flooded. In Monroe
  County at 3 inches, 85 of the 220 cut road segments have 30 m or less under water. Some of these may be passable.
- **Bridges.** They count as open whatever the water depth, but a flooded approach still closes the route.
- **Minor roads.** Parking lots, private drives and service roads are left out.
- **Depth unit.** Depths are read as millimeters, with 9999 as permanent water. The unit comes from project notes, not
  from the files, so please confirm it.
- **Fluvial and pluvial maps are separate.** The tool uses one at a time and does not combine them. The `_FD`
  files appear to be river flooding with flood defenses in place, and the `_P` files rainfall flooding. We inferred this from
  the file names.

**Privacy.** Searches are sent to OpenStreetMap, and addresses that start with a house number also go to the US
Census Bureau. The road and map servers see which area you view. Do not enter the addresses of real residents without
checking that this is acceptable.

## Settings we chose

These values are judgment calls, not standards.

| Setting | Value | Can you change it on the page? | Why |
|---|---|---|---|
| Largest study area | 6,000 km², margin included | No | Larger areas download slowly and make the browser sluggish. The number is an estimate; the largest area we have loaded is about 3,100 km². Monroe County with the default margin is about 1,800 km². |
| Extra margin | 3 km | Yes, 0 to 30 km | Lets routes use roads just outside the area. |
| Smallest searched area | 10 km across | No | A search for one building is widened so there are roads to use. |
| Impassable depth | 3 inches | Yes, 0.5 to 120 inches | The project's starting value, on the cautious side. |
| Safe distance from water | 150 m | Yes, 0 to 5,000 m | Separates green from yellow destinations. |
| Bridges | Open | Yes | The flood map shows water under the bridge, not on it. |
| Routes shown | 3 | Yes, 1 to 5 | Fewer appear when there are no clearly different ones. |
| Points per trip | 8, including start and destination | No | Keeps the search quick. |
| Longest distance to a road | 5 km | No | Farther points are refused. |
| Shared road between routes | 70% at most | No | Avoids near-copies of the same route. |
| Extra time for other routes | 1.5 times the fastest | No | Leaves out unreasonable detours. |
| Search region | United States | No | Matches the flood data. |

Saved roads do not update themselves. To get the latest roads, stop the tool, delete the `.cache` folder in the project folder, and start
it again.

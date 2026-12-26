# Flood Evacuation Routes

A map tool for planning evacuation by road during a flood. It overlays a flood depth map on the
OpenStreetMap road network, removes the road sections that are too deep to drive, and finds the fastest
dry routes between places. It also shows which roads are cut off with no way out.

It runs on your own computer and you use it in a web browser. The page has a desktop layout and a phone layout.

**This is a planning aid, not live guidance.** Please read [the limits](docs/USER_GUIDE.md#limits) before using results.

## 1. Install (once)

You need an internet connection, and about 1 GB of free disk space besides the flood data.

1. Install **uv**, which sets up Python and everything else the tool needs.
   - Mac or Linux, in Terminal: `curl -LsSf https://astral.sh/uv/install.sh | sh`
   - Windows, in PowerShell: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
2. Close that window and open a new one.
3. Get this project: on its GitHub page choose **Code > Download ZIP** and unzip it, or use `git clone`.

The tool was built and tested on a Mac. It should also run on Windows and Linux, but that has not been tested.

## 2. Add the flood data

The flood data is **not** included here. Copy your Fathom folders into the project's `data` folder and keep
their structure:

```
data/
  Fluvial/
    1in100/
      n39w84_FD.tif
      ...
      Outside/
        n39w87_FD.tif
        ...
  Pluvial/
    1in100/
      n39w87_P.tif
      ...
```

- **Keep `Outside`.** The main fluvial folder covers only the Great Lakes region. `Outside` holds the rest of the
  country, including all of Indiana south of 39°N. The tool reads both together.
- To add another scenario, such as 1in1000, add another folder. It then appears in the tool's Folder list.
- Only the `.tif` files are needed. The `.ovr` and `.aux.xml` files are ignored.
- To keep the data somewhere else, see [Settings](#settings).

## 3. Start it

Open Terminal (or PowerShell), go to the project folder, and run:

```
uv run python -m floodroute
```

The first start takes a few minutes while it downloads what it needs. When you see
`Uvicorn running on http://127.0.0.1:8000`, open this address in your browser:

**http://127.0.0.1:8000**

Keep the Terminal window open while you use the tool. Press Ctrl+C in it to stop.

The address works only on the computer running the tool. Nobody else on the network can open it.

## 4. Try it

1. Type `Monroe County, Indiana` in the box at the top, press Enter, and choose the result. The roads load by
   themselves, usually in under half a minute the first time.
2. On the right, type a start address and press Enter, then choose a match. Do the same for the destination.
3. Compare the routes listed on the right.

The [user guide](docs/USER_GUIDE.md) explains every control, how results are worked out, and the limits.

## 5. See the phone layout

On a small screen the page switches to a phone layout by itself: a full-screen map, with panels that open from the
bottom. A real phone cannot open the tool yet, because it runs only on your own computer. You can preview the phone
layout there in Chrome:

1. Open http://127.0.0.1:8000.
2. Press Cmd+Option+I (Mac) or F12 (Windows) to open the developer tools.
3. Press Cmd+Shift+M (Mac) or Ctrl+Shift+M (Windows) to turn on the phone view.
4. Choose a phone, such as an iPhone, from the list above the page, then refresh the page.

Repeat step 3 to go back to the desktop layout. The [user guide](docs/USER_GUIDE.md#on-a-phone) explains the phone controls.

## If something goes wrong

| What you see | What to do |
|---|---|
| "No .tif files found in ..." | Put the flood folders in the location shown, then refresh the page. |
| "The OpenStreetMap road servers are not answering" | They are public and sometimes busy. Wait a minute and choose **Reload**. |
| "That area is ... km² with its margin" | Choose a smaller area, or lower **Extra margin**. |
| `uv` is not recognized | Open a new Terminal window. If that fails, repeat step 1. |
| "address already in use" | The tool is already running in another window, or another program uses port 8000. See Settings. |
| The page looks out of date after an update | Reload it with Cmd+Shift+R (Mac) or Ctrl+F5 (Windows). |

## Settings

Set these before starting, if you need them.

| Name | Meaning | Default |
|---|---|---|
| `FLOODROUTE_DATA` | Folder that holds the flood data | `data` in this project |
| `PORT` | Number at the end of the address | `8000` |

Mac or Linux: `FLOODROUTE_DATA="/path/to/flood data" uv run python -m floodroute`

Windows PowerShell: `$env:FLOODROUTE_DATA="D:\flood data"; uv run python -m floodroute`

## For developers

`floodroute/` holds the Python code: `flood.py` reads rasters, `network.py` downloads roads, `routing.py` finds
routes, `geocode.py` looks up addresses, `server.py` is the web API. The page is in `static/`.
Run the tests with `uv run pytest`.

If `data` has no folders in it and a `Fluvial` or `Pluvial` folder sits next to the project folder, that location
is used instead.

Map and road data © OpenStreetMap contributors, available under the Open Database License. The map display uses Leaflet.

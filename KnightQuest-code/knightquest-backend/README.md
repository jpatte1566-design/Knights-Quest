# KnightQuest (beta)

The indoor navigation app for MGA's Macon campus: a FastAPI server plus a simple
web app. The server stores the campus map, works out where a student is from the
Knights Tags their phone can hear, plans routes between rooms (including between
floors), keeps each student's class schedule, and gives admins a view of tag health and
user feedback plus a map editor for drawing buildings. The website has a home page,
turn-by-turn navigation, a class schedule, help with a first-time tour, and the admin
pages. It's plain HTML, CSS and JavaScript served by the same server, so there's no
build step.

Built with **Python 3.13 + FastAPI + SQLite**. This is a class-project beta: the login
is a mock and the map is a made-up two-floor building called *Sample Hall*.

**Live demo with an iPhone and a Raspberry Pi:** see [DEMO.md](DEMO.md). The Pi becomes a
smart room sign whose QR code changes every minute; scanning it with the phone locates you.

## Run it

First time only:

```bash
cd D:\Claude\knightquest-backend
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

Every time:

```bash
cd D:\Claude\knightquest-backend
.venv\Scripts\python -m uvicorn app.main:app --reload
```

Then open **http://127.0.0.1:8000** for the web app, or **http://127.0.0.1:8000/docs**
for the interactive API docs. The database (`knightquest.db`) is created and filled with
the sample building on first start. To start over: `.venv\Scripts\python -m app.seed --reset`.

Every command in this README runs from the `knightquest-backend` folder, so start each new
terminal with that `cd`. From any other folder, PowerShell can't find `.venv` and says
*The module '.venv' could not be loaded*.

## Share it online

The commands above only let this laptop open the site. To give anyone a link, even people
on another Wi-Fi network or on cellular data:

```bash
cd D:\Claude\knightquest-backend
.venv\Scripts\python tools\demo_server.py --online
```

It asks you to choose an admin password, then prints a public link like
`https://three-random-words.trycloudflare.com` to send around. Things to know:

- **It's only up while this runs.** The computer has to stay on and online (it won't go to
  sleep while this runs), and Ctrl+C takes the site offline. The link is different every time
  you start it, and can take up to a minute to start working.
- **The Pi works through it too.** It also prints the Pi command for the public link, so a Pi
  on another network (like your phone's hotspot in class) can be the sign. See DEMO.md, *If
  KnightQuest stays on your PC at home*.
- **Only admin1 needs the password**, so visitors can't change the map, switch off tags or
  read feedback. Everyone else logs in with the demo accounts as before, so visitors share
  student1's schedule.
- **Fresh keys every time.** Login tokens and the access point key are random instead of the
  defaults written in the code. The Pi command it prints includes `--key`; give
  `tools\simulate_access_points.py` the same `--key`.
- **How it works:** a free Cloudflare quick tunnel (`tools\cloudflared\cloudflared.exe`, no
  account needed) passes visitors' requests through Cloudflare to your laptop. People on your
  Wi-Fi can still use the local address it prints, as in the phone + Pi demo.

## How to test it

### 1. Automated tests (about one second)

```bash
.venv\Scripts\python -m pytest -q
```

54 tests cover every endpoint: login (including the admin password for shared links),
search, routing between floors, accessible routes, locating from tags and from room signs,
rejecting fake, replayed or photographed codes, the class schedule (including that nobody
else can see yours), the admin dashboard, feedback, the map editor (drawing a building and
routing through it, walkways that stretch when places move, linking floors, the map check,
and refusing bad edits), the Raspberry Pi sign program, the demo server's online mode, and
that the web app is served with its security headers.
They use a throwaway database, so they never touch `knightquest.db`.

### 2. Click through the web app

With the server running, open http://127.0.0.1:8000 and try:

1. **Log in** from the home page with a demo account: `student1`, `faculty1` or `admin1`
   (no password). The first time, a short tour explains the app; replay it from *Help*.
2. **Search**: type `101` in *From* and `205` in *To*. You get the fastest route (stairs)
   and an alternate (elevator). You can also click any room on the map to make it the destination.
3. **Follow the directions**: press *Start*, then *Next step*. The current step lights up
   in gold, and the map switches to Floor 2 after the stairs.
4. **Accessible route**: tick *Accessible route (no stairs)*. Only the elevator route is left.
5. **Locate me**: click *Locate me*, then click anywhere in the hallway. Browsers can't scan
   for Bluetooth, so the server simulates what a phone standing there would hear, and the
   app locates you from those signals exactly like the phone app would. The blue dot is
   where it placed you; the small × is where you actually clicked.
6. **Schedule**: `student1` comes with four sample classes. Their next class shows at the
   top of *Navigate*; tap *Directions* to route there. In *Schedule*, add, edit or delete
   a class. Try saving an empty or backwards class: each part says what's wrong.
7. **Help and feedback**: *Help* has how-to steps, common questions and the feedback form.
   *Something wrong with these directions?* under the steps opens it with the route filled in.
8. **Admin** (log in as `admin1`): first fill the dashboard with demo data by running,
   in a second terminal,
   ```bash
   cd D:\Claude\knightquest-backend
   .venv\Scripts\python tools\simulate_access_points.py
   ```
   This plays the part of the Wi-Fi access points: most tags report in, one has a low
   battery, and two never report so they show up as alerts. Add `--loop` to keep it reporting.
   The Admin tab refreshes every 15 seconds. Try *Disable* on a tag, then *Locate me* near
   it: the server stops trusting that tag.
9. **Map editor** (Admin, then *Map editor*): click a room to see and change it, or drag it
   and watch its walkways stretch. *Room* adds a room where you click, joined to the
   nearest hallway point and with its own Knights Tag. *Hallway* draws a hallway point by
   point, and *Join* adds a walkway between two places. The *Map check* in the side panel
   flags problems as you go: try removing a room's only walkway, or the elevator's link to
   Floor 2, and see what it says. *New building* and *Add floor* are for entering a real
   building. Changes are saved straight away and used for the next route. Leave the editor
   and *Navigate* uses the new map.

### 3. Try the API directly

In http://127.0.0.1:8000/docs: `POST /auth/login` with `{"username": "admin1"}`, copy the
`access_token`, click **Authorize** and paste it. Every endpoint can then be run from the page.

## How it maps to the presentation

| Data-flow diagram (slide 14) | Endpoint | Web app |
|---|---|---|
| 1.0 Verify credentials | `POST /auth/login`, `GET /auth/me` | Login screen |
| 2.0 Access the correct server | `GET /institutions` | Picks the campus on login |
| 3.0 / 4.0 Load and display the campus map | `GET /campuses/{id}/map` | Floor plan |
| 5.0 Find room | `GET /search?q=` | *From* / *To* boxes |
| 6.0 Request location | `POST /locate`, `POST /locate/sign` | *Locate me*, scanning a room sign |
| 7.0 Quickest route and alternates | `POST /routes` | Route options + directions |
| 9.0 Begin route | (in the app) | *Start* / *Next step* |
| Feedback area (slide 24) | `POST /feedback`, `GET /admin/feedback` | *Help* page, admin inbox |
| Processing times and pop-up warnings (slide 24) | (in the app) | Loading bar, button spinners, pop-up messages |
| Calendar (slide 26) | `GET/POST/PUT/DELETE /me/schedule` | *Schedule* page, next-class card |
| Online tutorials (slide 26) | (in the app) | First-time tour, *Help* page |
| Monitoring dashboard (slide 42) | `GET /admin/tags`, `POST /telemetry` | Admin tab |
| Each building mapped on site (slide 4) | `/admin/campuses/{id}/map`, `/admin/buildings`, `/admin/floors`, `/admin/nodes`, `/admin/edges` | Admin, *Map editor* |

## Key design decisions

**The building is a graph.** Every place a person can stand (room door, hallway
intersection, stairs, elevator, entrance) is a *node*; every walkable link is an *edge*
with a length in meters. Stairs and elevators are edges between floors. Edges for
stairs are marked not accessible, so `accessible_only: true` routes use the elevator.

**Routing is A\*** (the algorithm slide 7 mentions). Alternates are found by making
the best route's hallways "more expensive" and searching again; anything more than
60% longer than the best route is dropped. Steps are turned into plain English
("Walk 20 m, then turn right", "Take the stairs up to Floor 2"), and each step says
which part of the route it covers so the app can highlight it.

**The phone finds the tags, not the other way round.** The tags are fixed behind the
room signs, so the phone listens for them and sends what it hears to `/locate`. The
server averages the strongest few on the same floor, weighted by signal strength.
The tag → Wi-Fi access point → server path from slide 40 is still used, but for
*health monitoring* (`/telemetry`): last seen, battery, which access point heard it.

**Tags can't be faked or replayed.** Each tag broadcasts an ID that changes every
5 minutes, computed from a secret only the server knows (`app/tag_crypto.py`).
Unknown or old IDs are rejected, and an admin can disable a tag suspected of
tampering. This addresses the fake-location attack on slide 8.

**Map edits keep routes exact.** Walkway lengths are always worked out from where
their ends are on the map, never typed in, so A* stays exact. Stairs and elevators count
as 15 m and 25 m of walking per floor on top of that. After every change the server runs
a map check (`app/map_check.py`): a room that can't be reached from an entrance, a room
only reachable by stairs (so accessible routes can't get there), a building with no
entrance, a room number used twice, or a room without a Knights Tag. A room that's in
someone's class schedule can't be deleted, so nobody's class silently disappears.

**Privacy.** `/locate` uses the readings once and stores nothing. The users table
holds only username, display name and role; there is no location history. A class
schedule is visible only to its owner: anyone else, admins included, gets "not found".

**Web app security (slide 11).** The page only loads its own files: the server sends a
strict Content-Security-Policy, so the browser refuses injected scripts or other sites
framing the app. All text from the server (room names, feedback) is inserted as plain
text, never as HTML.

## Dev mode

`KQ_DEV_MODE=1` (the default) adds helper endpoints under `/dev`: the simulated phone
scan behind *Locate me*, and the set-up that hands the Raspberry Pi sign its secret
(which needs the access-point key). They reveal what tags are broadcasting, which is
exactly what the rotating IDs protect, so **set `KQ_DEV_MODE=0` for anything real**.
With dev mode off, *Locate me* in the browser says the simulation is off. `--online` keeps
dev mode on so visitors can try *Locate me*, but swaps in a random access point key, so the
Pi set-up can't hand tag secrets to anyone else.

## Not done yet (beta limits)

- **Login is a mock.** Swap `POST /auth/login` for MGA's real single sign-on; the rest stays the same.
  Until then only admins have a password, and only when one is set (`--online` always sets one).
- **Sample map only.** Real buildings go in through the map editor by hand: there's no import
  from floor-plan files yet, and no undo (deleting asks first).
- **Locating in a browser is simulated.** The real phone app would scan for the tags over Bluetooth.
- **SQLite** is fine for a demo; use PostgreSQL for a real deployment (only `KQ_DATABASE_URL` changes).
- No rate limiting yet (a wrong admin password only waits a second), CORS allows any origin, and
  `KQ_SECRET_KEY` must be changed before anything is public (`--online` does that for you).
- The tour is text and icons rather than the short video slide 26 suggests.

## Project layout

```
app/
  main.py         app setup, security headers, serves the web app
  config.py       settings (override with KQ_* environment variables)
  models.py       database tables
  schemas.py      request/response shapes and input validation
  auth.py         tokens, roles
  routing.py      A*, alternates, turn-by-turn steps
  locator.py      position from tag signal strengths
  tag_crypto.py   rotating tag IDs
  map_check.py    finds problems with the map (rooms nobody can reach, stairs-only rooms)
  seed.py         sample building and sample classes
  routers/        endpoints, grouped by diagram step (schedule.py = classes,
                  map_editor.py = the admin map editor, dev.py = dev-mode helpers)
frontend/
  index.html      every page: home and login, navigate, schedule, help, admin, map editor, plus the dialogs
  styles.css      layout, light and dark themes, phone layout
  js/app.js       login, room search, locate, routes, directions, next-class card
  js/map.js       draws the floor plan, route and markers as SVG
  js/schedule.js  the class schedule: week view, add/edit form, working out the next class
  js/help.js      the first-time tour
  js/ui.js        loading bar, pop-up messages, busy buttons
  js/admin.js     tag dashboard and feedback inbox
  js/editor.js    the map editor: drawing, tools, details panel, map check
  js/api.js       every call to the server
  js/dom.js       small helpers (safe element building, icons, formatting)
pi/
  knightquest_sign.py         the Raspberry Pi smart room sign (see DEMO.md)
tools/
  demo_server.py              runs the server for the phone + Pi demo; --online adds a public link
  simulate_access_points.py   fake Wi-Fi access point reports for demos
  cloudflared/cloudflared.exe Cloudflare's tunnel program, used by --online
tests/            54 tests covering every endpoint group, the schedule, the map editor, the Pi sign, the demo server and the web app
```

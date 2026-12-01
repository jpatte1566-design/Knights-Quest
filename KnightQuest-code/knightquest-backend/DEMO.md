# KnightQuest demo: iPhone + Raspberry Pi

The Raspberry Pi plays a **Knights Tag**: the smart sign next to Room 101's door. Its
screen shows the room and a QR code. The code inside is the tag's rotating ID: it's
computed on the Pi from a secret that only the tag and the server know, and it changes
every minute. The Pi broadcasts the same code over Bluetooth and checks in with the
server so the admin dashboard can see it.

Your iPhone plays the **student's phone**. Scanning the sign with the Camera opens
KnightQuest, the server checks the code, and the app knows you're at Room 101. From
there it routes you anywhere. A photo of the sign stops working a couple of minutes
later, which is the anti-copying protection from slide 8, live.

## What you need

- The laptop with this project.
- Your iPhone.
- A Raspberry Pi 3, 4, 5, Zero W or Zero 2 W running **Raspberry Pi OS with desktop**,
  with a screen, keyboard and mouse.
- One Wi-Fi network for all three. School Wi-Fi often stops devices from talking to
  each other. If that happens, turn on the iPhone's **Personal Hotspot** and connect
  the laptop and the Pi to it. On the hotspot, two settings matter:
  - **Maximize Compatibility** (iPhone: Settings > Personal Hotspot): turn it on if you
    have it. A Pi 3 Model B, Zero W or Zero 2 W only sees 2.4 GHz Wi-Fi, and newer
    iPhones make a 5 GHz hotspot unless this is on.
  - **Private network** (laptop: Settings > Network & internet > Wi-Fi > the iPhone's
    network > Network profile type). Windows makes a new network Public, and on a
    Public network the firewall blocks the phone and the Pi.

## Set up (before the presentation, about 15 minutes the first time)

Do this, and a full run-through, at home on the network you'll present on (most likely
the iPhone's hotspot), so the addresses are the same on the day.

**1. Laptop: start the demo server.** If your normal server is running, stop it first
with Ctrl+C. Then:

```
cd D:\Claude\knightquest-backend
.venv\Scripts\python tools\demo_server.py
```

It prints the address for your phone (something like `http://192.168.1.23:8000`) and
the exact commands for the Pi. If Windows asks whether Python can use the network,
choose **Allow** (private networks).

*Optional: let the class follow along.* Add `--online` to that command and it also prints
a public link that works on any Wi-Fi or on cellular, so classmates can open KnightQuest on
their own phones. It asks you to choose an admin password first (you'll need it for admin1
in step 5), and the Pi command it prints gets an extra `--key`: copy it as printed. See
*Share it online* in the README.

**2. iPhone: log in once.** Open that address in Safari and tap **student1**. A short
tour pops up the first time; tap through it or Skip. You stay logged in, so scanning the
sign later goes straight to the map. Use Safari itself, not
"Add to Home Screen": QR codes open in Safari, and a home-screen app has its own login.
The login is saved for that address only. If the laptop's address changes (a different
network), log in again at the new address, and restart the sign on the Pi with it.

**3. Raspberry Pi: start the sign.** Open Terminal on the Pi's desktop and run the
three commands the laptop printed. They look like this:

```
sudo apt install -y python3-qrcode
curl -O http://192.168.1.23:8000/dev/pi/knightquest_sign.py
python3 knightquest_sign.py --server http://192.168.1.23:8000 --tag KT-SH-1-R101 --kiosk
```

The first one needs internet on the Pi, so do it at home. The screen turns into the
Room 101 sign. Check the bottom line: it should say **Server connected**, and ideally
**Bluetooth on, broadcasting as KQ-101**. If Bluetooth is off, the demo still works
(see Troubleshooting).

**4. Try it once.** Point the iPhone Camera at the QR code and tap the Safari banner.
KnightQuest should say **You're at Room 101: you scanned its sign.**

## If KnightQuest stays on your PC at home

Use this instead of the set-up above when the computer running KnightQuest can't come to
class. The PC serves everything through its public link, and the Pi and your iPhone reach it
over your iPhone's hotspot. It depends on the PC and your home internet staying up while
you're out, so record a run-through on your iPhone as a backup.

**Before you leave home:**

1. **Pause Windows updates** (Settings > Windows Update > Pause updates), so the PC doesn't
   restart while you're out.
2. **Start the server on the PC** with `.venv\Scripts\python tools\demo_server.py --online`
   and choose the admin password. It keeps the PC awake while it runs. Leave it running: if it
   stops, the link changes and the Pi has to be set up again.
3. **Connect the Pi to your iPhone's hotspot once**, so it joins it by itself in class (see
   *What you need* for the hotspot settings).
4. **Set up the Pi** with the two lines the PC printed under *For a Pi on any network*: the
   `curl -O https://...` line, then the `python3 knightquest_sign.py --server https://... --key ...`
   line. Check the bottom line says **Server connected**, then close the sign (Alt+F4) and shut
   the Pi down. It remembers the link and the key.
5. **Text yourself the public link**, so you can open it on any device in class.

**In class:**

1. Turn on your iPhone's **Personal Hotspot**, then start the Pi.
2. On the Pi, open Terminal and run `python3 knightquest_sign.py --kiosk`. The bottom line
   should say **Server connected**.
3. Open the public link on the iPhone, log in as **student1**, and run the demo below. The
   sign's QR code opens the public link, so classmates can scan it with their own phones too.
4. For the admin part, open the public link on any device and log in as **admin1** with your
   password.

## The demo (about 3 minutes)

1. **The tag.** Point at the Pi: "This is a Knights Tag, the sign by Room 101. The code
   in this QR code, and in its Bluetooth signal, comes from a secret only the tag and
   our server know, and it changes every minute." The bar along the bottom counts down
   to the next code.
2. **Find me.** Scan the sign with the iPhone Camera and tap the banner. KnightQuest
   opens with your dot at Room 101.
3. **Take me somewhere.** Type `205` in **To**. The fastest route uses the stairs. Tick
   **Accessible route** and it switches to the elevator. Tap **Start**, then
   **Next step**: after the stairs, the map switches to Floor 2 by itself.
4. **You can't fake it.** At least 3 minutes before this step, take a normal photo of
   the sign with the iPhone. Now open that photo in Photos, touch and hold the QR code,
   and open the link. KnightQuest refuses: "That sign code is about 4 minutes old...
   a photo or copy of a sign stops working."
5. **The admin side.** On the laptop, open the same address, log in as **admin1** (with
   your password, if you started with `--online`) and open **Admin**. Room 101's tag shows **Online**, checked in by `PI-<your Pi's name>`.
   - Unplug the Pi, or press Ctrl+C in its terminal. About 2 minutes later the tag
     turns **Offline**: the alert from slide 42.
   - Or press **Disable** on the tag and scan the live sign again. Now it's refused as
     switched off, which is what an admin would do if a tag looked tampered with.
6. **Optional: the Bluetooth signal.** Install the free **nRF Connect** app on the
   iPhone, start scanning and find **KQ-101**. Its manufacturer data ends with the same
   code shown at the bottom of the sign, and it changes every minute.
7. **Optional: the map editor.** Still logged in as admin1 on the laptop, open **Admin**,
   then **Map editor**, and click the **East elevator** on Floor 1. Under **Other floors**,
   press the × next to Floor 2. The map check lights up straight away: "Room 205 on Floor 2
   can only be reached using stairs", and the same for the other Floor 2 rooms and the
   elevator. On the iPhone, tick **Accessible route** (untick it first if it's already on):
   there's no route to 205 now. Back in the editor, pick **Floor 2: East elevator** under
   **Other floors** and press **Link**. The check says **All good** again, and ticking
   **Accessible route** off and on brings the elevator route back.

## Troubleshooting

| Problem | Fix |
|---|---|
| The iPhone can't open the address | All three devices must be on the same Wi-Fi. If school Wi-Fi blocks it, use the iPhone's Personal Hotspot. Check the laptop treats that Wi-Fi as a **Private** network (see What you need), and that the Windows firewall allowed Python (Windows Security > Firewall > Allow an app > Python, Private). |
| A new public link says it can't be found | Brand-new links take up to a minute to start working. Wait, then try again. |
| In class, the Pi can't reach the public link | The Pi needs internet: check it's on the hotspot and the iPhone has cellular data. If it still fails, the PC at home has probably stopped (power, restart or internet), and the link won't come back until it's started again. |
| The Pi doesn't see the iPhone's hotspot | Turn on **Maximize Compatibility** (see What you need), and stay on the iPhone's Personal Hotspot screen until the Pi has joined. |
| The Pi says it can't reach the server | Same causes as above. Check you typed the address the laptop printed. |
| The demo server prints the wrong address | It lists other addresses for the laptop on the next line. Try those, or run `ipconfig` and use the Wi-Fi adapter's IPv4 address. |
| Bluetooth: "sudo wants a password" | Run `sudo -v` in the Pi's terminal, type your password, then start the sign again. |
| Bluetooth: "couldn't start it" | The QR code works without it. The Bluetooth broadcast is best effort and hasn't been tested on a real Pi yet. |
| A fresh scan says the code is old | The sign takes its time from the server, so this shouldn't happen. Check the sign's bottom line says "Server connected", then scan again. |
| The sign isn't full screen, or you want to close it | Press Alt+F4, or Ctrl+C in the Pi's terminal. Start the sign from the Terminal on the Pi's own desktop: `--kiosk` may not open a window when started over SSH. |

## How it works

- **The code** is HMAC-SHA256(secret, minute number), first 8 bytes, written as 16 hex
  characters. The Pi (`pi/knightquest_sign.py`) and the server (`app/tag_crypto.py`) use
  the same formula, and a test checks they always agree.
- **Scanning** opens `http://LAPTOP:8000/app/#tag=CODE`. The web app sends the code to
  `POST /locate/sign`. The server works out which tag made it and how old it is. This
  minute, the previous minute and the next minute are accepted, so small clock
  differences don't matter. Older codes get the "photo" message.
- **The Pi gets its secret** once, at start-up, from `GET /dev/tags/<tag>/provision`.
  That needs the access-point key and only exists in dev mode. It stands in for
  programming each tag with its secret when it's installed.
- **The Pi takes its time from the server's replies.** A Pi has no clock battery, so
  without internet its own time can be far off, and the codes depend on the time.
- **Heartbeat:** the Pi checks in with `POST /telemetry` every 20 seconds.
- **What's simulated:** in the real app, the phone would hear the tag's Bluetooth signal
  itself. Web pages on an iPhone can't use Bluetooth, so the QR code carries the same
  code to the phone instead.
- **Timings:** `demo_server.py` uses 60-second codes and marks a tag offline after 90
  seconds without a check-in. Use `--window 120` for slower codes.

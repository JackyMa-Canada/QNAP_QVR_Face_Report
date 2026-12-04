# QNAP QVR Face Report

A visitor analytics dashboard for **QNAP QVR Face**. It runs on your QNAP NAS in Container Station, collects the face detections from QVR Face automatically, and shows them as easy-to-read charts and monthly reports. Open it in any browser; no extra software or licences are needed, and all data stays on your NAS.

**What you get**

- **Dashboard**: visits, unique visitors, male / female, average age, peak hour, age groups, visits by hour and by day, a weekday × hour heat map, and more
- **Filters**: date range, camera, registered vs unregistered visitors
- **Monthly reports**: created automatically every month and kept for 12 months
- **Management PDF**: a one-page summary for managers, plus a page of details
- **CSV export** for Excel
- **Automatic sync** from QVR Face every 10 minutes (or import CSV files instead)
- **English and Chinese**, works on phones too

**Screenshots** (demo data)

![Dashboard](docs/screenshots/dashboard.png)

Monthly management PDF:

<p>
  <img src="docs/screenshots/report-page1.png" width="49%" alt="Monthly report PDF, page 1">
  <img src="docs/screenshots/report-page2.png" width="49%" alt="Monthly report PDF, page 2">
</p>

---

## Requirements

- A QNAP NAS with **Container Station** (from App Center)
- **QVR Face Insight** installed, with at least one camera set up as a **live analytics task** (see below)
- Internet access on the NAS the first time the app starts

---

## Before you start: set up QVR Face

> **Important:** this app does not analyse video itself. It reads the face detections that **QVR Face** records.
> If no camera is set up as an analytics task in QVR Face, there is nothing to report and the dashboard stays empty.

How the data flows:

```
Camera  →  QVR Surveillance / QVR Pro (or RTSP)  →  QVR Face analytics task  →  QVR Face logs  →  this app  →  dashboard & PDF
```

### 1. Make the camera available

Use either of these:

- **Add the camera to your QNAP surveillance app** (QVR Surveillance, QVR Pro or QVR Elite), or
- **Have the camera's RTSP address ready**, e.g. `rtsp://192.168.1.50:554/stream1` with the camera's user name and password (see the camera's manual).

### 2. Create a live analytics task in QVR Face

1. Open **QVR Face** → **Live Analytics Tasks**.
2. Select **Add Video Stream** (or **Create Task** if you already have tasks).
3. Choose the source:
   - **From QNAP Surveillance App / From QVR Pro**: enter the surveillance app's IP address, port (usually `8080`), user name and password, then select the camera.
   - **From RTSP**: enter the RTSP URL, user name and password, and select **Test**.
4. Enter a **task name**. This name appears as the camera name in the reports, so use something clear like `Main_Entrance`.
5. **Turn on gender, age and emotion detection.** Without this, the reports have no gender or age figures.
6. Select **Finish**, and make sure the task is running.

QVR Face includes one free analytics task. Each additional camera needs a QVR Face licence from QNAP.

### 3. Check that detections are recorded

Walk in front of the camera, then open QVR Face → **Logs**. You should see new records with a time, the task name, gender and age.
**If the logs are empty, fix this in QVR Face first; the report app cannot show data that QVR Face has not recorded.**

### Registered people are optional

You do **not** need to add anyone to QVR Face. Unknown faces are still recorded (as "Unregistered face 1, 2, 3 ..."), with gender and age, so visitor counts, gender and age reports work without any profiles.
Add profiles in QVR Face only if you want to tell registered people (members, VIPs, staff) apart from other visitors.

### Camera placement makes a big difference

The reports can only be as good as what the camera sees:

- Point the camera at people **walking towards it**, e.g. at the entrance, so faces are seen from the front.
- Mount it at about **2–2.5 m**, tilted down only slightly.
- **Avoid backlight**, such as a glass door with bright sunlight behind people.
- Make sure faces are **large enough** in the picture; zoom in or move the camera closer if faces are small.

---

## Installation

### Step 1 – Install Container Station

1. Open **App Center** on the NAS, search for **Container Station** and install it.
2. Open Container Station once. When it asks where to store data, keep the default `/Container` and select **Start**.

This also creates a shared folder called **Container** in File Station.

### Step 2 – Create a NAS account for the app

The app uses this account to read data from QVR Face.

1. Go to **Control Panel → Privilege → Users → Create → Create a User**.
2. Username: `qvrreport`. Choose a strong password and write it down.
3. Under **User Groups**, tick **administrators** (QVR Face only allows administrators to use its API).
4. Keep the other settings as they are and select **Create**.

> Do **not** turn on 2-step verification for this account, or the app cannot sign in.

### Step 3 – Check that QVR Face can be reached

On a computer in the same network, open this address in a browser (use your NAS IP; `8080` is the usual NAS web port):

```
http://NAS-IP:8080/qvrfaceinsight/apis/ping
```

You should see `{"error_code":0,"error_message":""}`. If the page does not open, use the port you normally use to sign in to the NAS.

### Step 4 – Copy the app to the NAS

1. Download this project (**Code → Download ZIP**) and unzip it on your computer.
2. Open **File Station** → **Container** shared folder.
3. Create a folder named `qvr-face-report`, and inside it two folders: `app-src` and `data`.
4. Open `app-src` and upload:
   - the **`app`** folder (**Upload → Folder**)
   - the **`requirements.txt`** file (**Upload → File**)

It should look like this:

```
Container
└── qvr-face-report
    ├── app-src
    │   ├── app              (contains main.py, fonts, static ...)
    │   └── requirements.txt
    └── data                 (empty – the app keeps its data here)
```

> Upload the **contents** of the project into `app-src`, not the whole project folder.

### Step 5 – Create the application in Container Station

1. Open **Container Station → Applications → Create**.
2. Application name: `qvr-face-report`.
3. Open `docker-compose.yml` from the project in a text editor, copy everything and paste it into the box.
4. Check the time zone line (`TZ:`), for example `America/Toronto` or `Asia/Hong_Kong`.
5. Select **Create**.

Wait until the status shows **Running**. The first start takes a few minutes.

> If port 8090 is already used on your NAS, change `"8090:8000"` to another port, e.g. `"8091:8000"`.

### Step 6 – First-time setup

1. Open **`https://NAS-IP:8090`** in your browser (note **https**).
   The browser shows a security warning the first time. Select **Advanced → Continue**. The connection is encrypted; the warning only appears because the app uses its own certificate.
2. **Setup code**: find it in **Container Station → Containers → qvr-face-report → Logs** (line `SETUP CODE: XXXXXXXX`), or open `Container/qvr-face-report/data/SETUP_CODE.txt` in File Station.
3. **Dashboard login**: enter a report title (e.g. your shop name), a user name and a password. This is the login you give to managers. Use a different password from the NAS account.
4. **QVR Face connection**:
   - NAS IP: your NAS IP address
   - Port: `8080` (the port from step 3)
   - NAS account: `qvrreport` and its password
5. Select **Test connection**. You should see a success message with your QVR Face task names.
6. Select **Finish setup** and sign in with the dashboard login you just created.

The app now pulls the last 90 days from QVR Face and keeps syncing every 10 minutes.

---

## Using the dashboard

Open `https://NAS-IP:8090` and sign in.

| Button / menu | What it does |
|---|---|
| **Report → Live data** | Current data. Choose dates, or *Last 7 days*, *Last 30 days*, *All* |
| **Camera / Visitor type** | Show one camera only, or only registered / unregistered visitors |
| **Sync now** | Fetch new data from QVR Face immediately |
| **Upload CSV** | Import a CSV exported from QVR Face (optional) |
| **Export CSV** | Download the data shown, to open in Excel |
| **Export PDF** | Print the current screen |
| **EN / 中文** | Switch language |
| **Settings** | Change the dashboard password or the QVR Face connection, and see the sync status |

You can also drop CSV files into `Container/qvr-face-report/data/inbox` in File Station; they are imported within a minute.

---

## Monthly reports and the management PDF

A report for each month is created automatically on the 1st of the next month.

1. Open the **Report** menu (top left) and choose a month, e.g. *November 2026 report*.
2. Select **Download report PDF**.

The PDF has two pages:

- **Page 1 – Summary**: visits compared with last month, daily average, unique visitors, peak hour, male / female, largest age group, key points, and charts by day and by hour
- **Page 2 – Details**: age groups, male / female and registered / unregistered charts, weekday × hour heat map, emotion and cameras

Tips:

- The PDF follows the language shown on the dashboard. Select **EN** first for an English PDF.
- Camera and visitor-type filters also apply to the PDF.
- **Export CSV** in report mode downloads the figures of that monthly report.

---

## Updating to a new version

1. Download and unzip the new version.
2. In File Station, upload the new `app` folder and `requirements.txt` into `Container/qvr-face-report/app-src` and choose **Overwrite**.
3. In **Container Station → Applications**, select the gear icon next to `qvr-face-report` → **Restart**.
4. Open the dashboard and press **Ctrl + F5**. The version number is shown at the bottom of the page.

Your settings and data are kept.

## Backup

Back up the folder `Container/qvr-face-report/data`. It contains all data, reports and settings.

## The dashboard is empty or shows no gender / age?

Check QVR Face first; the app only shows what QVR Face records:

1. **QVR Face → Live Analytics Tasks**: is the task running?
2. **QVR Face → Logs**: are there new detection records?
3. Were **gender, age and emotion detection** turned on when the task was created? If not, edit or recreate the task.
4. In the dashboard, open **Settings** and look at **Sync status** for connection errors, or select **Sync now**.

## Good to know

- Keep the dashboard on your local network. To view it from outside, use the NAS VPN (QVPN) instead of opening the port to the internet.
- The `data` folder contains names and the NAS account password. Do not share it or upload it anywhere.
- Using face recognition on visitors may be regulated where you operate (for example, a notice may be required). Check the rules before you deploy.

---

*This project is not affiliated with or endorsed by QNAP Systems, Inc. QNAP and QVR are trademarks of QNAP Systems, Inc.*

---

## License

MIT License. See [LICENSE](LICENSE). The software is provided "as is", without warranty of any kind.

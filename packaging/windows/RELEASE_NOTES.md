## Curling Score for Windows

Turn a curling game on YouTube into a shot-by-shot chart on your own computer. Paste a link and the app does the rest. You get every delivery, where each stone came to rest, the line against the skip's broom, hog-to-hog times, thinking time, and the score.

**Download `CurlingScore-Setup-….exe` below and run it.** It installs for your Windows account only, so you don't need administrator rights.

Windows will probably say **"Windows protected your PC"**, because the installer isn't signed yet. Click **More info → Run anyway**.

### What it works on

- **Finished games only.** Streams that are still live aren't supported.
- **Streams from these clubs:**
  - Granite Curling Club, Seattle
  - Cincinnati Curling Club
  - Ardsley Curling Club
  - Coyotes Curling Club, Tempe
  - DFW Curling Club, Dallas (only the three-panel view, not the stream that switches to a close-up of the house)
  - Curling Stadium
  - Martensville, as SSN broadcasts it for CurlingZone

  The app works out which club a video is from its YouTube channel or from the picture. If it gets it wrong, choose the club under **Club**. Other camera layouts aren't supported yet. The app will tell you if a video doesn't fit.
- **Fours and mixed doubles.**

### What it needs

- Windows 10 or 11, 64-bit.
- **16 GB of memory (RAM).** Analysing a game uses up to about 13 GB at its busiest; with less, Windows slows to a crawl or the run fails. Close other large programs while it works.
- About **5 GB of free disk** per game while it works. You can delete downloaded videos afterwards with **Settings → Free space**; the charts are kept.
- A **graphics card helps a lot**: NVIDIA, AMD or Intel all work.
  - With one, a game takes roughly 30–60 minutes.
  - Without one, it runs on the processor and takes several hours (up to 6–8 for a full game).
  - The page shows which one it's using.

### Using it

1. Start **Curling Score** from the Start menu. A page opens in your browser.
2. Paste the YouTube link.
   - If the stream begins with a warm-up, put the game's start time in **Game starts at**.
   - A link copied with the time in it (`&t=…`) fills this in for you.
3. Press **Analyse**. Keep the computer awake until the game shows **ready**, then press **Open chart**.

Corrections you make on the chart are saved on your computer. They are kept if you run the game again.

The app sits in the notification area by the clock. Right-click its icon to open the page again or to quit.

### Privacy

Everything runs on your computer. The app contacts three places:
- YouTube, to download the video.
- GitHub, to check for a newer version.
- The Python package index, to keep its YouTube downloader up to date.

Nothing about you or your games is sent anywhere.

### If YouTube refuses

Sometimes YouTube says "confirm you're not a bot". Wait an hour or two and press **Run again**. If it keeps happening:
1. Export a `cookies.txt` from a browser window that is signed in to YouTube.
2. Give its path under **Settings → YouTube cookies**.

### Problems

Use **Settings → Copy diagnostics** and paste the result into an issue at https://github.com/wdimmit/curling_stats/issues.

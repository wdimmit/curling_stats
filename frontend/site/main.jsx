/* One bundle for every page on the site.
 *
 * All six together are ~35 KB against React's ~190, so serving all of them
 * everywhere costs almost nothing and means React is downloaded once and
 * cached across the whole site -- which five separate bundles would not do.
 *
 * The page is chosen by body[data-page], never by reading location.pathname:
 * the status page is served both at `/c/{slug}/` and, once a run is ready, is
 * replaced by the viewer at the same URL. The document says what it is.
 */
import { createRoot } from "react-dom/client";
import { Games } from "./Games.jsx";
import { HitSim } from "./HitSim.jsx";
import { Join } from "./Join.jsx";
import { Label } from "./Label.jsx";
import { Mine } from "./Mine.jsx";
import { Playlists } from "./Playlists.jsx";
import { Practice } from "./Practice.jsx";
import { Shots } from "./Shots.jsx";
import { SignIn } from "./SignIn.jsx";
import { Status } from "./Status.jsx";
import { Submit } from "./Submit.jsx";
import { Thinking } from "./Thinking.jsx";
import { Ice } from "./Ice.jsx";
import { IceWeekly } from "./IceWeekly.jsx";
import { LegalLinks } from "./ui.jsx";
import { Users } from "./Users.jsx";

const PAGES = { submit: Submit, games: Games, mine: Mine, join: Join, status: Status,
                thinking: Thinking, ice: Ice, iceweekly: IceWeekly, shots: Shots, practice: Practice,
                users: Users, playlists: Playlists, signin: SignIn, label: Label, hitsim: HitSim };

const which = document.body.dataset.page;
const Page = PAGES[which];
const root = document.getElementById("root");

if (!Page || !root) {
  console.error(`no page for data-page=${JSON.stringify(which)}`);
} else {
  createRoot(root).render(<><Page /><LegalLinks /></>);
}

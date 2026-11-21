/* What the two ice reports share, so neither imports the other: the readings
 * a report can show and the links between the reports. */

export const READINGS = [
  { key: "curl", name: "Curl figure", field: "curl_m",
    about: "sideways at rest from the thrown line, as on every chart" },
  { key: "tail", name: "Last 10 m", field: "tail_m",
    about: "how far it bent over its last 10 m, which doesn't depend on weight" },
];

/* The two ice reports, each a link to the other. */
export function IceSwitch({ on }) {
  return (
    <nav className="iceswitch" aria-label="Ice report">
      {[["weekly", "/ice/weekly", "Week by week"], ["draws", "/ice", "Draw against draw"]].map(([k, href, text]) => (
        <a key={k} href={href} className={k === on ? "on" : undefined}
           aria-current={k === on ? "page" : undefined}>{text}</a>
      ))}
    </nav>
  );
}

/* The slide close up: the delivery chart's stretch from the hack to the tee
 * line, over the whole screen, the back line on it (spec 2026-12-28). Opened
 * by a tap on that chart, in the phone's Delivery tab and on a practice card.
 *
 * `sliding` ({shot, who}) is the snapshot taken when it was opened: the video
 * moves on, and a practice throw comes in, under the person reading it. A
 * native <dialog>, as the others are; Back closes it too (backClose.mjs). */
import { useEffect, useRef } from "react";
import { slideGeometry } from "../core/index.mjs";
import { pushBack } from "../runtime/backClose.mjs";
import { DeliveryChart, dotColours } from "./Delivery.jsx";
import { CLOSE } from "./DeliveryDialog.jsx";

export function SlideDialog({ sliding, onClose }) {
  const ref = useRef(null);
  const open = !!sliding;
  useEffect(() => {
    if (!open) return undefined;
    const d = ref.current;
    d.showModal();
    const undo = pushBack(onClose);
    return () => { if (d.open) d.close(); undo(); };
  }, [open, onClose]);
  // Beside the panel on a wide screen is the backdrop, which is the <dialog> itself.
  const onClick = e => { if (e.target === e.currentTarget) e.currentTarget.close(); };
  return (
    <dialog id="slideDialog" ref={ref} onClose={onClose} onClick={onClick} aria-labelledby="slideTitle">
      {sliding && <Large shot={sliding.shot} who={sliding.who} />}
    </dialog>
  );
}

function Large({ shot, who }) {
  const g = slideGeometry(shot);
  return (
    <div className="sz-body">
      <div className="sz-head">
        <h2 id="slideTitle">Slide</h2>
        <span className="sz-who">{who}</span>
        <form method="dialog"><button className="sz-close" aria-label="Close">{CLOSE}</button></form>
      </div>
      <DeliveryChart g={g} fluid className="sz-chart"
                     label={"The slide from above, thrower at the bottom: the rock from the hack to the tee line, with the "
                            + `back line${g.released ? `, ${g.released.text}` : ""}`} />
      <p className="dcap">Hack to tee line shaded · across ×{g.stretch} · a dot every {g.every.short}{dotColours(g)} · ticks every 2 in</p>
    </div>
  );
}

// Writes the hit simulator's parameter module. The fitters never edit
// frontend/core/hitsim-params.mjs by hand: they hand a patch to writeParams, which
// deep-merges it into the module's current PARAMS and rewrites the file, keeping its
// header comment.
import fs from "fs";
import { fileURLToPath, pathToFileURL } from "url";

export const PARAMS_FILE = fileURLToPath(new URL("../../frontend/core/hitsim-params.mjs", import.meta.url));

// What each top-level key's line says after it, kept from the seed file.
const NOTES = {
  data: "{from, to, games, hits, rocks, weightRows} once fitted",
  check: "{median_m, p90_m, n, date, beatsBaselines, inPlay, leftPlay, draws}, or null until check.mjs runs",
};

const isPlain = v => v !== null && typeof v === "object" && !Array.isArray(v);

// A patch object marked with this replaces the object it lands on instead of merging into it:
// `{ [REPLACE]: true, A: 1 }` leaves only A (a map that changed its form drops its old keys).
export const REPLACE = Symbol("replace");

// patch laid over base: plain objects merge key by key, anything else replaces.
export function deepMerge(base, patch) {
  if (isPlain(patch) && patch[REPLACE]) return { ...patch };
  if (!isPlain(base) || !isPlain(patch)) return patch;
  const out = { ...base };
  for (const k of Object.keys(patch)) out[k] = k in base ? deepMerge(base[k], patch[k]) : patch[k];
  return out;
}

const key = k => (/^[A-Za-z_$][\w$]*$/.test(k) ? k : JSON.stringify(k));

// One line of JS for a value: objects as {a: 1, b: 2}, in key order.
function inline(v) {
  if (isPlain(v)) {
    const parts = Object.keys(v).map(k => `${key(k)}: ${inline(v[k])}`);
    return parts.length ? `{ ${parts.join(", ")} }` : "{}";
  }
  if (Array.isArray(v)) return `[${v.map(inline).join(", ")}]`;
  return JSON.stringify(v) ?? "null";
}

export function render(header, P) {
  const lines = Object.keys(P).map(k => `  ${key(k)}: ${inline(P[k])},${NOTES[k] ? `   // ${NOTES[k]}` : ""}`);
  return `${header}export const PARAMS = {\n${lines.join("\n")}\n};\n`;
}

// The dotted paths of the numbers in v that are NaN or infinite (JSON would write them as null).
function notFinite(v, at = "") {
  if (typeof v === "number") return Number.isFinite(v) ? [] : [at];
  if (isPlain(v)) return Object.keys(v).flatMap(k => notFinite(v[k], at ? `${at}.${k}` : k));
  if (Array.isArray(v)) return v.flatMap((x, i) => notFinite(x, `${at}[${i}]`));
  return [];
}

// Deep-merge `patch` into the PARAMS exported by `file` and rewrite it. Throws, writing
// nothing, if the result holds a NaN or an infinite number.
export async function writeParams(patch, file = PARAMS_FILE) {
  const text = fs.readFileSync(file, "utf8");
  const at = text.indexOf("export const PARAMS");
  if (at < 0) throw new Error(`${file}: no "export const PARAMS"`);
  // A query string makes node load the file afresh, not the cached module.
  const { PARAMS } = await import(`${pathToFileURL(file).href}?w=${process.hrtime.bigint()}`);
  const merged = deepMerge(PARAMS, patch);
  const bad = notFinite(merged);
  if (bad.length) throw new Error(`writeParams: not a finite number: ${bad.join(", ")}; ${file} left as it was`);
  fs.writeFileSync(file, render(text.slice(0, at), merged));
  return merged;
}

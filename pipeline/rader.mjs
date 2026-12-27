// Räknar fram ett förslags rader med samma kod som appen. Anropas av pipeline/mejl.py:
//   node pipeline/rader.mjs lagkoll 128 < kupong.json   →  [{"nr": 1, "tecken": "1X", "skrall": null}, …]
import { readFileSync } from "node:fs";
import { optimeraForslag } from "../docs/forslag.js";

const [forslag, rader] = process.argv.slice(2);
const res = optimeraForslag(JSON.parse(readFileSync(0, "utf8")), forslag, Number(rader), {});
if (!res.ok) {
  console.error(res.fel);
  process.exit(1);
}
console.log(JSON.stringify(res.val.map((v) => ({ nr: v.nr, tecken: v.tecken, skrall: v.skrall || null }))));

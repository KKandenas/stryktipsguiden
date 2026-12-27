// Vilka rader ett förslag ger. Ren logik utan DOM: används av appen (app.js) och av mejlet före spelstopp
// (pipeline/rader.mjs), så att båda alltid räknar likadant.
import { TECKEN, optimera, skrallKrav, skrallUnderlag } from "./optimizer.js?v=20261227b";

export const vardeMot = (chans, streck) => {
  if (!chans || !streck) return null;
  const summa = TECKEN.reduce((a, t) => a + streck[t], 0) || 1;
  return Object.fromEntries(TECKEN.map((t) => [t, chans[t] - streck[t] / summa]));
};

/** Matcherna enligt valt förslag: "tips" och "lagkoll" byter chans och värde där de finns. */
export function matcherEnligtKalla(kupong, kalla) {
  if (kalla === "tips") {
    return kupong.matcher.map((m) => (m.chans_tips
      ? { ...m, chans: m.chans_tips, varde: m.varde_tips, chans_modell: m.chans, varde_modell: m.varde } : m));
  }
  if (kalla === "lagkoll") {
    return kupong.matcher.map((m) => (m.lagkoll
      ? { ...m, chans: m.lagkoll.chans, varde: vardeMot(m.lagkoll.chans, m.streck), chans_modell: m.chans, varde_modell: m.varde }
      : m));
  }
  return kupong.matcher;
}

/** Optimera enligt ett förslag (med skrällkrav för "skrall"). */
export function optimeraForslag(kupong, kalla, budget, lasningar) {
  const matcher = matcherEnligtKalla(kupong, kalla);
  return optimera(matcher, budget, lasningar, undefined,
    kalla === "skrall" ? skrallKrav(matcher, budget, lasningar, skrallUnderlag(kupong.matcher)) : {});
}

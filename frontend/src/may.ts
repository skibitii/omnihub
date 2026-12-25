/**
 * Whether a found version may install itself now, before the eyes of whoever is there: once per version, only while nothing works.
 * On a PC when nobody has touched it for three minutes. On a phone only in the first moments, before anything was tapped;
 * otherwise Android does it after the person has left (Updated.java).
 */
export const mayInstall = (x: { on: boolean; localOnly: boolean; step: string; tried: boolean; working: boolean; away: number; phone: boolean; first: boolean }) =>
  x.on && !x.localOnly && (x.step === "new" || x.step === "later") && !x.tried && !x.working && x.away >= (x.phone ? 5 : 180) && (!x.phone || x.first);

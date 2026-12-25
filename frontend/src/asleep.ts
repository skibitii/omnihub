/** "Stop listening to me": from then on only its name wakes it. Both the box on Windows and the bar on Android use this. */
const flat = (t: string) => (t.toLowerCase().normalize("NFKD").replace(/\p{M}|['’]/gu, "").match(/[\p{L}\p{N}_]+/gu) ?? []).join(" ");
const ASK = "(?:(?:please|ok|okay|hey|alright|all right|now|just|so|and|can you|could you|will you|would you|you can|i want you to|i need you to) )*";
const SLEEP = new RegExp(`^${ASK}(?:(?:stop|quit|dont|do not|no more) (?:listen(?:ing)?(?: in)?|hear(?:ing)?)(?: to)?(?: (?:me|us|my voice|anything|everything|what (?:i|we) say|what im saying))?|(?:turn off|mute|switch off) your (?:mic|microphone|ears)|turn your (?:mic|microphone|ears) off)`
  + "(?: (?:now|please|anymore|any more|at all|for now|for a (?:while|bit|minute|moment|second|sec)|ok|okay|thanks|thank you|(?:until|till|unless) (?:i|we) (?:say|call|use) (?:you|your name|NAME)(?: again)?|NAME))*$");
const WAKE = new RegExp(`^${ASK}(?:start listening|listen|wake up|im back|you can hear)(?: to)?(?: me)?(?: (?:again|now|please|NAME))*$`);
const fits = (r: RegExp, text: string, name: string) => r.test(flat(text).replaceAll(flat(name) || "\0", "NAME"));

export const wantsSleep = (text: string, name: string) => fits(SLEEP, text, name);
export const wantsWake = (text: string, name: string) => fits(WAKE, text, name);

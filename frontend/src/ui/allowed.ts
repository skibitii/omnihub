import { useEffect, useState } from "react";
import { call, HERE } from "../api";
import type { Allowed } from "../device/native";

/** What Android lets OmniHub do right now. People change it in Android's settings, so it is looked up again when they come back. */
export function useAllowed(): Allowed | null {
  const [a, setA] = useState<Allowed | null>(null);
  useEffect(() => {
    if (!HERE) return;
    const look = () => { if (document.visibilityState === "visible") void call<Allowed>("POST", "/device/allowed").then(setA); };
    look();
    addEventListener("focus", look); document.addEventListener("visibilitychange", look);
    const t = setInterval(look, 1500);
    return () => { removeEventListener("focus", look); document.removeEventListener("visibilitychange", look); clearInterval(t); };
  }, []);
  return a;
}

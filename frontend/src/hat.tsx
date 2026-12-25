/** A Santa hat, tilted over the left corner of the box. */
export const Hat = () => (
  <svg aria-hidden viewBox="0 0 52 42" width={46} height={37} className="pointer-events-none absolute left-0 top-0 z-10 -rotate-12 drop-shadow">
    <path d="M7 31C8 15 18 4 30 4c10 0 16 7 17 16-4-4-8-5-12-3 3 4 4 9 4 14z" fill="#d9333f" />
    <path d="M30 4c10 0 16 7 17 16-4-4-8-5-12-3-1-5-3-9-5-13z" fill="#b3202d" />
    <rect x="3" y="28" width="40" height="10" rx="5" fill="#f6f6f8" /><circle cx="46" cy="22" r="5" fill="#f6f6f8" />
  </svg>
);

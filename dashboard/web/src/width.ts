// How wide the page is. A phone on its side is none of a computer's: there it asks to be turned (upright.ts), and what
// is under that is not to be made anew.
export const WIDE = window.matchMedia(
  "(min-width: 900px) and (min-height: 501px), (min-width: 900px) and (pointer: fine), (min-width: 1000px)",
);
export const narrow = () =>
  window.matchMedia("(max-width: 56.24rem), (max-width: 999px) and (max-height: 500px) and (pointer: coarse)").matches;

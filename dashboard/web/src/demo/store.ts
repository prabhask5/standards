// What the demo remembers, in this browser alone.

export function read<T>(from: () => Storage, key: string, otherwise: T): T {
  try {
    return (JSON.parse(from().getItem(key) ?? "null") as T | null) ?? otherwise;
  } catch {
    return otherwise;
  }
}
export function keep(to: () => Storage, key: string, what: unknown): void {
  try {
    to().setItem(key, JSON.stringify(what));
  } catch {
    // then it is known until the page is closed
  }
}
export const tab = () => sessionStorage;
export const always = () => localStorage;

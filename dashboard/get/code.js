// A link as a square code, for a camera: bytes, level L, up to 106 of them (ISO/IEC 18004, versions 1 to 5).
const SIZES = [
  [19, 7],
  [34, 10],
  [55, 15],
  [80, 20],
  [108, 26],
]; // bytes of the text and of what mends it

const EXP = new Uint8Array(512);
const LOG = new Uint8Array(256);
for (let i = 0, x = 1; i < 255; i++) {
  EXP[i] = EXP[i + 255] = x;
  LOG[x] = i;
  x = (x << 1) ^ (x & 128 ? 0x11d : 0);
}
const times = (a, b) => (a && b ? EXP[LOG[a] + LOG[b]] : 0);

function mends(data, n) {
  let by = [1];
  for (let i = 0; i < n; i++) {
    const next = new Array(by.length + 1).fill(0);
    by.forEach((c, k) => {
      next[k] ^= c;
      next[k + 1] ^= times(c, EXP[i]);
    });
    by = next;
  }
  const rest = [...data, ...new Array(n).fill(0)];
  for (let i = 0; i < data.length; i++) {
    const c = rest[i];
    if (c) by.forEach((b, k) => (rest[i + k] ^= times(b, c)));
  }
  return rest.slice(data.length);
}

/** Rows of true and false. */
export function code(text) {
  const bytes = [...new TextEncoder().encode(text)];
  const version = SIZES.findIndex(([n]) => bytes.length + 2 <= n) + 1;
  if (!version) throw new Error("too long");
  const [room, more] = SIZES[version - 1];
  const bits = [];
  const put = (v, n) => {
    for (let i = n - 1; i >= 0; i--) bits.push((v >> i) & 1);
  };
  put(4, 4);
  put(bytes.length, 8);
  bytes.forEach((b) => put(b, 8));
  put(0, Math.min(4, room * 8 - bits.length));
  while (bits.length % 8) bits.push(0);
  const data = [];
  for (let i = 0; i < bits.length; i += 8)
    data.push(parseInt(bits.slice(i, i + 8).join(""), 2));
  for (let i = 0; data.length < room; i++) data.push(i % 2 ? 0x11 : 0xec);
  const all = [...data, ...mends(data, more)];

  const n = 17 + version * 4;
  const is = Array.from({ length: n }, () => new Array(n).fill(false));
  const kept = Array.from({ length: n }, () => new Array(n).fill(false));
  const set = (x, y, v) => {
    if (x < 0 || y < 0 || x >= n || y >= n) return;
    is[y][x] = !!v;
    kept[y][x] = true;
  };
  for (const [cx, cy] of [
    [3, 3],
    [n - 4, 3],
    [3, n - 4],
  ])
    for (let y = -4; y <= 4; y++)
      for (let x = -4; x <= 4; x++) {
        const far = Math.max(Math.abs(x), Math.abs(y));
        set(cx + x, cy + y, far !== 2 && far !== 4);
      }
  if (version > 1)
    for (let y = -2; y <= 2; y++)
      for (let x = -2; x <= 2; x++)
        set(n - 7 + x, n - 7 + y, Math.max(Math.abs(x), Math.abs(y)) !== 1);
  for (let i = 8; i < n - 8; i++) {
    set(i, 6, i % 2 === 0);
    set(6, i, i % 2 === 0);
  }
  // Level L with the first mask, and what mends those five bits.
  const said = 0b01 << 3;
  let rest = said;
  for (let i = 0; i < 10; i++) rest = (rest << 1) ^ ((rest >> 9) * 0x537);
  const form = ((said << 10) | rest) ^ 0x5412;
  const bit = (i) => (form >> i) & 1;
  for (let i = 0; i < 6; i++) set(8, i, bit(i));
  set(8, 7, bit(6));
  set(8, 8, bit(7));
  set(7, 8, bit(8));
  for (let i = 9; i < 15; i++) set(14 - i, 8, bit(i));
  for (let i = 0; i < 8; i++) set(n - 1 - i, 8, bit(i));
  for (let i = 8; i < 15; i++) set(8, n - 15 + i, bit(i));
  set(8, n - 8, true);

  let i = 0;
  for (let right = n - 1; right > 0; right -= 2) {
    if (right === 6) right = 5;
    for (let k = 0; k < n; k++)
      for (const x of [right, right - 1]) {
        const y = ((right + 1) & 2) === 0 ? n - 1 - k : k;
        if (kept[y][x]) continue;
        const v = i < all.length * 8 ? (all[i >> 3] >> (7 - (i & 7))) & 1 : 0;
        i++;
        is[y][x] = !!(v ^ ((x + y) % 2 === 0 ? 1 : 0));
      }
  }
  return is;
}

export function draws(canvas, text) {
  const all = code(text);
  const n = all.length;
  const each = Math.floor(456 / n);
  canvas.width = canvas.height = each * n;
  const g = canvas.getContext("2d");
  g.fillStyle = "#fff";
  g.fillRect(0, 0, canvas.width, canvas.height);
  g.fillStyle = "#0a1615";
  all.forEach((row, y) =>
    row.forEach((on, x) => on && g.fillRect(x * each, y * each, each, each)),
  );
}

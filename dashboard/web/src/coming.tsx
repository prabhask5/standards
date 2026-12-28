// The picture of the passcode page: a train comes down the line towards you, nearer with each digit, and the signal goes
// up when it was right. Its colours are the picture's own, by day and by night.

/** `near` is how much of the passcode is there, 0 to 1. */
export function Coming({ wide, near }: { wide: boolean; near: number }) {
  const W = wide ? 560 : 402;
  const H = wide ? 600 : 318;
  const x = W / 2;
  const far = H / 2; // where the line ends in the hills
  const sleepers = Array.from({ length: 13 }, (_, i) => {
    const t = (i / 12) ** 2.1;
    return { y: far + 8 + (H - far) * t, half: 8 + 150 * t, thick: 1.5 + 9 * t };
  });
  const post = x + 118;
  return (
    <svg class="coming" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="xMidYMid slice" aria-hidden="true" style={{ "--near": near }}>
      <path d={`M0 0h${W}v${H}H0z`} fill="#bcd9ce" />
      <circle cx={x - W * 0.27} cy={H * 0.24} r={H * 0.12} fill="#f7e9a8" />
      {[0, 1, 2, 3, 4, 5, 6].map((i) => (
        <path key={i} d={`M${x} ${far}L${x - W + (i * W) / 3} 0h${W / 6}z`} fill="#d4e8df" opacity=".6" />
      ))}
      <path
        d={`M0 ${far}Q${W * 0.18} ${far - 70} ${W * 0.36} ${far - 14}T${W * 0.7} ${far - 34}T${W} ${far - 20}V${H}H0z`}
        fill="#7fae9a"
      />
      <path d={`M0 ${far + 8}Q${W * 0.25} ${far - 24} ${W * 0.5} ${far + 4}T${W} ${far}V${H}H0z`} fill="#4d8a72" />
      <path d={`M${x - 7} ${far + 4}h14L${x + 210} ${H}h-420z`} fill="#d8cdb8" />
      {sleepers.map((s) => (
        <path key={s.y} d={`M${x - s.half} ${s.y}h${2 * s.half}`} stroke="#8a6f52" stroke-width={s.thick} />
      ))}
      <path d={`M${x - 4} ${far + 4}L${x - 104} ${H}M${x + 4} ${far + 4}L${x + 104} ${H}`} stroke="#51615d" stroke-width="5" />
      <g class="train" style={{ transformOrigin: `${x}px ${far + 4}px`, "--way": `${(H - far) * 0.4}px` }}>
        <path class="beam" d={`M${x - 26} ${far - 8}L${x - 150} ${far + 150}h300L${x + 26} ${far - 8}z`} fill="#f7e9a8" />
        <path d={`M${x - 46} ${far + 22}v-62q0-34 46-36q46 2 46 36v62q0 8-8 8h-76q-8 0-8-8z`} fill="#143a34" />
        <path d={`M${x - 34} ${far - 22}v-14q2-22 34-24q32 2 34 24v14z`} fill="#cfe9dd" />
        <path d={`M${x - 2} ${far - 60}h4v38h-4z`} fill="#143a34" />
        <path d={`M${x - 46} ${far - 14}h92v9h-92z`} fill="#4cc284" />
        <path d={`M${x - 46} ${far - 3}h92v4h-92z`} fill="#fafcfa" />
        <circle cx={x - 30} cy={far + 12} r="8" fill="#fff6cf" />
        <circle cx={x + 30} cy={far + 12} r="8" fill="#fff6cf" />
        <path d={`M${x - 52} ${far + 30}h104l-10 12h-84z`} fill="#14211f" />
      </g>
      <path d={`M${post} ${H - 8}V${far - 92}M${post - 14} ${H - 8}h28`} stroke="#14211f" stroke-width="7" />
      <path d={`M${post} ${far - 100}l-6 10h12z`} fill="#b3261e" />
      <g class="arm" style={{ transformOrigin: `${post}px ${far - 72}px` }}>
        <path d={`M${post} ${far - 82}h-64v20h64z`} fill="#b3261e" />
        <path d={`M${post - 46} ${far - 82}h9v20h-9z`} fill="#fafcfa" />
        <circle cx={post} cy={far - 72} r="7" fill="#14211f" />
      </g>
      <circle class="signal" cx={post + 16} cy={far - 72} r="7" />
    </svg>
  );
}

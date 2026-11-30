const staneneLattice = (() => {
  const COLS = 112;
  const ROWS = 60;
  const RAMP = ' ·∙∘○◎◉●';

  const hexDistance = (px, py) => {
    const sx = Math.sqrt(3);
    const q = (sx / 3) * px - (1 / 3) * py;
    const r = (2 / 3) * py;
    const s = -q - r;
    let rq = Math.round(q);
    let rr = Math.round(r);
    let rs = Math.round(s);
    const dq = Math.abs(rq - q);
    const dr = Math.abs(rr - r);
    const ds = Math.abs(rs - s);
    if (dq > dr && dq > ds) rq = -rr - rs;
    else if (dr > ds) rr = -rq - rs;
    else rs = -rq - rr;
    const cx = sx * (rq + rr / 2);
    const cy = 1.5 * rr;
    const dx = px - cx;
    const dy = py - cy;
    const radial = Math.hypot(dx, dy);
    const edge = Math.max(Math.abs(dx) * 0.866 + Math.abs(dy) * 0.5, Math.abs(dy));
    return { rq, rr, radial, edge };
  };

  function frameText(seconds) {
    const lines = new Array(ROWS);
    const driftX = Math.sin(seconds * 0.18) * 0.35;
    const driftY = Math.cos(seconds * 0.14) * 0.25;
    for (let row = 0; row < ROWS; row++) {
      let line = '';
      for (let col = 0; col < COLS; col++) {
        const px = (col - COLS * 0.42) * 0.145 + driftX;
        const py = (row - ROWS * 0.5) * 0.265 + driftY;
        const { rq, rr, radial, edge } = hexDistance(px, py);
        const wave = 0.5 + 0.5 * Math.sin(rq * 0.55 + rr * 0.42 - seconds * 1.15);
        const falloff = Math.max(0, 1 - Math.hypot(px * 0.085, py * 0.085));
        if (radial < 0.24) {
          const buckle = (rq + rr) % 2 === 0 ? 1 : 0.72;
          const intensity = Math.min(1, (0.28 + 0.72 * wave * buckle) * (0.35 + 0.65 * falloff));
          const idx = Math.max(1, Math.min(RAMP.length - 1, Math.round(intensity * (RAMP.length - 1))));
          line += RAMP[idx];
        } else if (Math.abs(edge - 0.84) < 0.075 && falloff > 0.08) {
          line += wave > 0.55 ? '─' : '·';
        } else {
          line += ' ';
        }
      }
      lines[row] = line;
    }
    return lines.join('\n');
  }

  function turning(node) {
    node.textContent = frameText(0);
    const still = matchMedia('(prefers-reduced-motion: reduce)');
    let seen = true;
    let last = 0;
    let clock = 0;
    new IntersectionObserver(([entry]) => { seen = entry.isIntersecting; }).observe(node);
    const frame = (now) => {
      if (last && !node.isConnected) return;
      requestAnimationFrame(frame);
      if (now - last < 60) return;
      if (seen && !document.hidden && !still.matches && node.offsetParent !== null) {
        clock += Math.min(now - last, 100) / 1000;
        node.textContent = frameText(clock);
      }
      last = now;
    };
    requestAnimationFrame(frame);
    return node;
  }

  return { frameText, turning };
})();

import * as THREE from 'three';

export interface EarthTextureBundle {
  dayMap: THREE.CanvasTexture;
  roughnessMap: THREE.CanvasTexture;
  bumpMap: THREE.CanvasTexture;
  emissiveMap: THREE.CanvasTexture;
  cloudMap: THREE.CanvasTexture;
  dispose: () => void;
}

// Fast deterministic 2D value noise for continents, biomes, and cloud formations
function hash2(ix: number, iy: number): number {
  const n = Math.sin(ix * 127.1 + iy * 311.7) * 43758.5453123;
  return n - Math.floor(n);
}

function noise2D(x: number, y: number): number {
  const ix = Math.floor(x);
  const iy = Math.floor(y);
  const fx = x - ix;
  const fy = y - iy;
  const ux = fx * fx * (3 - 2 * fx);
  const uy = fy * fy * (3 - 2 * fy);
  const a = hash2(ix, iy);
  const b = hash2(ix + 1, iy);
  const c = hash2(ix, iy + 1);
  const d = hash2(ix + 1, iy + 1);
  return a + (b - a) * ux + (c - a) * uy + (a - b - c + d) * ux * uy;
}

function fbm(x: number, y: number, octaves = 4): number {
  let value = 0;
  let amp = 0.5;
  let freq = 1;
  for (let i = 0; i < octaves; i++) {
    value += amp * noise2D(x * freq, y * freq);
    freq *= 2.02;
    amp *= 0.5;
  }
  return value;
}

// Accurate simplified equirectangular landmass polygons [lon, lat]
const CONTINENT_POLYGONS: Array<Array<[number, number]>> = [
  // North America
  [
    [-168, 65], [-162, 70], [-140, 70], [-125, 71], [-105, 69], [-92, 63],
    [-80, 62], [-66, 58], [-55, 52], [-60, 45], [-70, 42], [-75, 35],
    [-81, 25], [-83, 30], [-90, 29], [-97, 26], [-96, 19], [-88, 21],
    [-83, 10], [-78, 8], [-85, 11], [-93, 15], [-105, 20], [-112, 29],
    [-117, 32], [-124, 41], [-125, 49], [-136, 58], [-152, 60], [-164, 55],
  ],
  // Greenland
  [
    [-52, 60], [-42, 60], [-32, 68], [-18, 76], [-24, 82], [-44, 83],
    [-60, 78], [-56, 68],
  ],
  // South America
  [
    [-78, 9], [-72, 11], [-62, 10], [-50, 1], [-35, -6], [-38, -14],
    [-41, -22], [-48, -28], [-54, -35], [-64, -42], [-67, -54], [-74, -52],
    [-73, -38], [-71, -22], [-81, -5], [-79, 2],
  ],
  // Europe (Mainland)
  [
    [-9, 37], [-9, 43], [-2, 43], [-4, 48], [2, 51], [8, 54], [10, 57],
    [5, 61], [12, 66], [24, 70], [32, 69], [40, 66], [42, 55], [38, 46],
    [29, 41], [23, 37], [19, 40], [16, 40], [12, 44], [8, 44], [3, 42],
    [-5, 36],
  ],
  // Great Britain & Ireland
  [
    [-6, 50], [1.5, 51], [1.5, 53], [-1.5, 55.5], [-3, 58.6], [-6, 57.5],
    [-5.5, 54], [-5, 51.5],
  ],
  [
    [-10, 51.5], [-6.2, 52], [-6, 54.8], [-8.5, 55.2], [-10.2, 53.5],
  ],
  // Africa
  [
    [-17, 15], [-13, 28], [-6, 35.8], [10, 37], [12, 33], [25, 32], [33, 31],
    [40, 18], [51, 12], [41, -2], [40, -15], [34, -26], [26, -34], [18, -34.5],
    [14, -22], [12, -6], [9, 4], [-5, 5], [-15, 11],
  ],
  // Madagascar
  [
    [44, -25], [47, -25], [50, -15], [49, -12], [44, -18],
  ],
  // Eurasia & Asia
  [
    [35, 36], [42, 42], [40, 66], [60, 70], [85, 73], [115, 73], [145, 71],
    [172, 66], [162, 59], [142, 54], [135, 44], [128, 38], [122, 37],
    [121, 31], [118, 24], [108, 21], [109, 12], [103, 2], [99, 13], [92, 22],
    [80, 13], [77, 8], [72, 21], [66, 25], [56, 26], [59, 22], [53, 16],
    [44, 13], [36, 28],
  ],
  // Japan
  [
    [130, 31], [134, 34], [140, 35.5], [142, 40], [145, 44], [140, 42],
    [136, 36.5], [130, 33],
  ],
  // Indonesia / Borneo / Sumatra / Java / New Guinea
  [
    [95, 5], [104, -2], [106, -6], [114, -8], [105, -7], [98, 1],
  ],
  [
    [109, 2], [118, 5], [118, -3], [111, -3],
  ],
  [
    [132, -2], [141, -3], [150, -10], [140, -8], [133, -5],
  ],
  // Australia
  [
    [114, -22], [122, -17], [131, -12], [137, -14], [143, -11], [146, -18],
    [153, -27], [150, -37], [140, -38], [131, -32], [122, -34], [115, -34],
    [113, -26],
  ],
  // New Zealand
  [
    [167, -46], [173, -41], [178, -37], [174, -35], [171, -43],
  ],
  // Antarctica
  [
    [-180, -72], [-140, -74], [-90, -72], [-60, -64], [-40, -73], [0, -70],
    [45, -69], [90, -67], [135, -67], [170, -72], [180, -72], [180, -90],
    [-180, -90],
  ],
];

// Major global metro city lights [lon, lat, intensity]
const CITY_LIGHTS: Array<[number, number, number]> = [
  [-0.12, 51.5, 1.0], // London
  [2.35, 48.85, 0.9], // Paris
  [13.4, 52.52, 0.85], // Berlin
  [-3.7, 40.41, 0.75], // Madrid
  [12.49, 41.9, 0.7], // Rome
  [37.61, 55.75, 0.85], // Moscow
  [-74.0, 40.71, 1.0], // New York
  [-79.38, 43.65, 0.85], // Toronto
  [-87.62, 41.87, 0.8], // Chicago
  [-118.24, 34.05, 0.9], // Los Angeles
  [-122.41, 37.77, 0.75], // San Francisco
  [-99.13, 19.43, 0.8], // Mexico City
  [-46.63, -23.55, 0.85], // Sao Paulo
  [-58.38, -34.6, 0.7], // Buenos Aires
  [55.27, 25.2, 0.95], // Dubai
  [72.87, 19.07, 0.9], // Mumbai
  [77.2, 28.61, 0.9], // Delhi
  [103.82, 1.35, 0.9], // Singapore
  [121.47, 31.23, 0.95], // Shanghai
  [116.4, 39.9, 0.9], // Beijing
  [126.97, 37.56, 0.85], // Seoul
  [139.69, 35.68, 1.0], // Tokyo
  [151.2, -33.86, 0.85], // Sydney
  [144.96, -37.81, 0.75], // Melbourne
  [31.23, 30.04, 0.8], // Cairo
  [28.04, -26.2, 0.7], // Johannesburg
];

function lonLatToCanvas(lon: number, lat: number, w: number, h: number): [number, number] {
  const x = ((lon + 180) / 360) * w;
  const y = ((90 - lat) / 180) * h;
  return [x, y];
}

function drawContinentMask(ctx: CanvasRenderingContext2D, w: number, h: number, blurPx = 0) {
  ctx.save();
  if (blurPx > 0) {
    ctx.filter = `blur(${blurPx}px)`;
  }
  ctx.fillStyle = '#ffffff';
  for (const poly of CONTINENT_POLYGONS) {
    ctx.beginPath();
    poly.forEach(([lon, lat], idx) => {
      const [x, y] = lonLatToCanvas(lon, lat, w, h);
      if (idx === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.closePath();
    ctx.fill();
  }
  ctx.restore();
}

export function createEarthTextures(maxAnisotropy: number): EarthTextureBundle {
  const W = 2048;
  const H = 1024;

  // 1. Build crisp + blurred landmass mask canvases
  const maskCanvas = document.createElement('canvas');
  maskCanvas.width = W;
  maskCanvas.height = H;
  const maskCtx = maskCanvas.getContext('2d')!;
  maskCtx.fillStyle = '#000000';
  maskCtx.fillRect(0, 0, W, H);
  drawContinentMask(maskCtx, W, H, 1.8);
  const maskData = maskCtx.getImageData(0, 0, W, H).data;

  const shelfCanvas = document.createElement('canvas');
  shelfCanvas.width = W;
  shelfCanvas.height = H;
  const shelfCtx = shelfCanvas.getContext('2d')!;
  shelfCtx.fillStyle = '#000000';
  shelfCtx.fillRect(0, 0, W, H);
  drawContinentMask(shelfCtx, W, H, 14);
  const shelfData = shelfCtx.getImageData(0, 0, W, H).data;

  // 2. Day Albedo, Roughness, and Bump Maps
  const dayCanvas = document.createElement('canvas');
  dayCanvas.width = W;
  dayCanvas.height = H;
  const dayCtx = dayCanvas.getContext('2d')!;
  const dayImg = dayCtx.createImageData(W, H);
  const dayPixels = dayImg.data;

  const RW = 1024;
  const RH = 512;
  const roughCanvas = document.createElement('canvas');
  roughCanvas.width = RW;
  roughCanvas.height = RH;
  const roughCtx = roughCanvas.getContext('2d')!;
  const roughImg = roughCtx.createImageData(RW, RH);
  const roughPixels = roughImg.data;

  const bumpCanvas = document.createElement('canvas');
  bumpCanvas.width = RW;
  bumpCanvas.height = RH;
  const bumpCtx = bumpCanvas.getContext('2d')!;
  const bumpImg = bumpCtx.createImageData(RW, RH);
  const bumpPixels = bumpImg.data;

  for (let y = 0; y < H; y++) {
    const v = y / H;
    const lat = 90 - v * 180; // +90 to -90
    const absLat = Math.abs(lat);

    for (let x = 0; x < W; x++) {
      const idx = (y * W + x) * 4;
      const u = x / W;
      const lon = u * 360 - 180;

      // Perturb coastline slightly with multi-octave FBM for natural jagged shores
      const coastNoise = fbm(u * 38, v * 19, 3) - 0.5;
      const rawMask = maskData[idx] / 255;
      const shelfVal = shelfData[idx] / 255;
      const landFactor = Math.max(0, Math.min(1, (rawMask + coastNoise * 0.24 - 0.42) * 5.2));

      const detail = fbm(u * 26 + 4.1, v * 13 + 1.7, 4);
      const fine = fbm(u * 68 + 9.2, v * 34 + 3.3, 2);

      // Ocean color (deep orbital sapphire with bathymetric depth & coastal turquoise shelf)
      const oceanDepth = 0.45 + 0.55 * detail;
      let oR = 7 + oceanDepth * 10 + shelfVal * 18;
      let oG = 32 + oceanDepth * 28 + shelfVal * 52;
      let oB = 78 + oceanDepth * 42 + shelfVal * 46;

      // Subtle polar sea ice tint near high latitudes
      if (absLat > 78) {
        const ice = Math.min(1, (absLat - 78) / 10);
        oR = oR + (215 - oR) * ice * 0.75;
        oG = oG + (230 - oG) * ice * 0.75;
        oB = oB + (242 - oB) * ice * 0.75;
      }

      // Land biome shading
      // Desert belts: Sahara/Arabia (lon -15..60, lat 14..33), Australia interior (lon 115..144, lat -31..-18), SW US/Central Asia
      const inSahara =
        lon > -16 && lon < 62 && lat > 12 && lat < 34
          ? Math.max(0, 1 - Math.hypot((lon - 22) / 42, (lat - 23) / 13))
          : 0;
      const inOutback =
        lon > 114 && lon < 146 && lat > -32 && lat < -16
          ? Math.max(0, 1 - Math.hypot((lon - 130) / 16, (lat + 24) / 9))
          : 0;
      const inCentralAsia =
        lon > 55 && lon < 108 && lat > 34 && lat < 48
          ? Math.max(0, 1 - Math.hypot((lon - 82) / 28, (lat - 41) / 9))
          : 0;
      const desertWeight = Math.min(1, (inSahara * 1.35 + inOutback * 1.2 + inCentralAsia * 0.85) * (0.75 + 0.5 * detail));

      // Lush forest / temperate green base
      let lR = 38 + detail * 42 + fine * 14;
      let lG = 78 + detail * 48 + fine * 12;
      let lB = 42 + detail * 20;

      // Blend desert ochre/sandstone
      if (desertWeight > 0.01) {
        const dR = 186 + detail * 32;
        const dG = 158 + detail * 28;
        const dB = 112 + detail * 22;
        lR = lR + (dR - lR) * desertWeight;
        lG = lG + (dG - lG) * desertWeight;
        lB = lB + (dB - lB) * desertWeight;
      }

      // Mountain ridges / high elevation rocky tones
      const mountain = Math.max(0, (detail * 0.7 + fine * 0.3 - 0.62) * 3.1);
      if (mountain > 0) {
        lR = lR + (132 - lR) * mountain * 0.65;
        lG = lG + (126 - lG) * mountain * 0.65;
        lB = lB + (118 - lB) * mountain * 0.65;
      }

      // Snow & Polar ice caps (Antarctica, Greenland, high Arctic)
      const isPolarIce = absLat > 65 ? Math.min(1, (absLat - 65) / 11 + detail * 0.25) : 0;
      if (isPolarIce > 0) {
        lR = lR + (232 - lR) * isPolarIce;
        lG = lG + (238 - lG) * isPolarIce;
        lB = lB + (245 - lB) * isPolarIce;
      }

      dayPixels[idx] = Math.round(oR + (lR - oR) * landFactor);
      dayPixels[idx + 1] = Math.round(oG + (lG - oG) * landFactor);
      dayPixels[idx + 2] = Math.round(oB + (lB - oB) * landFactor);
      dayPixels[idx + 3] = 255;

      // Downsampled roughness + bump maps (1024x512)
      if ((x & 1) === 0 && (y & 1) === 0) {
        const rIdx = ((y >> 1) * RW + (x >> 1)) * 4;
        // Ocean: glossy (~72/255 = 0.28 roughness); Land: matte (~228/255 = 0.89 roughness)
        const roughVal = Math.round(74 + landFactor * 152 + fine * 14);
        roughPixels[rIdx] = roughVal;
        roughPixels[rIdx + 1] = roughVal;
        roughPixels[rIdx + 2] = roughVal;
        roughPixels[rIdx + 3] = 255;

        const bumpVal = Math.round(28 + landFactor * (90 + detail * 95 + mountain * 40));
        bumpPixels[rIdx] = Math.min(255, bumpVal);
        bumpPixels[rIdx + 1] = Math.min(255, bumpVal);
        bumpPixels[rIdx + 2] = Math.min(255, bumpVal);
        bumpPixels[rIdx + 3] = 255;
      }
    }
  }

  dayCtx.putImageData(dayImg, 0, 0);
  roughCtx.putImageData(roughImg, 0, 0);
  bumpCtx.putImageData(bumpImg, 0, 0);

  // 3. Night-side subtle golden city lights map
  const emissiveCanvas = document.createElement('canvas');
  emissiveCanvas.width = RW;
  emissiveCanvas.height = RH;
  const emCtx = emissiveCanvas.getContext('2d')!;
  emCtx.fillStyle = '#000000';
  emCtx.fillRect(0, 0, RW, RH);

  for (const [lon, lat, intensity] of CITY_LIGHTS) {
    const [cx, cy] = lonLatToCanvas(lon, lat, RW, RH);
    const radius = 11 * intensity;
    const grad = emCtx.createRadialGradient(cx, cy, 0.5, cx, cy, radius);
    grad.addColorStop(0, `rgba(255, 224, 150, ${0.85 * intensity})`);
    grad.addColorStop(0.35, `rgba(255, 178, 72, ${0.42 * intensity})`);
    grad.addColorStop(1, 'rgba(255, 140, 40, 0)');
    emCtx.fillStyle = grad;
    emCtx.beginPath();
    emCtx.arc(cx, cy, radius, 0, Math.PI * 2);
    emCtx.fill();
  }

  // 4. Procedural Orbital Cloud Layer (2048x1024 transparent PNG-like CanvasTexture)
  const cloudCanvas = document.createElement('canvas');
  cloudCanvas.width = W;
  cloudCanvas.height = H;
  const cloudCtx = cloudCanvas.getContext('2d')!;
  const cloudImg = cloudCtx.createImageData(W, H);
  const cloudPixels = cloudImg.data;

  for (let y = 0; y < H; y++) {
    const v = y / H;
    const latRad = (v - 0.5) * Math.PI;
    const jetStreamShift = Math.sin(latRad * 4.0) * 0.14;
    for (let x = 0; x < W; x++) {
      const idx = (y * W + x) * 4;
      const u = x / W;
      // Seamless horizontal wrap using cylindrical trig sampling
      const angle = u * Math.PI * 2;
      const sx = Math.cos(angle) * 2.2 + jetStreamShift;
      const sz = Math.sin(angle) * 2.2;
      const c1 = fbm(sx + 5.3, v * 7.5 + sz * 0.45, 4);
      const c2 = fbm(sx * 2.4 + 11.1, v * 15.0 - sz * 0.8, 3);
      const density = c1 * 0.65 + c2 * 0.35;
      const alpha = Math.max(0, Math.min(1, (density - 0.53) * 3.1));

      cloudPixels[idx] = 248;
      cloudPixels[idx + 1] = 251;
      cloudPixels[idx + 2] = 255;
      cloudPixels[idx + 3] = Math.round(alpha * 195);
    }
  }
  cloudCtx.putImageData(cloudImg, 0, 0);

  const dayMap = new THREE.CanvasTexture(dayCanvas);
  dayMap.colorSpace = THREE.SRGBColorSpace;
  dayMap.anisotropy = maxAnisotropy;
  dayMap.needsUpdate = true;

  const roughnessMap = new THREE.CanvasTexture(roughCanvas);
  roughnessMap.anisotropy = maxAnisotropy;
  roughnessMap.needsUpdate = true;

  const bumpMap = new THREE.CanvasTexture(bumpCanvas);
  bumpMap.anisotropy = maxAnisotropy;
  bumpMap.needsUpdate = true;

  const emissiveMap = new THREE.CanvasTexture(emissiveCanvas);
  emissiveMap.colorSpace = THREE.SRGBColorSpace;
  emissiveMap.needsUpdate = true;

  const cloudMap = new THREE.CanvasTexture(cloudCanvas);
  cloudMap.colorSpace = THREE.SRGBColorSpace;
  cloudMap.anisotropy = maxAnisotropy;
  cloudMap.needsUpdate = true;

  return {
    dayMap,
    roughnessMap,
    bumpMap,
    emissiveMap,
    cloudMap,
    dispose: () => {
      dayMap.dispose();
      roughnessMap.dispose();
      bumpMap.dispose();
      emissiveMap.dispose();
      cloudMap.dispose();
    },
  };
}

export function latLonToVector3(
  lat: number,
  lon: number,
  radius: number,
  target = new THREE.Vector3()
): THREE.Vector3 {
  const phi = ((lon + 180) / 360) * Math.PI * 2;
  const theta = ((90 - lat) / 180) * Math.PI;
  const sinTheta = Math.sin(theta);
  target.set(
    -radius * Math.cos(phi) * sinTheta,
    radius * Math.cos(theta),
    radius * Math.sin(phi) * sinTheta
  );
  return target;
}

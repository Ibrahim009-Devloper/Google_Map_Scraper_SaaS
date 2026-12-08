import * as THREE from 'three';

export interface FacadeMaterialMaps {
  map: THREE.CanvasTexture;
  emissiveMap: THREE.CanvasTexture;
  roughnessMap: THREE.CanvasTexture;
}

export interface CityTextureBundle {
  facades: [FacadeMaterialMaps, FacadeMaterialMaps, FacadeMaterialMaps];
  roadMap: THREE.CanvasTexture;
  cloudSpriteMap: THREE.CanvasTexture;
  dispose: () => void;
}

function seededRand(seed: number): number {
  const x = Math.sin(seed * 12.9898 + 78.233) * 43758.5453;
  return x - Math.floor(x);
}

function createFacadeSet(
  style: 0 | 1 | 2,
  maxAnisotropy: number
): FacadeMaterialMaps {
  const W = 512;
  const H = 512;

  const albedoCanvas = document.createElement('canvas');
  albedoCanvas.width = W;
  albedoCanvas.height = H;
  const aCtx = albedoCanvas.getContext('2d')!;

  const emissiveCanvas = document.createElement('canvas');
  emissiveCanvas.width = W;
  emissiveCanvas.height = H;
  const eCtx = emissiveCanvas.getContext('2d')!;

  const roughCanvas = document.createElement('canvas');
  roughCanvas.width = W;
  roughCanvas.height = H;
  const rCtx = roughCanvas.getContext('2d')!;

  // Structural base wall (mullions / concrete / steel frame)
  const wallBg =
    style === 0 ? '#182436' : style === 1 ? '#29303d' : '#35312c';
  aCtx.fillStyle = wallBg;
  aCtx.fillRect(0, 0, W, H);

  eCtx.fillStyle = '#000000';
  eCtx.fillRect(0, 0, W, H);

  // Matte concrete/metal frame roughness (~0.82)
  rCtx.fillStyle = 'rgb(212, 212, 212)';
  rCtx.fillRect(0, 0, W, H);

  const cols = style === 0 ? 10 : style === 1 ? 8 : 6;
  const rows = style === 0 ? 16 : style === 1 ? 12 : 10;
  const cellW = W / cols;
  const cellH = H / rows;
  const padX = style === 0 ? 3.5 : 6;
  const padY = style === 0 ? 4.5 : 7;

  // Floor spandrel ledges
  aCtx.fillStyle = style === 0 ? '#23344d' : style === 1 ? '#3b4454' : '#4a433b';
  for (let r = 0; r < rows; r++) {
    aCtx.fillRect(0, r * cellH, W, padY * 0.8);
  }

  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const seed = style * 1000 + r * 37 + c * 13;
      const rnd = seededRand(seed);
      const wx = c * cellW + padX;
      const wy = r * cellH + padY;
      const ww = cellW - padX * 2;
      const wh = cellH - padY * 1.6;

      // Reflective glass pane roughness (~0.14 = crisp PBR reflection)
      rCtx.fillStyle = 'rgb(34, 34, 34)';
      rCtx.fillRect(wx, wy, ww, wh);

      // Lit vs unlit office/apartment window
      const litChance = style === 0 ? 0.56 : style === 1 ? 0.44 : 0.36;
      const isLit = rnd < litChance;

      if (isLit) {
        const warmth = seededRand(seed + 7);
        const litColor =
          warmth < 0.55
            ? '#ffe3a8' // warm golden office interior
            : warmth < 0.82
            ? '#ffd082' // amber dusk lamp
            : '#d6ecff'; // cool studio/office white

        const grad = aCtx.createLinearGradient(wx, wy, wx, wy + wh);
        grad.addColorStop(0, litColor);
        grad.addColorStop(1, '#8c6e46');
        aCtx.fillStyle = grad;
        aCtx.fillRect(wx, wy, ww, wh);

        const eGrad = eCtx.createLinearGradient(wx, wy, wx, wy + wh);
        eGrad.addColorStop(0, litColor);
        eGrad.addColorStop(1, '#594225');
        eCtx.fillStyle = eGrad;
        eCtx.fillRect(wx, wy, ww, wh);
      } else {
        // Dark reflective glass reflecting twilight sky
        const glassGrad = aCtx.createLinearGradient(wx, wy, wx, wy + wh);
        glassGrad.addColorStop(0, style === 0 ? '#2b476e' : '#25354c');
        glassGrad.addColorStop(1, '#101827');
        aCtx.fillStyle = glassGrad;
        aCtx.fillRect(wx, wy, ww, wh);
      }
    }
  }

  const map = new THREE.CanvasTexture(albedoCanvas);
  map.colorSpace = THREE.SRGBColorSpace;
  map.wrapS = THREE.RepeatWrapping;
  map.wrapT = THREE.RepeatWrapping;
  map.anisotropy = maxAnisotropy;

  const emissiveMap = new THREE.CanvasTexture(emissiveCanvas);
  emissiveMap.colorSpace = THREE.SRGBColorSpace;
  emissiveMap.wrapS = THREE.RepeatWrapping;
  emissiveMap.wrapT = THREE.RepeatWrapping;

  const roughnessMap = new THREE.CanvasTexture(roughCanvas);
  roughnessMap.wrapS = THREE.RepeatWrapping;
  roughnessMap.wrapT = THREE.RepeatWrapping;

  return { map, emissiveMap, roughnessMap };
}

function createRoadGridTexture(maxAnisotropy: number): THREE.CanvasTexture {
  const S = 1024;
  const canvas = document.createElement('canvas');
  canvas.width = S;
  canvas.height = S;
  const ctx = canvas.getContext('2d')!;

  // Urban asphalt & sidewalk base
  ctx.fillStyle = '#141923';
  ctx.fillRect(0, 0, S, S);

  // Subtle concrete city block pads
  const gridSteps = 8;
  const step = S / gridSteps;
  for (let gx = 0; gx < gridSteps; gx++) {
    for (let gy = 0; gy < gridSteps; gy++) {
      ctx.fillStyle = '#1e2636';
      ctx.fillRect(gx * step + 14, gy * step + 14, step - 28, step - 28);
      ctx.strokeStyle = '#2d394f';
      ctx.lineWidth = 2;
      ctx.strokeRect(gx * step + 14, gy * step + 14, step - 28, step - 28);
    }
  }

  // Primary avenues (centered cross + secondary grid)
  ctx.strokeStyle = 'rgba(255, 224, 150, 0.28)';
  ctx.lineWidth = 2;
  ctx.setLineDash([12, 14]);
  for (let i = 0; i <= gridSteps; i++) {
    const p = i * step;
    ctx.beginPath();
    ctx.moveTo(p, 0);
    ctx.lineTo(p, S);
    ctx.stroke();

    ctx.beginPath();
    ctx.moveTo(0, p);
    ctx.lineTo(S, p);
    ctx.stroke();
  }
  ctx.setLineDash([]);

  // Subtle street intersection glow pools
  for (let gx = 0; gx <= gridSteps; gx++) {
    for (let gy = 0; gy <= gridSteps; gy++) {
      const ix = gx * step;
      const iy = gy * step;
      const g = ctx.createRadialGradient(ix, iy, 2, ix, iy, 26);
      g.addColorStop(0, 'rgba(255, 198, 118, 0.22)');
      g.addColorStop(1, 'rgba(255, 198, 118, 0)');
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.arc(ix, iy, 26, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(2, 2);
  tex.anisotropy = maxAnisotropy;
  return tex;
}

function createVolumetricCloudSprite(): THREE.CanvasTexture {
  const S = 256;
  const canvas = document.createElement('canvas');
  canvas.width = S;
  canvas.height = S;
  const ctx = canvas.getContext('2d')!;
  ctx.clearRect(0, 0, S, S);

  // Soft multi-puff cloud silhouette
  const puffs: Array<[number, number, number, number]> = [
    [128, 128, 92, 0.55],
    [88, 134, 68, 0.45],
    [168, 132, 70, 0.45],
    [114, 96, 62, 0.4],
    [146, 102, 58, 0.4],
  ];

  for (const [cx, cy, r, alpha] of puffs) {
    const grad = ctx.createRadialGradient(cx, cy, r * 0.1, cx, cy, r);
    grad.addColorStop(0, `rgba(242, 248, 255, ${alpha})`);
    grad.addColorStop(0.55, `rgba(218, 232, 248, ${alpha * 0.45})`);
    grad.addColorStop(1, 'rgba(210, 226, 245, 0)');
    ctx.fillStyle = grad;
    ctx.beginPath();
    ctx.arc(cx, cy, r, 0, Math.PI * 2);
    ctx.fill();
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

export function createCityTextures(maxAnisotropy: number): CityTextureBundle {
  const f0 = createFacadeSet(0, maxAnisotropy);
  const f1 = createFacadeSet(1, maxAnisotropy);
  const f2 = createFacadeSet(2, maxAnisotropy);
  const roadMap = createRoadGridTexture(maxAnisotropy);
  const cloudSpriteMap = createVolumetricCloudSprite();

  return {
    facades: [f0, f1, f2],
    roadMap,
    cloudSpriteMap,
    dispose: () => {
      [f0, f1, f2].forEach((f) => {
        f.map.dispose();
        f.emissiveMap.dispose();
        f.roughnessMap.dispose();
      });
      roadMap.dispose();
      cloudSpriteMap.dispose();
    },
  };
}

import React, { useEffect, useRef } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

function buildDerivedEarthMaps(image: HTMLImageElement) {
  const isSmallScreen = typeof window !== 'undefined' && window.innerWidth < 768;
  const maxW = isSmallScreen ? 1024 : 2048;
  const maxH = isSmallScreen ? 512 : 1024;
  const width = Math.min(maxW, image.naturalWidth || maxW);
  const height = Math.min(maxH, image.naturalHeight || maxH);

  const albedoCanvas = document.createElement('canvas');
  albedoCanvas.width = width;
  albedoCanvas.height = height;
  const aCtx = albedoCanvas.getContext('2d');

  const roughCanvas = document.createElement('canvas');
  roughCanvas.width = width;
  roughCanvas.height = height;
  const rCtx = roughCanvas.getContext('2d');

  const bumpCanvas = document.createElement('canvas');
  bumpCanvas.width = width;
  bumpCanvas.height = height;
  const bCtx = bumpCanvas.getContext('2d');

  if (aCtx && rCtx && bCtx) {
    aCtx.drawImage(image, 0, 0, width, height);
    const albedoImg = aCtx.getImageData(0, 0, width, height);
    const src = albedoImg.data;
    const roughImg = rCtx.createImageData(width, height);
    const bumpImg = bCtx.createImageData(width, height);

    for (let i = 0; i < width * height; i++) {
      const idx = i * 4;
      const r = src[idx];
      const g = src[idx + 1];
      const b = src[idx + 2];
      const luma = (0.299 * r + 0.587 * g + 0.114 * b) / 255;

      const isIce = r > 185 && g > 190 && b > 195;
      const isOcean = !isIce && b > r * 1.12 && luma < 0.5;

      if (isOcean) {
        // Deep NASA midnight-sapphire ocean while keeping coastal turquoise shelves
        const shallow = Math.max(0, Math.min(1, (g - r * 0.78) / 92));
        src[idx] = Math.round(r * (0.48 + 0.48 * shallow));
        src[idx + 1] = Math.round(g * (0.62 + 0.36 * shallow));
        src[idx + 2] = Math.round(b * (0.80 + 0.20 * shallow));
      } else if (!isIce) {
        // Crisp sunlit continental greens & golden highland contrast
        src[idx] = Math.min(255, Math.round(r * 1.07));
        src[idx + 1] = Math.min(255, Math.round(g * 1.1));
        src[idx + 2] = Math.min(255, Math.round(b * 0.92));
      }

      // Smooth ocean specular (0.28), matte land (0.90), medium ice (0.60)
      const roughVal = isOcean ? 72 : isIce ? 154 : 232;
      roughImg.data[idx] = roughVal;
      roughImg.data[idx + 1] = roughVal;
      roughImg.data[idx + 2] = roughVal;
      roughImg.data[idx + 3] = 255;

      const elev = isOcean ? 12 : Math.min(255, Math.round(78 + luma * 177));
      bumpImg.data[idx] = elev;
      bumpImg.data[idx + 1] = elev;
      bumpImg.data[idx + 2] = elev;
      bumpImg.data[idx + 3] = 255;
    }

    aCtx.putImageData(albedoImg, 0, 0);
    rCtx.putImageData(roughImg, 0, 0);
    bCtx.putImageData(bumpImg, 0, 0);
  }

  const gradedAlbedoMap = new THREE.CanvasTexture(albedoCanvas);
  gradedAlbedoMap.colorSpace = THREE.SRGBColorSpace;
  gradedAlbedoMap.wrapS = THREE.RepeatWrapping;
  gradedAlbedoMap.wrapT = THREE.ClampToEdgeWrapping;

  const roughnessMap = new THREE.CanvasTexture(roughCanvas);
  roughnessMap.wrapS = THREE.RepeatWrapping;
  roughnessMap.wrapT = THREE.ClampToEdgeWrapping;

  const bumpMap = new THREE.CanvasTexture(bumpCanvas);
  bumpMap.wrapS = THREE.RepeatWrapping;
  bumpMap.wrapT = THREE.ClampToEdgeWrapping;

  return { gradedAlbedoMap, roughnessMap, bumpMap };
}

function buildCloudAlphaTexture(image: HTMLImageElement): THREE.CanvasTexture {
  const width = Math.min(2048, image.naturalWidth || 2048);
  const height = Math.min(1024, image.naturalHeight || 1024);

  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext('2d');

  if (ctx) {
    ctx.drawImage(image, 0, 0, width, height);
    const img = ctx.getImageData(0, 0, width, height);
    const d = img.data;

    for (let y = 0; y < height; y++) {
      const v = y / height;
      // Softly feather extreme polar edge (top 11%) so Greenland's mask edge blends smoothly
      const polarFade = v < 0.12 ? Math.max(0.35, v / 0.12) : 1.0;

      for (let x = 0; x < width; x++) {
        const idx = (y * width + x) * 4;
        const luma = (0.299 * d[idx] + 0.587 * d[idx + 1] + 0.114 * d[idx + 2]) / 255;
        const alpha = Math.max(0, Math.min(1, (luma - 0.045) * 1.18 * polarFade));
        d[idx] = 252;
        d[idx + 1] = 253;
        d[idx + 2] = 255;
        d[idx + 3] = Math.round(alpha * 255);
      }
    }
    ctx.putImageData(img, 0, 0);
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.ClampToEdgeWrapping;
  return tex;
}

export const HeroRealEarth3D: React.FC = () => {
  const mountRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const mount = mountRef.current;
    if (!mount) return;

    const isSoftwareGl = (() => {
      try {
        const probe = document.createElement('canvas');
        const gl = probe.getContext('webgl2') || probe.getContext('webgl');
        if (!gl) return true;
        const ext = gl.getExtension('WEBGL_debug_renderer_info');
        const param = ext ? ext.UNMASKED_RENDERER_WEBGL : gl.RENDERER;
        const gpu = String(gl.getParameter(param) || '');
        gl.getExtension('WEBGL_lose_context')?.loseContext();
        return /SwiftShader|llvmpipe|softpipe|Software|Basic Render/i.test(gpu);
      } catch {
        return true;
      }
    })();

    const prefersReducedMotion =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

    const width = mount.clientWidth || 820;
    const height = mount.clientHeight || 500;

    const scene = new THREE.Scene();

    const camera = new THREE.PerspectiveCamera(34, width / height, 0.1, 100);
    camera.position.set(0, 0.04, 3.45);

    const renderer = new THREE.WebGLRenderer({
      antialias: !isSoftwareGl,
      alpha: true,
      powerPreference: 'high-performance',
    });
    renderer.setClearColor(0x000000, 0);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.06;
    renderer.setPixelRatio(isSoftwareGl ? 1 : Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(width, height);
    renderer.domElement.style.display = 'block';
    renderer.domElement.style.width = '100%';
    renderer.domElement.style.height = '100%';
    mount.appendChild(renderer.domElement);

    const pmremGenerator = new THREE.PMREMGenerator(renderer);
    const roomEnv = new RoomEnvironment();
    const envTarget = pmremGenerator.fromScene(roomEnv, 0.04);
    scene.environment = envTarget.texture;
    roomEnv.dispose();
    pmremGenerator.dispose();

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = !isSoftwareGl;
    controls.dampingFactor = 0.055;
    controls.enableZoom = false;
    controls.enablePan = false;
    controls.rotateSpeed = 0.6;
    controls.minPolarAngle = Math.PI * 0.2;
    controls.maxPolarAngle = Math.PI * 0.8;

    let isDragging = false;
    const onControlStart = () => {
      isDragging = true;
    };
    const onControlEnd = () => {
      isDragging = false;
    };
    controls.addEventListener('start', onControlStart);
    controls.addEventListener('end', onControlEnd);

    // Crisp upper-left sunlight creating the exact deep twilight terminator across the Atlantic
    const sunDir = new THREE.Vector3(-2.15, 0.9, 1.38).normalize();
    const sunLight = new THREE.DirectionalLight(0xfffaf0, 3.35);
    sunLight.position.copy(sunDir).multiplyScalar(10);
    scene.add(sunLight);

    const hemiLight = new THREE.HemisphereLight(0x2d68c4, 0x030712, 0.16);
    scene.add(hemiLight);

    const rimLight = new THREE.DirectionalLight(0x1e40af, 0.22);
    rimLight.position.set(4.5, -1.2, -3.2);
    scene.add(rimLight);

    // Orbital tilt matching the reference Earth orientation
    const earthTiltGroup = new THREE.Group();
    earthTiltGroup.rotation.z = THREE.MathUtils.degToRad(-11);
    earthTiltGroup.rotation.x = THREE.MathUtils.degToRad(18);
    scene.add(earthTiltGroup);

    const earthGroup = new THREE.Group();
    earthGroup.rotation.y = -0.17; // Frames North/Central/South America & Gulf of Mexico
    earthTiltGroup.add(earthGroup);

    // 1x1 transparent fallback texture until NASA cloud map loads
    const fallbackCloudCanvas = document.createElement('canvas');
    fallbackCloudCanvas.width = 2;
    fallbackCloudCanvas.height = 2;
    const fallbackCloudTex = new THREE.CanvasTexture(fallbackCloudCanvas);

    const earthUniforms = {
      uSunDir: { value: sunDir },
      uCloudMap: { value: fallbackCloudTex as THREE.Texture },
      uCloudOffset: { value: 0 },
    };

    const earthGeo = new THREE.SphereGeometry(1, 96, 96);
    const earthMat = new THREE.MeshStandardMaterial({
      color: new THREE.Color(0xffffff),
      roughness: 0.82,
      metalness: 0.04,
      envMapIntensity: 0.22,
    });

    // Inject crisp cloud cast shadows + intense sunlit Rayleigh surface scatter
    earthMat.onBeforeCompile = (shader) => {
      shader.uniforms.uSunDir = earthUniforms.uSunDir;
      shader.uniforms.uCloudMap = earthUniforms.uCloudMap;
      shader.uniforms.uCloudOffset = earthUniforms.uCloudOffset;

      shader.vertexShader = shader.vertexShader
        .replace(
          '#include <common>',
          `#include <common>
           varying vec3 vWorldNormalLP;
           varying vec3 vViewNormalLP;
           varying vec2 vEarthUvLP;`
        )
        .replace(
          '#include <uv_vertex>',
          `#include <uv_vertex>
           vEarthUvLP = uv;`
        )
        .replace(
          '#include <worldpos_vertex>',
          `#include <worldpos_vertex>
           vWorldNormalLP = normalize(mat3(modelMatrix) * objectNormal);
           vViewNormalLP = normalize(normalMatrix * objectNormal);`
        );

      shader.fragmentShader = shader.fragmentShader
        .replace(
          '#include <common>',
          `#include <common>
           uniform vec3 uSunDir;
           uniform sampler2D uCloudMap;
           uniform float uCloudOffset;
           varying vec3 vWorldNormalLP;
           varying vec3 vViewNormalLP;
           varying vec2 vEarthUvLP;`
        )
        .replace(
          '#include <color_fragment>',
          `#include <color_fragment>
           vec2 shadowUvLP = vec2(fract(vEarthUvLP.x + uCloudOffset + 0.0042), clamp(vEarthUvLP.y - 0.0022, 0.0, 1.0));
           float cloudShadowLP = texture2D(uCloudMap, shadowUvLP).a;
           diffuseColor.rgb *= (1.0 - cloudShadowLP * 0.42);`
        )
        .replace(
          '#include <dithering_fragment>',
          `#include <dithering_fragment>
           vec3 nViewLP = normalize(vViewNormalLP);
           vec3 vDirLP = normalize(vViewPosition);
           float ndvLP = clamp(dot(nViewLP, vDirLP), 0.0, 1.0);
           float surfFresnelLP = pow(1.0 - ndvLP, 3.0);
           float sunLitLP = smoothstep(-0.18, 0.52, dot(normalize(vWorldNormalLP), normalize(uSunDir)));
           vec3 cyanEdgeLP = mix(vec3(0.08, 0.34, 0.72), vec3(0.28, 0.74, 1.0), sunLitLP);
           gl_FragColor.rgb += cyanEdgeLP * surfFresnelLP * (0.08 + 1.05 * sunLitLP);`
        );
    };

    const earthMesh = new THREE.Mesh(earthGeo, earthMat);
    earthGroup.add(earthMesh);

    // High-resolution NASA-style satellite cloud layer
    const cloudGeo = new THREE.SphereGeometry(1.011, 96, 96);
    const cloudMat = new THREE.MeshStandardMaterial({
      map: fallbackCloudTex,
      transparent: true,
      opacity: 0.96,
      roughness: 0.92,
      metalness: 0.0,
      depthWrite: false,
      envMapIntensity: 0.12,
    });
    const cloudMesh = new THREE.Mesh(cloudGeo, cloudMat);
    earthGroup.add(cloudMesh);

    // Tight, glowing sky-blue Rayleigh atmospheric halo around Earth's limb
    const atmoGeo = new THREE.SphereGeometry(1.064, 96, 96);
    const atmoMat = new THREE.ShaderMaterial({
      uniforms: {
        uSunDir: { value: sunDir },
      },
      vertexShader: `
        varying vec3 vNormalWorld;
        varying vec3 vPosWorld;
        void main() {
          vec4 worldPos = modelMatrix * vec4(position, 1.0);
          vPosWorld = worldPos.xyz;
          vNormalWorld = normalize(mat3(modelMatrix) * normal);
          gl_Position = projectionMatrix * viewMatrix * worldPos;
        }
      `,
      fragmentShader: `
        uniform vec3 uSunDir;
        varying vec3 vNormalWorld;
        varying vec3 vPosWorld;
        void main() {
          vec3 viewDir = normalize(cameraPosition - vPosWorld);
          float d = max(0.0, dot(vNormalWorld, -viewDir));
          float halo = pow(smoothstep(0.0, 0.36, d), 2.1);
          float sunSide = smoothstep(-0.35, 0.60, dot(vNormalWorld, normalize(uSunDir)));
          vec3 ceruleanDay = vec3(0.26, 0.76, 1.0);
          vec3 deepBlueNight = vec3(0.06, 0.30, 0.72);
          vec3 glowColor = mix(deepBlueNight, ceruleanDay, sunSide);
          float alpha = halo * (0.22 + 0.76 * sunSide);
          gl_FragColor = vec4(glowColor, clamp(alpha, 0.0, 0.94));
        }
      `,
      side: THREE.BackSide,
      blending: THREE.AdditiveBlending,
      transparent: true,
      depthWrite: false,
    });
    const atmoMesh = new THREE.Mesh(atmoGeo, atmoMat);
    scene.add(atmoMesh);

    // Load satellite albedo & cloud layers in parallel
    let disposed = false;
    const loadedTextures: THREE.Texture[] = [fallbackCloudTex];
    const texLoader = new THREE.TextureLoader();

    texLoader.load('/src/assets/images/earth_satellite_map_1796642090941.jpg', (albedoTex) => {
      if (disposed) {
        albedoTex.dispose();
        return;
      }
      const img = albedoTex.image as HTMLImageElement;
      const { gradedAlbedoMap, roughnessMap, bumpMap } = buildDerivedEarthMaps(img);
      albedoTex.dispose();

      const maxAniso = Math.min(8, renderer.capabilities.getMaxAnisotropy());
      gradedAlbedoMap.anisotropy = maxAniso;
      roughnessMap.anisotropy = maxAniso;
      bumpMap.anisotropy = maxAniso;
      loadedTextures.push(gradedAlbedoMap, roughnessMap, bumpMap);

      earthMat.map = gradedAlbedoMap;
      earthMat.roughnessMap = roughnessMap;
      earthMat.roughness = 1.0;
      earthMat.bumpMap = bumpMap;
      earthMat.bumpScale = 0.024;
      earthMat.needsUpdate = true;

      if (!isSoftwareGl) {
        renderer.compile(scene, camera);
      }
    });

    texLoader.load('/src/assets/images/earth_satellite_clouds_1796645213378.jpg', (rawCloudTex) => {
      if (disposed) {
        rawCloudTex.dispose();
        return;
      }
      const img = rawCloudTex.image as HTMLImageElement;
      const alphaCloudTex = buildCloudAlphaTexture(img);
      rawCloudTex.dispose();

      alphaCloudTex.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
      loadedTextures.push(alphaCloudTex);

      cloudMat.map = alphaCloudTex;
      cloudMat.needsUpdate = true;
      earthUniforms.uCloudMap.value = alphaCloudTex;

      if (!isSoftwareGl) {
        renderer.compile(scene, camera);
      }
    });

    if (!isSoftwareGl) {
      renderer.compile(scene, camera);
    }

    const handleResize = () => {
      const w = mount.clientWidth || 820;
      const h = mount.clientHeight || 500;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setPixelRatio(isSoftwareGl ? 1 : Math.min(window.devicePixelRatio || 1, 2));
      renderer.setSize(w, h);
    };
    const ro = new ResizeObserver(handleResize);
    ro.observe(mount);

    let isVisible = true;
    let frameId = 0;
    let lastTime = performance.now();

    const scheduleNext = () => {
      if (disposed || frameId) return;
      if (!isVisible || document.hidden) return;
      if (isSoftwareGl) {
        afterDraw(tick);
      } else {
        frameId = requestAnimationFrame(tick);
      }
    };

    const io =
      typeof IntersectionObserver !== 'undefined'
        ? new IntersectionObserver(
            (entries) => {
              const nextVisible = Boolean(entries[0]?.isIntersecting);
              if (nextVisible === isVisible) return;
              isVisible = nextVisible;
              if (isVisible && !document.hidden) {
                lastTime = performance.now();
                scheduleNext();
              } else {
                cancelAnimationFrame(frameId);
                clearTimeout(frameId);
                frameId = 0;
              }
            },
            { threshold: 0.05 }
          )
        : null;
    io?.observe(mount);

    const onVisibility = () => {
      if (!document.hidden && isVisible) {
        lastTime = performance.now();
        scheduleNext();
      } else {
        cancelAnimationFrame(frameId);
        clearTimeout(frameId);
        frameId = 0;
      }
    };
    document.addEventListener('visibilitychange', onVisibility);

    function afterDraw(cb: () => void) {
      const gl = renderer.getContext() as WebGL2RenderingContext;
      if (!gl || typeof gl.fenceSync !== 'function') {
        frameId = window.setTimeout(cb, 80);
        return;
      }
      const sync = gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE, 0);
      gl.flush();
      const poll = () => {
        if (disposed) {
          if (sync) gl.deleteSync(sync);
          return;
        }
        const state = sync && gl.getSyncParameter(sync, gl.SYNC_STATUS);
        if (state === gl.UNSIGNALED) {
          frameId = window.setTimeout(poll, 5);
        } else {
          if (sync) gl.deleteSync(sync);
          frameId = window.setTimeout(cb, 80);
        }
      };
      frameId = window.setTimeout(poll, 5);
    }

    const tick = () => {
      frameId = 0;
      if (disposed || !isVisible || document.hidden) return;

      const now = performance.now();
      const dt = Math.min(0.05, (now - lastTime) / 1000);
      lastTime = now;

      if (!prefersReducedMotion) {
        if (!isDragging) {
          earthGroup.rotation.y += dt * 0.028;
        }
        const cloudDrift = dt * 0.008;
        cloudMesh.rotation.y += cloudDrift;
        earthUniforms.uCloudOffset.value =
          (earthUniforms.uCloudOffset.value - cloudDrift / (Math.PI * 2)) % 1;
      }

      controls.update();
      renderer.render(scene, camera);

      scheduleNext();
    };

    if (isSoftwareGl) {
      renderer.render(scene, camera);
    }
    scheduleNext();

    return () => {
      disposed = true;
      cancelAnimationFrame(frameId);
      clearTimeout(frameId);
      document.removeEventListener('visibilitychange', onVisibility);
      io?.disconnect();
      ro.disconnect();
      controls.removeEventListener('start', onControlStart);
      controls.removeEventListener('end', onControlEnd);
      controls.dispose();

      earthGeo.dispose();
      earthMat.dispose();
      cloudGeo.dispose();
      cloudMat.dispose();
      atmoGeo.dispose();
      atmoMat.dispose();
      loadedTextures.forEach((t) => t.dispose());
      envTarget.dispose();
      renderer.dispose();
      if (renderer.domElement.parentNode === mount) {
        mount.removeChild(renderer.domElement);
      }
    };
  }, []);

  return (
    <div
      ref={mountRef}
      className="w-full h-full cursor-grab active:cursor-grabbing select-none"
      aria-label="Interactive photorealistic 3D Earth"
    />
  );
};

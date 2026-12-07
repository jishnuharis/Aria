const canvas = document.getElementById('orb-canvas');

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(60, window.innerWidth / window.innerHeight, 0.1, 100);
camera.position.z = 5;

const REFERENCE_HEIGHT = 680;
const BASE_CAMERA_Z = 5;

const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
renderer.setSize(window.innerWidth, window.innerHeight);
renderer.setPixelRatio(window.devicePixelRatio);

let viewZoom = 1, lastMood = null, reduceMotion = false;
const _m = new THREE.Vector3();
function updateCameraDistance() {
    camera.position.z = BASE_CAMERA_Z * (window.innerHeight / REFERENCE_HEIGHT) / viewZoom;
}
window.setOrbZoom = (z) => { viewZoom = z; updateCameraDistance(); }
updateCameraDistance();

function createParticleTexture() {
    const size = 64;
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = size;
    const ctx = canvas.getContext('2d');
    const gradient = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
    gradient.addColorStop(0, 'rgba(255, 255, 255, 1)');
    gradient.addColorStop(0.6, 'rgba(255, 255, 255, 0.9)');
    gradient.addColorStop(1, 'rgba(255, 255, 255, 0)');
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, size, size);
    return new THREE.CanvasTexture(canvas);
}

function createGlowTexture() {
    const size = 256;
    const c = document.createElement('canvas');
    c.width = c.height = size;
    const ctx = c.getContext('2d');
    const gradient = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
    gradient.addColorStop(0, 'rgba(255, 255, 255, 0.9)');
    gradient.addColorStop(0.3, 'rgba(255, 255, 255, 0.4)');
    gradient.addColorStop(1, 'rgba(255, 255, 255, 0)');
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, size, size);
    return new THREE.CanvasTexture(c);
}

const COOL_COLOR = new THREE.Color(0x4fd8ff);
const WARM_COLOR = new THREE.Color(0xffb35c);

const _coolHSL = {};
const _warmHSL = {};
COOL_COLOR.getHSL(_coolHSL);
WARM_COLOR.getHSL(_warmHSL);
let _warmHue = _warmHSL.h;
if (_warmHue < _coolHSL.h) _warmHue += 1;

let speedMultiplier = 1;
let currentEnergy = 0.5;
let currentCuriosity = 0.5;
let currentColor = COOL_COLOR.clone();
const targetColor = currentColor.clone();

function updateMoodVisuals(mood) {
    lastMood = mood;
    const warmthT = Math.max(0, Math.min(1, mood.warmth));

    const hue = (_coolHSL.h + (_warmHue - _coolHSL.h) * warmthT) % 1;

    const midDip = 1 - Math.sin(warmthT * Math.PI) * 0.55;
    const baseSat = _coolHSL.s + (_warmHSL.s - _coolHSL.s) * warmthT;
    const saturation = Math.max(0.25, baseSat * midDip - mood.concern * 0.3);
    
    const lightness = Math.max(0.3, Math.min(0.75, (_coolHSL.l + (_warmHSL.l - _coolHSL.l) * warmthT) + mood.energy * 0.1));

    targetColor.setHSL(hue, saturation, lightness);

    speedMultiplier = 0.5 + mood.playfulness * 0.6 + mood.energy * 0.6;
    currentEnergy = mood.energy;
    currentCuriosity = mood.curiosity ?? 0.5;
    particleMaterial.uniforms.uSize.value = 0.02 + currentCuriosity * 0.012;
    particleMaterial.uniforms.uOpacity.value = 0.28 + currentCuriosity * 0.14;

    document.documentElement.style.setProperty('--mood-rgb',
        [targetColor.r, targetColor.g, targetColor.b].map((v) => Math.round(v * 255)).join(',')
    );
    applyMoodToFix(mood);
}

const PARTICLE_COUNT = 20000;
const positions = new Float32Array(PARTICLE_COUNT * 3);
const axes = new Float32Array(PARTICLE_COUNT * 3);
const speeds = new Float32Array(PARTICLE_COUNT);
const seeds = new Float32Array(PARTICLE_COUNT);
const tints = new Float32Array(PARTICLE_COUNT);

const maxRadius = 2.2;
const CENTER_BIAS = 6.7;

for (let i = 0; i < PARTICLE_COUNT; i++) {
    const theta = Math.random() * Math.PI * 2;
    const phi = Math.acos((Math.random() * 2) - 1);
    const r = maxRadius * Math.pow(Math.random(), CENTER_BIAS) + 1.1;

    tints[i] = Math.random();

    positions[i * 3 + 0] = r * Math.sin(phi) * Math.cos(theta);
    positions[i * 3 + 1] = r * Math.sin(phi) * Math.sin(theta);
    positions[i * 3 + 2] = r * Math.cos(phi);

    let ax = Math.random() * 2 - 1;
    let ay = Math.random() * 2 - 1;
    let az = Math.random() * 2 - 1;
    const len = Math.sqrt(ax * ax + ay * ay + az * az) || 1;

    axes[i * 3 + 0] = ax / len;
    axes[i * 3 + 1] = ay / len;
    axes[i * 3 + 2] = az / len;

    speeds[i] = (Math.random() * 0.3 + 0.03) * (Math.random() < 0.5 ? -1 : 1);
    seeds[i] = Math.random();
}

const particleGeometry = new THREE.BufferGeometry()
particleGeometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
particleGeometry.setAttribute('aAxis', new THREE.BufferAttribute(axes, 3));
particleGeometry.setAttribute('aSpeed', new THREE.BufferAttribute(speeds, 1));
particleGeometry.setAttribute('aSeed', new THREE.BufferAttribute(seeds, 1));
particleGeometry.setAttribute('aTint', new THREE.BufferAttribute(tints, 1));

const particleMaterial = new THREE.ShaderMaterial({
    uniforms: {
        uMap:       { value: createParticleTexture() },
        uColor:     { value: new THREE.Color(0x4fd8ff) },
        uSize:      { value: 0.025 },
        uOpacity:   { value: 0.35 },
        uScale:     { value: 1 },
        uMotion:    { value: 0 },
        uTime:      { value: 0 },
        uRadius:    { value: 1 },
        uWobble:    { value: 0 },
        uTremor:    { value: 0 },
        uSag:       { value: 0 },
        uShimmer:   { value: 0 },
        uRippleR:   { value: 99 },
        uRippleAmp: { value: 0 },
        uColor2:    { value: new THREE.Color(0x4fd8ff) },
        uMouse:     { value: new THREE.Vector3(99, 99, 0) },
        uMouseAmt:  { value: 0 },
    },
    vertexShader: `
        attribute vec3 aAxis;
        attribute float aSpeed;
        attribute float aSeed;
        uniform float uMotion, uTime, uSize, uScale, uRadius, uWobble, uTremor, uSag, uShimmer, uRippleR, uRippleAmp;
        attribute float aTint; varying float vTint;
        uniform vec3 uMouse; uniform float uMouseAmt;

        void main() {
            float th = aSpeed * uMotion;
            float c = cos(th);
            float s = sin(th);
            vec3 p = position * c + cross(aAxis, position) * s + aAxis * dot(aAxis, position) * (1.0 - c);

            float r = length(p);
            vec3 n = p / max(r, 0.0001);
            float k = uRadius;
            k += sin(uTime * 2.2 + aSeed * 6.2831 + n.y * 3.0) * 0.12 * uWobble;
            float d = r - uRippleR;
            k += exp(-d * d * 10.0) * uRippleAmp;
            k += sin(uTime * 45.0 + aSpeed * 91.0) * 0.03 * uTremor;
            p = n * r * k;
            p.y -= uSag * 0.25;
            vec2 dm = p.xy - uMouse.xy;
            float dd = length(dm);
            float push = exp(-dd * dd * 6.0) * uMouseAmt * 0.18;
            vec2 away = dm / max(dd, 0.001);
            p.xy += away * push + vec2(-away.y, away.x) * push * 0.3;
            vTint = aTint;

            vec4 mv = modelViewMatrix * vec4(p, 1.0);
            gl_Position = projectionMatrix * mv;
            float sz = uSize * (1.0 + uShimmer * 0.6 * sin(uTime * 30.0 + aSeed * 40.0));
            gl_PointSize = sz * uScale / -mv.z;
        }
    `,
    fragmentShader: `
        uniform sampler2D uMap;
        uniform vec3 uColor, uColor2;
        uniform float uOpacity;
        varying float vTint;
        void main() {
            gl_FragColor = texture2D(uMap, gl_PointCoord) * vec4(mix(uColor, uColor2, vTint), uOpacity);
        }
    `,
    transparent: true,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
});

function updateParticleScale() {
    particleMaterial.uniforms.uScale.value = renderer.domElement.height * 0.5;
}
updateParticleScale();


const particles = new THREE.Points(particleGeometry, particleMaterial);
particles.frustumCulled = false;
scene.add(particles);

const QUALITY = { count: PARTICLE_COUNT, pr: Math.min(window.devicePixelRatio, 2), mode: 'auto' };
let perfAcc = 0, perfFrames = 0, perfSlow = 0;
function applyQuality() {
    particleGeometry.setDrawRange(0, QUALITY.count);
    renderer.setPixelRatio(QUALITY.pr);
    renderer.setSize(window.innerWidth, window.innerHeight);
    updateParticleScale();
}
function perfTick(rawDt) {
    if (rawDt > 0.5 || QUALITY.mode !== 'auto' || quiet > 0.5) { perfAcc = perfFrames = 0; return; }
    perfAcc += rawDt; perfFrames++;
    if (perfAcc < 2) return;
    const fps = perfFrames / perfAcc;
    perfAcc = perfFrames = 0;
    if (fps >= 40) { perfSlow = 0; return; }
    if (++perfSlow < 2) return;
    perfSlow = 0;
    if (QUALITY.pr > 0.75) QUALITY.pr  = Math.max(0.75, QUALITY.pr * 0.8);
    else QUALITY.count = Math.max(6000, Math.floor(QUALITY.count * 0.75));
    applyQuality();
};
window.setOrbPref = (mode, reduce) => {
    reduceMotion = !!reduce;
    QUALITY.mode = mode;
    const dpr = Math.min(window.devicePixelRatio, 2);
    QUALITY.count = mode === 'low' ? 8000 : PARTICLE_COUNT;
    QUALITY.pr = mode === 'low' ? 1 : dpr;
    if (reduceMotion) QUALITY.count = Math.min(QUALITY.count, 8000);
    applyQuality();
}

const burstParticles = [];
const burstGeometry = new THREE.BufferGeometry();
const burstMaxCount = 200;
const burstPositions = new Float32Array(burstMaxCount * 3);
burstGeometry.setAttribute('position', new THREE.BufferAttribute(burstPositions, 3));
const burstMaterial = new THREE.PointsMaterial({
    map: createParticleTexture(),
    color: 0x4fd8ff,
    size: 0.05,
    transparent: true,
    opacity: 1,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
});
const burstPoints = new THREE.Points(burstGeometry, burstMaterial);
scene.add(burstPoints);

function spawnBurst() {
    shockT = 0;
    shockMat.color.copy(currentColor);
    if (window.lookAt) window.lookAt(0, 0, 2.5);
    for (let i = 0; i < 40; i++) {
        const theta = Math.random() * Math.PI * 2;
        const phi = Math.acos((Math.random() * 2) - 1);
        burstParticles.push({
            x: 0, y: 0, z: 0,
            vx: Math.sin(phi) * Math.cos(theta) * 1.5,
            vy: Math.sin(phi) * Math.sin(theta) * 1.5,
            vz: Math.cos(phi) * 1.5,
            life: 1.0,
        });
    }
}

let isThinking = false;
function setThinkingVisual(active) {
    isThinking = active;
}

window.spawnBurst = spawnBurst;
window.setThinkingVisual = setThinkingVisual;

const coreGeometry = new THREE.SphereGeometry(0.32, 32, 32);
const coreMaterial = new THREE.MeshBasicMaterial({
    color: 0x4fd8ff,
    transparent: true,
    opacity: 0.9,
});
const core = new THREE.Mesh(coreGeometry, coreMaterial);
scene.add(core);

const coreGlowMaterial = new THREE.SpriteMaterial({
    map: createGlowTexture(),
    color: 0x4fd8ff,
    transparent: true,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
});
const coreGlow = new THREE.Sprite(coreGlowMaterial);
coreGlow.scale.set(1.6, 1.6, 1);
scene.add(coreGlow);

const ringMaterials = [];
const rings = [];

function makeRing(radius, tube, tiltX, tiltY, speed) {
    const geo = new THREE.TorusGeometry(radius, tube, 8, 128);
    const mat = new THREE.MeshBasicMaterial({
        color: 0x4fd8ff,
        transparent: true,
        opacity: 0.55,
    });
    const mesh = new THREE.Mesh(geo, mat);
    mesh.rotation.x = tiltX;
    mesh.rotation.y = tiltY;
    mesh.userData.spinSpeed = speed;
    scene.add(mesh);
    ringMaterials.push(mat);
    rings.push(mesh);
    return mesh;
}

makeRing(1.15, 0.006, Math.PI / 2.3, 0, 0.15);
makeRing(1.35, 0.005, Math.PI / 3.5, Math.PI / 5, -0.22);
makeRing(1.55, 0.007, 0, Math.PI / 2.1, 0.1);

const arcs = [];

function makeArc(radius, tube, arcLength, tiltX, tiltY, speed) {
    const geo = new THREE.TorusGeometry(radius, tube, 6, 64, arcLength);
    const mat = new THREE.MeshBasicMaterial({
        color: 0x4fd8ff,
        transparent: true,
        opacity: 0.8,
    });
    const mesh = new THREE.Mesh(geo, mat);
    mesh.rotation.x = tiltX;
    mesh.rotation.y = tiltY;
    mesh.userData.spinSpeed = speed;
    scene.add(mesh);
    ringMaterials.push(mat);
    arcs.push(mesh);
    return mesh;
}

makeArc(1.42, 0.009, Math.PI * 0.6, Math.PI / 4, Math.PI / 6, 0.35);
makeArc(1.68, 0.008, Math.PI * 0.4, -Math.PI / 5, Math.PI / 2.5, -0.3);

const shockMat = new THREE.MeshBasicMaterial({ color: 0x4fd8ff, transparent: true, opacity: 0, blending: THREE.AdditiveBlending, depthWrite: false });
const shock = new THREE.Mesh(new THREE.TorusGeometry(1, 0.012, 6, 96), shockMat);
shock.rotation.x = Math.PI / 2.4;
scene.add(shock);
let shockT = 1;

const beaconMat = new THREE.MeshBasicMaterial({ color: 0xffab40, transparent: true, opacity: 0, depthWrite: false });
const beacon = new THREE.Mesh(new THREE.TorusGeometry(1.8, 0.014, 6, 96, Math.PI * 1.2), beaconMat);
beacon.rotation.x = Math.PI / 2.8;
scene.add(beacon);
let approvalCount = 0;
window.setApprovalVisual = (n) => { approvalCount = n | 0; };

const mouse = { x: 0, y: 0 };
window.addEventListener('mousemove', (e) => {
    mouse.x = (e.clientX / window.innerWidth - 0.5) * 2;
    mouse.y = (e.clientY / window.innerHeight - 0.5) * 2;
});

let isWorking = false, isListening = false;
let voice = 0, voiceTarget = 0, lastVoiceT = 0;
window.setVoiceLevel = (v) => {
    if (v - voiceTarget > 0.25) { rippleR = 1.0; rippleAmp = (0.08 + v * 0.14) * SPEAK; shimmerEnv = 0.4 * SPEAK; }
    voiceTarget = v; lastVoiceT = performance.now();
};
window.setWorkingVisual = (on, name) => { isWorking = !!on; if (on && name === 'what_do_you_know') window.orbRecall(12); };
window.setListeningVisual = (on) => { isListening = !!on; };

const EVENT_COLORS = { mail: 0xffab40, approved: 0x7dff9b, failed: 0xff5c5c, denied: 0xff9a9a };
window.orbEvent = (kind) => {
    bloom = 1;
    shockT = 0;
    if (EVENT_COLORS[kind]) shockMat.color.set(EVENT_COLORS[kind]);
    else shockMat.color.copy(currentColor);
};

const sats = {
    mail: { color: 0x9be8ff, radius: 1.95, speed: 0.9, side: 1, n: 0 },
    jobs: { color: 0x7dff9b, radius: 2.1, speed: -0.6, side: -1, n: 0 },
};
Object.values(sats).forEach((s) => {
    s.sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: createGlowTexture(), color: s.color,
        transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, opacity: 0 }));
    scene.add(s.sprite);
});
window.setOrbCounts = (c) => { sats.mail.n = c.mail | 0; sats.jobs.n = c.jobs | 0; approvalCount = c.approvals | 0; };

let lastMouseT = performance.now();
window.addEventListener('mousemove', () => { lastMouseT = performance.now(); });

const pupil = new THREE.Sprite(new THREE.SpriteMaterial({ map: createGlowTexture(), color: 0xffffff,
    transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, opacity: 0.95 }));
pupil.scale.set(0.2, 0.2, 1);
scene.add(pupil);
const WHITE = new THREE.Color(0xffffff);
const gaze = { x: 0, y: 0, tx: 0, ty: 0, hold: 0, nextSaccade: 0 };
let blinkT = 9, nextBlink = 3;
window.lookAt = (x, y, secs = 2) => { gaze.tx = x; gaze.ty = y; gaze.hold = performance.now() + secs * 1000; };

const clock = new THREE.Clock();

let is_sleeping = false;
function setSleepingVisual(active) {
    const was = is_sleeping;
    is_sleeping = active;
    document.body.classList.toggle('sleeping', !!active);
    if (was && !active) { window.orbGesture('stretch'); wakeFlash = 1; }
}
window.setSleepingVisual = setSleepingVisual;

let isSpeaking = false;
function setSpeakingVisual(active) {
    isSpeaking = active;
}
window.setSpeakingVisual = setSpeakingVisual;

let quietTarget = 0, quiet = 0, quietLock = false, frameN = 0;
let blurAt = 0;
const setQuiet = (on) => { quietTarget = (on || quietLock) ? 1 : 0; };
window.setQuietVisual = setQuiet;
window.addEventListener('blur', () => { blurAt = Date.now(); setQuiet(true); });
window.addEventListener('focus', () => {
    setQuiet(false);
    if (blurAt && Date.now() - blurAt > 20 * 60 * 1000 && !is_sleeping) { window.orbGesture('perk'); window.setExpression('soft'); }
    blurAt = 0;
});
window.addEventListener('keydown', (e) => {
    if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === 'q') { quietLock = !quietLock; setQuiet(quietLock); };
});

let motionT = 0;
const SPEAK = 0.5;

const FX_KEYS = ['tight', 'bounce', 'tremor', 'sag', 'shimmer', 'radius', 'squint', 'wide', 'lid', 'slow'];
const fx = {}, baseFx = {};
FX_KEYS.forEach((k) => { fx[k] = baseFx[k] = (k === 'radius' ? 1 : 0); });
let fxTint = 0;
const tintColor = new THREE.Color(0xffffff);
const _shown = new THREE.Color();

let glowBase = 1.6, gazeGain = 0.35, curiosityLevel = 0.5;
let gazeRotX = 0, gazeRotY = 0, curiEnv = 0, listenEnv = 0;
let micTarget = 0, micSmooth = 0, lastMicT = 0;
let rippleR = 99, rippleAmp = 0, shimmerEnv = 0, fakeRippleAt = 0;
window.setMicLevel = (v) => { micTarget = v; lastMicT = performance.now(); };

const EXPRESSIONS = {
    amused:     { hold: 1.8, bounce: 0.8, squint: 0.7, shimmer: 0.25, radius: 0.04, color: 0xffd27a },
    soft:       { hold: 2.6, squint: 0.5, slow: 1, sag: 0.15, radius: -0.02, color: 0xff9fc4, look: [-0.3, -0.35] },
    surprised:  { hold: 1.0, wide: 1, radius: 0.12, shimmer: 0.4, color: 0xffffff },
    wary:       { hold: 2.2, tight: 0.7, tremor: 0.45, wide: 0.3, color: 0x9aa8ff },
    thoughtful: { hold: 2.0, lid: 0.25, tight: 0.2, look: [-0.55, 0.5] },
    sad:        { hold: 2.6, sag: 0.8, lid: 0.45, radius: -0.06, look: [-0.4, -0.55] },
    upset:      { hold: 1.2, tight: 0.5, tremor: 0.3, color: 0xff5c5c },
    proud:      { hold: 2.0, radius: 0.06, wide: 0.2, color: 0xffb35c },
};
let expr = null, exprT = 0, exprStr = 1;

window.setExpression = (name, strength = 1) => {
    const e = EXPRESSIONS[name];
    if (!e) return;
    expr = e; exprT = 0; exprStr = strength;
    if (e.color !== undefined) tintColor.set(e.color);
    if (e.look) window.lookAt(e.look[0], e.look[1], e.hold);
};

function exprEnvelope() {
    if (!expr) return 0;
    const attack = Math.min(1, exprT / 0.15);
    const release = Math.max(0, Math.min(1, (exprT - expr.hold) / 0.9));
    if (release >= 1) { expr = null; return 0; }
    return attack * (1 - release) * exprStr;
}

const GESTURES = {
    nod:     { dur: 0.7,  f: (u) => ({ rx: 0.22 * Math.sin(u * Math.PI * 2) * (1 - u) }) },
    mm:      { dur: 0.45, f: (u) => ({ rx: 0.10 * Math.sin(u * Math.PI * 2) * (1 - u) }) },
    shake:   { dur: 0.8,  f: (u) => ({ ry: 0.30 * Math.sin(u * Math.PI * 4) * (1 - u) }) },
    hmm:     { dur: 1.2,  f: (u) => ({ ry: -0.15 * Math.sin(u * Math.PI), rx: 0.08 * Math.sin(u * Math.PI) }) },
    perk:    { dur: 0.6,  f: (u) => { const b = Math.sin(u * Math.PI); return { dy: 0.18 * b, s: 0.08 * b }; } },
    flinch:  { dur: 0.6,  f: (u) => { const e = Math.exp(-u * 6); return { dz: -0.35 * e, s: -0.12 * e, tr: e }; } },
    sigh:    { dur: 1.8,  f: (u) => { const b = Math.sin(u * Math.PI); return { s: -0.08 * b, dy: -0.12 * b, sag: b }; } },
    laugh:   { dur: 1.3,  f: (u) => { const b = Math.abs(Math.sin(u * Math.PI * 6)) * (1 - u); return { s: 0.07 * b, dy: 0.06 * b }; } },
    stretch: { dur: 1.6,  f: (u) => { const b = Math.sin(u * Math.PI); return { dy: 0.2 * b, s: 0.1 * b, rx: -0.12 * b }; } },
};
const GESTURE_EXPR = { laugh: 'amused', sigh: 'sad', hmm: 'thoughtful', flinch: 'upset' };
let gest = null, gestT = 0, lastGest = { name: '', at: 0 };
let gOff = { rx: 0, ry: 0, dx: 0, dy: 0, dz: 0, s: 0, sag: 0, tr: 0}

window.orbGesture = (name) => {
    const g = GESTURES[name];
    if (!g) return;
    const now = performance.now();
    if (lastGest.name === name && now - lastGest.at < 1200) return;
    lastGest = { name, at: now};
    gest = g; gestT = 0;
    if (GESTURE_EXPR[name]) window.setExpression(GESTURE_EXPR[name]);
};

function gestureOffsets(dt) {
    const z = { rx: 0, ry: 0, dx: 0, dy: 0, dz: 0, s: 0, sag: 0, tr: 0};
    if (!gest) return z;
    gestT += dt;
    const u = gestT / gest.dur;
    if (u >= 1) { gest = null; return z; }
    return Object.assign(z, gest.f(u));
}

let prevMood = null;
function applyMoodToFix(m) {
    const curi = m.curiosity ?? 0.5;
    baseFx.tight    = m.concern * 0.7;
    baseFx.bounce   = Math.max(0, m.playfulness - 0.4) * 1.2;
    baseFx.tremor   = Math.max(0, m.concern - 0.5) * 0.8;
    baseFx.sag      = Math.max(0, 0.35 - m.energy) * 1.5;
    glowBase        = 1.6 * (0.9 + 0.3 * m.warmth);
    gazeGain        = 0.35 * (1 + Math.max(0, curi - 0.5) * 1.6);
    curiosityLevel  = curi;

    if (prevMood) {
        const dW = m.warmth - prevMood.warmth;
        const dC = m.concern - prevMood.concern;
        const dP = m.playfulness - prevMood.playfulness;
        const dE = m.energy - prevMood.energy;
        if (dW <= -0.08)     { window.orbGesture('flinch'); }
        else if (dC >= 0.08) { window.setExpression('soft'); window.orbGesture('nod'); }
        else if (dP >= 0.08) { window.setExpression('amused'); window.orbGesture('perk'); }
        else if (dE >= 0.10) { window.setExpression('proud'); window.orbGesture('perk'); }
    }
    prevMood = { ...m };
}

const EXPR_RULES = [
    [/\b(ha(ha)+|hehe+|lol|lmao)\b|😂|😆|🤣/i, 'amused'],
    [/\b(wow|whoa|no way)\b|\?!|😮|😲/i, 'surprised'],
    [/\b(sorry|i'm here|here for you|take your time|proud of you)\b|🥺|🤍|💙/i, 'soft'],
    [/\b(careful|warning|worried|risky|dangerous)\b|⚠/i, 'wary'],
    [/\b(hmm+|let me think|not sure|i wonder)\b|🤔/i, 'thoughtful'],
    [/\b(unfortunately|ugh|sigh|that sucks)\b|😔|😞|😢/i, 'sad'],
    [/👀|🤯|😱|🤨/i, 'surprised'],
    [/🎉|🔥|💯|👍/i, 'proud'],
    [/❤|🥰|😍|🤗/i, 'soft'],
];
const EXPR_GESTURE = { surprised: 'perk', soft: 'nod' };
window.expressFromText = (text) => {
    const head = String(text || '').slice(0, 220);
    for (const [re, name] of EXPR_RULES) {
        if (re.test(head)) {
            window.setExpression(name);
            if (EXPR_GESTURE[name]) window.orbGesture(EXPR_GESTURE[name]);
            return name;
        }
    }
    return null;
};

window.addEventListener('keydown', (e) => {
    if (!(e.ctrlKey && e.altKey)) return;
    const ex = ['amused', 'soft', 'surprised', 'wary', 'thoughtful', 'sad', 'upset', 'proud'];
    const ge = { n: 'nod', s: 'shake', p: 'perk', f: 'flinch', g: 'sigh', l: 'laugh', m: 'mm', h: 'hmm' };
    const k = e.code.startsWith('Key') ? e.code.slice(3).toLowerCase()
            : e.code.startsWith('Digit') ? e.code.slice(5) : e.key.toLowerCase();
    e.preventDefault();
    if (k >= '1' && k <= '8') window.setExpression(ex[+k - 1]);
    else if (ge[k]) window.orbGesture(ge[k]);
});

let wakeFlash = 0, sleepEnv = 0, workEnv = 0, hoverEnv = 0, hoverTarget = 0, bloom = 0;
let closeness = 0.2, tension = 0, growthDays = 0;

const RECALL_MAX = 60, recallPos = new Float32Array(RECALL_MAX * 3).fill(9999), recallList = [];
const recallGeo = new THREE.BufferGeometry();
recallGeo.setAttribute('position', new THREE.BufferAttribute(recallPos, 3));
const recallMat = new THREE.PointsMaterial({ map: createParticleTexture(), size: 0.07, transparent: true,
    opacity: 0.9, blending: THREE.AdditiveBlending, depthWrite: false
});
const recallPts = new THREE.Points(recallGeo, recallMat);
recallPts.frustumCulled = false;
scene.add(recallPts);
window.orbRecall = (n = 8) => {
    if (reduceMotion) return;
    for (let i = 0; i < Math.min(n, 20) && recallList.length < RECALL_MAX; i++) {
        const th = Math.random() * 6.283, ph = Math.acos(Math.random() * 2 - 1);
        recallList.push({ x: 2.4 * Math.sin(ph) * Math.cos(th), y: 2.4 * Math.sin(ph) * Math.sin(th), z: 2.4 * Math.cos(ph), t: -i * 0.07 });
    }
};

const probeMat = new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0, depthWrite: false, blending: THREE.AdditiveBlending });
const probe = new THREE.Mesh(new THREE.TorusGeometry(1.25, 0.012, 6, 48, Math.PI * 0.28), probeMat);
probe.rotation.x = Math.PI / 2.6;
scene.add(probe);

const rimMat = new THREE.ShaderMaterial({
    uniforms: { uColor: { value: new THREE.Color(0x4fd8ff) }, uAmt: { value: 0.22 } },
    vertexShader: 'varying vec3 vN; varying vec3 vV; void main(){ vec4 mv = modelViewMatrix * vec4(position,1.0); vN = normalize(normalMatrix * normal); vV = normalize(-mv.xyz); gl_Position = projectionMatrix * mv; }',
    fragmentShader: 'uniform vec3 uColor; uniform float uAmt; varying vec3 vN; varying vec3 vV; void main(){ float f = pow(1.0 - abs(dot(vN, vV)), 3.0); gl_FragColor = vec4(uColor, f * uAmt); }',
    transparent: true, blending: THREE.AdditiveBlending, depthWrite: false,
});
scene.add(new THREE.Mesh(new THREE.SphereGeometry(1.5, 48, 48), rimMat));

const AMBER = new THREE.Color(0xffab40), RED = new THREE.Color(0xff5c5c);
const provArcs = ['groq', 'gemini', 'ollama'].map((name, i) => {
    const mat = new THREE.MeshBasicMaterial({ color: 0x4fd8ff, transparent: true, opacity: 0.18, depthWrite: false });
    const mesh = new THREE.Mesh(new THREE.TorusGeometry(1.74, 0.014, 6, 32, Math.PI * 2 / 3 - 0.35), mat);
    mesh.rotation.x = Math.PI / 2.2;
    mesh.rotation.z = i * Math.PI * 2 / 3;
    scene.add(mesh);
    return { name, mat, state: 'ok' };
});
window.setProviderHealth = (h) => provArcs.forEach((a) => { a.state = h[a.name] || 'ok'; });

const growth = [];
window.setOrbRelationship = (rel, days) => {
    closeness = rel.closeness ?? 0.2; tension = rel.tension ?? 0; growthDays = days | 0;
    const want = Math.min(4, Math.floor(growthDays / 30));
    while (growth.length < want) {
        const i = growth.length;
        const mat = new THREE.MeshBasicMaterial({ color: 0x4fd8ff, transparent: true, opacity: 0.18, depthWrite: false });
        const m = new THREE.Mesh(new THREE.TorusGeometry(0.62 + i * 0.09, 0.004, 6, 96), mat);
        m.rotation.set(0.6 + i * 0.7, i * 0.9, 0);
        scene.add(m);
        growth.push({ m, mat });
    }
};

const hoverE1 = document.getElementById('orb-hover');
hoverE1.addEventListener('mouseenter', () => { hoverTarget = 1; });
hoverE1.addEventListener('mouseleave', () => { hoverTarget = 0; });
let downAt = null, petting = false, petTimer = null;
const pokeLog = [];
hoverE1.addEventListener('mousedown', (e) => {
    downAt = { x: e.clientX, y: e.clientY, t: performance.now() };
    clearTimeout(petTimer);
    petTimer = setTimeout(() => { if (downAt && !is_sleeping) startPet(); }, 350);
});
window.addEventListener('mousemove', (e) => {
    if (downAt && !petting && Math.hypot(e.clientX - downAt.x, e.clientY - downAt.y) > 5) clearTimeout(petTimer);
});
window.addEventListener('mouseup', (e) => {
    clearTimeout(petTimer);
    if (!downAt) return;
    const moved = Math.hypot(e.clientX - downAt.x, e.clientY - downAt.y), held = performance.now() - downAt.t;
    downAt = null;
    if (petting) { endPet(); return; }
    if (moved < 5 && held < 350) window.orbPoke();
});
window.addEventListener('blur', () => {
    clearTimeout(petTimer);
    downAt = null;
    if (petting) endPet();
});

function startPet() {
    petting = true;
    window.setExpression('soft', 1);
    window.orbGesture('mm');
}
function endPet() {
    petting = false;
    pokeLog.length = 0;
    window.orbGesture('nod');
}

window.orbPoke = () => {
    if (is_sleeping) { window.orbGesture('mm'); return; }
    const now = performance.now();
    while (pokeLog.length && now - pokeLog[0] > 6000) pokeLog.shift();
    pokeLog.push(now);
    const n = pokeLog.length;
    const m = lastMood || { warmth: 0.5, playfulness: 0.5, concern: 0 };
    if (m.warmth < 0.3 || m.concern > 0.7 || n >= 7) {
        window.setExpression('upset');
        window.orbGesture('flinch');
    } else if (n >= 5) {
        window.setExpression('wary');
        window.orbGesture('shake');
    } else if (n >= 3) {
        window.setExpression('surprised');
        window.orbGesture('perk');
    } else if (m.playfulness > 0.55) {
        window.orbGesture('laugh');
    } else {
        window.orbGesture('perk');
    }
    shockT = 0; shockMat.color.copy(currentColor);
    rippleR = 1.0; rippleAmp = 0.1 + Math.min(n, 6) * 0.02;
};

let tickle = 0, lastMX = null, lastMY = 0, lastTickleAt = 0;
hoverE1.addEventListener('mousemove', (e) => {
    if (lastMX !== null && !downAt) tickle += Math.hypot(e.clientX - lastMX, e.clientY - lastMY) * 0.02;
    lastMX = e.clientX; lastMY = e.clientY;
});
hoverE1.addEventListener('mouseleave', () => { lastMX = null; });

let lastInputT = performance.now(), nextIdleAct = 0, drowsy = 0;
['mousemove', 'mousedown', 'keydown', 'wheel', 'touchstart'].forEach((ev) => {
    window.addEventListener(ev, () => {
        const now = performance.now(), away = (now - lastInputT) / 1000;
        lastInputT = now;
        if (away >= 90 && !is_sleeping) window.orbWelcomeBack(away);
    }, { passive: true });
});

window.orbWelcomeBack = (secs) => {
    if (secs >= 20 * 60)     { window.orbGesture('stretch'); window.setExpression('soft'); }
    else if (secs >= 5 * 60) { window.orbGesture('perk'); window.setExpression('soft', 0.8); }
    else                     { window.orbGesture('perk'); }
    wakeFlash = Math.max(wakeFlash, 0.4);
};

function idleAct(d) {
    const r = Math.random();
    if (r < 0.45)                   window.lookAt((Math.random() * 2 - 1) * 0.9, (Math.random() * 2 - 1) * 0.6, 1.2 + Math.random() * 1.5);
    else if (r < 0.65)              window.orbGesture('hmm');
    else if (r < 0.80)              window.setExpression('thoughtful');
    else if (r < 0.92 && d > 0.3)   window.orbGesture('sigh');
    else                            window.orbGesture('mm');
}

window.setOrbAccent = (hex) => {
    COOL_COLOR.set(hex); COOL_COLOR.getHSL(_coolHSL);
    _warmHue = _warmHSL.h; if (_warmHue < _coolHSL.h) _warmHue += 1;
    if (lastMood) updateMoodVisuals(lastMood);
};

function tickExtras(dt, sleepFactor) {
    const U = particleMaterial.uniforms, t = clock.elapsedTime, k = (v) => Math.min(1, dt * v);
    workEnv += ((isWorking ? 1 : 0) - workEnv) * k(6);
    sleepEnv += ((is_sleeping ? 1 : 0) - sleepEnv) * k(1.5);
    hoverEnv += (hoverTarget - hoverEnv) * k(5);
    wakeFlash *= Math.exp(-dt * 2.2);
    bloom *= Math.exp(-dt * 3);

    tickle *= Math.exp(-dt * 2.5);
    if (tickle > 7 && !is_sleeping && !petting && performance.now() - lastTickleAt > 4000) {
        lastTickleAt = performance.now(); tickle = 0;
        window.setExpression('amused');
        window.orbGesture('laugh');
        shimmerEnv = 0.6;
    }

    const idleS = (performance.now() - lastInputT) / 1000;
    const calmNow = !isSpeaking && !isListening && !isWorking && !isThinking && !is_sleeping && !petting;
    const drowsyTarget = calmNow ? Math.min(1, Math.max(0, (idleS - 240) / 360)) : 0;
    drowsy += (drowsyTarget - drowsy) * k(0.5);
    baseFx.lid = 0.35 * drowsy;
    baseFx.slow = drowsy;
    if (calmNow && idleS > 45 && performance.now() > nextIdleAct) {
        nextIdleAct = performance.now() + (9000 + Math.random() * 16000) * (1 + drowsy);
        idleAct(drowsy);
    }

    probe.visible = workEnv > 0.02;
    probe.rotation.z += dt * 5 * workEnv;
    probeMat.opacity = 0.85 * workEnv;
    probeMat.color.copy(_shown).lerp(WHITE, 0.4);

    for (let i = recallList.length - 1; i >= 0; i--) { recallList[i].t += dt / 1.1; if (recallList[i].t >= 1) recallList.splice(i, 1); }
    for (let i = 0; i < RECALL_MAX; i++) {
        const p = recallList[i];
        if (p && p.t >= 0) { const e = 1 - p.t * p.t * (3 - 2 * p.t); recallPos[i * 3] = p.x * e; recallPos[i * 3 + 1] = p.y * e; recallPos[i * 3 + 2] = p.z * e; }
        else recallPos[i * 3] = 9999;
    }
    recallGeo.attributes.position.needsUpdate = true;
    recallMat.color.copy(_shown).lerp(WHITE, 0.5);

    rimMat.uniforms.uColor.value.copy(_shown);
    rimMat.uniforms.uAmt.value = 0.22 + 0.2 * (isSpeaking ? voice : 0) + 0.3 * bloom + 0.25 * wakeFlash;
    U.uColor2.value.copy(_shown).offsetHSL(0.07, 0, 0.05);

    provArcs.forEach((a) => {
        if (a.state === 'cool') { a.mat.color.copy(AMBER); a.mat.opacity = 0.35 + 0.3 * Math.sin(t * 6); }
        else if (a.state === 'off') { a.mat.color.copy(RED); a.mat.opacity = 0.18; }
        else { a.mat.color.copy(_shown); a.mat.opacity = 0.5; }
    });
    growth.forEach((g, i) => { g.mat.color.copy(_shown); g.m.rotation.z += dt * 0.05 * (i + 1) * sleepFactor; });

    const halfH = Math.tan(Math.PI / 6) * camera.position.z;
    _m.set(mouse.x * halfH * camera.aspect, -mouse.y * halfH, 0);
    particles.updateWorldMatrix(true, false);
    particles.worldToLocal(_m);
    U.uMouse.value.copy(_m);
    const want = (!is_sleeping && !reduceMotion && curiEnv > 0.05) ? 1 : 0;
    U.uMouseAmt.value += (want - U.uMouseAmt.value) * k(4);
}

function animate() {
    requestAnimationFrame(animate);
    if (document.hidden) return;
    if (quiet > 0.95 && (frameN++ & 1)) return;
    const rawDt = clock.getDelta(), dt = Math.min(rawDt, 0.05);
    perfTick(rawDt);
    quiet += (quietTarget - quiet) * Math.min(1, dt * 2);
    const calm = (1 - 0.65 * quiet) * (reduceMotion ? 0.4 : 1);

    voice += (voiceTarget - voice) * Math.min(1, dt * 14);

    const env = exprEnvelope();
    exprT += dt;

    if (petting) {
        if (expr !== EXPRESSIONS.soft) window.setExpression('soft');
        else exprT = Math.min(exprT, 0.4);
        shimmerEnv = Math.max(shimmerEnv, 0.18);
    }

    gOff = gestureOffsets(dt);
    const ek = 1 - Math.exp(-dt * 6);
    FX_KEYS.forEach((k) => {
        const add = (expr && expr[k] !== undefined) ? expr[k] * env : 0;
        fx[k] += (baseFx[k] + add - fx[k]) * ek;
    });
    fxTint += (((expr && expr.color !== undefined) ? env : 0) - fxTint) * (1 - Math.exp(-dt * 4));
    if (performance.now() - lastMicT > 400) micTarget = 0;
    micSmooth += (micTarget - micSmooth) * Math.min(1, dt * 12);
    listenEnv += ((isListening && !isSpeaking ? 1 : 0) - listenEnv) * Math.min(1, dt * 3);
    curiEnv += (((performance.now() - lastMouseT < 6000) ? 1 : 0) - curiEnv) * Math.min(1, dt * 2);

    currentColor.lerp(targetColor, Math.min(1, dt * 1.2));
    _shown.copy(currentColor).lerp(tintColor, fxTint * 0.6);
    coreMaterial.color.copy(_shown);
    coreGlowMaterial.color.copy(_shown);
    particleMaterial.uniforms.uColor.value.copy(_shown);
    ringMaterials.forEach(m => m.color.copy(_shown));

    const sleepFactor = (is_sleeping ? 0.15 : 1) * calm;
    const thinkingBoost = isThinking ? 2.2 : 1;
    const workBoost = isWorking ? 3 : 1;
    const flicker = isThinking ? 0.6 + Math.sin(clock.elapsedTime * 8) * 0.3 : null;
    const realVoice = performance.now() - lastVoiceT < 300;
    const speakingNow = isSpeaking && (performance.now() - lastVoiceT < 900);
    const speakBoost = speakingNow ? 1.6 : 1;
    const talk = isSpeaking ? voice : 0;

    rings.forEach((r, i) => {
        r.scale.setScalar(1 + talk * 0.06 + fx.bounce * 0.03 * Math.sin(clock.elapsedTime * 5 + i));
        r.rotation.z += r.userData.spinSpeed * dt * speedMultiplier * sleepFactor * speakBoost + (Math.random() - 0.5) * tension * 0.03;
        ringMaterials[i].opacity = (flicker !== null ? flicker : 0.55) * (is_sleeping ? 0.4 : 1) * (0.75 + 0.5 * closeness);
    });
    arcs.forEach((a, i) => {
        a.scale.setScalar(1 + talk * 0.06 + fx.bounce * 0.03 * Math.sin(clock.elapsedTime * 5 + i));
        a.rotation.z += a.userData.spinSpeed * dt * speedMultiplier * thinkingBoost * workBoost * sleepFactor * speakBoost;
        ringMaterials[rings.length + i].opacity = (flicker !== null ? flicker : 0.8) * (is_sleeping ? 0.4 : 1);
    });

    motionT += dt * speedMultiplier * thinkingBoost * sleepFactor;
    const U = particleMaterial.uniforms;
    U.uMotion.value = motionT;
    U.uTime.value = clock.elapsedTime

    if (rippleAmp > 0.002) { rippleR += dt * 3.2; rippleAmp *= Math.exp(-dt * 3.5); }
    else { rippleAmp = 0; rippleR = 99; }
    shimmerEnv *= Math.exp(-dt * 6);

    U.uRadius.value     = fx.radius * (1 - 0.10 * fx.tight) + talk * 0.05 - listenEnv * (0.015 + micSmooth * 0.08);
    U.uWobble.value     = fx.bounce;
    U.uTremor.value     = Math.max(fx.tremor, gOff.tr * 0.6);
    U.uSag.value        = Math.min(1, fx.sag + gOff.sag + sleepEnv * 0.6);
    U.uShimmer.value    = Math.max(fx.shimmer, shimmerEnv);
    U.uRippleR.value     = rippleR;
    U.uRippleAmp.value  = rippleAmp;

    const pulseRate = isThinking ? 6 : (speakingNow ? 5 : 2.4);
    const pulseSize = (isThinking ? 0.12 : (speakingNow ? 0.1 : 0.06)) * calm;
    const pulse = 1 + Math.sin(clock.elapsedTime * pulseRate) * pulseSize * (0.3 + currentEnergy);
    const vp = pulse * (1 + (realVoice ? voice * 0.22 : 0));
    core.scale.set(vp, vp, vp);
    coreGlow.scale.set(glowBase * pulse + talk * 0.6 * SPEAK, glowBase * pulse + talk * 0.6 * SPEAK, 1);
    coreMaterial.opacity = (isThinking ? 0.7 + Math.sin(clock.elapsedTime * 10) * 0.3 : 0.9) * (is_sleeping ? 0.5 : 1);

    for (let i = burstParticles.length - 1; i >= 0; i--) {
        const p = burstParticles[i];
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        p.z += p.vz * dt;
        p.life -= dt * 1.2;
        if (p.life <= 0) burstParticles.splice(i, 1);
    }
    for (let i = 0; i < burstMaxCount; i++) {
        if (i < burstParticles.length) {
            burstPositions[i * 3 + 0] = burstParticles[i].x;
            burstPositions[i * 3 + 1] = burstParticles[i].y;
            burstPositions[i * 3 + 2] = burstParticles[i].z;
        } else {
            burstPositions[i * 3] = 9999;
        }
    }
    burstGeometry.attributes.position.needsUpdate = true;
    burstMaterial.opacity = burstParticles.length > 0 ? 1 : 0;

    if (shockT < 1) {
        shockT = Math.min(1, shockT + dt * 0.8);
        const s = 0.3 + shockT * 2.4;
        shock.scale.set(s, s, s);
        shockMat.opacity = (1 - shockT) * 0.6;
    }
    beaconMat.opacity = approvalCount > 0 ? 0.45 + 0.35 * Math.sin(clock.elapsedTime * 3) : 0;
    beacon.visible = approvalCount > 0;
    beacon.rotation.z += dt * 0.5;

    gazeRotY += (gaze.x * gazeGain - gazeRotY) * 0.06;
    gazeRotX += (-gaze.y * 0.25 - gazeRotX) * 0.06;
    scene.rotation.y = gazeRotY + gOff.ry;
    scene.rotation.x = gazeRotX + gOff.rx;
    const curiLean = Math.max(0, curiosityLevel - 0.5) * 0.6 * curiEnv;
    scene.position.set(gOff.dx, gOff.dy, gOff.dz + listenEnv * (0.06 + micSmooth * 0.25) + curiLean + hoverEnv * 0.18);
    scene.scale.setScalar(1 + gOff.s + sleepEnv * 0.03 * Math.sin(clock.elapsedTime * 0.9) + wakeFlash * 0.04);

    let k = 0;
    for (const s of Object.values(sats)) {
        const a = clock.elapsedTime * s.speed + (k++) * 2;
        s.sprite.position.set(Math.cos(a) * s.radius, Math.sin(a) * s.radius * 0.4 * s.side, Math.sin(a) * s.radius * 0.6);
        const sz = 0.1 + Math.min(s.n, 5) * 0.03;
        s.sprite.scale.set(sz, sz, 1);
        s.sprite.material.opacity = s.n > 0 ? 0.9 : 0;
    }
    if (isListening) {
        const g = glowBase + 0.35 * (0.5 + 0.5 * Math.sin(clock.elapsedTime * 2.2)) + micSmooth * 0.5;
        coreGlow.scale.set(g, g, 1);
    }

    const nowMs = performance.now();
    if (petting) {
        const g = glowBase * 1.15 + 0.12 * Math.sin(clock.elapsedTime * 2) + 0.05 * Math.sin(clock.elapsedTime * 18);
        coreGlow.scale.set(g, g, 1);
    }
    if (nowMs > gaze.hold) {
        const cursorActive = nowMs - lastMouseT < 6000;
        if (is_sleeping) { gaze.tx = 0; gaze.ty = 0; }
        else if (isSpeaking || isListening) { gaze.tx = 0; gaze.ty = 0; }
        else if (cursorActive) { gaze.tx = mouse.x; gaze.ty = -mouse.y; }
        else if (isThinking) { gaze.tx = -0.55; gaze.ty = 0.5; }
        else if (nowMs > gaze.nextSaccade) {
            gaze.tx = (Math.random() * 2 - 1) * 0.8;
            gaze.ty = (Math.random() * 2 - 1) * 0.5;
            gaze.nextSaccade = nowMs + 1500 + Math.random() * 3500;
        }
    }
    const ge = 1 - Math.exp(-dt * 9);
    gaze.x += (gaze.tx - gaze.x) * ge;
    gaze.y += (gaze.ty - gaze.y) * ge;

    const blinkDur = 0.18 + 0.30 * fx.slow;
    if (clock.elapsedTime > nextBlink) { blinkT = 0; nextBlink = clock.elapsedTime + (3 + Math.random() * 4) * (1.5 - currentEnergy); }
    blinkT += dt;
    const blink = blinkT < blinkDur ? Math.sin((blinkT / blinkDur) * Math.PI) : 0;

    const ps = (0.2 + (realVoice ? voice * 0.14 : 0) + (currentCuriosity - 0.5) * 0.06) * (1 + 0.5 * fx.wide);
    pupil.scale.set(ps, ps * (1 - 0.65 * fx.squint) * (1 - 0.8 * fx.lid), 1);
    pupil.position.set(gaze.x * 0.16, gaze.y * 0.16, 0.45);
    pupil.material.color.copy(currentColor).lerp(WHITE, 0.6);
    pupil.material.opacity = is_sleeping ? 0 : 0.95 * (1 - blink);
    core.position.set(gaze.x * 0.05, gaze.y * 0.05, 0);
    coreGlow.position.copy(core.position);
    core.scale.y *= (1 - 0.8 * blink) * (1 - 0.35 * fx.lid) * (1 - 0.25 * fx.squint);
    const flash = 1 + wakeFlash * 0.5 + bloom * 0.6;
    coreGlow.scale.x *= flash;
    coreGlow.scale.y *= flash * (1 - 0.6 * blink);
    particles.position.set(-gaze.x * 0.12, -gaze.y * 0.12, 0);
    
    tickExtras(dt, sleepFactor);

    renderer.render(scene, camera);
}
animate();

window.addEventListener('resize', () => {
    camera.aspect = window.innerWidth / window.innerHeight;
    updateCameraDistance();
    camera.updateProjectionMatrix();
    renderer.setSize(window.innerWidth, window.innerHeight);
    updateParticleScale();
});
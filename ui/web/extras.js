const $ = (id) => document.getElementById(id);
const ACCENTS = { cyan: '#4fd8ff', violet: '#b18cff', rose: '#ff8fb8', green: '#7dff9b', amber: '#ffb35c' }

function wrap(name, fn, after = false) {
    const orig = window[name];
    if (typeof orig !== 'function') return;
    window[name] = function (...a) {
        if (!after) { try { fn(...a); } catch (e) {}}
        const r = orig.apply(this, a);
        if (after) { try { fn(...a); } catch (e) {}}
        return r;
    };
}

function syncSettingsUI() {
    const p = uiPrefs;
    $('set-reduce').checked = !!p.reduce_motion;
    $('set-word-reveal').checked = !!p.word_reveal;
    $('set-sounds').checked = !!p.ui_sounds;
    $('set-ptt').checked = !!p.global_ptt;
    $('set-capsize').value = p.caption_size || 14;
    document.querySelectorAll('#set-perf button').forEach((b) => b.classList.toggle('active', b.dataset.v === (p.perf_mode || 'auto')));
    document.querySelectorAll('#set-accent .swatch').forEach((s) => s.classList.toggle('on', s.dataset.k === (p.accent || 'cyan')));
}

function applyPrefs() {
    const p = uiPrefs, hex = ACCENTS[p.accent] || ACCENTS.cyan, root = document.documentElement.style;
    root.setProperty('--caption-size', (p.caption_size || 14) + 'px');
    root.setProperty('--accent', hex);
    document.body.classList.toggle('reduce-motion', !!p.reduce_motion);
    window.setOrbAccent && window.setOrbAccent(hex);
    window.setOrbPerf && window.setOrbPerf(p.perf_mode || 'auto', p.reduce_motion);
    syncSettingsUI();
}

async function savePref(key, value) {
    const r = await api().set_pref(key, value);
    if (r && r.ok) { uiPrefs = r.prefs; applyPrefs(); }
}

function wireSettings() {
    Object.entries(ACCENTS).forEach(([k, hex]) => {
        const s = document.createElement('button');
        s.className = 'swatch'; s.dataset.k = k; s.style.background = hex;
        s.onclick = () => savePref('accent', k);
        $('set-accent').appendChild(s);
    });
    $('set-capsize').onchange = (e) => savePref('caption_size', +e.target.value);
    [['set-reduce', 'reduce_motion'], ['set-word-reveal', 'word_reveal'], ['set-sounds', 'ui_sounds'], ['set-ptt', 'global_ptt']]
        .forEach(([id, key]) => { $(id).onchange = (e) => savePref(key, e.target.checked); });
    document.querySelectorAll('#set-perf button').forEach((b) => { b.onclick = () => savePref('perf_mode', b.dataset.v); });
    $('set-float').onclick = () => toggleFloating();
    $('btn-float').onclick = () => toggleFloating();
}
wireSettings();
window.addEventListener('pywebviewready', async () => { uiPrefs = await api().get_prefs(); applyPrefs(); });

let actx;
function uiSound(kind) {
    if (!uiPrefs.ui_sounds) return;
    try {
        actx = actx || new (window.AudioContext || window.webkitAudioContext)();
        actx.resume();
        const [f1, f2] = { send: [520, 700], recv: [660, 520], notify: [880, 1100] }[kind] || [600, 600];
        const o = actx.createOscillator(), g = actx.createGain(), t = actx.currentTime;
        o.type = 'sine';
        o.frequency.setValueAtTime(f1, t); o.frequency.exponentialRampToValueAtTime(f2, t + 0.12);
        g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.05, t + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, t + 0.2);
        o.connect(g).connect(actx.destination); o.start(t); o.stop(t + 0.22);
    } catch (e) {}
}

wrap('receiveReply', () => { uiSound('recv'); window.setStatusLine(''); });
wrap('receiveNoReply', () => window.setStatusLine(''));
wrap('receiveUnprompted', () => uiSound('notify'));
wrap('receiveTelegram', (role) => role === 'assistant' && uiSound('notify'));
wrap('orbEvent', (k) => (k === 'mail' || k === 'approved') && uiSound('notify'));
const onSend = () => { uiSound('send'); window.setStatusLine('thinking'); };
$('send-btn').addEventListener('click', onSend);
$('message-input').addEventListener('keydown', (e) => { if (e.key === 'Enter' && !isImeEvent(e) && e.target.value.trim()) onSend(); });

const banner = document.createElement('div');
banner.id = 'no-model-banner';
document.body.appendChild(banner);
wrap('updateHealthDot', (status) => {
    const bad = $('health-dot').className === 'bad';
    banner.classList.toggle('on', bad);
    banner.textContent = bad ? 'No model is reachable. Start Ollama, or check your Groq/Gemini keys and routing mode (Ctrl+,).' : '';
    const prov = Object.fromEntries(status.llm_providers.map((p) => [p.name, p])), cd = status.cooldowns || {};
    const st = (n) => (!(prov[n] && prov[n].ready) ? 'off' : (cd[n] ? 'cool' : 'ok'));
    window.setProviderHealth && window.setProviderHealth({ groq: st('groq'), gemini: st('gemini'), ollama: st('ollama') });
    const inner = status.inner || {};
    window.setOrbRelationship && window.setOrbRelationship(inner.relationship || {}, inner.days_known || 0);
}, true);

const hud = document.createElement('div');
hud.id = 'mood-hud';
document.body.appendChild(hud);
$('orb-hover').addEventListener('mouseenter', async () => {
    if (!apiReady) return;
    const s = await api().get_debug_status(), inner = s.inner || {};
    hud.replaceChildren();
    ['warmth', 'playfulness', 'concern', 'energy', 'curiosity'].forEach((k) => {
        const row = document.createElement('div');
        row.className = 'hud-row';
        row.innerHTML = `<span>${k}</span><b><i style='width:${Math.round((s.mood[k] ?? 0.5) * 100)}%'></i></b>`;
        hud.appendChild(row);
    });
    const why = document.createElement('div');
    why.className = 'hud-why';
    why.textContent = (inner.mood_cause ? 'because ' + inner.mood_cause : 'nothing in particular') + ' · ' + (inner.days_known ?? 0) + 'd together';
    hud.appendChild(why);
    hud.classList.add('on');
});
$('orb-hover').addEventListener('mouseleave', () => hud.classList.remove('on'));

function syncLayout() {
    document.body.classList.toggle('panel-open', $('history-panel').classList.contains('open'));
    document.body.classList.toggle('control-open', $('control-panel').classList.contains('open'));
}
window.addEventListener('resize', syncLayout);

let floating = false;
async function toggleFloating() {
    const want = !floating;
    if (want) { $('btn-history-close').click(); $('btn-control-close').click(); }
    document.body.classList.toggle('floating', want);
    window.setOrbZoom && window.setOrbZoom(want ? 0.62 : 1);
    try {
        const r = await api().set_floating(want);
        floating = !!(r && r.on);
    } catch (e) {
        console.error('set_floating failed', e);
        floating = false;
    }
    document.body.classList.toggle('floating', floating);
    window.setOrbZoom && window.setOrbZoom(floating ? 0.62 : 1);
    syncLayout();

    setTimeout(() => window.dispatchEvent(new Event('resize')), 300);
}

async function nudge(m) {
    const s = await api().get_debug_status(), mood = { ...s.mood, ...m };
    await api().mem_set_mood(mood.warmth, mood.playfulness, mood.concern, mood.energy, mood.curiosity ?? 0.5);
    updateMoodVisuals(mood);
}

function searchHistory(q) {
    if (!$('history-panel').classList.contains('open')) $('btn-history').click();
    const i = $('history-search-input');
    i.value = q;
    i.dispatchEvent(new Event('input'));
}

const CMDS = [
    ['Routing: Auto', () => api().set_route_mode('auto')],
    ['Routing: Local only', () => api().set_route_mode('local')],
    ['Routing: Cloud only', () => api().set_route_mode('cloud')],
    ['Quiet for 1 hour', () => api().set_quiet(60)],
    ['Quiet until morning', () => api().set_quiet(-1)],
    ['Quiet: off', () => api().set_quiet(0)],
    ...['status', 'assistant', 'skills', 'memory', 'traces', 'planner', 'settings'].map((v) => ['Open: ' + v, () => openControl(v)]),
    ['Open history', () => $('btn-history').click()],
    ['Toggle floating orb', () => toggleFloating()],
    ['Toggle reduce motion', () => savePref('reduce_motion', !uiPrefs.reduce_motion)],
    ['Toggle UI sounds', () => savePref('ui_sounds', !uiPrefs.ui_sounds)],
    ['Mood: playful', () => nudge({ warmth: 0.8, playfulness: 0.9, concern: 0.1, energy: 0.8 })],
    ['Mood: sad', () => nudge({ warmth: 0.5, playfulness: 0.1, concern: 0.6, energy: 0.2 })],
    ['Mood: tense', () => nudge({ warmth: 0.2, playfulness: 0.1, concern: 0.8, energy: 0.7 })],
    ['Mood: calm', () => nudge({ warmth: 0.6, playfulness: 0.4, concern: 0.1, energy: 0.4 })],
    ['Orb: laugh', () => window.orbGesture('laugh')],
    ['Orb: stretch', () => window.orbGesture('stretch')],
    ['Orb: recall particles', () => window.orbRecall(14)],
];
const pal = document.createElement('div');
pal.id = 'palette';
pal.innerHTML = "<div><input id='pal-input' placeholder='Type a command... (Esc to close)' autocomplete='off'><div id='pal-list'></div></div>";
document.body.appendChild(pal);
let palSel = 0, palItems = [];

function palRender() {
    const q = $('pal-input').value.trim().toLowerCase();
    palItems = CMDS.filter(([n]) => n.toLowerCase().includes(q));
    if (q) palItems.push(['Search history for "' + q + '"', () => searchHistory(q)]);
    palItems = palItems.slice(0, 9);
    palSel = Math.min(palSel, Math.max(0, palItems.length - 1));
    const list = $('pal-list');
    list.replaceChildren();
    palItems.forEach(([n], i) => {
        const d = document.createElement('div');
        d.textContent = n; d.className = i === palSel ? 'sel' : '';
        d.onclick = () => palRun(i);
        list.appendChild(d);
    });
}

function palClose() { pal.classList.remove('on'); }

function palRun(i) { const it = palItems[i]; palClose(); if (it) it[1](); }

function palOpen() { pal.classList.add('on'); $('pal-input').value = ''; palSel = 0; palRender(); $('pal-input').focus(); }

$('pal-input').addEventListener('input', () => { palSel = 0; palRender(); });
$('pal-input').addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown') { palSel = Math.min(palItems.length - 1, palSel + 1); palRender(); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { palSel = Math.max(0, palSel - 1); palRender(); e.preventDefault(); }
    else if (e.key === 'Enter' && !isImeEvent(e)) palRun(palSel);
    else if (e.key === 'Escape') { palClose(); e.stopPropagation(); }
});
document.addEventListener('keydown', (e) => {
    if (e.ctrlKey && e.key.toLowerCase() === 'p') { e.preventDefault(); pal.classList.contains('on') ? palClose() : palOpen(); }
});

async function renderStars() {
    $('memory-toolbar').replaceChildren();
    const box = $('memory-content');
    box.replaceChildren();
    const res = await api().mem_list_facts(null, null, null, 'importance', true, 300, 0, null);
    if (memUI.tab !== 'stars') return;
    const rows = (res && res.rows) || [];
    if (!rows.length) { box.textContent = 'No facts yet.'; return; }

    const holder = document.createElement('div'), cv = document.createElement('canvas');
    const tip = document.createElement('div'), hint = document.createElement('div'), speedEl = document.createElement('div');
    holder.id = 'stars-wrap'; tip.id = 'stars-tip'; hint.id = 'stars-hint'; speedEl.id = 'stars-speed';
    cv.tabIndex = 0;
    holder.append(cv, hint, speedEl, tip);
    box.appendChild(holder);

    const rd = new THREE.WebGLRenderer({ canvas: cv, alpha: true, antialias: true });
    rd.setPixelRatio(Math.min(window.devicePixelRatio, 1.5));
    const sc = new THREE.Scene();
    const BASE_FOV = 55, cam = new THREE.PerspectiveCamera(BASE_FOV, 1, 0.05, 400);
    const V3 = THREE.Vector3;
    const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
    const angDiff = (a, b) => ((a - b + Math.PI) % (2 * Math.PI) + 2 * Math.PI) % (2 * Math.PI) - Math.PI;

    const PALETTE = [0x7fd8ff, 0xb79bff, 0xff9ccf, 0x9dffcb, 0xffd37a, 0xff8f7a, 0x8fa8ff];
    const q = (memUI.q || '').trim().toLowerCase();
    const match = rows.map((f) => !q || (f.fact + ' ' + (f.subject || '') + ' ' + (f.category || '')).toLowerCase().includes(q));
    const matches = match.filter(Boolean).length;
    const subs = [...new Set(rows.map((f) => f.subject || 'general'))];
    const hash = (s) => [...s].reduce((a, ch) => (a * 31 + ch.charCodeAt(0)) >>> 0, 7) / 4294967296;
    const maxImp = Math.max(1e-6, ...rows.map((f) => +f.importance || 0));
    const P = [], C = [], S = [], PH = [], tmp = new THREE.Color();
    rows.forEach((f, n) => {
        const i = subs.indexOf(f.subject || 'general'), k = (i + 0.5) / subs.length;
        const ph = Math.acos(1 - 2 * k), th = Math.PI * (1 + Math.sqrt(5)) * i;
        const cat = f.category || 'general', a = hash(cat) * 6.283, b = hash(cat + '!') * 3.14, j = () => (Math.random() - 0.5) * 2.2;
        P.push(
            4 * Math.sin(ph) * Math.cos(th) + 1.4 * Math.cos(a) * Math.sin(b) + j(),
            4 * Math.cos(ph) + 1.4 * Math.cos(b) + j(),
            4 * Math.sin(ph) * Math.sin(th) + 1.4 * Math.sin(a) * Math.sin(b) + j()
        );
        const days = (Date.now() - Date.parse((f.last_referenced || '').replace(' ', 'T') + 'Z')) / 864e5;
        const recent = days >= 0 && days < 3, imp = (+f.importance || 0) / maxImp;
        tmp.setHex(PALETTE[Math.floor(hash(cat) * PALETTE.length)]);
        if (recent) tmp.lerp(new THREE.Color(1, 1, 1), 0.3);
        const dim = match[n] ? 1 : 0.16;
        C.push(tmp.r * dim, tmp.g * dim, tmp.b * dim);
        S.push((0.16 + 0.3 * imp + (f.pinned ? 0.1 : 0) + (recent ? 0.08 : 0)) * (match[n] ? 1 : 0.6));
        PH.push(Math.random());
    });

    const dP = [], dC = [], dS = [], dPH = [];
    for (let i = 0; i < 1700; i++) {
        const vol = i < 900, r = vol ? 3 + Math.random() * 24 : 32 + Math.random() * 100;
        const u = Math.random() * 2 - 1, t = Math.random() * 6.2832, s = Math.sqrt(1 - u * u), br = 0.55 + Math.random() * 0.45;
        dP.push(r * s * Math.cos(t), r * u, r * s * Math.sin(t));
        if (Math.random() < 0.8) tmp.setHSL(0.56 + Math.random() * 0.1, 0.55, 0.78); else tmp.setHSL(0.07 + Math.random() * 0.05, 0.6, 0.78);
        dC.push(tmp.r * br, tmp.g * br, tmp.b * br);
        dS.push(vol ? 0.03 + Math.random() * 0.06 : 0.1 + Math.random() * 0.25);
        dPH.push(Math.random());
    }

    const shared = {
        uPx: { value: 300 }, uVel: { value: new V3() }, uStreak: { value: 0.07 },
        uTime: { value: 0 }, uFar: { value: 140 },
    };
    const VERT = `
        attribute vec2 aCorner; attribute vec3 aColor; attribute float aSize; attribute float aPhase;
        uniform float uPx, uMinPx, uStreak, uTime, uFar, uBright; uniform vec3 uVel;
        varying vec2 vUv; varying vec3 vColor; varying float vAlpha; varying float vPh;
        void main() {
            vec4 mv = modelViewMatrix * vec4(position, 1.0);
            if (mv.z > -0.05) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }
            float dist = -mv.z;
            float sz = max(aSize, uMinPx * dist / uPx);
            vec3 V = -uVel;
            vec2 d = vec2(-V.x / mv.z + mv.x * V.z / (mv.z * mv.z), -V.y / mv.z + mv.y * V.z / (mv.z * mv.z));
            float len = min(length(d) * dist * uStreak, min(sz * 30.0, 6.0));
            vec2 dn = length(d) > 1e-5 ? normalize(d) : vec2(1.0, 0.0);
            vec2 pr = vec2(-dn.y, dn.x);
            vec2 off = dn * aCorner.x * (sz + 0.5 * len) + pr * aCorner.y * sz;
            gl_Position = projectionMatrix * vec4(mv.xy + off, mv.z, 1.0);
            float tw = 0.78 + 0.22 * sin(uTime * (1.2 + aPhase * 0.8) + aPhase * 40.0);
            float fade = smoothstep(0.5, 2.2, dist) * (1.0 - smoothstep(uFar * 0.55, uFar, dist));
            vUv = aCorner; vColor = aColor; vPh = aPhase;
            vAlpha = uBright * tw * fade / (1.0 + len / sz * 0.12);
        }`;
    const FRAG = `
        uniform float uSpike; varying vec2 vUv; varying vec3 vColor; varying float vAlpha; varying float vPh;
        void main() {
            float cs = cos(vPh * 0.6), sn = sin(vPh * 0.6);
            vec2 p = mat2(cs, -sn, sn, cs) * vUv;
            float d = length(p);
            float core = exp(-d * d * 55.0);
            float halo = exp(-d * 7.0) * 0.28;
            float sH = exp(-abs(p.y) * 38.0) * exp(-abs(p.x) * 4.2);
            float sV = exp(-abs(p.x) * 38.0) * exp(-abs(p.y) * 4.2);
            float I = core + halo + (sH + sV) * 0.7 * uSpike;
            I *= 1.0 - smoothstep(0.8, 1.0, max(abs(vUv.x), abs(vUv.y)));
            vec3 c = mix(vColor, vec3(1.0), clamp(core * 0.85, 0.0, 1.0));
            vec3 rgb = c * I * vAlpha;
            gl_FragColor = vec4(rgb, clamp(max(rgb.r, max(rgb.g, rgb.b)), 0.0, 1.0));
        }`;
    const makeMat = (minPx, bright, spike) => new THREE.ShaderMaterial({
        uniforms: { ...shared, uMinPx: { value: minPx }, uBright: { value: bright }, uSpike: { value: spike } },
        vertexShader: VERT, fragmentShader: FRAG,
        transparent: true, depthWrite: false,
        blending: THREE.CustomBlending,
        blendEquation: THREE.AddEquation, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor,
        blendEquationAlpha: THREE.AddEquation, blendSrcAlpha: THREE.OneFactor, blendDstAlpha: THREE.OneFactor,
    });
    const quadGeo = (pp, cc, ss, pph) => {
        const n = ss.length, g = new THREE.BufferGeometry();
        const p = new Float32Array(n * 12), cr = new Float32Array(n * 8), cl = new Float32Array(n * 12);
        const sz = new Float32Array(n * 4), ph = new Float32Array(n * 4), idx = new Uint16Array(n * 6);
        const K = [[-1, -1], [1, -1], [1, 1], [-1, 1]];
        for (let i = 0; i < n; i++) {
            for (let k = 0; k < 4; k++) {
                const v = i * 4 + k;
                p.set([pp[i * 3], pp[i * 3 + 1], pp[i * 3 + 2]], v * 3);
                cl.set([cc[i * 3], cc[i * 3 + 1], cc[i * 3 + 2]], v * 3);
                cr.set(K[k], v * 2); sz[v] = ss[i]; ph[v] = pph[i];
            }
            idx.set([i * 4, i * 4 + 1, i * 4 + 2, i * 4, i * 4 + 2, i * 4 + 3], i * 6);
        }
        g.setAttribute('position', new THREE.BufferAttribute(p, 3));
        g.setAttribute('aCorner', new THREE.BufferAttribute(cr, 2));
        g.setAttribute('aColor', new THREE.BufferAttribute(cl, 3));
        g.setAttribute('aSize', new THREE.BufferAttribute(sz, 1));
        g.setAttribute('aPhase', new THREE.BufferAttribute(ph, 1));
        g.setIndex(new THREE.BufferAttribute(idx, 1));
        return g;
    };
    const dustMat = makeMat(3.5, 0.6, 0.3), starMat = makeMat(7, 1.0, 1.0);
    const dustGeo = quadGeo(dP, dC, dS, dPH), starGeo = quadGeo(P, C, S, PH);
    const dust = new THREE.Mesh(dustGeo, dustMat), stars = new THREE.Mesh(starGeo, starMat);
    dust.frustumCulled = stars.frustumCulled = false;
    sc.add(dust, stars);

    const lp = [], lc = [], seen = new Set();
    for (let i = 0; i < rows.length; i++) {
        if (!match[i]) continue;
        let best = -1, bd = 2.6 * 2.6;
        for (let j = 0; j < rows.length; j++) {
            if (j === i || !match[j] || (rows[j].subject || 'general') !== (rows[i].subject || 'general')) continue;
            const d = (P[i * 3] - P[j * 3]) ** 2 + (P[i * 3 + 1] - P[j * 3 + 1]) ** 2 + (P[i * 3 + 2] - P[j * 3 + 2]) ** 2;
            if (d < bd) { bd = d; best = j; }
        }
        const key = best < 0 ? '' : Math.min(i, best) + '-' + Math.max(i, best);
        if (best < 0 || seen.has(key)) continue;
        seen.add(key);
        lp.push(P[i * 3], P[i * 3 + 1], P[i * 3 + 2], P[best * 3], P[best * 3 + 1], P[best * 3 + 2]);
        lc.push(C[i * 3] * 0.5, C[i * 3 + 1] * 0.5, C[i * 3 + 2] * 0.5, C[best * 3] * 0.5, C[best * 3 + 1] * 0.5, C[best * 3 + 2] * 0.5);
    }
    const lineGeo = new THREE.BufferGeometry();
    lineGeo.setAttribute('position', new THREE.Float32BufferAttribute(lp, 3));
    lineGeo.setAttribute('color', new THREE.Float32BufferAttribute(lc, 3));
    const lineMat = new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.45, depthWrite: false, blending: THREE.AdditiveBlending });
    const lines = new THREE.LineSegments(lineGeo, lineMat);
    lines.frustumCulled = false;
    sc.add(lines);

    const nebTex = (() => {
        const c = document.createElement('canvas'); c.width = c.height = 128;
        const g = c.getContext('2d');
        for (let i = 0; i < 7; i++) {
            const x = 40 + Math.random() * 48, y = 40 + Math.random() * 48, r = 28 + Math.random() * 30;
            const gr = g.createRadialGradient(x, y, 0, x, y, r);
            gr.addColorStop(0, 'rgba(255,255,255,.55)'); gr.addColorStop(1, 'rgba(255,255,255,0)');
            g.fillStyle = gr; g.fillRect(0, 0, 128, 128);
        }
        return new THREE.CanvasTexture(c);
    })();
    const nebs = subs.map((sName, si) => {
        const mine = rows.map((f, n) => n).filter((n) => (rows[n].subject || 'general') === sName);
        const ctr = new V3();
        mine.forEach((n) => ctr.add(new V3(P[n * 3], P[n * 3 + 1], P[n * 3 + 2])));
        ctr.multiplyScalar(1 / mine.length);
        const sp = new THREE.Sprite(new THREE.SpriteMaterial({
            map: nebTex, color: PALETTE[si % PALETTE.length], transparent: true, opacity: 0.14,
            depthWrite: false, blending: THREE.AdditiveBlending,
        }));
        sp.position.copy(ctr); sp.scale.setScalar(9 + Math.min(6, mine.length * 0.25)); sp.renderOrder = -1;
        sc.add(sp);
        return sp;
    });

    const ringTex = (() => {
        const c = document.createElement('canvas'); c.width = c.height = 64;
        const g = c.getContext('2d');
        g.strokeStyle = 'rgba(255,255,255,.95)'; g.lineWidth = 3; g.beginPath(); g.arc(32, 32, 22, 0, 6.2832); g.stroke();
        g.strokeStyle = 'rgba(255,255,255,.35)'; g.lineWidth = 1.5; g.beginPath(); g.arc(32, 32, 28, 0, 6.2832); g.stroke();
        return new THREE.CanvasTexture(c);
    })();
    const ring = new THREE.Sprite(new THREE.SpriteMaterial({ map: ringTex, transparent: true, depthTest: false, blending: THREE.AdditiveBlending }));
    ring.visible = false; ring.renderOrder = 10;
    sc.add(ring);

    const st = { pos: new V3(0, 2.2, 14), yaw: 0, pitch: -0.15, vel: new V3() };
    let home = 14, lastTouch = performance.now(), drag = null, hover = -1, sel = -1, selAt = 0, fly = null, tanBase = Math.tan(BASE_FOV / 2 * Math.PI / 180);
    const keys = {};
    const fwdOf = () => new V3(Math.sin(st.yaw) * Math.cos(st.pitch), Math.sin(st.pitch), -Math.cos(st.yaw) * Math.cos(st.pitch));
    const lookAtOrigin = () => {
        const f = st.pos.clone().negate().normalize();
        st.yaw = Math.atan2(f.x, -f.z); st.pitch = Math.asin(clamp(f.y, -1, 1));
    };
    const orbitBy = (da, de) => {
        const r = st.pos.length() || 1;
        const a = Math.atan2(st.pos.x, st.pos.z) + da, e = clamp(Math.asin(clamp(st.pos.y / r, -1, 1)) + de, -1.3, 1.3);
        st.pos.set(r * Math.cos(e) * Math.sin(a), r * Math.sin(e), r * Math.cos(e) * Math.cos(a));
        lookAtOrigin();
    };
    const applyCam = () => {
        cam.position.copy(st.pos);
        cam.lookAt(st.pos.clone().add(fwdOf()));
        cam.updateMatrix();
    };
    const flyTo = (p1, y1, pt1, dur) => {
        fly = { p0: st.pos.clone(), p1, y0: st.yaw, pt0: st.pitch, y1, pt1, t: 0, dur };
        st.vel.set(0, 0, 0);
    };
    const flyToStar = (i) => {
        const t = new V3(P[i * 3], P[i * 3 + 1], P[i * 3 + 2]), dir = t.clone().sub(st.pos), d = dir.length();
        dir.normalize();
        flyTo(t.clone().addScaledVector(dir, -Math.min(2.4, d * 0.6)), Math.atan2(dir.x, -dir.z), Math.asin(clamp(dir.y, -1, 1)), 1.1);
    };
    const goHome = () => {
        sel = -1;
        flyTo(new V3(0, 2.2, home), 0, -Math.atan2(2.2, home), 1.4);
    };
    const touch = () => { lastTouch = performance.now(); fly = null; };

    const onResize = () => {
        const w = holder.clientWidth, h = holder.clientHeight;
        if (!w || !h) return;
        rd.setSize(w, h, false);
        cam.aspect = w / h; cam.updateProjectionMatrix();
        home = 6.8 / (tanBase * Math.min(1, w / h));
    };
    const ro = new ResizeObserver(onResize);
    ro.observe(holder);
    onResize();
    st.pos.set(0, 2.2, home); lookAtOrigin(); applyCam();

    const pv = new V3();
    const pick = (e) => {
        const r = cv.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
        let best = -1, bd = 15 * 15;
        for (let i = 0; i < rows.length; i++) {
            if (!match[i]) continue;
            pv.set(P[i * 3], P[i * 3 + 1], P[i * 3 + 2]).applyMatrix4(cam.matrixWorldInverse);
            if (pv.z > -0.1) continue;
            pv.applyMatrix4(cam.projectionMatrix);
            const d = ((pv.x + 1) / 2 * r.width - mx) ** 2 + ((1 - pv.y) / 2 * r.height - my) ** 2;
            if (d < bd) { bd = d; best = i; }
        }
        return best;
    };
    const shown = () => (hover >= 0 ? hover : sel);
    const refreshTip = () => {
        const i = shown();
        tip.style.opacity = i >= 0 ? 1 : 0;
        cv.style.cursor = drag ? 'grabbing' : (hover >= 0 ? 'pointer' : 'grab');
        if (i < 0) return;
        const f = rows[i];
        tip.textContent = f.fact + '  ·  ' + (f.subject || 'general') + ' / ' + (f.category || 'general') +
            (f.pinned ? '  ·  pinned' : '') + (i === sel ? '  ·  click again to open' : '');
    };

    cv.addEventListener('contextmenu', (e) => e.preventDefault());
    cv.addEventListener('pointerdown', (e) => {
        cv.focus(); cv.setPointerCapture(e.pointerId); touch();
        drag = { x: e.clientX, y: e.clientY, sx: e.clientX, sy: e.clientY, pan: e.button === 2 || e.button === 1 || e.shiftKey };
    });
    cv.addEventListener('pointermove', (e) => {
        lastTouch = performance.now();
        if (!drag) { hover = pick(e); refreshTip(); return; }
        const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
        drag.x = e.clientX; drag.y = e.clientY;
        if (drag.pan) {
            const k = clamp(st.pos.length(), 4, 40) * 2 * tanBase / cv.clientHeight;
            const right = new V3().setFromMatrixColumn(cam.matrix, 0), up = new V3().setFromMatrixColumn(cam.matrix, 1);
            st.pos.addScaledVector(right, -dx * k).addScaledVector(up, dy * k);
        } else if (st.pos.length() > 8) {
            orbitBy(-dx * 0.006, dy * 0.006);
        } else {
            st.yaw -= dx * 0.004;
            st.pitch = clamp(st.pitch + dy * 0.004, -1.5, 1.5);
        }
        hover = -1; refreshTip();
    });
    cv.addEventListener('pointerup', (e) => {
        const wasClick = drag && !drag.pan && Math.hypot(e.clientX - drag.sx, e.clientY - drag.sy) < 4;
        drag = null;
        if (wasClick) {
            const i = pick(e), now = performance.now();
            if (i >= 0 && i === sel && now - selAt > 450) openFactInMemory(rows[i].fact);
            else if (i >= 0 && i !== sel) { sel = i; selAt = now; flyToStar(i); }
            else if (i < 0) sel = -1;
        }
        hover = pick(e); refreshTip();
    });
    cv.addEventListener('pointerleave', () => { if (!drag) { hover = -1; refreshTip(); } });
    cv.addEventListener('wheel', (e) => {
        e.preventDefault(); touch();
        st.vel.addScaledVector(fwdOf(), -e.deltaY * 0.012);
    }, { passive: false });
    cv.addEventListener('dblclick', goHome);
    cv.addEventListener('keydown', (e) => {
        const k = e.key.toLowerCase();
        if (k.length === 1 && 'wasdqe'.includes(k)) { keys[k] = true; touch(); e.preventDefault(); }
        if (e.key === 'Shift') keys.shift = true;
    });
    cv.addEventListener('keyup', (e) => { keys[e.key.toLowerCase()] = false; if (e.key === 'Shift') keys.shift = false; });
    cv.addEventListener('blur', () => { for (const k in keys) keys[k] = false; });

    hint.textContent = (q ? matches + ' of ' + rows.length + ' match "' + q + '"' : rows.length + ' memories') +
        '  ·  drag: orbit / look  ·  scroll or W/S: fly  ·  A/D Q/E: strafe  ·  shift: boost  ·  click a star: fly to it  ·  double-click: home';
    refreshTip();

    const R = new V3(), U = new V3(), B = new V3();
    let last = performance.now(), shownSpeed = '';
    const loop = () => {
        if (!cv.isConnected || memUI.tab !== 'stars') {
            ro.disconnect(); rd.dispose(); rd.forceContextLoss();
            [dustGeo, starGeo, lineGeo].forEach((g) => g.dispose());
            [dustMat, starMat, lineMat, ring.material, ...nebs.map((n) => n.material)].forEach((m) => m.dispose());
            nebTex.dispose(); ringTex.dispose();
            return;
        }
        requestAnimationFrame(loop);
        const now = performance.now(), dt = Math.min(0.05, (now - last) / 1000);
        last = now;
        if (!$('control-panel').classList.contains('open') || document.hidden) return;

        R.setFromMatrixColumn(cam.matrix, 0); U.setFromMatrixColumn(cam.matrix, 1); B.setFromMatrixColumn(cam.matrix, 2);
        const boost = keys.shift ? 2.1 : 1, acc = 26 * boost, fwd = B.clone().negate();
        if (keys.w) st.vel.addScaledVector(fwd, acc * dt);
        if (keys.s) st.vel.addScaledVector(fwd, -acc * dt);
        if (keys.d) st.vel.addScaledVector(R, acc * dt);
        if (keys.a) st.vel.addScaledVector(R, -acc * dt);
        if (keys.e) st.vel.addScaledVector(U, acc * dt);
        if (keys.q) st.vel.addScaledVector(U, -acc * dt);
        st.vel.multiplyScalar(Math.exp(-dt * 2.2));
        let speed = st.vel.length();
        if (speed > 34) { st.vel.multiplyScalar(34 / speed); speed = 34; }
        st.pos.addScaledVector(st.vel, dt);
        const L = st.pos.length();
        if (L > 70) st.vel.addScaledVector(st.pos, -(L - 70) * 0.6 * dt);

        if (fly) {
            fly.t += dt / fly.dur;
            const t = Math.min(1, fly.t), e = t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
            st.pos.lerpVectors(fly.p0, fly.p1, e);
            st.yaw = fly.y0 + angDiff(fly.y1, fly.y0) * e;
            st.pitch = fly.pt0 + (fly.pt1 - fly.pt0) * e;
            if (t >= 1) fly = null;
        } else if (!drag && now - lastTouch > 4500 && speed < 0.2 && sel < 0 && hover < 0 && st.pos.length() > 8) {
            if (st.pos.clone().negate().normalize().dot(fwdOf()) > 0.97) orbitBy(0.07 * dt, 0);
        }

        const targetFov = BASE_FOV + (speed / 34) * 24;
        cam.fov += (targetFov - cam.fov) * Math.min(1, dt * 6);
        cam.updateProjectionMatrix();
        applyCam();
        R.setFromMatrixColumn(cam.matrix, 0); U.setFromMatrixColumn(cam.matrix, 1); B.setFromMatrixColumn(cam.matrix, 2);
        shared.uVel.value.set(st.vel.dot(R), st.vel.dot(U), st.vel.dot(B));
        shared.uPx.value = cv.clientHeight * rd.getPixelRatio() / (2 * Math.tan(cam.fov / 2 * Math.PI / 180));
        shared.uTime.value = now / 1000;

        nebs.forEach((n) => {
            n.material.opacity = 0.14 * clamp((cam.position.distanceTo(n.position) - 3) / 6, 0, 1);
        });
        const si = shown();
        ring.visible = si >= 0;
        if (si >= 0) {
            ring.position.set(P[si * 3], P[si * 3 + 1], P[si * 3 + 2]);
            ring.scale.setScalar(Math.max(0.12, cam.position.distanceTo(ring.position) * 0.075));
        }
        const sTxt = speed > 0.4 ? 'speed ' + speed.toFixed(1) : '';
        if (sTxt !== shownSpeed) { speedEl.textContent = sTxt; shownSpeed = sTxt; }
        rd.render(sc, cam);
    };
    loop();
}

function sparkline(values, { w = 110, h = 22, min = 0, max = 1 } = {}) {
   const NS = 'http://www.w3.org/2000/svg';
   const svg = document.createElementNS(NS, 'svg');
   svg.setAttribute('viewBox', `0 0 ${w} ${h}`);
   svg.setAttribute('width', w);
   svg.setAttribute('height', h);
   if (values.length < 2) return svg;
   const span = Math.max(1e-6, max - min);
   const pts = values.map((v, i) => `${(i / (values.length - 1) * (w - 2) + 1).toFixed(1)},${(h - 2 - ((v - min) / span) * (h - 4)).toFixed(1)}`);
   const line = document.createElementNS(NS, 'polyline');
   line.setAttribute('points', pts.join(' '));
   line.setAttribute('fill', 'none');
   line.setAttribute('stroke', 'var(--accent)');
   line.setAttribute('stroke-width', '1.5');
   line.setAttribute('stroke-linejoin', 'round');
   svg.appendChild(line);
   const last = pts[pts.length - 1].split(',');
   const dot = document.createElementNS(NS, 'circle');
   dot.setAttribute('cx', last[0]); dot.setAttribute('cy', last[1]); dot.setAttribute('r', '2'); dot.setAttribute('fill', 'var(--accent)');
   svg.append(dot);
   return svg;
}

function trendDelta(points, key) {
    if (points.length < 2) return '';
    const now = points[points.length - 1], cutoff = Date.now() - 24 * 3600e3;
    const ref = points.find((p) => parseUtc(p.recorded_at || p.at).getTime() >= cutoff) || points[0];
    const d = (now[key] ?? 0.5) - (ref[key] ?? 0.5);
    if (Math.abs(d) < 0.02) return 'steady';
    return (d > 0 ? '\u2191 +' : '\u2193 ') + d.toFixed(2);
}

let lastTrendSig = '';
async function drawTrends() {
    const box = $('trends-box');
    if (!box) return;
    let t;
    try { t = await api().get_trends(); } catch (e) { return; }
    const sig = JSON.stringify([t.mood.length && t.mood[t.mood.length - 1], t.relationship.length]);
    if (sig === lastTrendSig) return;
    lastTrendSig = sig;
    box.replaceChildren();
    const row = (label, pts, key, opts) => {
        const r = el('div', 'trend-row');
        r.append(el('span', 'trend-label', label), sparkline(pts.map((p) => p[key] ?? 0.5), opts),
                 el('span', 'trend-delta memory-meta', trendDelta(pts, key)));
        box.appendChild(r);
    };
    if (!t.mood.length) { box.appendChild(el('div', 'skill-empty', 'No mood history yet.')); return; }
    ['warmth', 'playfulness', 'concern', 'energy', 'curiosity'].forEach((k) => row(k, t.mood, k));
    if (t.relationship.length > 1) {
        box.appendChild(el('div', 'memory-meta trend-sub', 'Relationship (vs. 24h ago)'));
        ['closeness', 'trust', 'tension'].forEach((k) => row(k, t.relationship, k));
    }
}

async function renderReview() {
    const bar = memToolbar(), content = memContent();
    bar.replaceChildren(); content.replaceChildren();
    const res = await api().mem_review_queue(48);
    if (memUI.tab !== 'facts' || memUI.view != 'review') return;
    bar.append(button('\u2190 Back', '', () => { memUI.view = null; renderFacts(); }),
               el('span', 'memory-meta', ` ${res.total} new in the last 2 days`));
    if (res.total) {
        bar.append(button('Keep all', 'primary', async () => { await api().mem_review_keep(res.rows.map((r) => r.id)); renderReview(); }));
    }
    if (!res.rows.length) content.appendChild(el('div', 'skill-empty', 'Nothing new to review.'));
    res.rows.forEach((f) => {
        const row = el('div', 'memory-row fact-row');
        const body = el('div', 'fact-body');
        body.append(el('div', 'fact-text', f.fact),
            el('div', 'memory-meta', `#${f.id} \u00b7 ${f.subject} \u00b7 ${f.category}${f.kind && f.kind !== 'fact' ? ' \u00b7 ' + f.kind : ''} \u00b7 ${fmtUtc(f.created_at)}`));
        const tools = el('div', 'row-tools');
        tools.append(
            button('Keep', 'primary', async () => { await api().mem_review_keep([f.id]); row.remove(); }),
            button('\u270E', '', () => row.replaceWith(editableFactRow(f))),
            armedButton('Reject', 'danger', async () => { await api().mem_delete_facts([f.id]); row.remove(); }, 'Sure?')
        );
        row.append(body, tools);
        content.appendChild(row);
    });
}

async function renderDupes() {
    const bar = memToolbar(), content = memContent();
    bar.replaceChildren(); content.replaceChildren();
    content.appendChild(el('div', 'skill-empty', 'Looking for near-duplicates...'));
    const res = await api().mem_find_duplicates();
    if (memUI.tab !== 'facts' || memUI.view !== 'dupes') return;
    content.replaceChildren();
    bar.append(button('\u2190 Back', '', () => { memUI.view = null; renderFacts(); }),
               el('span', 'memory-meta', ` ${res.total_groups} group${res.total_groups === 1 ? '' : 's'} found`));
    if (!res.groups.length) content.appendChild(el('div', 'skill-empty', 'No near-duplicates found.'));
    res.groups.forEach((g) => {
        const card = el('div', 'memory-row dupe-group');
        let keep = g.keep_id;
        g.facts.forEach((f) => {
            const line = el('label', 'dupe-line');
            const r = el('input'); r.type = 'radio'; r.name = 'keep-' + g.keep_id; r.checked = f.id === keep;
            r.addEventListener('change', () => { keep = f.id; });
            line.append(r, el('span', 'fact-text', f.fact),
                el('span', 'memory-meta', ` #${f.id} \u00b7 imp ${Number(f.importance).toFixed(2)}${f.pinned ? ' \u00b7 pinned' : ''}`));
            card.appendChild(line);
        });
        const tools = el('div', 'fact-editor-row');
        tools.append(
            button('Merge into selected', 'primary', async () => {
                const drop = g.facts.map((f) => f.id).filter((id) => id !== keep);
                const r = await api().mem_merge_facts(keep, drop);
                if (r && r.ok) card.remove(); else flashNote((r && r.error) || 'Merge failed.');

            }),
            button('Not duplicates', '', () => card.remove())
        );
        card.appendChild(tools);
        content.appendChild(card);
    });
}

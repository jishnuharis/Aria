let apiReady = false;

const captionE1 = document.getElementById('caption');
let captionTimeout = null;

let oldestLoadedId = null;

let lastRenderedDate = null;

let captionFresh = true;
let sendHistory = [];
let recallIdx = 0;
let unread = 0;
let uiPrefs = { voice_review: false, always_on_top: false, notify: true };
let historyFilter = '';
let watchTimer = null;
let pendingTraceFocus = null; 
let handsfreeOn = false;
const isImeEvent = (e) => e.isComposing || e.keyCode === 229;

const SOURCE_LABELS = { telegram: 'via Telegram', both: 'sent to app + Telegram' };

function parseUtc(ts) {
    const s = String(ts);
    return new Date(/Z$|[+-]\d\d:?\d\d$/.test(s) ? s : s.replace(' ', 'T') + 'Z');
}

const historyMessagesE1 = document.getElementById('history-messages');
const jumpBtn = document.getElementById('jump-to-bottom');

historyMessagesE1.addEventListener('scroll', () => {
    const atBottom = historyMessagesE1.scrollHeight - historyMessagesE1.scrollTop - historyMessagesE1.clientHeight < 40;
    jumpBtn.classList.toggle('visible', !atBottom);
});

jumpBtn.addEventListener('click', () => {
    historyMessagesE1.scrollTop = historyMessagesE1.scrollHeight;
    jumpBtn.classList.remove('visible');
});

document.addEventListener('click', (e) => {
    const ripple = document.createElement('div');
    ripple.className = 'click-ripple';
    ripple.style.left = `${e.clientX}px`;
    ripple.style.top = `${e.clientY}px`;
    document.body.appendChild(ripple);
    setTimeout(() => ripple.remove(), 600);
})

const CONTROL_VIEW_TITLES = { status: 'Status', assistant: 'Assistant', skills: 'Pending Skills', memory: 'Memory', traces: 'Turn traces', planner: 'Reminders & tasks', settings: 'Settings' };

document.getElementById('btn-control').addEventListener('click', () => {
    document.getElementById('control-panel').classList.toggle('open');
    document.body.classList.toggle('control-open');
    refreshDebugStatus();
});

document.getElementById('btn-control-close').addEventListener('click', () => {
    document.getElementById('control-panel').classList.remove('open');
    document.body.classList.remove('control-open');
});

document.querySelectorAll('.control-tab').forEach((tab) => {
    tab.addEventListener('click', () => {
        document.querySelectorAll('.control-tab').forEach((t) => t.classList.remove('active'));
        tab.classList.add('active');

        const view = tab.dataset.view;
        document.querySelectorAll('.control-view').forEach((v) => v.classList.remove('active'));
        document.querySelector(`.control-view[data-view="${view}"]`).classList.add('active');
        document.getElementById('control-panel-title').textContent = CONTROL_VIEW_TITLES[view];

        refreshActiveControlView();
    });
});

function setHandsfree(on) {
    handsfreeOn = !!on;
    document.getElementById('handsfree-btn').classList.toggle('on', handsfreeOn);
    window.setListeningVisual && window.setListeningVisual(handsfreeOn);
}

function receiveHandsfree(text) {
    if (!text) return;
    document.getElementById('message-input').value = text;
    document.getElementById('send-btn').click();
}

function flashNote(text, ms = 5000) {
    const note = document.getElementById('reply-note');
    note.textContent = text;
    setTimeout(() => { if (note.textContent === text) note.textContent = ''; }, ms);
}

function updateHealthDot(status) {
    const dot = document.getElementById('health-dot');
    const prov = Object.fromEntries(status.llm_providers.map((p) => [p.name, p]));
    const cd = status.cooldowns || {};
    const ollamaUp = status.ollama_status === 'online';
    const cloudReady = ['groq', 'gemini'].filter((n) => prov[n] && prov[n].ready && !cd[n]);
    const issues = [];
    if (!ollamaUp) issues.push('Ollama offline');
    ['groq', 'gemini'].forEach((n) => { if (cd[n]) issues.push(`${n} cooling ${Math.ceil(cd[n])}s`); });
    const mode = status.route_mode;
    const usable = mode === 'local' ? ollamaUp
        : mode === 'cloud' ? cloudReady.length > 0
        : (ollamaUp || cloudReady.length > 0);
    dot.className = !usable ? 'bad' : (issues.length ? 'warn' : 'ok');
    dot.title = usable ? (issues.join(' · ') || 'All providers healthy')
                       : 'No usable model: ' + (issues.join(' · ') || 'check keys and routing'); 
}

function pollHealth() {
    if (!apiReady) return;
    window.pywebview.api.get_debug_status().then(updateHealthDot).catch(() => {});
}

function applyHistoryFilter() {
    const q = historyFilter;
    historyMessagesE1.querySelectorAll('.history-msg').forEach((b) => {
        const t = (b.querySelector('.msg-text')?.textContent || '').toLowerCase();
        b.classList.toggle('filtered-out', !!q && !t.includes(q));
    });
    historyMessagesE1.querySelectorAll('.history-date-separator').forEach((s) => {
        s.classList.toggle('filtered-out', !!q);
    });
}

document.getElementById('history-search-input').addEventListener('input', (e) => {
    historyFilter = e.target.value.trim().toLowerCase();
    applyHistoryFilter();
});
document.getElementById('history-search-input').addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && e.target.value) {
        e.stopPropagation();
        e.target.value = '';
        historyFilter = '';
        applyHistoryFilter();
    }
});

function refreshRetryButton() {
    historyMessagesE1.querySelectorAll('.retry-btn').forEach((b) => b.remove());
    const all = historyMessagesE1.querySelectorAll('.history-msg.assistant');
    const last = all[all.length - 1];
    const bar = last && last.querySelector('.msg-actions');
    if (!bar) return;
    const wrap = document.createElement('span');
    wrap.className = 'retry-btn retry-wrap';
    const b = document.createElement('button');
    b.className = 'msg-act';
    b.textContent = 'Retry \u25BE';
    const menu = document.createElement('div');
    menu.className = 'retry-menu';
    menu.hidden = true;
    const run = async (style, otherProvider) => {
        menu.hidden = true;
        const res = await window.pywebview.api.regenerate_last(style, otherProvider);
        if (!res || !res.ok) { flashNote((res && res.error) || 'Could not retry.'); return; }
        await reloadHistoryPanel();
        appendHistoryMessage('user', res.text);
        captionFresh = true;
        document.getElementById('thinking-indicator').classList.add('visible');
        window.setThinkingVisual(true);
        startReplyWatch();
    };
    [['Same again', null, false], ['Shorter', 'shorter', false], ['Different angle', 'angle', false],
     ['Try another model', null, true]].forEach(([label, style, other]) => {
        const item = document.createElement('button');
        item.className = 'retry-item';
        item.textContent = label;
        item.addEventListener('click', (e) => { e.stopPropagation(); run(style, other); });
        menu.appendChild(item);
    });
    b.addEventListener('click', (e) => { e.stopPropagation(); menu.hidden = !menu.hidden; });
    document.addEventListener('click', () => { menu.hidden = true; });
    wrap.append(b, menu);
    bar.appendChild(wrap);
}

function wireDropZone() {
    document.addEventListener('dragover', (e) => {
        e.preventDefault();
        document.body.classList.add('dropping');
    });
    document.addEventListener('dragleave', (e) => {
        if (e.relatedTarget === null) document.body.classList.remove('dropping');
    });
    document.addEventListener('drop', (e) => {
        e.preventDefault();
        document.body.classList.remove('dropping');
        const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
        if (file) handleDroppedFile(file);
    });
}

function handleDroppedFile(file) {
    if (file.size > 8_000_000) { flashNote('That file is over 8MB.'); return; }
    const reader = new FileReader();
    reader.onload = async () => {
        const b64 = String(reader.result).split(',')[1] || '';
        const res = await window.pywebview.api.save_dropped_file(file.name, b64);
        if (!res || !res.ok) { flashNote((res && res.error) || 'Could not add that file.'); return; }
        const input = document.getElementById('message-input');
        input.value = `I added "${res.name}" to the shared folder. `;
        input.focus();
    };
    reader.readAsDataURL(file);
}

function refreshActiveControlView() {
    const view = document.querySelector('.control-tab.active')?.dataset.view || 'status';
    if (view === 'status') refreshDebugStatus();
    else if (view === 'assistant') loadAssistant();
    else if (view === 'skills') { loadPendingSkills(); loadInstalledSkills(); }
    else if (view === 'memory') loadMemoryTab(document.querySelector('.memory-tab.active')?.dataset.tab || 'facts');
    else if (view === 'traces') loadTraces();
    else if (view === 'planner') loadPlanner();
}

function refreshDebugStatus() {
    window.pywebview.api.get_debug_status().then((status) => {
        const fmtLlm = (u) => (u ? `${u.provider} / ${u.model || '?'}` : 'none yet');
        const prov = Object.fromEntries(status.llm_providers.map((p) => [p.name, p]));
        const label = (p) => (p.ready ? (p.model || '?') : 'not configured');

        document.getElementById('debug-ollama').textContent = status.ollama_status + (prov.ollama.model ? ` (${prov.ollama.model})` : '');
        
        const cd = status.cooldowns || {};
        const withCd = (p, n) => label(p) + (cd[n] ? ` (cooling ${Math.ceil(cd[n])}s)` : '');
        document.getElementById('debug-llm-groq').textContent = withCd(prov.groq, 'groq');
        document.getElementById('debug-llm-gemini').textContent = withCd(prov.gemini, 'gemini');

        document.getElementById('debug-llm-last').textContent = fmtLlm(status.llm_last);
        document.getElementById('debug-llm-bg').textContent = fmtLlm(status.llm_last_bg)
        document.getElementById('debug-sleeping').textContent = status.is_sleeping ? "yes" : "no";
        document.getElementById('debug-warmth').textContent = status.mood.warmth.toFixed(2);
        document.getElementById('debug-playfulness').textContent = status.mood.playfulness.toFixed(2);
        document.getElementById('debug-concern').textContent = status.mood.concern.toFixed(2);
        document.getElementById('debug-energy').textContent = status.mood.energy.toFixed(2);

        const m = status.mood, inner = status.inner || {}, rel = inner.relationship || {};
        const f2 = (v) => (v === undefined || v === null ? '-' : Number(v).toFixed(2));
        document.getElementById('debug-curiosity').textContent = f2(m.curiosity);
        document.getElementById('debug-cause').textContent = inner.mood_cause || 'nothing in particular';
        document.getElementById('debug-days').textContent = inner.days_known ?? '-';
        document.getElementById('debug-closeness').textContent = f2(rel.closeness);
        document.getElementById('debug-trust').textContent = f2(rel.trust);
        document.getElementById('debug-tension').textContent = rel.tension > 0.05
            ? `${f2(rel.tension)}${rel.cause ? ' (' + rel.cause + ')' : ''}` : 'none';

        const bar = (id, v) => document.getElementById(id).parentElement
            .style.setProperty('--v', Math.round(Math.max(0, Math.min(1, v || 0)) * 100) + '%');
        bar('debug-warmth', m.warmth); bar('debug-playfulness', m.playfulness); bar('debug-concern', m.concern);
        bar('debug-energy', m.energy); bar('debug-curiosity', m.curiosity);
        bar('debug-closeness', rel.closeness); bar('debug-trust', rel.trust);
        const dot = (id, s) => { document.getElementById(id).parentElement.dataset.state = s; };
        dot('debug-ollama', status.ollama_status === 'online' ? 'ok' : 'off');
        dot('debug-llm-groq', !prov.groq.ready ? 'off' : (cd.groq ? 'warn' : 'ok'));
        dot('debug-llm-gemini', !prov.gemini.ready ? 'off' : (cd.gemini ? 'warn' : 'ok'));

        updateHealthDot(status);
        const qs = document.getElementById('quiet-start'), qe = document.getElementById('quiet-end');
        if (status.quiet_window) {
            if (document.activeElement !== qs) qs.value = status.quiet_window[0];
            if (document.activeElement !== qe) qe.value = status.quiet_window[1];
        }

        document.querySelectorAll('#route-seg button').forEach((b) => b.classList.toggle('on', b.dataset.mode === status.route_mode));
        document.getElementById('pro-quiet').textContent = status.quiet_until || 'off';
        window.pywebview.api.get_proactive().then((p) => {
            document.getElementById('pro-today').textContent = `${p.today} of ${p.cap}`;
            document.getElementById('pro-rate').textContent = p.rate === null ? 'not enough data' : `${Math.round(p.rate * 100)}%`;
            const capBox = document.getElementById('pro-cap');
            if (document.activeElement !== capBox) capBox.value = p.cap;
            const recent = document.getElementById('pro-recent');
            recent.replaceChildren();
            p.recent.forEach((r) => recent.appendChild(el('div', 'memory-meta',
                `${fmtUtc(r.created_at)} ${r.kind}${r.replied_at ? ' (replied)' : ''}: ${(r.text || '').slice(0, 60)}`
            )));
            document.getElementById('pro-next').textContent = p.next_at ? fmtTime(p.next_at) : '-';
            document.getElementById('pro-last').textContent = p.last ? `${fmtTime(p.last.at)}: ${p.last.result}`: '-';
            const ex = p.explain || {};
            document.getElementById('pro-why').textContent = ex.text || '-';
            const skip = document.getElementById('pro-skip');
            skip.classList.toggle('on', !!ex.vetoed);
            skip.textContent = ex.vetoed ? 'Undo skip' : 'Skip her next message';
            skip.dataset.vetoed = ex.vetoed ? '1' : '';
        });
        drawTrends();
    });
}

setInterval(() => {
    const panel = document.getElementById('control-panel');
    const activeView = document.querySelector('.control-tab.active')?.dataset.view;
    if (panel.classList.contains('open') && activeView === 'status') {
        refreshDebugStatus();
    } else if (panel.classList.contains('open') && activeView === 'assistant' && !panel.querySelector('[data-armed]')) {
        loadAssistant();
    }
}, 5000);

function maybeInsertDateSeparator(container, isoTimestamp, insertBeforeE1 = null) {
    const dateStr = parseUtc(isoTimestamp).toLocaleDateString();
    if (dateStr === lastRenderedDate) return;
    lastRenderedDate = dateStr;
    const sep = document.createElement('div');
    sep.className = 'history-date-separator';
    sep.textContent = dateStr;
    if (insertBeforeE1) container.insertBefore(sep, insertBeforeE1);
    else container.appendChild(sep);
}

function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) return navigator.clipboard.writeText(text);
    const ta = document.createElement('textarea');
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand('copy');
    ta.remove();
    return Promise.resolve();
}

function msgActions(text, traceId, flagged) {
    const bar = document.createElement('div');
    bar.className = 'msg-actions';
    const mk = (label, onClick) => {
        const b = document.createElement('button');
        b.className = 'msg-act';
        b.textContent = label;
        b.addEventListener('click', onClick);
        return b;
    };
    const copy = mk('Copy', () => copyText(text).then(() => {
        copy.textContent = 'Copied';
        setTimeout(() => { copy.textContent = 'Copy'; }, 1200);
    }));
    bar.appendChild(copy);
    if (traceId != null && traceId != undefined) {
        bar.appendChild(mk('Why', () => openTrace(traceId)));
        const flag = mk(flagged ? 'Flagged' : 'Flag', () => {
            window.pywebview.api.flag_reply(traceId).then((r) => {
                if (r && r.ok) setFlagged(traceId, r.flagged);
            });
        });
        flag.classList.add('flag-btn');
        flag.dataset.trace = traceId;
        flag.classList.toggle('on', !!flagged);
        bar.appendChild(flag);
    }
    return bar;
}

function setFlagged(traceId, on) {
    document.querySelectorAll(`.flag-btn[data-trace="${traceId}"]`).forEach((b) => {
        b.textContent = on ? 'Flagged' : 'Flag';
        b.classList.toggle('on', on);
    });
}

const INLINE_RE = /(`[^`\n]+`)|(\*\*(?!\s)[^*\n]+?(?<!\s)\*\*)|(\*(?!\s)[^*\n]+?(?<!\s)\*)|(https?:\/\/[^\s<>)]*[^\s<>).,;:!?'"])/g;

function appendInline(target, text) {
    let last = 0, m;
    INLINE_RE.lastIndex = 0;
    while ((m = INLINE_RE.exec(text)) != null) {
        if (m.index > last) target.appendChild(document.createTextNode(text.slice(last, m.index)));
        let node;
        if (m[1]) { node = document.createElement('code'); node.className = 'msg-inline-code'; node.textContent = m[1].slice(1, -1); }
        else if (m[2]) { node = document.createElement('strong'); node.textContent = m[2].slice(2, -2); }
        else if (m[3]) { node = document.createElement('em'); node.textContent = m[3].slice(1, -1); }
        else {
            const url = m[4];
            node = document.createElement('a');
            node.textContent = url;
            node.href = url;
            node.addEventListener('click', (e) => { e.preventDefault(); window.pywebview.api.open_url(url); });
        }
        target.appendChild(node);
        last = INLINE_RE.lastIndex;
    }
    if (last < text.length) target.appendChild(document.createTextNode(text.slice(last)));
}

function renderRich(target, text) {
    target.replaceChildren();
    const parts = String(text).split(/```([\s\S]*?)```/g);
    parts.forEach((chunk, i) => {
        if (i % 2 === 1) {
            const pre = document.createElement('pre');
            pre.className = 'msg-code';
            const code = document.createElement('code');
            code.textContent = chunk.replace(/^[\w+-]*\n/, '').replace(/\n$/, '');
            pre.appendChild(code);
            target.appendChild(pre);
            return;
        }
        if (i > 0) chunk = chunk.replace(/^\n/, '');
        if (i < parts.length - 1) chunk = chunk.replace(/\n$/, '');
        if (chunk) appendInline(target, chunk);
    });
}

function makeBubble(role, text, id, animate, traceId, flagged, source = null, createdAt = null) {
    const bubble = document.createElement('div');
    bubble.className = `history-msg ${role}` + (animate ? '' : ' no-anim');
    bubble.title = fmtUtc(createdAt || new Date().toISOString());
    const body = document.createElement('div');
    body.className = 'msg-text';
    renderRich(body, text);
    bubble.appendChild(body);
    
    if (SOURCE_LABELS[source]) {
        const tag = document.createElement('div');
        tag.className = 'msg-source';
        tag.textContent = SOURCE_LABELS[source];
        bubble.appendChild(tag);
    }

    if (id !== null  && id !== undefined) bubble.dataset.id = id;
    if (role === 'assistant') bubble.appendChild(msgActions(text, traceId, flagged));
    return bubble;
}

function appendHistoryMessage(role, text, id = null, animate = true, traceId = null, flagged = false, source = null, createdAt = null) {
    const container = document.getElementById('history-messages');
    container.appendChild(makeBubble(role, text, id, animate, traceId, flagged, source, createdAt));
    if (historyFilter) applyHistoryFilter();
    if (animate && role === 'assistant') refreshRetryButton();
    container.scrollTop = container.scrollHeight;
}

function prependHistoryMessages(messages) {
    const container = document.getElementById('history-messages');
    const prevHeight = container.scrollHeight;
    const frag = document.createDocumentFragment();
    let lastDate = null;
    messages.forEach(msg => {
        const d = parseUtc(msg.created_at).toLocaleDateString();
        if (d !== lastDate) {
            const sep = document.createElement('div');
            sep.className = 'history-date-separator';
            sep.textContent = d;
            frag.appendChild(sep);
            lastDate = d;
        }
        frag.appendChild(makeBubble(msg.role === 'user' ? 'user' : 'assistant', msg.content, msg.id, false, msg.trace_id, msg.flagged, msg.source, msg.created_at));
    });
    const first = container.firstElementChild;
    if (first && first.classList.contains('history-date-separator') && first.textContent === lastDate) first.remove();
    container.insertBefore(frag, container.firstChild);
    if (historyFilter) applyHistoryFilter();
    container.scrollTop = container.scrollHeight - prevHeight;
}

window.addEventListener("pywebviewready", () => {
    apiReady = true

    reloadHistoryPanel();
    loadPrefs();
    wireStatusExtras();

    window.pywebview.api.get_debug_status().then((status) => {
        updateMoodVisuals(status.mood);
        window.setSleepingVisual(status.is_sleeping);
        updateHealthDot(status);
    });
    wireDropZone();
    setInterval(pollHealth, 15000);

    document.getElementById('load-older-btn').addEventListener('click', () => {
        if (oldestLoadedId === null) return;
        window.pywebview.api.get_older_history(oldestLoadedId).then((older) => {
            if (older.length === 0) {
                document.getElementById('load-older-btn').style.display = 'none';
                return;
            }
            prependHistoryMessages(older);
            oldestLoadedId = older[0].id;
        })
    })

    document.getElementById('btn-history').addEventListener('click', () => {
        document.getElementById('history-panel').classList.toggle('open');
        document.body.classList.toggle('panel-open');
    });

    document.getElementById('btn-history-close').addEventListener('click', () => {
        document.getElementById('history-panel').classList.remove('open');
        document.body.classList.remove('panel-open');
    });

    document.querySelectorAll('.panel-resize-handle').forEach((handle) => {
        const anchor = handle.dataset.anchor;
        handle.addEventListener('mousedown', (e) => {
            e.preventDefault();
            document.body.style.userSelect = 'none';

            function onMouseMove(e) {
                if (anchor == 'left') {
                    const newWidth = Math.min(500, Math.max(220, e.clientX));
                    document.documentElement.style.setProperty('--control-panel-width', `${newWidth}px`);
                } else {
                    const newWidth = Math.min(500, Math.max(220, window.innerWidth - e.clientX));
                    document.documentElement.style.setProperty('--panel-width', `${newWidth}px`);
                }
            }
            function onMouseUp() {
                document.removeEventListener('mousemove', onMouseMove);
                document.removeEventListener('mouseup', onMouseUp);
                document.body.style.userSelect = '';
            }
            document.addEventListener('mousemove', onMouseMove);
            document.addEventListener('mouseup', onMouseUp);
        });
    });

    document.querySelectorAll('.resize-handle').forEach(handle => {
        handle.addEventListener('mousedown', (e) => {
            const direction = handle.dataset.dir;
            e.preventDefault();

            function onMouseMove(e) {
                window.pywebview.api.resize_by(direction, e.movementX, e.movementY);
            }
            function onMouseUp() {
                document.removeEventListener('mousemove', onMouseMove);
                document.removeEventListener('mouseup', onMouseUp);
                window.pywebview.api.save_geometry();
            }
            document.addEventListener('mousemove', onMouseMove);
            document.addEventListener('mouseup', onMouseUp);
        });
    });

    document.getElementById('btn-minimize').addEventListener('click', () => {
        window.pywebview.api.minimize_window();
    });

    document.getElementById('btn-maximize').addEventListener('click', () => {
        window.pywebview.api.toggle_maximize();
    })
    document.getElementById('btn-fullscreen').addEventListener('click', () => {
        window.pywebview.api.toggle_fullscreen();
    });

    window.setWindowMode = (mode) => {
        const max = document.getElementById('btn-maximize');
        const full = document.getElementById('btn-fullscreen');
        max.innerHTML = mode === 'maximized' ? '&#10697;' : '&#9723;';
        max.title = mode === 'maximized' ? 'Restore' : 'Maximize';
        full.title = mode === 'fullscreen' ? 'Exit full screen (F11 / Esc)' : 'Full screen (F11)';
        document.body.classList.toggle('is-fullscreen', mode === 'fullscreen');

        document.querySelectorAll('#orb-canvas, #orb-hover').forEach((el) => {
            el.classList.toggle('pywebview-drag-region', mode === 'normal');
        });
    };

    document.addEventListener('keydown', (e) => {
        if (e.key === 'F11') {
            e.preventDefault();
            window.pywebview.api.toggle_fullscreen();
        } else if (e.key === 'Escape' && document.body.classList.contains('is-fullscreen')
                   && !document.body.classList.contains('panel-open') && !document.body.classList.contains('control-open')) {
            window.pywebview.api.toggle_fullscreen();
        } 
    });

    document.getElementById('btn-close').addEventListener('click', () => {
        window.pywebview.api.close_window();
    });

    const input = document.getElementById('message-input');
    const sendBtn = document.getElementById('send-btn');

    function submitMessage() {
        const text = input.value.trim();
        if (!text) return;
        if (!apiReady) { flashNote('Still starting up, try again in a second.'); return; }
        historyMessagesE1.querySelectorAll('.retry-btn').forEach((b) => b.remove());
        maybeInsertDateSeparator(document.getElementById('history-messages'), new Date().toISOString());
        appendHistoryMessage('user', text);
        sendHistory.push(text);
        recallIdx = sendHistory.length;
        captionFresh = true;
        document.getElementById('thinking-indicator').classList.add('visible');
        window.spawnBurst();
        window.setThinkingVisual(true);
        startReplyWatch();
        sendMessage(text);
        input.value = '';
    }

    sendBtn.addEventListener('click', submitMessage);

    const micBtn = document.getElementById('mic-btn');
    let listening = false;

    micBtn.addEventListener('mousedown', () => {
        if (listening) return;
        listening = true;
        micBtn.classList.add('listening');
        window.pywebview.api.start_listening();
    });

    document.addEventListener('mouseup', () => {
        if (!listening) return;
        listening = false;
        micBtn.classList.remove('listening');
        micBtn.classList.add('busy');
        window.pywebview.api.stop_listening();
    })

    input.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
            if (isImeEvent(e)) return;
            submitMessage();
        } else if (e.key === 'ArrowUp' && sendHistory.length) {
            e.preventDefault();
            recallIdx = Math.max(0, recallIdx - 1);
            input.value = sendHistory[recallIdx];
        } else if (e.key === 'ArrowDown' && sendHistory.length) {
            e.preventDefault();
            recallIdx = Math.min(sendHistory.length, recallIdx + 1);
            input.value = sendHistory[recallIdx] || '';
        }
    });

    document.getElementById('stop-btn').addEventListener('click', () => window.pywebview.api.stop_speaking());

    document.getElementById('attach-btn').addEventListener('click', async () => {
        const res = await window.pywebview.api.attach_file();
        if (!res || !res.ok) return;
        const input = document.getElementById('message-input');
        input.value = `I added "${res.name}" to the shared folder. `;
        input.focus();
    });

    document.getElementById('handsfree-btn').addEventListener('click', async () => {
        const res = await window.pywebview.api.set_handsfree(!handsfreeOn);
        if (res && res.ok) setHandsfree(res.on);
    });

    console.log("pywebview is API is ready")
});

function sendMessage(text) {
    if (!apiReady){
        console.warn("API not ready yet.");
        return;
    }
    window.pywebview.api.send_message(text);
}

function startReplyWatch() {
    stopReplyWatch();
    const note = document.getElementById('reply-note');
    note.textContent = '';
    watchTimer = setInterval(() => {
        window.pywebview.api.get_inflight().then((i) => {
            if (!i || i.elapsed < 5) return;
            const local = i.provider === 'ollama' ? ' (local model, slow ones can take a while)' : '';
            note.textContent = `Still working... waiting on ${i.model || i.provider}${local} - ${Math.round(i.elapsed)}s`;
        });
    }, 1500);
}

function stopReplyWatch() {
    clearInterval(watchTimer);
    watchTimer = null;
    captionE1.querySelectorAll('.caption-stream').forEach((n) => n.remove());
    document.getElementById('reply-note').textContent = '';
}

let speakingFlag = false;

function hideCaptionLater(ms) {
    clearTimeout(captionTimeout);
    if (speakingFlag) return;
    captionTimeout = setTimeout(() => captionE1.classList.remove('visible'), ms);
}

function revealWords(line, text) {
    const words = text.split(' ');
    const step = Math.min(230, 9000 / Math.max(1, words.length));
    words.forEach((w, i) => {
        const s = document.createElement('span');
        s.className = 'cw';
        s.textContent = w + ' ';
        line.appendChild(s);
        setTimeout(() => s.classList.add('on'), i * step);
    });
}

function receiveStream(text) {
    if (!text) return;
    if (captionFresh) { captionE1.replaceChildren(); captionFresh = false; }
    captionE1.querySelectorAll('.typing-dots').forEach((n) => n.remove());
    let line = captionE1.querySelector('.caption-stream');
    if (!line) {
        line = document.createElement('div');
        line.className = 'caption-line caption-stream';
        captionE1.appendChild(line);
    }
    line.textContent = text;
    captionE1.classList.add('visible');
    clearTimeout(captionTimeout);
}
window.receiveStream = receiveStream;

function showCaption(text) {
    captionE1.querySelectorAll('.caption-stream').forEach((n) => n.remove());
    if (captionFresh) { captionE1.replaceChildren(); captionFresh = false; }
    captionE1.querySelectorAll('.typing-dots').forEach((n) => n.remove());
    const line = document.createElement('div');
    line.className = 'caption-line';
    if (uiPrefs.word_reveal) revealWords(line, text); else line.textContent = text;
    captionE1.appendChild(line);
    captionE1.classList.add('visible');
    hideCaptionLater(Math.max(6000, text.length * 70));
}

function noteUnread(text) {
    if (document.hasFocus()) return;
    unread += 1;
    setUnread(unread);
    if (uiPrefs.notify && text) window.pywebview.api.notify(text);
}

function setUnread(n) {
    unread = n;
    document.title = n ? `(${n}) Aria` : 'Aria';
    const badge = document.getElementById('unread-badge');
    if (badge) { badge.textContent = n > 9 ? '9+' : String(n); badge.classList.toggle('on', n > 0); }
    if (apiReady) window.pywebview.api.set_unread(n).catch(() => {});
}

window.addEventListener('focus', () => { if (unread) setUnread(0); });

function receiveTyping() {
    if (captionFresh) { captionE1.replaceChildren(); captionFresh = false; }
    if (!captionE1.querySelector('.typing-dots')) {
        const dots = document.createElement('div');
        dots.className = 'typing-dots';
        dots.innerHTML = '<span></span><span></span><span></span>';
        captionE1.appendChild(dots);
    }
    captionE1.classList.add('visible');
    clearTimeout(captionTimeout);
}

function receiveNoReply(mood, is_sleeping) {
    stopReplyWatch();
    window.setThinkingVisual(false);
    document.getElementById('thinking-indicator').classList.remove('visible');
    updateMoodVisuals(mood);
    window.setSleepingVisual(is_sleeping);
    const note = document.getElementById('reply-note');
    note.textContent = 'No reply this time. Check the model status (and routing mode) in the control panel.';
    setTimeout(() => { if (note.textContent.startsWith('No reply')) note.textContent = ''; }, 8000);
}

function receiveReply(text, mood, is_sleeping, traceId = null) {
    if (!text || !text.trim()) { receiveNoReply(mood, is_sleeping); return; }
    stopReplyWatch();
    window.setThinkingVisual(false);
    document.getElementById('thinking-indicator').classList.remove('visible');
    showCaption(text);

    const wasAtBottom = historyMessagesE1.scrollHeight - historyMessagesE1.scrollTop - historyMessagesE1.clientHeight < 40;
    maybeInsertDateSeparator(historyMessagesE1, new Date().toISOString());
    appendHistoryMessage('assistant', text, null, true, traceId);
    if (!wasAtBottom) jumpBtn.classList.add('visible');

    noteUnread(text);
    updateMoodVisuals(mood);
    window.setSleepingVisual(is_sleeping);
    if (window.expressFromText) window.expressFromText(text);
}

function receiveTranscript(text) {
    document.getElementById('mic-btn').classList.remove('busy');
    if (!text) return;
    const input = document.getElementById('message-input');
    input.value = text;
    if (uiPrefs.voice_review) { input.focus(); return; }
    document.getElementById('send-btn').click();
}

function receiveUnprompted(text, mood, traceId = null) {
    updateMoodVisuals(mood);
    window.setSleepingVisual(false);
    window.spawnBurst();

    captionFresh = true;
    showCaption(text);

    if (window.expressFromText) window.expressFromText(text);

    maybeInsertDateSeparator(historyMessagesE1, new Date().toISOString());
    appendHistoryMessage('assistant', text, null, true, traceId);
    noteUnread(text);
}

function receiveTelegram(role, text, mood, isSleeping, traceId=null) {
    maybeInsertDateSeparator(historyMessagesE1, new Date().toISOString());
    appendHistoryMessage(role, text, null, true, traceId, false, 'telegram');
    if (role === 'assistant') {
        captionFresh = true;
        showCaption(text);
        window.spawnBurst();
        noteUnread(text);
        if (mood) updateMoodVisuals(mood);
        if (window.expressFromText) window.expressFromText(text);
        window.setSleepingVisual(isSleeping);
    }
}

function setSpeaking(on) {
    document.getElementById('stop-btn').classList.toggle('visible', !!on);
    window.setSpeakingVisual(!!on);
    speakingFlag = !!on;
    if (on && captionE1.childElementCount) captionE1.classList.add('visible');
    hideCaptionLater(on ? 0 : 2500);
}

function openControl(view) {
    document.getElementById('control-panel').classList.add('open');
    document.body.classList.add('control-open');
    document.querySelector(`.control-tab[data-view="${view}"]`).click();
}

function openTrace(traceId) {
    pendingTraceFocus = traceId;
    openControl('traces');
}

function openFactInMemory(text) {
    const clean = String(text).replace(/^\[vague\]\s*/, '');
    memUI.q = clean;
    memUI.subject = '';
    memUI.category = '';
    memUI.expiring = false;
    memUI.limit = 100;
    memUI.view = null;
    memUI.selected.clear();
    document.getElementById('memory-search-input').value = clean;
    document.querySelector('.memory-tab[data-tab="facts"]').click();
    openControl('memory');
}

function loadPrefs() {
    window.pywebview.api.get_prefs().then((p) => {
        uiPrefs = p;
        document.getElementById('pref-voice-review').checked = !!p.voice_review;
        document.getElementById('pref-on-top').checked = !!p.always_on_top;
        document.getElementById('pref-notify').checked = !!p.notify;
    });
}

function wireStatusExtras() {
    document.querySelectorAll('#route-seg button').forEach((b) => b.addEventListener('click', async () => {
        await window.pywebview.api.set_route_mode(b.dataset.mode);
        refreshDebugStatus();
    }));
    document.querySelectorAll('#quiet-seg button').forEach((b) => b.addEventListener('click', async () => {
        await window.pywebview.api.set_quiet(parseInt(b.dataset.min, 10));
        refreshDebugStatus();
    }));
    document.getElementById('pro-skip').addEventListener('click', async (e) => {
        const on = e.currentTarget.dataset.vetoed !== '1';
        await window.pywebview.api.proactive_veto(on);
        refreshDebugStatus();
    });
    document.getElementById('pro-cap').addEventListener('change', async (e) => {
        const r = await window.pywebview.api.set_proactive_cap(parseInt(e.target.value, 10) || 0);
        e.target.value = r.cap;
        refreshDebugStatus();  
    });
    const saveQuietWindow = async () => {
        const from = parseInt(document.getElementById('quiet-start').value, 10);
        const to = parseInt(document.getElementById('quiet-end').value, 10);
        if (Number.isNaN(from) || Number.isNaN(to)) return;
        await window.pywebview.api.set_quiet_window(from, to);
        refreshDebugStatus();
    };
    document.getElementById('quiet-start').addEventListener('change', saveQuietWindow);
    document.getElementById('quiet-end').addEventListener('change', saveQuietWindow);
    const pref = (id, key) => document.getElementById(id).addEventListener('change', async (e) => {
        const r = await window.pywebview.api.set_pref(key, e.target.checked);
        if (r.ok) uiPrefs = r.prefs;
    });
    pref('pref-voice-review', 'voice_review');
    pref('pref-on-top', 'always_on_top');
    pref('pref-notify', 'notify');
}

document.addEventListener('keydown', (e) => {
    const controlOpen = document.getElementById('control-panel').classList.contains('open');
    const historyOpen = document.getElementById('history-panel').classList.contains('open');
    if (e.key === 'Escape') {
        if (controlOpen) document.getElementById('btn-control-close').click();
        else if (historyOpen) document.getElementById('btn-history-close').click();
        else if (apiReady) window.pywebview.api.stop_speaking();
    } else if (e.ctrlKey && !e.altKey && e.key.toLowerCase() === 'h') {
        e.preventDefault();
        document.getElementById('btn-history').click();
    } else if (e.ctrlKey && !e.altKey && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        document.getElementById('message-input').focus();
    } else if (e.ctrlKey && !e.altKey && e.key === '/') {
        e.preventDefault();
        openControl('settings');
    } else if (e.ctrlKey && !e.altKey && e.key === ',') {
        e.preventDefault();
        document.getElementById('btn-control').click();
    } else if (e.ctrlKey && !e.altKey && e.key.toLowerCase() === 'f') {
        e.preventDefault();
        if (!historyOpen) document.getElementById('btn-history').click();
        document.getElementById('history-search-input').focus();
    }
});

function loadPendingSkills() {
    window.pywebview.api.list_pending_skills().then((skills) => {
        const list = document.getElementById('skills-list');
        list.innerHTML = '';
        if (skills.length == 0) {
            list.innerHTML = '<div class="skill-empty">No pending proposals.</div>';
            return;
        }
        skills.forEach((s) => {
            const item = document.createElement('div');
            item.className = 'skill-item';

            const nameE1 = document.createElement('div');
            nameE1.className = 'skill-name';
            nameE1.textContent = s.name;

            const descE1 = document.createElement('div');
            descE1.className = 'skill-desc';
            descE1.textContent = s.description;

            const needE1 = document.createElement('div');
            needE1.className = 'skill-need';
            needE1.textContent = `need: ${s.need}`;

            const codeE1 = document.createElement('pre');
            codeE1.className = 'skill-code';
            codeE1.style.display = 'none';

            const actions = document.createElement('div');
            actions.className = 'skill-actions';
            actions.innerHTML = `
                <button class="skill-view-btn">View code</button>
                <button class="skill-approve-btn">Approve</button>
                <button class="skill-reject-btn">Reject</button>`;

            item.append(nameE1, descE1, needE1, codeE1, actions);

            item.querySelector('.skill-view-btn').addEventListener('click', () => {
                if (codeE1.style.display === 'none') {
                    window.pywebview.api.get_skill_code(s.id).then((res) => {
                        codeE1.textContent = res.code || res.error;
                        codeE1.style.display = 'block';
                    });
                } else {
                    codeE1.style.display = 'none';
                }
            });
            item.querySelector('.skill-approve-btn').addEventListener('click', () => {
                window.pywebview.api.approve_skill(s.id).then(() => { loadPendingSkills(); loadInstalledSkills(); });
            });
            item.querySelector('.skill-reject-btn').addEventListener('click', () => {
                window.pywebview.api.reject_skill(s.id).then(() => loadPendingSkills());
            });

            list.appendChild(item);
        });
    });
}

async function loadInstalledSkills() {
    const list = document.getElementById('installed-skills-list');
    const skills = await api().skills_list_all();
    list.replaceChildren();
    if (!skills.length) {
        list.appendChild(el('div', 'skill-empty', 'No installed skills.'));
        return;
    }
    skills.forEach((s) => {
        const row = el('div', 'memory-row fact-row');
        const err = el('div', 'memory-error');

        const body = el('div', 'fact-body');
        body.append(
            el('div', 'skill-name', s.file),
            el('div', 'skill-desc', s.description),
            el('div', 'memory-meta',
                (s.enabled ? 'enabled' : 'disabled') +
                ` · ${s.runs || 0} runs · ${s.failures || 0} failed` +
                (s.last_error ? ` · last error: ${s.last_error}` : '')),
            err,
        );

        const tools = el('div', 'row-tools');
        tools.append(
            button(s.enabled ? 'Disable' : 'Enable', '', async () => {
                const r = await api().skills_set_enabled(s.file, !s.enabled);
                if (!r.ok) { err.textContent = r.error; return; }
                loadInstalledSkills();
            }),
            button('Test', '', async () => {
                err.textContent = 'Testing...';
                const r = await api().skills_selftest(s.file);
                err.textContent = r.error ? r.error
                    : r.ok ? `Passed ${r.checked} checks.`
                    : `Failed: ${r.failed.join(' | ')}`;
            }),
            armedButton('Delete', 'danger', async () => {
                const r = await api().skills_delete(s.file);
                if (!r.ok) { err.textContent = r.error; return; }
                loadInstalledSkills();
            }),
        );

        row.append(body, tools);
        list.appendChild(row);
    });
}

const api = () => window.pywebview.api;

const memUI = {
    tab: "facts",
    q: '',
    subject: '', category: '', sort: 'importance', desc: true, limit: 100, expiring: false,
    selected: new Set(),
    chatLimit: 50,
    view: null,
}

function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
}

function button(label, cls, onClick) {
    const b = el('button', `memory-btn ${cls || ''}`, label);
    if (onClick) b.addEventListener('click', onClick);
    return b;
}


function armedButton(label, cls, onConfirm, armedLabel = 'Sure?') {
    const b = button(label, cls);
    let timer = null;
    b.addEventListener('click', () => {
        if (b.dataset.armed) {
            clearTimeout(timer);
            delete b.dataset.armed;
            b.textContent = label;
            onConfirm();
            return;
        }
        b.dataset.armed = '1';
        b.textContent = armedLabel;
        timer = setTimeout(() => { delete b.dataset.armed; b.textContent = label; }, 3000);
    });
    return b;
}

function selectOf(options, value, onChange) {
    const s = el('select', 'memory-select');
    options.forEach(([v, label]) => {
        const o = el('option', '', label);
        o.value = v;
        if (v == value) o.selected = true;
        s.appendChild(o);
    });
    s.addEventListener('change', () => onChange(s.value));
    return s;
}

const fmtMood = (m) => (m ? `w${m.warmth} p${m.playfulness} c${m.concern} e${m.energy}` : '');

async function loadTraces(focusId = pendingTraceFocus) {
    pendingTraceFocus = null;
    const list = document.getElementById('traces-list');
    const rows = await window.pywebview.api.get_traces(30, focusId);
    list.replaceChildren();
    if (!rows.length) { list.appendChild(el('div', 'skill-empty', 'No turns recorded yet.')); return; }
    rows.forEach((t) => {
        const d = t.data;
        const won = (d.attempts || []).filter((a) => a.ok).pop();
        const row = el('div', 'memory-row trace-row');
        row.dataset.id = t.id;
        const head = el('div', 'trace-head');
        head.append(el('span', 'trace-prov', `${t.kind || 'chat'} · ${won ? won.provider : 'no provider'}`),
                    el("span", 'memory-meta', `${(d.total_ms / 1000).toFixed(1)}s`));
        const detail = el('div', 'trace-detail');
        detail.hidden = true;
        const lines = [];
        (d.attempts || []).forEach((a) => lines.push(`${a.ok ? 'ok ' : 'fail'} ${a.provider} ${a.ms}ms${a.error ? ' - ' + a.error : ''}`));
        (d.tools || []).forEach((x) => lines.push(`tool ${x.name}(${JSON.stringify(x.args)})`));
        if (d.mood_before) lines.push(`mood: ${fmtMood(d.mood_before)} -> ${fmtMood(d.mood_after)}`);
        if (d.ollama_prompt_tokens) lines.push(`local prompt tokens: ${d.ollama_prompt_tokens}`);
        if (d.reason) lines.push(`why she reached out: ${d.reason}`);
        if (d.mood_cause) lines.push(`mood cause: ${d.mood_cause}`);
        if (d.relationship) lines.push(`relationship: closeness ${d.relationship.closeness}, trust ${d.relationship.trust}, tension ${d.relationship.tension}`);
        if (d.prompt_chars) lines.push(`prompt chars: ${d.prompt_chars}`);
        detail.appendChild(el('div', '', lines.join('\n')));
        if (d.facts && d.facts.length) {
            detail.appendChild(el('div', 'memory-meta', 'memories used (click to open):'));
            d.facts.forEach((f) => {
                const link = el('div', 'trace-fact', f);
                link.addEventListener('click', (e) => {e.stopPropagation(); openFactInMemory(f); });
                detail.appendChild(link);
            });
        }
        row.addEventListener('click', () => { detail.hidden = !detail.hidden; });
        row.append(head, el('div', 'fact-text', t.user_text || `(${t.kind || 'unprompted'})`),
                    el('div', 'memory-meta', 'Aria: ' + (t.reply || '')), detail);
        list.appendChild(row);
        if (focusId !== null && focusId !== undefined && t.id === focusId) {
            detail.hidden = false;
            row.classList.add('focused');
            setTimeout(() => row.scrollIntoView({ block: 'nearest' }), 0);
        }
    });
}

async function loadPlanner() {
    const data = await api().get_planner();
    const rem = document.getElementById('reminders-list');
    const tasks = document.getElementById('tasks-list');
    rem.replaceChildren();
    tasks.replaceChildren();

    if (!data.reminders.length) rem.appendChild(el('div', 'skill-empty', 'No pending reminders.'));
    data.reminders.forEach((r) => {
        const row = el('div', 'memory-row fact-row');
        const body = el('div', 'fact-body');
        body.append(el('div', 'fact-text', r.text), el('div', 'memory-meta', `due ${fmtTime(r.due_at)}`));
        const tools = el('div', 'row-tools');
        tools.append(armedButton('Cancel', 'danger', async () => {
            await api().cancel_reminder(r.id);
            loadPlanner();
        }));
        row.append(body, tools);
        rem.appendChild(row);
    });

    if (!data.tasks.length) tasks.appendChild(el('div', 'skill-empty', 'No open tasks.'));
    data.tasks.forEach((t) => tasks.appendChild(el('div', 'memory-row', `#${t.id} ${t.text}`)));
}

let lastAsstSig = '', lastAgendaSig = '';

function keepScroll(fn) {
    const boxes = [document.getElementById('control-views'), document.querySelector('.control-view[data-view="assistant"]')]
        .filter(Boolean);
    const tops = boxes.map((b) => b.scrollTop);
    fn();
    boxes.forEach((b, i) => { b.scrollTop = tops[i]; });
}

async function loadAssistant() {
    try {
        const s = await api().get_assistant();
        const sig = JSON.stringify(s);
        if (sig !== lastAsstSig) {
            lastAsstSig = sig;
            keepScroll(() => renderAssistant(s));
        }
        api().get_agenda().then((a) => {
            const asig = JSON.stringify(a);
            if (asig === lastAgendaSig) return;
            lastAgendaSig = asig;
            keepScroll(() => renderAgenda(a));
        }).catch(() => {});
    } catch (e) {
        lastAsstSig = '';
        document.getElementById('asst-state').replaceChildren(el('div', "skill-empty", 'Could not load the assistant panel.'));
    }
}

function asstEmpty(box, text) {
    box.replaceChildren(el('div', 'skill-empty', text));
}

async function decideApproval(id, approve, row) {
    const btns = row.querySelectorAll('button');
    btns.forEach((b) => { b.disabled = true; });
    let msg, ok = false;
    try {
        const r = await api().assistant_decide(id, approve);
        ok = !!r && (r.status === 'approved' || r.status === 'denied');
        msg = (r && r.text) || (ok ? 'Done.' : 'No answer from Aria.');
    } catch (err) {
        msg = 'Could not reach Aria. ' + err;
    }
    let out = row.querySelector('.asst-result');
    if (!out) { out = el('div', 'memory-meta asst-result'); row.appendChild(out); }
    out.textContent = msg.slice(0, 300);
    out.style.color = ok ? '' : '#e05252';
    flashNote(msg.slice(0, 160), ok ? 5000 : 9000);
    if (!ok) btns.forEach((b) => { b.disabled = false; });
    setTimeout(loadAssistant, ok ? 1200 : 2500);
}

function renderAssistant(s) {
    const st = document.getElementById('asst-state');
    st.replaceChildren();
    const bar = el('div', `asst-bar ${s.paused ? 'paused' : ''}`);
    bar.append(el('span', 'asst-bar-text', s.paused ? 'Paused: only read-only things work' : 'Active'));
    bar.append(s.paused
        ? button('Resume', 'primary', async () => { await api().assistant_set_paused(false); loadAssistant(); })
        : armedButton('Stop everything', 'danger', async () => { await api().assistant_set_paused(true); loadAssistant(); })
    );
    st.appendChild(bar);

    if (s.approvals.length) bar.prepend(el('span', 'asst-badge', String(s.approvals.length)));
    if (window.setApprovalVisual) window.setApprovalVisual(s.approvals.length);

    const ap = document.getElementById('asst-approvals');
    ap.replaceChildren();
    if (!s.approvals.length) asstEmpty(ap, 'Nothing needs your OK.');
    s.approvals.forEach((a) => {
        const row = el('div', 'memory-row asst-approval');
        row.append(el('div', 'fact-text', a.summary || a.tool), el('div', 'memory-meta asst-dim', fmtUtc(a.created_at)));
        const tools = el('div', 'asst-actions-row');
        tools.append(
            button('Approve', 'primary', (e) => decideApproval(a.id, true, row)),
            button('Deny', 'danger', (e) => decideApproval(a.id, false, row))
        );
        row.appendChild(tools);
        ap.appendChild(row);
    });

    const mail = document.getElementById('asst-mail');
    mail.replaceChildren();
    if (!s.accounts.length) asstEmpty(mail, 'No google account connected yet.');
    else if (!s.mail.length) asstEmpty(mail, 'Nothing important in the last 2 days.');
    s.mail.forEach((m) => {
        const row = el('div', 'memory-row');
        const head = el('div', 'asst-line');
        head.append(el('span', 'asst-chip', m.account), el('span', 'fact-text', m.subject));
        row.append(head, el('div', 'memory-meta asst-dim', m.sender));
        mail.appendChild(row);
    });

    const jobs = document.getElementById('asst-jobs');
    jobs.replaceChildren();
    if (!s.jobs.length) asstEmpty(jobs, 'No jobs yet.');
    s.jobs.forEach((j) => {
        const row = el('div', 'memory-row fact-row');
        const body = el('div', 'fact-body');
        const head = el('div', 'asst-line');
        head.append(el('span', `asst-chip st-${j.status}`, j.repeat_daily_at ? `${j.status} · daily ${j.repeat_daily_at}` : j.status),
                    el('span', 'asst-dim', `#${j.id}`));
        body.append(head, el('div', 'fact-text', j.kind === 'morning' ? 'Morning check-in' : j.goal));
        if (j.error && j.status === 'failed') body.append(el('div', 'memory-error', j.error));
        row.appendChild(body);
        if (j.status === 'queued' || j.status === 'running') {
            const tools = el('div', 'row-tools');
            tools.append(armedButton('Cancel', 'danger', async () => { await api().assistant_cancel_job(j.id); loadAssistant(); }));
            row.append(tools);
        }
        jobs.appendChild(row);
    });

    const acts = document.getElementById('asst-actions');
    acts.replaceChildren();
    if (!s.actions.length) asstEmpty(acts, 'Nothing yet.');
    s.actions.forEach((a) => {
        const row = el('div', 'memory-row');
        const head = el('div', 'asst-line');
        head.append(el('span', `asst-chip tier-${a.ok ? a.tier : 'fail'}`, a.ok ? a.tier : 'failed'), el('span', 'fact-text', a.tool));
        row.append(head, el('div', 'memory-meta asst-dim', `${fmtUtc(a.at)} ${a.result}`));
        acts.appendChild(row);
    });

    const tg = document.getElementById('asst-toggles');
    tg.replaceChildren();
    const toggle = (label, on, fn) => {
        const l = el('label', 'pref-row');
        const c = document.createElement('input');
        c.type = 'checkbox';
        c.checked = !!on;
        c.addEventListener('change', async () => { await fn(c.checked); loadAssistant(); });
        l.append(c, document.createTextNode(' ' + label));
        return l;
    };

    const holder = el('div', 'asst-toggles');
    holder.append(
        toggle('Watch my inboxes' + (s.accounts.length ? ` (${s.accounts.join(', ')})` : ''), s.mail_enabled, (v) => api().assistant_set_mail(v)),
        toggle('Morning check-in', s.morning_enabled, (v) => api().assistant_set_morning(v))
    );
    tg.appendChild(holder);
}

function renderAgenda(a) {
    const box = document.getElementById('asst-agenda');
    box.replaceChildren();
    if (!a.ok) return asstEmpty(box, a.error || 'Calendar unavailable.');
    if (!a.events.length) return asstEmpty(box, 'Nothing on the calendar.');
    let last = null;
    a.events.forEach((e) => {
        if (e.day != last) { box.appendChild(el('div', 'asst-day', e.day)); last = e.day; }
        const row = el('div', 'memory-row');
        const head = el('div', 'asst-line');
        head.append(el('span', 'asst-when', e.when || ''), el('span', 'fact-text', e.title));
        row.appendChild(head);
        if (e.where) row.appendChild(el('div', 'memory-meta asst-dim', e.where));
        box.appendChild(row);
    });
}

const fmtTime = (t) => (t ? String(t).replace('T', ' ').slice(0, 16) : '');

const fmtUtc = (t) => {
    if (!t) return '';
    const d = parseUtc(t);
    if (isNaN(d)) return String(t);
    const p = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

const memToolbar = () => document.getElementById('memory-toolbar');
const memContent = () => document.getElementById('memory-content');

document.querySelectorAll('.memory-tab').forEach((tab) => {
    tab.addEventListener('click', () => {
        document.querySelectorAll('.memory-tab').forEach((t) => t.classList.remove('active'));
        tab.classList.add('active');
        memUI.selected.clear();
        loadMemoryTab(tab.dataset.tab);
    });
});

function runMemorySearch() {
    memUI.q = document.getElementById('memory-search-input').value.trim();
    memUI.selected.clear();
    loadMemoryTab(memUI.tab);
}
document.getElementById('memory-search-btn').addEventListener('click', runMemorySearch);
document.getElementById('memory-search-input').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') runMemorySearch();
});

function loadMemoryTab(tab) {
    memUI.tab = tab;
    if (tab === 'facts') return renderFacts();
    if (tab === 'conversation') return renderChat();
    if (tab === 'mood') return renderMood();
    if (tab === 'state') return renderState();
    if (tab === 'stars') return renderStars();
    if (tab === 'recall') return renderRecall();
}

async function renderFacts() {
    const bar = memToolbar(), content = memContent();
    if (memUI.view === 'review') return renderReview();
    if (memUI.view === 'dupes') return renderDupes();
    bar.replaceChildren();
    content.replaceChildren();

    const [summary, res] = await Promise.all([
        api().mem_facts_summary(),
        api().mem_list_facts(memUI.subject || null, memUI.category || null, memUI.q || null, memUI.sort, memUI.desc, memUI.limit, 0, memUI.expiring ? 7 : null),
    ]);
    if (memUI.tab !== 'facts') return;
    bar.replaceChildren();
    content.replaceChildren();

    const subjOpts = [['', 'All subjects'], ...summary.subjects.map((s) => [s.subject || '', `${s.subject || '(none)'} (${s.n})`])];
    const catOpts = [['', 'All categories'], ...summary.categories.map((c) => [c.category, `${c.category} (${c.n})`])];
    const sortOpts = [['importance', 'Importance'], ['created_at', 'Newest'], ['last_referenced', 'Last Used'], ['category', 'Category']];

    const filters = el('div', 'memory-filters');
    filters.append(
        selectOf(subjOpts, memUI.subject, (v) => { memUI.subject = v; memUI.selected.clear(); renderFacts(); }),
        selectOf(catOpts, memUI.category, (v) => { memUI.category = v; memUI.selected.clear(); renderFacts(); }),
        selectOf(sortOpts, memUI.sort, (v) => { memUI.sort = v; renderFacts(); }),
        button(memUI.desc ? '↓' : '↑', '', () => { memUI.desc = !memUI.desc; renderFacts(); }),
        button('Expiring 7d', memUI.expiring ? 'primary' : '', () => { memUI.expiring = !memUI.expiring; memUI.selected.clear(); renderFacts(); }),
    );
    bar.appendChild(filters);

    const dl = el('datalist');
    dl.id = 'category-list';
    summary.categories.forEach((c) => { const o = el('option'); o.value = c.category; dl.appendChild(o); });
    bar.appendChild(dl);

    const actions = el('div', 'memory-filters');
    const addHolder = el('div', 'fact-add-holder');
    actions.append(
        button('+ Add fact', 'primary', () => {
            if (addHolder.firstChild) { addHolder.replaceChildren(); return; }
            addHolder.appendChild(factEditor(null, () => renderFacts()));
        }),
        el('span', 'memory-meta', `${res.total} fact${res.total === 1 ? '' : 's'}`),
    );
    const selSlot = el('span', 'sel-slot');
    memUI.refreshSelection = () => {
        selSlot.replaceChildren();
        if (!memUI.selected.size) return;
        selSlot.append(armedButton(`Delete ${memUI.selected.size} selected`, 'danger', async () => {
            await api().mem_delete_facts([...memUI.selected]);
            memUI.selected.clear();
            renderFacts();
        }));
    };
    memUI.refreshSelection();
    actions.append(selSlot,
        button('Review new', '', () => { memUI.view = 'review'; renderFacts(); }),
        button('Find duplicates', '', () => { memUI.view = 'dupes'; renderFacts(); })
    );
    if (res.total > 0 && !memUI.expiring) {
        const scope = (memUI.subject || memUI.category || memUI.q) ? 'matching' : 'ALL';
        actions.append(armedButton(`Delete ${scope} ${res.total}`, 'danger', async () => {
            await api().mem_clear_facts(memUI.subject || null, memUI.category || null, memUI.q || null);
            memUI.selected.clear();
            renderFacts();
        }, 'Backs up first - sure?'));
    }
    bar.append(actions, addHolder);

    if (!res.rows.length) content.appendChild(el('div', 'skill-empty', 'No facts match.'));
    res.rows.forEach((f) => content.appendChild(factRow(f)));

    if (res.total > res.rows.length) {
        content.appendChild(button(`Load more (${res.total - res.rows.length} left)`, '', () => {
            memUI.limit += 100;
            renderFacts();
        }));
    }
}

function factRow(f) {
    const row = el('div', 'memory-row fact-row');

    const cb = el('input');
    cb.type = 'checkbox';
    cb.checked = memUI.selected.has(f.id);
    cb.addEventListener('change', () => {
        cb.checked ? memUI.selected.add(f.id) : memUI.selected.delete(f.id);
        if (memUI.refreshSelection) memUI.refreshSelection();
    });

    const body = el('div', 'fact-body');
    body.append(
        el('div', 'fact-text', f.fact),
        el('div', 'memory-meta',
            `#${f.id} · ${f.subject} · ${f.category}${f.kind && f.kind !== 'fact' ? ' · ' + f.kind : ''} · imp ${Number(f.importance).toFixed(2)}` +
            (f.pinned ? ' · pinned' : '') +
            (f.valid_until ? ` · until ${fmtTime(f.valid_until)}` : '') +
            (f.last_referenced ? ` · used ${fmtTime(f.last_referenced)}` : '')),
    );

    const tools = el('div', 'row-tools');
    tools.append(
        button(f.pinned ? 'Unpin' : 'Pin', '', async () => { await api().mem_pin_fact(f.id, !f.pinned); renderFacts(); }),
        button('why?', '', async () => {
            const old = row.querySelector('.fact-source');
            if (old) { old.remove(); return; }
            const res = await api().mem_fact_source(f.id);
            const box = el('div', 'fact-source memory-meta');
            box.style.whiteSpace = 'pre-wrap';
            box.textContent = res.ok
                ? res.rows.map(m => `${m.role}: ${m.content}`).join('\n')
                : (res.error || 'No source recorded.');
            body.appendChild(box);
        }),
        button('Edit', '', () => row.replaceWith(editableFactRow(f))),
        armedButton('Del', 'danger', async () => { await api().mem_delete_facts([f.id]); renderFacts(); }, 'Sure?'),
    );

    row.append(cb, body, tools);
    return row;
}

function editableFactRow(f) {
    const row = el('div', 'memory-row');
    row.appendChild(factEditor(f, () => renderFacts()));
    return row;
}

function factEditor(f, onDone) {
    const box = el('div', 'fact-editor');

    const ta = el('textarea');
    ta.rows = 2;
    ta.value = f ? f.fact : 'User ';
    ta.placeholder = ' User likes ... / Aria likes ...';

    const cat = el('input');
    cat.value = f ? f.category : 'general';
    cat.setAttribute('list', 'category-list');
    cat.placeholder = 'category';

    const imp = el('input');
    imp.type = 'range'; imp.min = 0; imp.max = 1; imp.step = 0.05;
    imp.value = f ? f.importance : 0.5;
    const impLabel = el('span', 'memory-meta', Number(imp.value).toFixed(2));
    imp.addEventListener('input', () => { impLabel.textContent = Number(imp.value).toFixed(2); });

    const err = el('div', 'memory-error');

    const save = button('Save', 'primary', async () => {
        const args = [ta.value, cat.value, parseFloat(imp.value)];
        const res = f ? await api().mem_update_fact(f.id, ...args) : await api().mem_add_fact(...args);
        if (!res.ok) { err.textContent = res.error || 'Failed.'; return; }
        onDone();
    });
    ta.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); save.click(); }
        if (e.key === 'Escape') onDone();
    });

    const line = el('div', 'fact-editor-row');
    line.append(cat, imp, impLabel);
    const btns = el('div', 'fact-editor-row');
    btns.append(save, button('Cancel', '', onDone));
    box.append(ta, line, err, btns);
    setTimeout(() => ta.focus(), 0);
    return box;
}

function reloadHistoryPanel() {
    historyMessagesE1.innerHTML = '';
    lastRenderedDate = null;
    oldestLoadedId = null;
    document.getElementById('load-older-btn').style.display = '';
    return window.pywebview.api.get_history().then((history) => {
        history.forEach((msg) => {
            maybeInsertDateSeparator(historyMessagesE1, msg.created_at);
            appendHistoryMessage(msg.role === 'user' ? 'user' : 'assistant', msg.content, msg.id, false, msg.trace_id, msg.flagged, msg.source, msg.created_at);
        });
        sendHistory = history.filter((m) => m.role === 'user').map((m) => m.content).slice(-50);
        recallIdx = sendHistory.length;
        if (history.length > 0) oldestLoadedId = history[0].id;
        refreshRetryButton();
    });
}

async function renderChat() {
    const bar = memToolbar(), content = memContent();
    bar.replaceChildren();
    content.replaceChildren();

    const res = await api().mem_list_messages(memUI.chatLimit, null, memUI.q || null);
    if (memUI.tab !== 'conversation') return;

    const actions = el('div', 'memory-filters');
    actions.append(el('span', 'memory-meta', `${res.total} message${res.total === 1 ? '' : 's'}`));
    if (res.total > 0 && !memUI.q) {
        actions.append(armedButton('Clear whole conversation', 'danger', async () => {
            await api().mem_clear_messages();
            reloadHistoryPanel();
            renderChat();
        }, 'Back up first - sure?'));
    }
    bar.appendChild(actions);

    if (res.total > res.rows.length) {
        content.appendChild(button(`Load older (${res.total - res.rows.length} more)`, '', () => {
            memUI.chatLimit += 50;
            renderChat();
        }));
    }
    if (!res.rows.length) content.appendChild(el('div', 'skill-empty', 'No messages.'));
    res.rows.forEach((m) => content.appendChild(chatRow(m)));
    content.scrollTop = content.scrollHeight;
}

function chatRow(m) {
    const row = el('div', 'memory-row fact-row');
    const body = el('div', 'fact-body');
    body.append(
        el('div', 'fact-text', m.content),
        el('div', 'memory-meta', `#${m.id} · ${m.role} · ${fmtUtc(m.created_at)}${SOURCE_LABELS[m.source] ? ' · ' + SOURCE_LABELS[m.source] : ''}`),
    );

    const done = () => { reloadHistoryPanel(); renderChat(); };

    const tools = el('div', 'row-tools');
    tools.append(
        button('Edit', '', () => {
            const box = el('div', 'fact-editor');
            const ta = el('textarea');
            ta.rows = 3; ta.value = m.content;
            const err = el('div', 'memory-error');
            const btns = el('div', 'fact-editor-row');
            btns.append(
                button('Save', 'primary', async () => {
                    const res = await api().mem_update_message(m.id, ta.value);
                    if (!res.ok) { err.textContent = res.error || 'Failed.'; return; }
                    done();
                }),
                button('Cancel', '', () => renderChat()),
            );
            box.append(ta, err, btns);
            row.replaceChildren(box);
            ta.focus();
        }),
        armedButton('Del', 'danger', async () => { await api().mem_delete_messages([m.id]); done(); }, 'Sure?'),
        armedButton('⤓', 'danger', async () => { await api().mem_delete_messages_from(m.id); done(); }, 'Del from here?'),
    );
    row.append(body, tools);
    return row;
}

async function renderMood() {
    const bar = memToolbar(), content = memContent();
    bar.replaceChildren();
    content.replaceChildren();
    
    const [status, history] = await Promise.all([api().get_debug_status(), api().mem_list_mood(30)]);
    if (memUI.tab !== 'mood') return;

    const sliders = {};
    const box = el('div', 'memory-row');
    box.appendChild(el('div', 'memory-section-title', 'Set current mood'));
    ['warmth', 'playfulness', 'concern', 'energy', 'curiosity'].forEach((k) => {
        const cur = status.mood[k] ?? 0.5;
        const line = el('div', 'fact-editor-row');
        const val = el('span', 'memory-meta', cur.toFixed(2));
        const s = el('input');
        s.type = 'range'; s.min = 0; s.max = 1; s.step = 0.05; s.value = cur;
        s.addEventListener('input', () => { val.textContent = Number(s.value).toFixed(2); });
        sliders[k] = s;
        line.append(el('span', 'mood-label', k), s, val);
        box.appendChild(line);
    });
    const btns = el('div', 'fact-editor-row');
    btns.append(
        button('Apply', 'primary', async () => {
            const v = (k) => parseFloat(sliders[k].value);
            await api().mem_set_mood(v('warmth'), v('playfulness'), v('concern'), v('energy'), v('curiosity'));
            const s = await api().get_debug_status();
            updateMoodVisuals(s.mood);
            renderMood();
        }),
        armedButton('Clear mood history', 'danger', async () => {
            await api().mem_clear_mood();
            const s = await api().get_debug_status();
            updateMoodVisuals(s.mood);
            renderMood();
        }, 'Backs up first - sure?'),
    );
    box.appendChild(btns);
    content.appendChild(box);

    content.appendChild(el('div', 'memory-section-title', `History (last ${history.length})`));
    history.forEach((h) => {
        content.appendChild(el('div', 'memory-row memory-meta',
            `${fmtUtc(h.recorded_at)} W ${h.warmth.toFixed(2)} · P ${h.playfulness.toFixed(2)} · C ${h.concern.toFixed(2)} · E ${h.energy.toFixed(2)} · Cu ${(h.curiosity ?? 0.5).toFixed(2)}` +
            (h.cause ? ` · ${h.cause}` : '')));
    });
}

async function renderState() {
    const bar = memToolbar(), content = memContent();
    bar.replaceChildren();
    content.replaceChildren();

    const [rows, counts] = await Promise.all([api().mem_list_state(), api().mem_counts()]);
    if (memUI.tab !== 'state') return;

    const data = el('div', 'memory-row');
    data.appendChild(el('div', 'memory-meta',
        `${counts.facts} facts · ${counts.messages} messages · ${counts.mood_entries} mood entries · ${counts.db_mb} MB`));
    const out = el('div', 'memory-meta');
    const line = el('div', 'fact-editor-row');
    line.append(
        button('Backup DB', '', async () => { const r = await api().mem_backup(); out.textContent = `Saved: ${r.path}`; }),
        button('Export JSON', '', async () => {
            const r = await api().mem_export(); 
            out.textContent = r.ok ? `Exported: ${r.path}` : '';
        }),
    );
    data.append(line, out);
    content.appendChild(data);

    content.appendChild(el('div', 'memory-section-title', 'companion_state'));
    rows.forEach((r) => {
        const row = el('div', 'memory-row');
        row.appendChild(el('div', 'memory-meta', r.key));
        const line = el('div', 'fact-editor-row');
        const input = el('input', 'state-input');
        input.value = r.value;
        input.title = r.value;
        const saved = el('span', 'memory-meta');
        input.addEventListener('keydown', async (e) => {
            if (e.key !== 'Enter') return;
            const res = await api().mem_set_state(r.key, input.value);
            saved.textContent = res.ok ? 'saved' : res.error;
        });
        line.append(input, saved,
            armedButton('Del', 'danger', async () => { await api().mem_delete_state(r.key); renderState(); }, 'Sure?'));
        row.appendChild(line);
        content.appendChild(row);
    });
}

setInterval(() => {
    try {
        api().get_assistant().then(s => {
            if (!window.setOrbCounts) return;
            window.setOrbCounts({ approvals: s.approvals.length, mail: s.mail.length,
                jobs: s.jobs.filter(j => j.status === 'running' || j.status === 'queued').length });  
        }).catch(() => {});
    } catch (e) {}
}, 15000);

const statusLine = document.createElement('div');
statusLine.id = 'status-line';
document.body.appendChild(statusLine);
window.setStatusLine = (t) => { statusLine.textContent = t ? t + '...' : ''; statusLine.classList.toggle('on', !!t); };
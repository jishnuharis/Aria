async function renderRecall() {
    memToolbar().replaceChildren();
    memContent().replaceChildren();
    const res = await api().mem_explain_recall(memUI.q || '');
    if (memUI.tab !== 'recall') return;
    const box = memContent();
    box.replaceChildren();
    memToolbar().replaceChildren(el('div', 'memory-meta',
        res.query ? `Recall for: "${res.query}"` : 'Type a message in the filter box and press Go.'
    ));
    if (!res.nodes.length) { box.appendChild(el('div', 'skill-empty', 'Nothing to show yet.')); return; }

    const NS = 'http://www.w3.org/2000/svg';
    const make = (tag, attrs) => {
        const n = document.createElementNS(NS, tag);
        Object.entries(attrs).forEach(([k, v]) => n.setAttribute(k, v));
        return n;
    };
    const svg = make('svg', { viewBox: '0 0 320 320', class: 'recall-graph'});
    const detail = el('div', 'memory-row recall-detail', 'Tap a dot to see why.');

    const picked = res.nodes.filter((n) => n.picked), rest = res.nodes.filter((n) => !n.picked);
    const pos = {};
    const ring = (list, radius, turn) => list.forEach((n, i) => {
        const a = (2 * Math.PI * i) / list.length + turn;
        pos[n.id] = [160 + radius * Math.cos(a), 160 + radius * Math.sin(a)];
    });
    ring(picked, 70, -Math.PI / 2);
    ring(rest, 135, -Math.PI / 3);

    const line = (a, b, cls) => svg.appendChild(make('line', { x1: a[0], y1: a[1], x2: b[0], y2: b[1], class: cls }));
    res.edges.forEach((e) => line(pos[e.a], pos[e.b], 'recall-edge'));
    picked.forEach((n) => line([160, 160], pos[n.id], 'recall-link'));
    svg.appendChild(make('circle', { cx: 160, cy: 160, r: 9, class: 'recall-query'}));

    const why = (n) => `#${n.id} ${n.fact}\n${n.picked ? 'RECALLED (' + n.picked + (n.vague ? ', vague' : '') + ')' : 'not recalled'}`
        + `\nscore ${n.score} = words ${n.parts.words} + importance ${n.parts.importance} + meaning ${n.parts.meaning}`
        + ` + recency ${n.parts.recency} + mood ${n.parts.mood}`
        + (n.shared.length ? `\nshared words: ${n.shared.join(', ')}` : '') + `\nsimilarity ${n.sim}`;
    
    res.nodes.forEach((n) => {
        const dot = make('circle', { cx: pos[n.id][0], cy: pos[n.id][1], r: 5 + 5 * n.importance,
            class: n.picked ? 'recall-dot picked' : 'recall-dot'
        });
        const label = make('text', { x: pos[n.id][0], y: pos[n.id][1] - 12, class: 'recall-label'});
        label.textContent = `#${n.id}`;
        dot.addEventListener('click', () => { detail.textContent = why(n); });
        svg.append(dot, label);
    });

    box.append(svg, detail);
    picked.forEach((n) => box.appendChild(el('div', 'memory-row', `${n.picked}: ${n.fact} (${n.score})`)));
}
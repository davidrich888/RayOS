// ==================== WEALTH ====================

function editQuote() {
    document.getElementById('quote-text-input').value = quote.text;
    document.getElementById('quote-author-input').value = quote.author;
    showModal('quote-modal');
}

function saveQuote() {
    quote.text = document.getElementById('quote-text-input').value;
    quote.author = document.getElementById('quote-author-input').value;
    localStorage.setItem('wealth_quote', JSON.stringify(quote));
    document.getElementById('wealth-quote-text').innerHTML = '"' + quote.text.replace(/\n/g, '<br>') + '"';
    document.getElementById('wealth-quote-author').textContent = '— ' + quote.author;
    hideModal('quote-modal');
    showToast('Quote saved');
}

function editGoal() {
    document.getElementById('wealth-goal-input').value = wealthGoal;
    showModal('goal-modal');
}

function saveGoal() {
    wealthGoal = parseInt(document.getElementById('wealth-goal-input').value) || 6500000;
    localStorage.setItem('wealth_goal', wealthGoal);
    document.getElementById('goal-target').textContent = formatNumber(wealthGoal);
    updateWealthDisplay();
    hideModal('goal-modal');
    showToast('Goal saved');
}

function renderAccountManager() {
    const c = document.getElementById('account-manager-list');
    const g = {};
    accounts.forEach(a => { if (!g[a.category]) g[a.category] = []; g[a.category].push(a); });
    let h = '';
    Object.keys(g).forEach(cat => {
        h += `<div style="margin-bottom:12px;"><div style="font-size:11px;color:var(--accent);margin-bottom:6px;">${CATEGORY_ICONS[cat] || ''} ${cat}</div>`;
        g[cat].forEach(a => {
            const amtDisplay = a.amount ? ` — ${a.currency} ${formatNumber(a.amount)}` : '';
            h += `<div style="display:flex;justify-content:space-between;align-items:center;padding:6px 0;border-bottom:1px solid var(--border);font-size:12px;"><span>${a.name} (${a.platform})${amtDisplay}</span></div>`;
        });
        h += '</div>';
    });
    if (!h) h = '<div style="text-align:center;padding:20px;color:var(--text-muted);">No accounts synced yet</div>';
    c.innerHTML = h;
}

function updateWealthDisplay() {
    if (wealthHistory.length > 0) {
        const lat = wealthHistory[wealthHistory.length - 1];
        const total = lat.totalAssets || 0;
        document.getElementById('display-total').textContent = formatMoney(total);
        document.getElementById('display-lastdate').textContent = lat.date || '--';
        document.getElementById('goal-current').textContent = formatNumber(total);
        const pct = Math.min(100, (total / wealthGoal) * 100);
        document.getElementById('goal-bar').style.width = pct + '%';
        document.getElementById('goal-pct').textContent = pct.toFixed(1) + '%';
        document.getElementById('goal-remain').textContent = '還差 ' + formatMoney(Math.max(0, wealthGoal - total));
        if (lat.monthlyGrowth !== null && lat.monthlyGrowth !== undefined) {
            const mg = lat.monthlyGrowth;
            document.getElementById('display-monthly').textContent = (mg > 0 ? '+' : '') + mg.toFixed(2) + '%';
            document.getElementById('display-monthly').className = 'summary-value ' + (mg >= 0 ? 'positive' : 'negative');
        }
        if (lat.yearlyGrowth !== null && lat.yearlyGrowth !== undefined) {
            const yg = lat.yearlyGrowth;
            document.getElementById('display-yearly').textContent = (yg > 0 ? '+' : '') + yg.toFixed(2) + '%';
            document.getElementById('display-yearly').className = 'summary-value ' + (yg >= 0 ? 'positive' : 'negative');
        }
        // MDD = current distance from all-time high (skip zero-asset entries)
        let mdd = lat.mdd;
        if (!mdd || mdd === 0) {
            const validHistory = wealthHistory.filter(h => (h.totalAssets || 0) > 0);
            if (validHistory.length > 0) {
                const peak = Math.max(...validHistory.map(h => h.totalAssets));
                const current = validHistory[validHistory.length - 1].totalAssets;
                mdd = peak > current ? peak - current : 0;
            }
        }
        // Emergency fund progress toward NT$3,000,000 (cover stat box)
        const statReserve = document.getElementById('stat-reserve');
        if (statReserve) {
            // Manually maintained: current emergency fund NT$1,000,000 (Ray, 2026-12-08); update when it changes
            const reserve = 1000000;
            const reservePct = Math.min(100, reserve / 3000000 * 100);
            statReserve.textContent = reservePct.toFixed(0) + '%';
            const reserveBar = document.getElementById('stat-reserve-bar');
            if (reserveBar) reserveBar.style.width = reservePct.toFixed(1) + '%';
        }
        // TWII algo account progress toward NT$1,000,000 (cover stat box)
        const statTwii = document.getElementById('stat-twii');
        if (statTwii) {
            // Manually maintained: current TWII account NT$400,000 (Ray, 2026-12-08); update when it changes
            const twii = 400000;
            const twiiPct = Math.min(100, twii / 1000000 * 100);
            statTwii.textContent = twiiPct.toFixed(0) + '%';
            const twiiBar = document.getElementById('stat-twii-bar');
            if (twiiBar) twiiBar.style.width = twiiPct.toFixed(1) + '%';
        }
        const statMdd = document.getElementById('stat-mdd');
        if (mdd && mdd > 0) {
            document.getElementById('display-mdd').textContent = formatMoney(mdd);
            document.getElementById('display-mdd').className = 'summary-value negative';
            if (statMdd) {
                statMdd.textContent = formatMoney(mdd);
                statMdd.style.color = '#e07a5f';
            }
        } else {
            document.getElementById('display-mdd').textContent = '--';
            document.getElementById('display-mdd').className = 'summary-value';
            if (statMdd) { statMdd.textContent = '--'; statMdd.style.color = ''; }
        }
        updateWealthChart();
    }
    const aiSuggestion = document.getElementById('wealth-ai-suggestion');
    if (aiSuggestion) aiSuggestion.innerHTML = '<strong>目標進度：</strong> ' + ((wealthHistory[wealthHistory.length-1]?.totalAssets || 0) / wealthGoal * 100).toFixed(1) + '%';
    if (typeof autoAnalyze === 'function') autoAnalyze('wealth');
}

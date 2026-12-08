// ==================== DAILY HABITS ====================

const ALL_HABITS = ['trading', 'advertise', 'deliver', 'gym', 'fatloss', 'ai', 'nofap', 'sleep', 'earlyrise', 'pullup', 'chest', 'shadowbox'];

const HABIT_META = {
    trading:   { emoji: '📈', label: 'Trading' },
    advertise: { emoji: '📣', label: 'Advertise' },
    deliver:   { emoji: '📦', label: 'Deliver' },
    gym:       { emoji: '💪', label: 'Gym' },
    fatloss:   { emoji: '🏃', label: 'FatLoss' },
    ai:        { emoji: '🤖', label: 'AI' },
    nofap:     { emoji: '🔫', label: 'NoFap' },
    sleep:     { emoji: '😴', label: 'Sleep' },
    earlyrise: { emoji: '🌅', label: 'EarlyRise' },
    pullup:    { emoji: '🏋️', label: 'PullUp' },
    chest:     { emoji: '🦍', label: 'Chest' },
    shadowbox: { emoji: '🥊', label: 'Shadowbox' },
};

// 欄位顯示控制：只影響 Recent Days 表格渲染，不影響 dailyHabitsData / Notion 資料
let HIDDEN_HABITS = [];
try {
    HIDDEN_HABITS = JSON.parse(localStorage.getItem('rayos_hidden_habits') || '[]');
} catch (e) { HIDDEN_HABITS = []; }

function saveHiddenHabits() {
    try { localStorage.setItem('rayos_hidden_habits', JSON.stringify(HIDDEN_HABITS)); } catch (e) {}
}

function applyHabitColumnVisibility() {
    const theadRow = document.querySelector('#daily-history-table thead tr');
    if (!theadRow) return;
    theadRow.querySelectorAll('th[data-habit]').forEach(th => {
        th.style.display = HIDDEN_HABITS.includes(th.dataset.habit) ? 'none' : '';
    });
}

function toggleHabitColPicker() {
    const el = document.getElementById('habit-col-picker');
    if (!el) return;
    if (el.hidden) {
        renderHabitColumnPicker();
        el.hidden = false;
    } else {
        el.hidden = true;
    }
}

function renderHabitColumnPicker() {
    const el = document.getElementById('habit-col-picker');
    if (!el) return;
    el.textContent = '';

    const resetBtn = document.createElement('button');
    resetBtn.type = 'button';
    resetBtn.className = 'habit-col-picker-reset';
    resetBtn.textContent = '↺ 全部顯示';
    resetBtn.onclick = () => {
        HIDDEN_HABITS = [];
        saveHiddenHabits();
        applyHabitColumnVisibility();
        updateDailyHistoryTable();
        renderHabitColumnPicker();
    };
    el.appendChild(resetBtn);

    ALL_HABITS.forEach(h => {
        const meta = HABIT_META[h] || { emoji: '', label: h };
        const row = document.createElement('label');
        row.className = 'habit-col-picker-row';
        const cb = document.createElement('input');
        cb.type = 'checkbox';
        cb.checked = !HIDDEN_HABITS.includes(h);
        cb.onchange = () => {
            if (cb.checked) {
                HIDDEN_HABITS = HIDDEN_HABITS.filter(x => x !== h);
            } else if (!HIDDEN_HABITS.includes(h)) {
                HIDDEN_HABITS.push(h);
            }
            saveHiddenHabits();
            applyHabitColumnVisibility();
            updateDailyHistoryTable();
        };
        row.appendChild(cb);
        row.appendChild(document.createTextNode(' ' + meta.emoji + ' ' + meta.label));
        el.appendChild(row);
    });
}

document.addEventListener('click', (e) => {
    const wrap = document.getElementById('habit-col-picker-wrap');
    const picker = document.getElementById('habit-col-picker');
    if (!wrap || !picker || picker.hidden) return;
    if (!wrap.contains(e.target)) picker.hidden = true;
});

// 三態循環：null → true → false → null
function cycleHabit(habit) {
    const today = new Date().toISOString().split('T')[0];
    if (!dailyHabitsData[today]) {
        dailyHabitsData[today] = {};
        ALL_HABITS.forEach(h => { dailyHabitsData[today][h] = null; });
    }
    const current = dailyHabitsData[today][habit];
    let next;
    if (current === null || current === undefined) next = true;
    else if (current === true) next = false;
    else next = null;
    dailyHabitsData[today][habit] = next;
    markHabitPending(today, habit, next); // protect until Notion write confirms
    try { localStorage.setItem('daily_habits', JSON.stringify(dailyHabitsData)); } catch(e) {}
    // 更新 UI
    updateHabitItemUI(habit, next);
    updateDailyProgress();
    // 同步到 Notion（Notion checkbox: true→true, false→false, null→false）
    syncHabitToNotion(today, habit, next);
}

async function syncHabitToNotion(dateStr, habit, value) {
    // 按需建立：若該日期不在 Notion，先建立再寫入
    if (!notionPageIndex[dateStr]) {
        await createDayInNotion(dateStr);
    }
    const confirmed = await writeHabitToNotion(dateStr, habit, value === true);
    // Only drop the guard once Notion has confirmed the write; otherwise the
    // cell stays protected so the next sync can't revert it.
    if (confirmed) clearHabitPending(dateStr, habit);
    return confirmed;
}

function updateHabitItemUI(habit, value) {
    const el = document.querySelector(`.habit-item[data-habit="${habit}"]`);
    if (!el) return;
    el.classList.remove('state-true', 'state-false');
    if (value === true) el.classList.add('state-true');
    else if (value === false) el.classList.add('state-false');
}

function updateDailyProgress() {
    const today = new Date().toISOString().split('T')[0];
    const todayHabits = dailyHabitsData[today] || {};
    const done = ALL_HABITS.filter(h => todayHabits[h] === true).length;
    const totalCount = ALL_HABITS.length;
    document.getElementById('daily-done').textContent = done;
    document.getElementById('daily-total').textContent = totalCount;
    document.getElementById('daily-bar').style.width = (done / totalCount * 100) + '%';
    // Cover stat: today's sleep / earlyrise / nofap completion
    const coverEl = document.getElementById('stat-rhythm');
    if (coverEl) {
        // Each emoji is lit when that habit is done today, dimmed otherwise
        coverEl.querySelectorAll('[data-habit]').forEach(el => {
            el.style.opacity = todayHabits[el.dataset.habit] === true ? '1' : '0.25';
        });
    }
    updateDailyHistoryTable();
}

// RETIRED (2026-07-15): This used to convert every `false` → `null` on each load,
// back when `false` meant "未記錄". Since the tri-state ✗ feature, `false` is a
// LEGITIMATE state (habit failed) persisted via the FailedHabits rich_text field and
// reconstructed by triState() on sync. Running this on every loadDailyHabits() call
// silently wiped ✗ back to ∅ right before render — the "✗ disappears on reload" bug.
// VERIFIED in-browser 2026-07-15: with this active, synced 2026-07-14 nofap=false was
// clobbered to null; neutered, it stayed false (✗). Legacy false-as-unrecorded data was
// already purged by the daily_data_version v2 cache clear in init.js, so this is a no-op.
function migrateOldData() { /* retired — see comment above */ }

function loadDailyHabits() {
    const today = new Date().toISOString().split('T')[0];
    document.getElementById('daily-date').textContent = today;
    if (!dailyHabitsData[today]) {
        dailyHabitsData[today] = {};
        ALL_HABITS.forEach(h => { dailyHabitsData[today][h] = null; });
        localStorage.setItem('daily_habits', JSON.stringify(dailyHabitsData));
    }
    const todayHabits = dailyHabitsData[today] || {};
    // 更新所有 habit item 的 UI 狀態
    ALL_HABITS.forEach(h => updateHabitItemUI(h, todayHabits[h]));
    // 計算 streak：一天中只要有任何 habit 值為 true 就算有記錄
    let streak = 0;
    const d = new Date();
    while (true) {
        const ds = d.toISOString().split('T')[0];
        const dh = dailyHabitsData[ds];
        if (!dh) break;
        if (Object.values(dh).some(v => v === true)) {
            streak++;
            d.setDate(d.getDate() - 1);
        } else break;
    }
    const streakEl = document.getElementById('stat-streak');
    if (streakEl) streakEl.textContent = streak;
    updateDailyProgress();
    updateDailyHistoryTable();
}

function updateDailyHistoryTable() {
    const tbody = document.getElementById('daily-history-body');
    if (!tbody) return;

    applyHabitColumnVisibility();
    const visibleHabits = ALL_HABITS.filter(h => !HIDDEN_HABITS.includes(h));

    const dayNames = ['日', '一', '二', '三', '四', '五', '六'];
    const todayStr = new Date().toISOString().split('T')[0];

    if (syncInProgress && Object.keys(dailyHabitsData).length === 0) {
        tbody.textContent = '';
        const tr = document.createElement('tr');
        const td = document.createElement('td');
        td.colSpan = visibleHabits.length + 2;
        td.style.cssText = 'text-align:center;color:var(--text-dim);padding:40px;font-size:12px;';
        td.textContent = '⏳ 正在從 Notion 同步資料...';
        tr.appendChild(td);
        tbody.appendChild(tr);
        return;
    }

    // 收集所有有資料的日期，加上今天
    const dates = new Set(Object.keys(dailyHabitsData));
    dates.add(todayStr);
    const sortedDates = Array.from(dates).filter(d => d.match(/^\d{4}-\d{2}-\d{2}$/)).sort((a, b) => b.localeCompare(a));

    tbody.textContent = '';
    for (const dateStr of sortedDates) {
        const d = new Date(dateStr + 'T00:00:00');
        const dayHabits = dailyHabitsData[dateStr] || {};
        const dateLabel = (d.getMonth() + 1) + '/' + d.getDate() + ' ' + dayNames[d.getDay()];
        const isToday = dateStr === todayStr;
        const inNotion = !!notionPageIndex[dateStr];

        const tr = document.createElement('tr');
        if (isToday) tr.className = 'today-row';

        // 日期欄
        const dateTd = document.createElement('td');
        dateTd.textContent = dateLabel + (inNotion ? '' : ' ⚠️');
        tr.appendChild(dateTd);

        // 各習慣欄（三態顯示）。Total 一律照全部 12 個習慣算，不受欄位隱藏影響
        let completed = 0;
        ALL_HABITS.forEach(h => { if (dayHabits[h] === true) completed++; });
        visibleHabits.forEach(h => {
            const val = dayHabits[h];
            const td = document.createElement('td');
            td.style.cssText = 'text-align:center;cursor:pointer;';
            if (val === true) {
                td.style.cssText += 'color:#4a7c59;font-weight:bold;font-size:14px;';
                td.textContent = '✓';
            } else if (val === false) {
                td.style.cssText += 'color:var(--danger);font-weight:bold;font-size:14px;';
                td.textContent = '✗';
            } else {
                td.style.cssText += 'color:var(--text-muted);font-size:12px;';
                td.textContent = '∅';
            }
            td.onclick = () => toggleHistoryHabit(dateStr, h);
            tr.appendChild(td);
        });

        // Total 欄（只計算 true）
        const totalTd = document.createElement('td');
        totalTd.style.cssText = completed > 0 ? 'color:var(--accent);font-weight:600;' : 'color:var(--text-muted);';
        totalTd.textContent = completed + '/' + ALL_HABITS.length;
        tr.appendChild(totalTd);

        tbody.appendChild(tr);
    }
}

// === Daily Tab Switching ===
function setDailyTab(tab) {
    // Toggle tab buttons
    document.querySelectorAll('#daily .content-tab-btn').forEach(b => b.classList.remove('active'));
    const btn = document.querySelector(`#daily .content-tab-btn[data-tab="${tab}"]`);
    if (btn) btn.classList.add('active');

    // Toggle tab content
    document.getElementById('daily-tab-habits').style.display = tab === 'daily-habits' ? '' : 'none';
    document.getElementById('daily-tab-sprint').style.display = tab === 'daily-sprint' ? '' : 'none';

    // Render sprint on switch
    if (tab === 'daily-sprint' && typeof renderSprintSection === 'function') {
        renderSprintSection();
    }
}

// 歷史表格點擊：三態循環
async function toggleHistoryHabit(dateStr, habit) {
    if (!dailyHabitsData[dateStr]) dailyHabitsData[dateStr] = {};
    const current = dailyHabitsData[dateStr][habit];
    let next;
    if (current === null || current === undefined) next = true;
    else if (current === true) next = false;
    else next = null;
    dailyHabitsData[dateStr][habit] = next;
    markHabitPending(dateStr, habit, next); // protect until Notion write confirms
    localStorage.setItem('daily_habits', JSON.stringify(dailyHabitsData));
    updateDailyHistoryTable();
    const today = new Date().toISOString().split('T')[0];
    if (dateStr === today) {
        updateHabitItemUI(habit, next);
        updateDailyProgress();
    }
    // 同步到 Notion
    await syncHabitToNotion(dateStr, habit, next);
}

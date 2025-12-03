/**
 * Memory Dashboard JavaScript
 * Handles data loading, rendering, and interactions for the memory dashboard
 */

// State
let memoryData = {
    sessions: [],
    memories: [],
    healthScores: [],
    insights: [],
    statistics: {},
    timeline: []
};

let emotionChart = null;
let refreshInterval = null;

// DOM Elements
const elements = {
    // Statistics
    statTotalSessions: document.getElementById('statTotalSessions'),
    statTotalSnapshots: document.getElementById('statTotalSnapshots'),
    statAvgSession: document.getElementById('statAvgSession'),
    statAvgMood: document.getElementById('statAvgMood'),
    statMostCommon: document.getElementById('statMostCommon'),
    
    // Content areas
    memoriesContent: document.getElementById('memoriesContent'),
    healthScoresContent: document.getElementById('healthScoresContent'),
    insightsContent: document.getElementById('insightsContent'),
    sessionsContent: document.getElementById('sessionsContent'),
    
    // Status
    memoryStatusDot: document.getElementById('memoryStatusDot'),
    memoryStatusText: document.getElementById('memoryStatusText'),
    lastUpdated: document.getElementById('lastUpdated'),
    
    // Buttons
    generateInsightsBtn: document.getElementById('generateInsightsBtn'),
    exportBtn: document.getElementById('exportBtn'),
    clearMemoryBtn: document.getElementById('clearMemoryBtn'),
    addMemoryBtn: document.getElementById('addMemoryBtn'),
    saveMemoryBtn: document.getElementById('saveMemoryBtn'),
    
    // Modals
    addMemoryModal: document.getElementById('addMemoryModal'),
    confirmModal: document.getElementById('confirmModal'),
    
    // Form elements
    memoryContent: document.getElementById('memoryContent'),
    memoryType: document.getElementById('memoryType'),
    memoryImportance: document.getElementById('memoryImportance'),
    importanceValue: document.getElementById('importanceValue'),
    
    // Timeline
    timelineRange: document.getElementById('timelineRange'),
    graphEmpty: document.getElementById('graphEmpty'),
    
    // Counts
    insightCount: document.getElementById('insightCount'),
    sessionCount: document.getElementById('sessionCount')
};

/**
 * Initialize the memory dashboard
 */
function initMemoryDashboard() {
    console.log('Initializing Memory Dashboard...');
    
    // Load all data
    loadAllData();
    
    // Setup event listeners
    setupEventListeners();
    
    // Start auto-refresh (every 30 seconds)
    refreshInterval = setInterval(loadAllData, 30000);
    
    console.log('Memory Dashboard initialized');
}

/**
 * Load all data from APIs
 */
async function loadAllData() {
    try {
        // Load data in parallel
        const [statusRes, statsRes, sessionsRes, memoriesRes, healthRes, insightsRes, timelineRes] = 
            await Promise.all([
                fetch('/api/memory/status'),
                fetch('/api/memory/statistics'),
                fetch('/api/memory/sessions?limit=20'),
                fetch('/api/memory/memories?limit=10'),
                fetch('/api/memory/health-scores?weeks=4'),
                fetch('/api/memory/insights?limit=10'),
                fetch(`/api/memory/timeline?days=${elements.timelineRange?.value || 7}`)
            ]);
        
        const [status, stats, sessions, memories, health, insights, timeline] = await Promise.all([
            statusRes.json(),
            statsRes.json(),
            sessionsRes.json(),
            memoriesRes.json(),
            healthRes.json(),
            insightsRes.json(),
            timelineRes.json()
        ]);
        
        // Update state
        if (stats.success) memoryData.statistics = stats.statistics;
        if (sessions.success) memoryData.sessions = sessions.sessions;
        if (memories.success) memoryData.memories = memories.memories;
        if (health.success) memoryData.healthScores = health.scores;
        if (insights.success) memoryData.insights = insights.insights;
        if (timeline.success) memoryData.timeline = timeline.timeline;
        
        // Update status indicator
        updateStatusIndicator(status);
        
        // Render all sections
        renderStatistics();
        renderMemories();
        renderHealthScores();
        renderInsights();
        renderSessions();
        renderTimelineGraph();
        
        // Update last updated timestamp
        elements.lastUpdated.textContent = `Last update: ${new Date().toLocaleTimeString()}`;
        
    } catch (error) {
        console.error('Error loading memory data:', error);
        showNotification('Failed to load memory data', 'error');
    }
}

/**
 * Update the status indicator
 */
function updateStatusIndicator(status) {
    if (status.success && status.enabled) {
        elements.memoryStatusDot.classList.add('active');
        elements.memoryStatusDot.classList.remove('inactive');
        elements.memoryStatusText.textContent = status.active_session 
            ? 'Memory Active (Session Running)' 
            : 'Memory Active';
    } else {
        elements.memoryStatusDot.classList.remove('active');
        elements.memoryStatusDot.classList.add('inactive');
        elements.memoryStatusText.textContent = 'Memory Disabled';
    }
}

/**
 * Render statistics summary bar
 */
function renderStatistics() {
    const stats = memoryData.statistics;
    
    elements.statTotalSessions.textContent = stats.total_sessions || 0;
    elements.statTotalSnapshots.textContent = stats.total_snapshots || 0;
    elements.statAvgSession.textContent = stats.avg_session_minutes 
        ? `${Math.round(stats.avg_session_minutes)}m` 
        : '--';
    elements.statAvgMood.textContent = stats.avg_mood_score 
        ? `${stats.avg_mood_score.toFixed(1)}/10` 
        : '--';
    elements.statMostCommon.textContent = stats.most_common_emotion 
        ? capitalizeFirst(stats.most_common_emotion) 
        : '--';
}

/**
 * Render memories list
 */
function renderMemories() {
    const memories = memoryData.memories;
    
    if (!memories || memories.length === 0) {
        elements.memoriesContent.innerHTML = `
            <div class="empty-state">
                <div class="empty-state-icon">📝</div>
                <p class="empty-state-text">No memories recorded yet</p>
                <p class="empty-state-text">Click "Add Note" to create your first memory</p>
            </div>
        `;
        return;
    }
    
    const memoryList = memories.map(memory => `
        <div class="memory-item type-${memory.type}">
            <div class="memory-item-content">${escapeHtml(memory.content)}</div>
            <div class="memory-item-meta">
                <span class="memory-item-type">${memory.type}</span>
                <span class="memory-item-date">${formatDate(memory.timestamp)}</span>
            </div>
        </div>
    `).join('');
    
    elements.memoriesContent.innerHTML = `<div class="memory-list">${memoryList}</div>`;
}

/**
 * Render health scores
 */
function renderHealthScores() {
    const scores = memoryData.healthScores;
    
    if (!scores || scores.length === 0) {
        elements.healthScoresContent.innerHTML = `
            <div class="empty-state">
                <div class="empty-state-icon">📊</div>
                <p class="empty-state-text">No health data yet</p>
            </div>
        `;
        return;
    }
    
    const scoresList = scores.map(score => {
        const scoreValue = score.score || 5;
        const scoreClass = scoreValue >= 7 ? 'score-high' : scoreValue >= 4 ? 'score-medium' : 'score-low';
        const fillWidth = (scoreValue / 10) * 100;
        
        return `
            <div class="health-score-item">
                <span class="health-score-week">${formatWeek(score.week)}</span>
                <div class="health-score-value">
                    <span class="health-score-number ${scoreClass}">${scoreValue.toFixed(1)}</span>
                    <div class="health-score-bar">
                        <div class="health-score-fill ${scoreClass}" style="width: ${fillWidth}%"></div>
                    </div>
                </div>
            </div>
        `;
    }).join('');
    
    elements.healthScoresContent.innerHTML = `<div class="health-scores-list">${scoresList}</div>`;
}

/**
 * Render insights
 */
function renderInsights() {
    const insights = memoryData.insights;
    
    elements.insightCount.textContent = `${insights?.length || 0} insights`;
    
    if (!insights || insights.length === 0) {
        elements.insightsContent.innerHTML = `
            <div class="empty-state">
                <div class="empty-state-icon">💡</div>
                <p class="empty-state-text">No insights yet</p>
                <p class="empty-state-text">Click "Generate Insights" after tracking some sessions</p>
            </div>
        `;
        return;
    }
    
    const insightsList = insights.map(insight => {
        const confidenceWidth = (insight.confidence || 0.5) * 100;
        
        return `
            <div class="insight-item category-${insight.category || 'pattern'}">
                <div class="insight-text">${escapeHtml(insight.text)}</div>
                <div class="insight-meta">
                    <span class="insight-based-on">${insight.based_on || ''}</span>
                    <div class="insight-confidence">
                        <span>${Math.round(confidenceWidth)}%</span>
                        <div class="confidence-bar">
                            <div class="confidence-fill" style="width: ${confidenceWidth}%"></div>
                        </div>
                    </div>
                </div>
            </div>
        `;
    }).join('');
    
    elements.insightsContent.innerHTML = `<div class="insights-list">${insightsList}</div>`;
}

/**
 * Render sessions list
 */
function renderSessions() {
    const sessions = memoryData.sessions;
    
    elements.sessionCount.textContent = `${sessions?.length || 0} sessions`;
    
    if (!sessions || sessions.length === 0) {
        elements.sessionsContent.innerHTML = `
            <div class="empty-state">
                <div class="empty-state-icon">📅</div>
                <p class="empty-state-text">No sessions recorded yet</p>
                <p class="empty-state-text">Start tracking on the main dashboard to create sessions</p>
            </div>
        `;
        return;
    }
    
    const sessionCards = sessions.map(session => {
        const moodScore = session.mood_score || 5;
        const moodClass = moodScore >= 6 ? 'mood-positive' : moodScore >= 4 ? 'mood-neutral' : 'mood-negative';
        const moodLabel = moodScore >= 6 ? 'Good' : moodScore >= 4 ? 'Neutral' : 'Low';
        
        return `
            <div class="session-card">
                <div class="session-header">
                    <span class="session-date">${formatDateTime(session.start_time)}</span>
                    <div class="session-mood">
                        <span class="mood-badge ${moodClass}">${moodLabel}</span>
                        <span>${moodScore.toFixed(1)}</span>
                    </div>
                </div>
                <div class="session-details">
                    <span>⏱️ ${Math.round(session.duration_minutes || 0)} min</span>
                    <span>💬 ${session.message_count || 0} messages</span>
                </div>
                ${session.dominant_emotion ? `
                    <div class="session-emotion">
                        <span class="emotion-name">${capitalizeFirst(session.dominant_emotion)}</span>
                        <span class="emotion-score">${(session.dominant_score || 0).toFixed(2)}</span>
                    </div>
                ` : ''}
            </div>
        `;
    }).join('');
    
    elements.sessionsContent.innerHTML = sessionCards;
}

/**
 * Render timeline graph using Chart.js
 */
function renderTimelineGraph() {
    const timeline = memoryData.timeline;
    const canvas = document.getElementById('emotionTimelineChart');
    
    if (!timeline || timeline.length === 0) {
        if (emotionChart) {
            emotionChart.destroy();
            emotionChart = null;
        }
        canvas.style.display = 'none';
        elements.graphEmpty.style.display = 'flex';
        return;
    }
    
    canvas.style.display = 'block';
    elements.graphEmpty.style.display = 'none';
    
    // Process timeline data - aggregate by time intervals
    const aggregatedData = aggregateTimelineData(timeline);
    
    // Select top 5 emotions to display
    const emotionAverages = calculateEmotionAverages(timeline);
    const topEmotions = Object.entries(emotionAverages)
        .sort((a, b) => b[1] - a[1])
        .slice(0, 5)
        .map(([name]) => name);
    
    // Prepare datasets for each emotion
    const colors = [
        '#6366f1', // brand primary
        '#10b981', // success
        '#f59e0b', // warning
        '#ef4444', // error
        '#3b82f6'  // info
    ];
    
    const datasets = topEmotions.map((emotion, i) => ({
        label: capitalizeFirst(emotion),
        data: aggregatedData.map(point => ({
            x: new Date(point.timestamp),
            y: point.emotions[emotion] || 0
        })),
        borderColor: colors[i],
        backgroundColor: colors[i] + '20',
        fill: false,
        tension: 0.4,
        pointRadius: 2,
        pointHoverRadius: 5
    }));
    
    // Destroy existing chart
    if (emotionChart) {
        emotionChart.destroy();
    }
    
    // Create new chart
    emotionChart = new Chart(canvas, {
        type: 'line',
        data: { datasets },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            interaction: {
                mode: 'index',
                intersect: false
            },
            plugins: {
                legend: {
                    position: 'top',
                    labels: {
                        color: '#a1a1aa',
                        font: { size: 11 },
                        boxWidth: 12,
                        padding: 8
                    }
                },
                tooltip: {
                    backgroundColor: '#1c1c24',
                    titleColor: '#f5f5f7',
                    bodyColor: '#a1a1aa',
                    borderColor: '#2d2d38',
                    borderWidth: 1,
                    padding: 12
                }
            },
            scales: {
                x: {
                    type: 'time',
                    time: {
                        unit: 'hour',
                        displayFormats: {
                            hour: 'MMM d, HH:mm'
                        }
                    },
                    grid: {
                        color: '#2d2d38'
                    },
                    ticks: {
                        color: '#71717a',
                        maxTicksLimit: 6
                    }
                },
                y: {
                    min: 0,
                    max: 1,
                    grid: {
                        color: '#2d2d38'
                    },
                    ticks: {
                        color: '#71717a',
                        callback: (value) => (value * 100).toFixed(0) + '%'
                    }
                }
            }
        }
    });
}

/**
 * Aggregate timeline data into time intervals
 */
function aggregateTimelineData(timeline) {
    // Group by 30-minute intervals
    const intervalMs = 30 * 60 * 1000;
    const groups = {};
    
    timeline.forEach(point => {
        const time = new Date(point.timestamp).getTime();
        const intervalStart = Math.floor(time / intervalMs) * intervalMs;
        
        if (!groups[intervalStart]) {
            groups[intervalStart] = {
                timestamp: new Date(intervalStart).toISOString(),
                emotions: {},
                count: 0
            };
        }
        
        // Sum emotions
        Object.entries(point.emotions).forEach(([emotion, score]) => {
            groups[intervalStart].emotions[emotion] = 
                (groups[intervalStart].emotions[emotion] || 0) + score;
        });
        groups[intervalStart].count++;
    });
    
    // Average the emotions
    Object.values(groups).forEach(group => {
        Object.keys(group.emotions).forEach(emotion => {
            group.emotions[emotion] /= group.count;
        });
    });
    
    return Object.values(groups).sort((a, b) => 
        new Date(a.timestamp) - new Date(b.timestamp)
    );
}

/**
 * Calculate average scores for each emotion
 */
function calculateEmotionAverages(timeline) {
    const sums = {};
    const counts = {};
    
    timeline.forEach(point => {
        Object.entries(point.emotions).forEach(([emotion, score]) => {
            sums[emotion] = (sums[emotion] || 0) + score;
            counts[emotion] = (counts[emotion] || 0) + 1;
        });
    });
    
    const averages = {};
    Object.keys(sums).forEach(emotion => {
        averages[emotion] = sums[emotion] / counts[emotion];
    });
    
    return averages;
}

/**
 * Setup event listeners
 */
function setupEventListeners() {
    // Generate Insights button
    elements.generateInsightsBtn?.addEventListener('click', handleGenerateInsights);
    
    // Export button
    elements.exportBtn?.addEventListener('click', handleExport);
    
    // Clear Memory button
    elements.clearMemoryBtn?.addEventListener('click', handleClearMemory);
    
    // Add Memory button
    elements.addMemoryBtn?.addEventListener('click', () => openModal('addMemoryModal'));
    
    // Save Memory button
    elements.saveMemoryBtn?.addEventListener('click', handleSaveMemory);
    
    // Timeline range change
    elements.timelineRange?.addEventListener('change', () => {
        loadTimelineData(elements.timelineRange.value);
    });
    
    // Importance slider
    elements.memoryImportance?.addEventListener('input', (e) => {
        elements.importanceValue.textContent = e.target.value;
    });
    
    // Modal close buttons
    document.querySelectorAll('.close-modal').forEach(btn => {
        btn.addEventListener('click', () => {
            closeAllModals();
        });
    });
    
    // Close modal on outside click
    document.querySelectorAll('.modal').forEach(modal => {
        modal.addEventListener('click', (e) => {
            if (e.target === modal) {
                closeAllModals();
            }
        });
    });
}

/**
 * Handle Generate Insights button click
 */
async function handleGenerateInsights() {
    try {
        elements.generateInsightsBtn.disabled = true;
        elements.generateInsightsBtn.textContent = 'Generating...';
        
        const response = await fetch('/api/memory/generate-insights', {
            method: 'POST'
        });
        
        const data = await response.json();
        
        if (data.success) {
            showNotification(`Generated ${data.count} insights`, 'success');
            memoryData.insights = data.insights;
            renderInsights();
        } else {
            showNotification(data.error || 'Failed to generate insights', 'error');
        }
    } catch (error) {
        console.error('Error generating insights:', error);
        showNotification('Failed to generate insights', 'error');
    } finally {
        elements.generateInsightsBtn.disabled = false;
        elements.generateInsightsBtn.innerHTML = '<span class="btn-icon">⚡</span>Generate Insights';
    }
}

/**
 * Handle Export button click
 */
async function handleExport() {
    try {
        elements.exportBtn.disabled = true;
        elements.exportBtn.textContent = 'Exporting...';
        
        const response = await fetch('/api/memory/export');
        const data = await response.json();
        
        // Create download link
        const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `emotion_memory_export_${new Date().toISOString().slice(0,10)}.json`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
        
        showNotification('Data exported successfully', 'success');
    } catch (error) {
        console.error('Error exporting data:', error);
        showNotification('Failed to export data', 'error');
    } finally {
        elements.exportBtn.disabled = false;
        elements.exportBtn.innerHTML = '<span class="btn-icon">📥</span>Export Results';
    }
}

/**
 * Handle Clear Memory button click
 */
function handleClearMemory() {
    showConfirmModal(
        'Clear All Memory',
        'Are you sure you want to delete all memory data? This action cannot be undone.',
        async () => {
            try {
                const response = await fetch('/api/memory/clear', {
                    method: 'DELETE'
                });
                
                const data = await response.json();
                
                if (data.success) {
                    showNotification('All memory data cleared', 'success');
                    loadAllData(); // Reload data
                } else {
                    showNotification(data.error || 'Failed to clear data', 'error');
                }
            } catch (error) {
                console.error('Error clearing data:', error);
                showNotification('Failed to clear data', 'error');
            }
        }
    );
}

/**
 * Handle Save Memory button click
 */
async function handleSaveMemory() {
    const content = elements.memoryContent.value.trim();
    
    if (!content) {
        showNotification('Please enter memory content', 'error');
        return;
    }
    
    try {
        elements.saveMemoryBtn.disabled = true;
        
        const response = await fetch('/api/memory/memories', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                content: content,
                type: elements.memoryType.value,
                importance: parseFloat(elements.memoryImportance.value)
            })
        });
        
        const data = await response.json();
        
        if (data.success) {
            showNotification('Memory saved', 'success');
            closeAllModals();
            elements.memoryContent.value = '';
            loadAllData(); // Reload data
        } else {
            showNotification(data.error || 'Failed to save memory', 'error');
        }
    } catch (error) {
        console.error('Error saving memory:', error);
        showNotification('Failed to save memory', 'error');
    } finally {
        elements.saveMemoryBtn.disabled = false;
    }
}

/**
 * Load timeline data for specific number of days
 */
async function loadTimelineData(days) {
    try {
        const response = await fetch(`/api/memory/timeline?days=${days}`);
        const data = await response.json();
        
        if (data.success) {
            memoryData.timeline = data.timeline;
            renderTimelineGraph();
        }
    } catch (error) {
        console.error('Error loading timeline data:', error);
    }
}

/**
 * Open a modal
 */
function openModal(modalId) {
    const modal = document.getElementById(modalId);
    if (modal) {
        modal.classList.add('active');
        modal.setAttribute('aria-hidden', 'false');
    }
}

/**
 * Close all modals
 */
function closeAllModals() {
    document.querySelectorAll('.modal').forEach(modal => {
        modal.classList.remove('active');
        modal.setAttribute('aria-hidden', 'true');
    });
}

/**
 * Show confirmation modal
 */
function showConfirmModal(title, message, onConfirm) {
    const modal = elements.confirmModal;
    const titleEl = document.getElementById('confirmTitle');
    const messageEl = document.getElementById('confirmMessage');
    const confirmBtn = document.getElementById('confirmActionBtn');
    
    titleEl.textContent = title;
    messageEl.textContent = message;
    
    // Remove old listener and add new one
    const newConfirmBtn = confirmBtn.cloneNode(true);
    confirmBtn.parentNode.replaceChild(newConfirmBtn, confirmBtn);
    
    newConfirmBtn.addEventListener('click', () => {
        closeAllModals();
        onConfirm();
    });
    
    openModal('confirmModal');
}

/**
 * Show notification
 */
function showNotification(message, type) {
    const notification = document.createElement('div');
    notification.className = `notification notification-${type}`;
    notification.textContent = message;
    notification.style.cssText = `
        position: fixed;
        top: 20px;
        right: 20px;
        background: ${type === 'success' ? '#10b981' : '#ef4444'};
        color: white;
        padding: 15px 25px;
        border-radius: 8px;
        box-shadow: 0 4px 12px rgba(0, 0, 0, 0.3);
        z-index: 1000;
        animation: slideIn 0.3s ease;
    `;
    
    document.body.appendChild(notification);
    
    setTimeout(() => {
        notification.style.animation = 'slideOut 0.3s ease';
        setTimeout(() => notification.remove(), 300);
    }, 3000);
}

// Utility functions
function capitalizeFirst(str) {
    if (!str) return '';
    return str.charAt(0).toUpperCase() + str.slice(1);
}

function escapeHtml(str) {
    if (!str) return '';
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
}

function formatDate(dateStr) {
    if (!dateStr) return '';
    const date = new Date(dateStr);
    return date.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
}

function formatDateTime(dateStr) {
    if (!dateStr) return '';
    const date = new Date(dateStr);
    return date.toLocaleDateString('en-US', { 
        month: 'short', 
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit'
    });
}

function formatWeek(weekStr) {
    if (!weekStr) return '';
    // Parse YYYY-WNN format
    const match = weekStr.match(/(\d{4})-W(\d{2})/);
    if (match) {
        return `Week ${parseInt(match[2])}`;
    }
    return weekStr;
}

// Add CSS for animations
const style = document.createElement('style');
style.textContent = `
    @keyframes slideIn {
        from {
            transform: translateX(100%);
            opacity: 0;
        }
        to {
            transform: translateX(0);
            opacity: 1;
        }
    }
    
    @keyframes slideOut {
        from {
            transform: translateX(0);
            opacity: 1;
        }
        to {
            transform: translateX(100%);
            opacity: 0;
        }
    }
`;
document.head.appendChild(style);

// Initialize when DOM is ready
if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initMemoryDashboard);
} else {
    initMemoryDashboard();
}

// Cleanup on page unload
window.addEventListener('beforeunload', () => {
    if (refreshInterval) {
        clearInterval(refreshInterval);
    }
});


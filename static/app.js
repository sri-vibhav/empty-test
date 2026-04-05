/* ════════════════════════════════════════════════════════════════════════════
   Meeting Notes Tracker — Frontend
   ════════════════════════════════════════════════════════════════════════════ */

// ── State ─────────────────────────────────────────────────────────────────
let currentMeetingId   = null;
let currentModalMeetingId = null;
let isRecording        = false;
let mediaStream        = null;
let mediaRecorder      = null;
let chunkTimer         = null;
let meetingTimerInterval = null;
let meetingStartTime   = null;
let segmentCount       = 0;
let participants       = [];
let allMeetings        = [];
let allActionItems     = [];
let eventSource        = null;
const CHUNK_DURATION   = 8000; // 8-second audio chunks

// ── API helpers ────────────────────────────────────────────────────────────
async function api(method, path, body) {
  const opts = { method, headers: { 'Content-Type': 'application/json' } };
  if (body) opts.body = JSON.stringify(body);
  const r = await fetch(path, opts);
  const data = await r.json();
  if (!r.ok) throw new Error(data.error || 'Request failed');
  return data;
}
const apiGet    = p        => api('GET',    p);
const apiPost   = (p, b)   => api('POST',   p, b);
const apiPut    = (p, b)   => api('PUT',    p, b);
const apiDelete = p        => api('DELETE', p);

// ── Toast ─────────────────────────────────────────────────────────────────
function toast(msg, type = 'info') {
  const icons = { success: '✅', error: '❌', info: 'ℹ️', warning: '⚠️' };
  const el = document.createElement('div');
  el.className = `toast-msg ${type}`;
  el.innerHTML = `<span>${icons[type] || ''}</span><span>${msg}</span>`;
  document.getElementById('toastContainer').appendChild(el);
  setTimeout(() => el.remove(), 4000);
}

// ── Tab switching ─────────────────────────────────────────────────────────
function switchTab(tab) {
  document.querySelectorAll('.tab-pane').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.nav-tab-btn').forEach(b => b.classList.remove('active'));
  document.getElementById(`tab-${tab}`).classList.add('active');
  const tabs = ['meeting', 'history', 'actions'];
  document.querySelectorAll('.nav-tab-btn')[tabs.indexOf(tab)].classList.add('active');
  if (tab === 'history') loadHistory();
  if (tab === 'actions') loadActionItems();
}

// ── Status bar ────────────────────────────────────────────────────────────
async function checkStatus() {
  try {
    const s = await apiGet('/api/status');
    const apiEl = document.getElementById('statusApiKey');
    const wEl   = document.getElementById('statusWhisper');

    apiEl.innerHTML = s.api_key_configured
      ? '<span class="status-dot ok"></span>Claude API ✓'
      : '<span class="status-dot err"></span>No API key';

    wEl.innerHTML = s.whisper_available
      ? `<span class="status-dot ok"></span>${s.whisper_type} (${s.whisper_model})`
      : '<span class="status-dot err"></span>Whisper not installed';
  } catch {
    /* ignore */
  }
}

// ── Participants ──────────────────────────────────────────────────────────
function addParticipant() {
  const inp = document.getElementById('participantInput');
  const name = inp.value.trim();
  if (!name || participants.includes(name)) { inp.value = ''; return; }
  participants.push(name);
  inp.value = '';
  renderParticipants();
  updateSpeakerSelect();
  if (currentMeetingId) syncParticipants();
}

function removeParticipant(name) {
  participants = participants.filter(p => p !== name);
  renderParticipants();
  updateSpeakerSelect();
  if (currentMeetingId) syncParticipants();
}

function renderParticipants() {
  const c = document.getElementById('participantChips');
  c.innerHTML = participants.map(n =>
    `<div class="participant-chip">
       <span>${n}</span>
       <button onclick="removeParticipant('${n.replace(/'/g,"\\'")}')">✕</button>
     </div>`).join('');
}

function updateSpeakerSelect() {
  const sel = document.getElementById('activeSpeaker');
  const cur = sel.value;
  const speakerName = document.getElementById('speakerName').value.trim();
  const all = [speakerName || 'Me', ...participants.filter(p => p !== (speakerName || 'Me'))];
  sel.innerHTML = all.map(n =>
    `<option value="${n}" ${n === cur ? 'selected' : ''}>${n}</option>`).join('');
}

async function syncParticipants() {
  try {
    await apiPut(`/api/meetings/${currentMeetingId}`, { participants });
  } catch { /* ignore */ }
}

// ── Meeting start / stop ──────────────────────────────────────────────────
async function startMeeting() {
  const title = document.getElementById('meetingTitle').value.trim();
  const speakerName = document.getElementById('speakerName').value.trim();

  try {
    const m = await apiPost('/api/meetings', { title, participants });
    currentMeetingId = m.id;
    segmentCount = 0;

    document.getElementById('startBtn').style.display = 'none';
    document.getElementById('stopBtn').style.display  = '';
    document.getElementById('setupCard').style.display = 'none';
    document.getElementById('speakerRow').style.display = '';
    document.getElementById('activeMeetingCard').style.display = '';
    document.getElementById('tipsCard').style.display = 'none';
    document.getElementById('activeMeetingId').textContent    = m.id;
    document.getElementById('activeMeetingStart').textContent = m.start_time;
    document.getElementById('genMinutesBtn').disabled = false;

    updateSpeakerSelect();
    startRecording();
    startMeetingTimer();
    connectSSE(m.id);
    toast(`Meeting started: ${m.title || 'Untitled'}`, 'success');
  } catch (e) {
    toast(e.message, 'error');
  }
}

async function stopMeeting() {
  if (!currentMeetingId) return;
  stopRecording();
  disconnectSSE();
  stopMeetingTimer();

  try {
    await apiPost(`/api/meetings/${currentMeetingId}/stop`);
    toast('Meeting stopped. You can now generate minutes.', 'info');
  } catch { /* ignore */ }

  setRecordingUI(false);
  document.getElementById('stopBtn').style.display  = 'none';
  document.getElementById('startBtn').style.display = '';
  document.getElementById('setupCard').style.display  = '';
  document.getElementById('speakerRow').style.display = 'none';
  document.getElementById('tipsCard').style.display   = '';
  document.getElementById('activeMeetingCard').style.display = 'none';
  document.getElementById('minutesPreviewCard').style.display = 'none';
}

// ── Timer ─────────────────────────────────────────────────────────────────
function startMeetingTimer() {
  meetingStartTime = Date.now();
  document.getElementById('meetingTimer').style.display = '';
  meetingTimerInterval = setInterval(() => {
    const s = Math.floor((Date.now() - meetingStartTime) / 1000);
    const mm = String(Math.floor(s / 60)).padStart(2, '0');
    const ss = String(s % 60).padStart(2, '0');
    document.getElementById('meetingTimer').textContent = `${mm}:${ss}`;
  }, 1000);
}

function stopMeetingTimer() {
  clearInterval(meetingTimerInterval);
  document.getElementById('meetingTimer').style.display = 'none';
}

// ── Audio recording ───────────────────────────────────────────────────────
function getSupportedMimeType() {
  const types = [
    'audio/webm;codecs=opus', 'audio/webm',
    'audio/ogg;codecs=opus',  'audio/mp4'
  ];
  return types.find(t => MediaRecorder.isTypeSupported(t)) || '';
}

async function startRecording() {
  try {
    mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    isRecording = true;
    setRecordingUI(true);
    scheduleChunk();
  } catch (e) {
    toast('Microphone access denied: ' + e.message, 'error');
  }
}

function stopRecording() {
  isRecording = false;
  if (chunkTimer) { clearTimeout(chunkTimer); chunkTimer = null; }
  if (mediaRecorder && mediaRecorder.state !== 'inactive') {
    mediaRecorder.stop();
  }
  if (mediaStream) {
    mediaStream.getTracks().forEach(t => t.stop());
    mediaStream = null;
  }
}

function scheduleChunk() {
  if (!isRecording || !mediaStream) return;
  const chunks  = [];
  const mimeType = getSupportedMimeType();
  mediaRecorder  = new MediaRecorder(mediaStream, mimeType ? { mimeType } : {});

  mediaRecorder.ondataavailable = e => {
    if (e.data && e.data.size > 0) chunks.push(e.data);
  };

  mediaRecorder.onstop = async () => {
    if (chunks.length > 0 && isRecording) {
      const blob = new Blob(chunks, { type: mediaRecorder.mimeType || 'audio/webm' });
      await sendAudioChunk(blob);
    }
    if (isRecording) scheduleChunk();  // start next chunk
  };

  mediaRecorder.start();
  chunkTimer = setTimeout(() => {
    if (mediaRecorder && mediaRecorder.state === 'recording') {
      mediaRecorder.stop();
    }
  }, CHUNK_DURATION);
}

async function sendAudioChunk(blob) {
  if (!currentMeetingId) return;
  const speaker = document.getElementById('activeSpeaker').value || 'Unknown';
  const form    = new FormData();
  form.append('audio', blob, 'chunk.webm');
  form.append('speaker', speaker);
  try {
    const r = await fetch(`/api/meetings/${currentMeetingId}/transcribe`, {
      method: 'POST', body: form
    });
    const d = await r.json();
    if (d.text) {
      appendTranscriptEntry(d.speaker, d.text, d.timestamp);
      segmentCount++;
      const el = document.getElementById('segmentCount');
      if (el) el.textContent = segmentCount;
    }
  } catch { /* network glitch — ignore */ }
}

// ── Recording UI ──────────────────────────────────────────────────────────
function setRecordingUI(recording) {
  const ind   = document.getElementById('recordingStatus');
  const dot   = ind.querySelector('.dot');
  const label = document.getElementById('recordingLabel');
  if (recording) {
    ind.className = 'recording-indicator recording';
    dot.style.display = '';
    label.textContent = 'Recording…';
  } else {
    ind.className = 'recording-indicator idle';
    dot.style.display = 'none';
    label.textContent = 'Stopped';
  }
}

// ── SSE ───────────────────────────────────────────────────────────────────
function connectSSE(mid) {
  disconnectSSE();
  eventSource = new EventSource(`/api/meetings/${mid}/stream`);
  eventSource.onmessage = e => {
    const ev = JSON.parse(e.data);
    if (ev.type === 'meeting_stopped') disconnectSSE();
  };
}

function disconnectSSE() {
  if (eventSource) { eventSource.close(); eventSource = null; }
}

// ── Transcript UI ──────────────────────────────────────────────────────────
function appendTranscriptEntry(speaker, text, ts) {
  const box = document.getElementById('transcriptBox');
  const empty = box.querySelector('.transcript-empty');
  if (empty) empty.remove();
  const el = document.createElement('div');
  el.className = 'transcript-entry';
  el.innerHTML =
    `<span class="transcript-ts">${ts}</span>
     <div>
       <span class="transcript-speaker">${escHtml(speaker)}:</span>
       <span class="transcript-text"> ${escHtml(text)}</span>
     </div>`;
  box.appendChild(el);
  box.scrollTop = box.scrollHeight;
}

function clearTranscriptView() {
  document.getElementById('transcriptBox').innerHTML =
    '<div class="transcript-empty">Transcript cleared from view (data preserved on server)</div>';
}

function copyTranscript() {
  const entries = document.querySelectorAll('.transcript-entry');
  if (!entries.length) { toast('No transcript to copy', 'warning'); return; }
  const lines = Array.from(entries).map(e => {
    const ts  = e.querySelector('.transcript-ts')?.textContent || '';
    const spk = e.querySelector('.transcript-speaker')?.textContent || '';
    const txt = e.querySelector('.transcript-text')?.textContent || '';
    return `[${ts}] ${spk}${txt}`;
  });
  navigator.clipboard.writeText(lines.join('\n')).then(
    () => toast('Transcript copied!', 'success'),
    () => toast('Copy failed', 'error')
  );
}

// ── Generate Minutes ───────────────────────────────────────────────────────
async function generateMinutes(mid) {
  const targetId = mid || currentMeetingId;
  if (!targetId) { toast('No active meeting', 'warning'); return; }

  const btn = mid ? document.getElementById('modalGenBtn')
                   : document.getElementById('genMinutesBtn');
  const origText = btn.innerHTML;
  btn.innerHTML = '<span class="loader"></span> Generating with AI…';
  btn.disabled  = true;

  try {
    const r = await apiPost(`/api/meetings/${targetId}/generate-minutes`);
    toast('Meeting minutes generated!', 'success');

    if (mid) {
      // Reload modal
      openMeetingDetail(targetId);
      loadActionItems();
    } else {
      // Show preview on active meeting panel
      showMinutesPreview(r.minutes);
      loadActionItems();
    }
  } catch (e) {
    toast(e.message, 'error');
  } finally {
    btn.innerHTML = origText;
    btn.disabled  = false;
  }
}

function showMinutesPreview(m) {
  const card = document.getElementById('minutesPreviewCard');
  const cont = document.getElementById('minutesPreviewContent');
  if (!m) return;
  card.style.display = '';
  const items = (m.action_items || []).slice(0, 3).map(a =>
    `<li>${escHtml(a.description)} <span style="color:var(--primary-h)">(${escHtml(a.owner || 'TBD')})</span></li>`).join('');
  cont.innerHTML = `
    <div class="mb-2"><strong>Attendees:</strong> ${escHtml((m.attendees || []).join(', ') || 'N/A')}</div>
    <div class="mb-2 text-small text-muted">${escHtml(m.agenda_summary || '')}</div>
    ${items ? `<div class="section-title">Action Items (${(m.action_items||[]).length})</div><ul class="minutes-list">${items}</ul>` : ''}
  `;
}

// ── History ────────────────────────────────────────────────────────────────
async function loadHistory() {
  try {
    allMeetings = await apiGet('/api/meetings');
    renderHistory(allMeetings);
    document.getElementById('historySubtitle').textContent =
      `${allMeetings.length} meeting${allMeetings.length !== 1 ? 's' : ''} recorded`;
  } catch (e) {
    toast(e.message, 'error');
  }
}

function renderHistory(meetings) {
  const list = document.getElementById('historyList');
  if (!meetings.length) {
    list.innerHTML = '<div class="empty-state"><div class="icon">📋</div>No meetings recorded yet. Start a meeting to see it here.</div>';
    return;
  }
  list.innerHTML = meetings.map(m => {
    const hasMinutes = !!m.minutes;
    const statusBadge = m.status === 'active'
      ? '<span class="badge badge-active">● Active</span>'
      : '<span class="badge badge-done">Completed</span>';
    const minutesBadge = hasMinutes
      ? '<span class="badge badge-progress" style="font-size:.72rem">Minutes ✓</span>' : '';
    return `
      <div class="meeting-card mb-2" onclick="openMeetingDetail(${m.id})">
        <div class="meeting-card-info">
          <h4>${escHtml(m.title)} ${statusBadge} ${minutesBadge}</h4>
          <div class="meeting-card-meta">
            📅 ${m.date} &nbsp;⏱ ${m.start_time}${m.end_time ? ' – ' + m.end_time : ''}
            &nbsp;👥 ${(m.participants || []).length} participant${(m.participants||[]).length !== 1 ? 's' : ''}
          </div>
        </div>
        <div class="meeting-card-actions">
          <button class="btn btn-ghost btn-sm" onclick="event.stopPropagation();openMeetingDetail(${m.id})">View →</button>
        </div>
      </div>`;
  }).join('');
}

function filterHistory() {
  const q = document.getElementById('historySearch').value.toLowerCase();
  renderHistory(allMeetings.filter(m =>
    m.title.toLowerCase().includes(q) ||
    m.date.includes(q) ||
    (m.participants || []).some(p => p.toLowerCase().includes(q))
  ));
}

// ── Meeting detail modal ───────────────────────────────────────────────────
async function openMeetingDetail(mid) {
  currentModalMeetingId = mid;
  document.getElementById('meetingModal').classList.remove('hidden');
  switchModalTab('minutes');

  document.getElementById('minutesContent').innerHTML =
    '<div class="text-muted text-small" style="padding:1rem">Loading…</div>';

  try {
    const m = await apiGet(`/api/meetings/${mid}`);
    document.getElementById('modalMeetingTitle').textContent = m.title;
    document.getElementById('modalMeetingMeta').textContent =
      `${m.date}  •  ${m.start_time}${m.end_time ? ' – ' + m.end_time : ''}  •  ` +
      `${(m.participants || []).join(', ') || 'No participants'}`;

    const hasMinutes = !!m.minutes;
    document.getElementById('modalGenRow').style.display = hasMinutes ? 'none' : '';

    // Minutes
    document.getElementById('minutesContent').innerHTML =
      hasMinutes ? renderMinutesHtml(m.minutes) :
      '<div class="empty-state"><div class="icon">📄</div>No minutes yet — click "Generate Minutes with AI"</div>';

    // Email
    document.getElementById('emailContent').textContent =
      m.email_draft || 'No email draft generated yet.';

    // Action items
    renderModalActionItems(m.action_items || []);

    // Transcript
    const tb = document.getElementById('modalTranscript');
    tb.innerHTML = '';
    if (m.segments && m.segments.length) {
      m.segments.forEach(s => {
        const el = document.createElement('div');
        el.className = 'transcript-entry';
        el.innerHTML = `<span class="transcript-ts">${s.timestamp}</span>
          <div><span class="transcript-speaker">${escHtml(s.speaker)}:</span>
          <span class="transcript-text"> ${escHtml(s.text)}</span></div>`;
        tb.appendChild(el);
      });
    } else if (m.transcript) {
      tb.innerHTML = `<pre style="white-space:pre-wrap;font-size:.83rem;color:var(--text)">${escHtml(m.transcript)}</pre>`;
    } else {
      tb.innerHTML = '<div class="transcript-empty">No transcript available</div>';
    }
  } catch (e) {
    toast(e.message, 'error');
  }
}

function closeModal() {
  document.getElementById('meetingModal').classList.add('hidden');
  currentModalMeetingId = null;
}

function switchModalTab(tab) {
  document.querySelectorAll('.modal-tab').forEach(b => b.classList.remove('active'));
  document.querySelectorAll('.modal-tab-content').forEach(c => c.classList.remove('active'));
  const tabs = ['minutes', 'email', 'actions', 'transcript'];
  document.querySelectorAll('.modal-tab')[tabs.indexOf(tab)].classList.add('active');
  document.getElementById(`modal-${tab}`).classList.add('active');
}

function renderMinutesHtml(m) {
  if (!m || typeof m === 'string') return `<pre style="white-space:pre-wrap">${escHtml(m||'')}</pre>`;

  const section = (title, content) =>
    `<div class="minutes-section"><h4>${title}</h4>${content}</div>`;

  const attendees = section('Attendees',
    `<p>${escHtml((m.attendees || []).join(', ') || 'N/A')}</p>`);

  const summary = section('Summary',
    `<p>${escHtml(m.agenda_summary || '')}</p>`);

  const discussion = m.discussion_points && m.discussion_points.length
    ? section('Discussion Points', m.discussion_points.map(d =>
        `<div class="discussion-block">
          <div class="topic">${escHtml(d.topic)}</div>
          <div class="text-small text-muted">${escHtml(d.summary)}</div>
          ${(d.decisions||[]).length ? `<ul class="minutes-list mt-3">${d.decisions.map(x => `<li>${escHtml(x)}</li>`).join('')}</ul>` : ''}
        </div>`).join(''))
    : '';

  const decisions = m.key_decisions && m.key_decisions.length
    ? section('Key Decisions',
        `<ul class="minutes-list">${m.key_decisions.map(d => `<li>${escHtml(d)}</li>`).join('')}</ul>`)
    : '';

  const actionItems = m.action_items && m.action_items.length
    ? section('Action Items', m.action_items.map(a =>
        `<div class="action-item-row">
          <span class="badge badge-${a.priority||'medium'}" style="flex-shrink:0">${a.priority||'medium'}</span>
          <div class="desc">
            <div>${escHtml(a.description)}</div>
            <div class="meta">Owner: ${escHtml(a.owner||'TBD')} &nbsp;|&nbsp; Due: ${escHtml(a.due_date||'—')}</div>
          </div>
        </div>`).join(''))
    : '';

  const next = m.next_meeting && m.next_meeting !== 'Not discussed'
    ? section('Next Meeting', `<p>${escHtml(m.next_meeting)}</p>`) : '';

  const notes = m.additional_notes
    ? section('Additional Notes', `<p>${escHtml(m.additional_notes)}</p>`) : '';

  return `<div class="minutes-container">${attendees}${summary}${discussion}${decisions}${actionItems}${next}${notes}</div>`;
}

function renderModalActionItems(items) {
  const c = document.getElementById('modalActionItems');
  if (!items.length) {
    c.innerHTML = '<div class="empty-state" style="padding:1.5rem">No action items</div>';
    return;
  }
  c.innerHTML = items.map(a =>
    `<div class="action-item-row mb-2">
      <span class="badge badge-${a.priority||'medium'}" style="flex-shrink:0">${a.priority||'medium'}</span>
      <div class="desc">
        <div>${escHtml(a.description)}</div>
        <div class="meta">Owner: ${escHtml(a.owner||'TBD')} &nbsp;|&nbsp; Due: ${escHtml(a.due_date||'—')} &nbsp;|&nbsp;
          <select class="form-select" style="display:inline;width:auto;padding:.1rem .4rem;font-size:.78rem"
                  onchange="updateActionStatus(${a.id}, this.value)">
            <option value="pending"     ${a.status==='pending'?'selected':''}>Pending</option>
            <option value="in-progress" ${a.status==='in-progress'?'selected':''}>In Progress</option>
            <option value="completed"   ${a.status==='completed'?'selected':''}>Completed</option>
          </select>
        </div>
      </div>
    </div>`).join('');
}

function copyEmail() {
  const text = document.getElementById('emailContent').textContent;
  navigator.clipboard.writeText(text).then(
    () => toast('Email copied to clipboard!', 'success'),
    () => toast('Copy failed — please select and copy manually', 'error')
  );
}

// ── Action Items ──────────────────────────────────────────────────────────
async function loadActionItems() {
  try {
    allActionItems = await apiGet('/api/action-items');
    updatePendingBadge();
    renderActionItemsStats();
    renderActionItemsTable(allActionItems);
  } catch (e) {
    toast(e.message, 'error');
  }
}

function updatePendingBadge() {
  const pending = allActionItems.filter(a => a.status === 'pending').length;
  const badge   = document.getElementById('pendingBadge');
  if (pending > 0) {
    badge.textContent = pending;
    badge.style.display = '';
  } else {
    badge.style.display = 'none';
  }
}

function renderActionItemsStats() {
  const total     = allActionItems.length;
  const pending   = allActionItems.filter(a => a.status === 'pending').length;
  const progress  = allActionItems.filter(a => a.status === 'in-progress').length;
  const completed = allActionItems.filter(a => a.status === 'completed').length;
  document.getElementById('aiStats').innerHTML = `
    <div class="stat-chip"><strong>${total}</strong> Total</div>
    <div class="stat-chip"><strong>${pending}</strong> Pending</div>
    <div class="stat-chip"><strong>${progress}</strong> In Progress</div>
    <div class="stat-chip"><strong>${completed}</strong> Completed</div>
  `;
}

function filterActionItems() {
  const status   = document.getElementById('aiFilterStatus').value;
  const priority = document.getElementById('aiFilterPriority').value;
  const owner    = document.getElementById('aiFilterOwner').value.toLowerCase();
  const filtered = allActionItems.filter(a =>
    (!status   || a.status   === status)   &&
    (!priority || a.priority === priority) &&
    (!owner    || (a.owner || '').toLowerCase().includes(owner))
  );
  renderActionItemsTable(filtered);
}

function renderActionItemsTable(items) {
  const tbody = document.getElementById('aiTableBody');
  const empty = document.getElementById('aiEmptyState');
  if (!items.length) {
    tbody.innerHTML = '';
    empty.style.display = '';
    return;
  }
  empty.style.display = 'none';
  tbody.innerHTML = items.map(a =>
    `<tr>
      <td><div style="font-weight:500">${escHtml(a.description)}</div></td>
      <td>${escHtml(a.owner || 'TBD')}</td>
      <td>${escHtml(a.due_date || '—')}</td>
      <td><span class="badge badge-${a.priority||'medium'}">${a.priority||'medium'}</span></td>
      <td>
        <select class="form-select" style="width:auto;padding:.2rem .5rem;font-size:.8rem"
                onchange="updateActionStatus(${a.id}, this.value)">
          <option value="pending"     ${a.status==='pending'     ?'selected':''}>Pending</option>
          <option value="in-progress" ${a.status==='in-progress' ?'selected':''}>In Progress</option>
          <option value="completed"   ${a.status==='completed'   ?'selected':''}>Completed</option>
        </select>
      </td>
      <td class="text-small text-muted">${escHtml(a.meeting_title || '')}<br>${escHtml(a.meeting_date || '')}</td>
      <td>
        <button class="btn btn-ghost btn-sm" onclick="deleteActionItem(${a.id})" title="Delete">🗑</button>
      </td>
    </tr>`).join('');
}

async function updateActionStatus(id, status) {
  try {
    await apiPut(`/api/action-items/${id}`, { status });
    allActionItems = allActionItems.map(a => a.id === id ? { ...a, status } : a);
    updatePendingBadge();
    renderActionItemsStats();
    toast('Status updated', 'success');
  } catch (e) {
    toast(e.message, 'error');
  }
}

async function updateActionStatus(id, status) {
  try {
    await apiPut(`/api/action-items/${id}`, { status });
    // Refresh
    allActionItems = allActionItems.map(a => a.id === id ? {...a, status} : a);
    updatePendingBadge();
    renderActionItemsStats();
    filterActionItems();
  } catch (e) {
    toast(e.message, 'error');
  }
}

async function deleteActionItem(id) {
  if (!confirm('Delete this action item?')) return;
  try {
    await apiDelete(`/api/action-items/${id}`);
    allActionItems = allActionItems.filter(a => a.id !== id);
    updatePendingBadge();
    renderActionItemsStats();
    filterActionItems();
    toast('Deleted', 'info');
  } catch (e) {
    toast(e.message, 'error');
  }
}

// ── Add Action Item modal ─────────────────────────────────────────────────
async function openAddActionItem(preferredMeetingId) {
  const sel = document.getElementById('aiMeetingId');
  try {
    const meetings = await apiGet('/api/meetings');
    sel.innerHTML = meetings.map(m =>
      `<option value="${m.id}" ${m.id === preferredMeetingId ? 'selected' : ''}>${escHtml(m.title)} (${m.date})</option>`
    ).join('');
  } catch {
    sel.innerHTML = '<option value="">No meetings found</option>';
  }
  document.getElementById('aiDesc').value     = '';
  document.getElementById('aiOwner').value    = '';
  document.getElementById('aiDueDate').value  = '';
  document.getElementById('aiPriority').value = 'medium';
  document.getElementById('addActionModal').classList.remove('hidden');
}

function closeAddActionModal() {
  document.getElementById('addActionModal').classList.add('hidden');
}

async function saveActionItem() {
  const desc    = document.getElementById('aiDesc').value.trim();
  const owner   = document.getElementById('aiOwner').value.trim();
  const due     = document.getElementById('aiDueDate').value.trim();
  const pri     = document.getElementById('aiPriority').value;
  const meetingId = Number(document.getElementById('aiMeetingId').value);

  if (!desc)      { toast('Description is required', 'warning'); return; }
  if (!meetingId) { toast('Please select a meeting', 'warning'); return; }

  try {
    const item = await apiPost('/api/action-items', {
      description: desc, owner, due_date: due, priority: pri, meeting_id: meetingId
    });
    allActionItems.unshift(item);
    updatePendingBadge();
    renderActionItemsStats();
    filterActionItems();
    closeAddActionModal();
    toast('Action item added!', 'success');
  } catch (e) {
    toast(e.message, 'error');
  }
}

// ── Utilities ─────────────────────────────────────────────────────────────
function escHtml(s) {
  if (s == null) return '';
  return String(s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

// ── Keyboard shortcuts ────────────────────────────────────────────────────
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') {
    closeModal();
    closeAddActionModal();
  }
  if (e.key === 'Enter' && document.activeElement === document.getElementById('participantInput')) {
    addParticipant();
  }
});

// Click outside modal to close
document.getElementById('meetingModal').addEventListener('click', e => {
  if (e.target === document.getElementById('meetingModal')) closeModal();
});
document.getElementById('addActionModal').addEventListener('click', e => {
  if (e.target === document.getElementById('addActionModal')) closeAddActionModal();
});

// ── Init ──────────────────────────────────────────────────────────────────
checkStatus();
setInterval(checkStatus, 30000);

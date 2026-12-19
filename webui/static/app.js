'use strict';

const $ = (selector) => document.querySelector(selector);

const state = {
  config: null,
  info: null,
  sourceUrl: '',
  mode: 'video',
};

/* ------------------------------------------------------------------ utils */

async function api(path, options = {}) {
  const init = { method: options.method || 'GET', headers: {} };
  if (options.body !== undefined) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(options.body);
  }
  const response = await fetch(path, init);
  const text = await response.text();
  let data = {};
  try { data = text ? JSON.parse(text) : {}; } catch { data = { error: text }; }
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}

function fmtBytes(bytes) {
  if (!bytes || bytes < 0) return '';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) { value /= 1024; unit += 1; }
  const digits = value >= 100 || unit === 0 ? 0 : 1;
  return `${value.toFixed(digits)} ${units[unit]}`;
}

function fmtDuration(seconds) {
  if (!seconds || seconds < 0) return '';
  const total = Math.round(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return h
    ? `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
    : `${m}:${String(s).padStart(2, '0')}`;
}

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (char) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[char]));
}

let toastTimer;
function toast(message, kind = 'info') {
  const element = $('#toast');
  element.textContent = message;
  element.className = `toast show ${kind}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { element.className = 'toast'; }, 4000);
}

function setStatus(message, isError = false) {
  const element = $('#fetch-status');
  element.textContent = message || 'Supports YouTube, Vimeo, Twitter/X, SoundCloud and 1800+ sites.';
  element.classList.toggle('error-text', isError);
}

/* ----------------------------------------------------------------- config */

async function loadConfig() {
  try {
    state.config = await api('/api/config');
  } catch (error) {
    toast(error.message, 'error');
    return;
  }
  const badge = $('#platform-badge');
  badge.textContent = state.config.platform === 'android' ? 'Android' : 'Desktop';
  badge.classList.remove('hidden');
  if (state.config.platform !== 'android') $('#open-folder').classList.remove('hidden');
  if (!state.config.can_merge) $('#merge-note').classList.remove('hidden');
  if (state.config.version) $('#version').textContent = `yt-dlp ${state.config.version}`;
}

/* ------------------------------------------------------------------ media */

function classifyFormat(format) {
  const hasVideo = format.vcodec && format.vcodec !== 'none';
  const hasAudio = format.acodec && format.acodec !== 'none';
  const note = (format.note || '').toLowerCase();
  if (format.ext === 'mhtml' || note.includes('storyboard')) return null;
  if (hasVideo && hasAudio) return 'combined';
  if (hasVideo) return 'video';
  if (hasAudio) return 'audio';
  return null;
}

function autoFormatChoice() {
  const info = state.info;
  if (!info || info.type === 'playlist' || state.mode === 'audio') return null;
  // With ffmpeg the server can merge the best video + audio streams itself.
  if (state.config && state.config.can_merge) return null;
  const formats = info.formats || [];
  const best = (kind) => formats
    .filter((format) => classifyFormat(format) === kind)
    .sort((a, b) => (b.height || 0) - (a.height || 0) || (b.tbr || 0) - (a.tbr || 0))[0];
  const combined = best('combined');
  if (combined) return { format: combined, videoOnly: false };
  const video = best('video');
  if (video) return { format: video, videoOnly: true };
  return null;
}

function populateFormats() {
  const info = state.info;
  if (!info) return;
  const select = $('#format-select');
  select.innerHTML = '';
  const add = (value, label) => {
    const option = document.createElement('option');
    option.value = value;
    option.textContent = label;
    select.appendChild(option);
  };

  if (info.type === 'playlist') {
    add('', 'Best available (auto)');
    return;
  }

  if (state.mode === 'audio') {
    add('', 'Best audio (auto)');
    const audioFormats = (info.formats || [])
      .filter((format) => classifyFormat(format) === 'audio')
      .sort((a, b) => (b.abr || b.tbr || 0) - (a.abr || a.tbr || 0));
    for (const format of audioFormats) {
      const bitrate = Math.round(format.abr || format.tbr || 0);
      add(format.id, `${format.ext} \u00b7 ${bitrate} kbps${format.filesize ? ' \u00b7 ' + fmtBytes(format.filesize) : ''}`);
    }
    return;
  }

  const auto = autoFormatChoice();
  let autoLabel = 'Best quality (auto)';
  if (auto) {
    const chosen = auto.format;
    autoLabel = `Best quality (auto: ${chosen.height ? chosen.height + 'p' : '?'} ${chosen.ext}${auto.videoOnly ? ', no sound' : ''})`;
  }
  add('', autoLabel);
  const canMerge = Boolean(state.config && state.config.can_merge);
  const videoFormats = (info.formats || [])
    .filter((format) => ['combined', 'video'].includes(classifyFormat(format)))
    .sort((a, b) => (b.height || 0) - (a.height || 0) || (b.tbr || 0) - (a.tbr || 0));
  for (const format of videoFormats) {
    const kind = classifyFormat(format);
    const parts = [
      format.height ? `${format.height}p` : '?',
      format.ext,
      format.fps ? `${Math.round(format.fps)}fps` : '',
      format.filesize ? fmtBytes(format.filesize) : '',
      kind === 'video' ? (canMerge ? '(video only)' : '(video only, no sound)') : '',
    ].filter(Boolean);
    add(format.id, parts.join(' \u00b7 '));
  }
}

function renderInfo() {
  const info = state.info;
  const card = $('#media-card');
  card.classList.remove('hidden');
  $('#media-title').textContent = info.title || 'Untitled';

  const subtitle = [];
  if (info.uploader) subtitle.push(info.uploader);
  if (info.duration) subtitle.push(fmtDuration(info.duration));
  if (info.type === 'playlist') subtitle.push(`${info.count} item${info.count === 1 ? '' : 's'}`);
  if (info.is_live) subtitle.push('live');
  $('#media-sub').textContent = subtitle.join(' \u00b7 ');

  const thumb = $('#thumb');
  if (info.thumbnail) {
    thumb.src = info.thumbnail;
    thumb.classList.remove('hidden');
  } else {
    thumb.removeAttribute('src');
    thumb.classList.add('hidden');
  }

  populateFormats();
}

async function fetchInfo(event, refresh = false) {
  if (event) event.preventDefault();
  const url = $('#url').value.trim();
  if (!url) return;
  const button = $('#fetch-btn');
  button.disabled = true;
  button.textContent = 'Fetching...';
  setStatus(refresh ? 'Refreshing media info...' : 'Looking up media info...');
  try {
    state.info = await api(`/api/info?url=${encodeURIComponent(url)}${refresh ? '&refresh=1' : ''}`);
    state.sourceUrl = state.info.url || url;
    renderInfo();
    setStatus('');
  } catch (error) {
    state.info = null;
    $('#media-card').classList.add('hidden');
    setStatus(error.message, true);
  } finally {
    button.disabled = false;
    button.textContent = 'Fetch';
  }
}

/* --------------------------------------------------------------- downloads */

async function startDownload() {
  if (!state.info) return;
  let formatId = $('#format-select').value || null;
  let videoOnly = false;
  if (formatId) {
    const format = state.info.formats.find((item) => item.id === formatId);
    videoOnly = format ? classifyFormat(format) === 'video' : false;
  } else {
    const auto = autoFormatChoice();
    if (auto) {
      formatId = auto.format.id;
      videoOnly = auto.videoOnly;
    }
  }
  const button = $('#download-btn');
  button.disabled = true;
  try {
    const result = await api('/api/download', {
      method: 'POST',
      body: {
        url: state.sourceUrl,
        format_id: formatId,
        audio_only: state.mode === 'audio',
        video_only: videoOnly,
      },
    });
    watchJob(result.job_id);
  } catch (error) {
    toast(error.message, 'error');
  } finally {
    button.disabled = false;
  }
}

function jobCard(jobId) {
  $('#jobs').classList.remove('hidden');
  let card = document.getElementById(`job-${jobId}`);
  if (card) return card;
  card = document.createElement('div');
  card.className = 'job';
  card.id = `job-${jobId}`;
  card.innerHTML = `
    <div class="job-head">
      <div class="job-title">Starting download...</div>
      <button type="button" class="ghost small cancel">Cancel</button>
    </div>
    <div class="bar"><div class="bar-fill"></div></div>
    <div class="job-meta muted"></div>
    <div class="job-actions"></div>
  `;
  card.querySelector('.cancel').addEventListener('click', async () => {
    try { await api(`/api/cancel/${jobId}`, { method: 'POST', body: {} }); } catch (error) { toast(error.message, 'error'); }
  });
  $('#jobs-list').prepend(card);
  return card;
}

function watchJob(jobId) {
  const card = jobCard(jobId);
  const title = card.querySelector('.job-title');
  const fill = card.querySelector('.bar-fill');
  const meta = card.querySelector('.job-meta');
  const actions = card.querySelector('.job-actions');
  const cancel = card.querySelector('.cancel');
  const events = new EventSource(`/api/events/${jobId}`);

  const finish = () => {
    events.close();
    cancel.remove();
  };

  events.onmessage = (event) => {
    const data = JSON.parse(event.data);
    if (data.type === 'progress') {
      if (data.percent != null) {
        fill.style.width = `${Math.min(data.percent, 100)}%`;
        title.textContent = `Downloading... ${data.percent.toFixed(1)}%`;
      } else {
        title.textContent = 'Downloading...';
      }
      const parts = [];
      if (data.downloaded) parts.push(`${fmtBytes(data.downloaded)}${data.total ? ' / ' + fmtBytes(data.total) : ''}`);
      if (data.speed) parts.push(`${fmtBytes(data.speed)}/s`);
      if (data.eta != null) parts.push(`ETA ${fmtDuration(data.eta)}`);
      if (data.fragment) parts.push(`fragment ${data.fragment}`);
      meta.textContent = parts.join(' \u00b7 ');
    } else if (data.type === 'phase') {
      title.textContent = 'Processing...';
      meta.textContent = data.message || '';
      fill.style.width = '100%';
    } else if (data.type === 'done') {
      const count = Array.isArray(data.files) ? data.files.length : 1;
      title.textContent = data.title
        ? `Done: ${data.title}${count > 1 ? ` (${count} files)` : ''}`
        : 'Download complete';
      fill.style.width = '100%';
      fill.classList.add('done');
      meta.textContent = '';
      if (data.filepath) {
        actions.innerHTML = '';
        const open = document.createElement('button');
        open.type = 'button';
        open.className = 'ghost small';
        open.textContent = 'Open';
        open.addEventListener('click', () => fileAction(data.filepath, 'open'));
        actions.appendChild(open);
        if (window.AndroidHost) {
          const share = document.createElement('button');
          share.type = 'button';
          share.className = 'ghost small';
          share.textContent = 'Share';
          share.addEventListener('click', () => fileAction(data.filepath, 'share'));
          actions.appendChild(share);
        }
      }
      finish();
      loadFiles();
    } else if (data.type === 'error') {
      title.textContent = 'Download failed';
      fill.style.width = '100%';
      fill.classList.add('error');
      meta.textContent = data.message || '';
      finish();
    } else if (data.type === 'cancelled') {
      title.textContent = 'Cancelled';
      fill.classList.add('error');
      finish();
    }
  };

  events.onerror = () => events.close();
}

/* ----------------------------------------------------------------- library */

async function fileAction(path, action = 'open') {
  if (window.AndroidHost) {
    if (action === 'share' && window.AndroidHost.shareFile) {
      window.AndroidHost.shareFile(path);
    } else if (window.AndroidHost.openFile) {
      window.AndroidHost.openFile(path);
    }
    return;
  }
  try { await api('/api/open', { method: 'POST', body: { path } }); } catch (error) { toast(error.message, 'error'); }
}

async function loadFiles() {
  const list = $('#files-list');
  try {
    const data = await api('/api/files');
    if (!data.files.length) {
      list.innerHTML = '<p class="muted empty">Nothing downloaded yet.</p>';
      return;
    }
    list.innerHTML = '';
    for (const file of data.files) {
      const row = document.createElement('div');
      row.className = 'file';
      const onAndroid = Boolean(window.AndroidHost);
      row.innerHTML = `
        <div class="file-main">
          <div class="file-name" title="${esc(file.name)}">${esc(file.name)}</div>
          <div class="file-meta muted">${fmtBytes(file.size)} \u00b7 ${new Date(file.mtime * 1000).toLocaleString()}</div>
        </div>
        <div class="file-actions">
          <button type="button" class="ghost small open">Open</button>
          ${onAndroid ? '<button type="button" class="ghost small share">Share</button>' : ''}
          <button type="button" class="ghost small danger del">Delete</button>
        </div>
      `;
      row.querySelector('.open').addEventListener('click', () => fileAction(file.path, 'open'));
      const shareButton = row.querySelector('.share');
      if (shareButton) shareButton.addEventListener('click', () => fileAction(file.path, 'share'));
      row.querySelector('.del').addEventListener('click', async () => {
        if (!confirm(`Delete ${file.name}?`)) return;
        try {
          await api('/api/delete', { method: 'DELETE', body: { path: file.path } });
          loadFiles();
        } catch (error) {
          toast(error.message, 'error');
        }
      });
      list.appendChild(row);
    }
  } catch (error) {
    list.innerHTML = `<p class="error-text">${esc(error.message)}</p>`;
  }
}

/* ------------------------------------------------------------------- batch */

function setupBatch() {
  $('#batch-toggle').addEventListener('click', () => {
    const body = $('#batch-body');
    body.classList.toggle('hidden');
    $('#batch-toggle').textContent = body.classList.contains('hidden') ? 'Show' : 'Hide';
  });

  $('#batch-download').addEventListener('click', async () => {
    const urls = [...new Set(
      $('#batch-urls').value.split('\n').map((line) => line.trim()).filter(Boolean),
    )];
    if (!urls.length) {
      toast('Paste at least one URL first', 'error');
      return;
    }
    const button = $('#batch-download');
    const mode = $('#batch-mode').value;
    button.disabled = true;
    let started = 0;
    for (const url of urls) {
      try {
        const result = await api('/api/download', {
          method: 'POST',
          body: { url, audio_only: mode === 'audio' },
        });
        watchJob(result.job_id);
        started += 1;
      } catch (error) {
        toast(`${url}: ${error.message}`, 'error');
      }
    }
    button.disabled = false;
    if (started) toast(`${started} download${started === 1 ? '' : 's'} started`);
  });
}

/* -------------------------------------------------------------------- init */

function init() {
  $('#url-form').addEventListener('submit', (event) => fetchInfo(event));
  $('#refresh-btn').addEventListener('click', () => fetchInfo(null, true));
  $('#download-btn').addEventListener('click', startDownload);
  $('#refresh-files').addEventListener('click', loadFiles);
  $('#open-folder').addEventListener('click', async () => {
    try { await api('/api/open', { method: 'POST', body: {} }); } catch (error) { toast(error.message, 'error'); }
  });
  document.querySelectorAll('.tab').forEach((tab) => {
    tab.addEventListener('click', () => {
      document.querySelectorAll('.tab').forEach((item) => item.classList.toggle('active', item === tab));
      state.mode = tab.dataset.mode;
      populateFormats();
    });
  });
  loadConfig();
  loadFiles();
  setupBatch();
}

init();

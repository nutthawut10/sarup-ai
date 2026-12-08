/* ============================================================
   Sarup AI v2 — Class-SS Frontend Application Logic
   All-Format Audio, Deep Human Summary, Template-Guided,
   Fact Verification & Auto-Refine, Word Online A4 Editor
   ============================================================ */

(() => {
  'use strict';

  const MOON_SVG = '<svg class="ico" viewBox="0 0 24 24"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>';
  const SUN_SVG = '<svg class="ico" viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/></svg>';

  const state = {
    user: null,
    currentPage: 'summarize',
    theme: localStorage.getItem('sarup_theme') || 'light',
    sidebarCollapsed: localStorage.getItem('sarup_sidebar_collapsed') === '1',
    focusMode: false,

    folders: [],
    documents: [],
    templates: [],
    uploads: [],
    uploadsFilterType: '',
    selectedUploadIds: new Set(),
    docsSubtab: 'docs',
    activeBgJob: null,
    bgPollTimer: null,
    bgElapsedTimer: null,
    bgStartMs: 0,

    activeFolderId: '',
    docsSearch: '',
    activeTemplateCat: '',

    sumSource: 'text',
    sumMode: 'executive',
    selectedFile: null,
    selectedAudioFile: null,
    reusedFileUpload: null,
    reusedAudioUpload: null,
    audioPreviewUrl: null,
    recognition: null,
    isRecording: false,

    currentDoc: {
      id: null,
      title: 'เอกสารใหม่',
      folder_id: null,
      content_html: '',
      page_orientation: 'portrait',
      is_shared: false,
      share_token: null,
      source_text: '',
      transcript_text: '',
    },
    branding: {
      logo_data_url: '',
      has_custom_logo: false,
      logo_height: 42,
      hashtag: '#NET ZERO TO SUSTAINABILITY',
      department: 'แผนกพัฒนาดิจิทัลและขับเคลื่อนนวัตกรรมองค์กร',
      accent_color: '#007A5E',
      banner_color: '#D6EEF8',
    },
    lastVerification: null,
    isDirty: false,
    isSaving: false,
    autoSaveTimer: null,
    savedRange: null,
    pendingAi: null,
  };

  const PAGE_META = {
    summarize: {
      title: 'สรุปเนื้อหาด้วย AI',
      subtitle: 'วางข้อความ อัปโหลดไฟล์เอกสาร ลิงก์เว็บ หรือไฟล์เสียงทุกฟอร์แมต',
    },
    editor: {
      title: 'Word Online A4 Editor',
      subtitle: 'แก้ไขเอกสาร A4 ตรวจสอบความถูกต้องเทียบต้นฉบับ และส่งออก PDF / DOCX',
    },
    docs: {
      title: 'เอกสารและโฟลเดอร์ของฉัน',
      subtitle: 'ค้นหา จัดหมวดหมู่ และจัดการเอกสารที่สรุปและสร้างไว้ทั้งหมด',
    },
    templates: {
      title: 'คลังเทมเพลตเอกสาร',
      subtitle: 'อัปโหลดเอกสารตัวอย่างเพื่อให้ AI สรุปตามโครงสร้าง หรือใช้เทมเพลตสำเร็จรูป',
    },
    admin: {
      title: 'สถานะระบบ 3 จุด & ผู้ดูแลระบบ',
      subtitle: 'Web Backend, ฐานข้อมูล db.nutthawut.dev และ AI Gateway ai.nutthawut.dev',
    },
  };

  const $ = (id) => document.getElementById(id);

  /* ==================== STATUS PILL TOAST ==================== */
  let islandTimer = null;
  function showIsland(text, type = 'info', duration = 3200) {
    const el = $('dynamic-island');
    const txt = $('di-text');
    if (!el || !txt) return;
    clearTimeout(islandTimer);
    txt.textContent = text;
    el.className = `status-pill-toast visible ${type}`;
    el.setAttribute('aria-hidden', 'false');
    if (type !== 'loading' && duration > 0) {
      islandTimer = setTimeout(() => {
        el.classList.remove('visible');
        el.setAttribute('aria-hidden', 'true');
      }, duration);
    }
  }

  function hideIsland() {
    const el = $('dynamic-island');
    if (!el) return;
    clearTimeout(islandTimer);
    el.classList.remove('visible');
    el.setAttribute('aria-hidden', 'true');
  }

  /* ==================== UTILITIES ==================== */
  function escapeHtml(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function stripHtml(html) {
    const tmp = document.createElement('div');
    tmp.innerHTML = html || '';
    return (tmp.textContent || tmp.innerText || '').trim();
  }

  function countWords(text) {
    const clean = (text || '').trim();
    if (!clean) return 0;
    if (typeof Intl !== 'undefined' && Intl.Segmenter) {
      try {
        const seg = new Intl.Segmenter('th', { granularity: 'word' });
        let count = 0;
        for (const s of seg.segment(clean)) {
          if (s.isWordLike) count++;
        }
        return count;
      } catch (_) {
        // fallback
      }
    }
    return clean.split(/\s+/).filter(Boolean).length;
  }

  function formatDateTH(isoStr) {
    if (!isoStr) return '—';
    try {
      const d = new Date(isoStr);
      if (Number.isNaN(d.getTime())) return String(isoStr).slice(0, 16);
      return d.toLocaleString('th-TH', {
        timeZone: 'Asia/Bangkok',
        year: 'numeric',
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      });
    } catch (_) {
      return String(isoStr);
    }
  }

  function formatTodayTH() {
    return new Date().toLocaleDateString('th-TH', {
      timeZone: 'Asia/Bangkok',
      year: 'numeric',
      month: 'long',
      day: 'numeric',
    });
  }

  function formatTodayThaiBE() {
    const months = [
      'มกราคม', 'กุมภาพันธ์', 'มีนาคม', 'เมษายน', 'พฤษภาคม', 'มิถุนายน',
      'กรกฎาคม', 'สิงหาคม', 'กันยายน', 'ตุลาคม', 'พฤศจิกายน', 'ธันวาคม',
    ];
    const parts = new Intl.DateTimeFormat('en-CA', {
      timeZone: 'Asia/Bangkok',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).formatToParts(new Date());
    const y = Number(parts.find((p) => p.type === 'year')?.value || new Date().getFullYear());
    const m = Number(parts.find((p) => p.type === 'month')?.value || 1);
    const d = Number(parts.find((p) => p.type === 'day')?.value || 1);
    return `${d} ${months[m - 1] || ''} พ.ศ. ${y + 543}`;
  }

  function isPoonpholTemplate(tpl) {
    if (!tpl) return false;
    return Boolean(tpl.is_primary) || /poonphol|กุ๊ก|พูลผล/i.test(tpl.name || '');
  }

  function formatBytes(bytes) {
    if (!bytes) return '0 B';
    const units = ['B', 'KB', 'MB', 'GB'];
    let i = 0;
    let val = bytes;
    while (val >= 1024 && i < units.length - 1) {
      val /= 1024;
      i++;
    }
    return `${val.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
  }

  async function api(url, options = {}) {
    const opts = {
      credentials: 'same-origin',
      ...options,
    };
    const isFormData = opts.body instanceof FormData;
    if (!isFormData && opts.body && typeof opts.body === 'object') {
      opts.headers = { 'Content-Type': 'application/json', ...(opts.headers || {}) };
      opts.body = JSON.stringify(opts.body);
    }

    const res = await fetch(url, opts);
    let data = null;
    const ct = res.headers.get('content-type') || '';
    if (ct.includes('application/json')) {
      try {
        data = await res.json();
      } catch (_) {
        data = null;
      }
    } else {
      data = await res.text();
    }

    if (!res.ok) {
      if (res.status === 401 && !url.includes('/api/auth/') && !url.includes('/api/health')) {
        showAuthScreen();
      }
      const msg =
        (data && typeof data === 'object' && (data.detail || data.message || data.error)) ||
        (typeof data === 'string' && data.slice(0, 180)) ||
        `HTTP ${res.status}`;
      const err = new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  /* ==================== THEME & SIDEBAR ==================== */
  function applyTheme(theme) {
    state.theme = theme === 'dark' ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', state.theme);
    localStorage.setItem('sarup_theme', state.theme);
    const metaTheme = document.querySelector('meta[name="theme-color"]');
    if (metaTheme) metaTheme.setAttribute('content', state.theme === 'dark' ? '#0E0F12' : '#F7F7F8');
    document.querySelectorAll('.theme-icon-slot').forEach((el) => {
      el.innerHTML = state.theme === 'dark' ? SUN_SVG : MOON_SVG;
    });
  }

  function toggleTheme() {
    applyTheme(state.theme === 'dark' ? 'light' : 'dark');
  }

  function applySidebarState() {
    const sb = $('sidebar');
    if (!sb) return;
    sb.classList.toggle('collapsed', state.sidebarCollapsed);
    document.body.classList.toggle('sidebar-collapsed', state.sidebarCollapsed);
    localStorage.setItem('sarup_sidebar_collapsed', state.sidebarCollapsed ? '1' : '0');
  }

  function setFocusMode(enabled) {
    state.focusMode = Boolean(enabled);
    document.body.classList.toggle('focus-mode', state.focusMode);
    $('focus-exit-bar')?.classList.toggle('hidden', !state.focusMode);
    if (state.focusMode) {
      showIsland('เข้าสู่โหมดโฟกัสการเขียน (กด Esc เพื่อออก)', 'info', 2400);
    }
  }

  /* ==================== AUTH ==================== */
  function showAuthScreen() {
    state.user = null;
    stopAutoSave();
    setFocusMode(false);
    $('app-shell').classList.add('hidden');
    $('auth-screen').classList.remove('hidden');
  }

  function showAppShell(user) {
    state.user = user;
    $('auth-screen').classList.add('hidden');
    $('app-shell').classList.remove('hidden');

    const name = user.display_name || user.username || 'ผู้ใช้';
    $('user-display-name').textContent = name;
    $('user-role-badge').textContent = user.role || 'user';
    $('user-avatar').textContent = name.charAt(0).toUpperCase();

    const isAdmin = user.role === 'admin';
    $('admin-only-panel').classList.toggle('hidden', !isAdmin);
    $('non-admin-notice').classList.toggle('hidden', isAdmin);

    startAutoSave();
    bootstrapWorkspace();
  }

  async function checkAuth() {
    try {
      const res = await api('/api/auth/me');
      const user = res?.user || res;
      if (user && user.username) {
        showAppShell(user);
      } else {
        showAuthScreen();
      }
    } catch (_) {
      showAuthScreen();
    }
  }

  async function bootstrapWorkspace() {
    await Promise.allSettled([
      loadBranding(),
      loadFolders(),
      loadDocuments(),
      loadTemplates(),
      loadHealth(),
      loadUploads(true),
      resumePendingBgJob(),
    ]);
  }

  /* ==================== CORPORATE BRANDING & LOGO (v3.1) ==================== */
  const DEFAULT_CORP_LOGO_HTML =
    '<span class="tpl-corp-logos">' +
    '<span class="tpl-corp-poonphol">Poonphol</span> ' +
    '<span class="tpl-corp-group">group</span> ' +
    '<span class="tpl-corp-sep">|</span> ' +
    '<span class="tpl-corp-cook">กุ๊ก</span>' +
    '</span>';

  function buildLetterheadInnerHtml(b) {
    const h = Math.max(24, Math.min(72, Number(b.logo_height) || 42));
    const accent = escapeHtml(b.accent_color || '#007A5E');
    const hashtag = escapeHtml(b.hashtag || '#NET ZERO TO SUSTAINABILITY');
    const logoPart = b.logo_data_url
      ? `<div class="corp-logo-wrap"><img src="${b.logo_data_url}" alt="Corporate Logo" class="corp-logo-img" style="height:${h}px; width:auto; max-width:280px; object-fit:contain;" /></div>`
      : `<div class="corp-logo-wrap">${DEFAULT_CORP_LOGO_HTML}</div>`;
    return `${logoPart}<div class="corp-hashtag" style="color:${accent};">${hashtag}</div>`;
  }

  function protectCorporateLetterhead() {
    const editor = $('a4-editor');
    if (!editor) return;
    editor.querySelectorAll('.corp-letterhead').forEach((el) => {
      el.setAttribute('contenteditable', 'false');
    });
  }

  async function loadBranding() {
    try {
      const res = await api('/api/branding');
      if (res && res.branding) {
        state.branding = { ...state.branding, ...res.branding };
      }
    } catch (_) {
      // keep defaults
    }
  }

  function updateBrandingPreview() {
    const b = state.branding;
    const h = Number($('brand-height-slider')?.value || b.logo_height || 42);
    const hashtag = ($('brand-hashtag-input')?.value || b.hashtag || '').trim();
    const accent = ($('brand-accent-input')?.value || b.accent_color || '#007A5E').trim();
    const banner = ($('brand-banner-input')?.value || b.banner_color || '#D6EEF8').trim();

    if ($('brand-height-val')) $('brand-height-val').textContent = `${h}px`;
    const slot = $('brand-preview-logo-slot');
    if (slot) {
      if (b.logo_data_url) {
        slot.innerHTML = `<img src="${b.logo_data_url}" alt="Logo Preview" style="height:${h}px; width:auto; max-width:240px; object-fit:contain;" />`;
      } else {
        slot.innerHTML = DEFAULT_CORP_LOGO_HTML;
      }
    }
    const lh = $('brand-preview-letterhead');
    if (lh) lh.style.borderBottomColor = accent;
    const ht = $('brand-preview-hashtag');
    if (ht) {
      ht.textContent = hashtag || '#NET ZERO TO SUSTAINABILITY';
      ht.style.color = accent;
    }
    const bn = $('brand-preview-banner');
    if (bn) bn.style.backgroundColor = banner;

    const status = $('brand-logo-status');
    if (status) {
      status.textContent = b.has_custom_logo
        ? 'กำลังใช้โลโก้องค์กรที่อัปโหลดไว้'
        : 'กำลังใช้โลโก้เริ่มต้น Poonphol Group / กุ๊ก';
    }
  }

  function openBrandingModal() {
    const b = state.branding;
    if ($('brand-height-slider')) $('brand-height-slider').value = String(b.logo_height || 42);
    if ($('brand-hashtag-input')) $('brand-hashtag-input').value = b.hashtag || '#NET ZERO TO SUSTAINABILITY';
    if ($('brand-dept-input')) $('brand-dept-input').value = b.department || '';
    if ($('brand-accent-input')) $('brand-accent-input').value = b.accent_color || '#007A5E';
    if ($('brand-accent-picker')) $('brand-accent-picker').value = b.accent_color || '#007A5E';
    if ($('brand-banner-input')) $('brand-banner-input').value = b.banner_color || '#D6EEF8';
    if ($('brand-banner-picker')) $('brand-banner-picker').value = b.banner_color || '#D6EEF8';
    updateBrandingPreview();
    openModal('branding-modal');
  }

  function applyBrandingToCurrentEditor() {
    const editor = $('a4-editor');
    if (!editor) return;
    const b = state.branding;
    const accent = b.accent_color || '#007A5E';
    const banner = b.banner_color || '#D6EEF8';

    let lh = editor.querySelector('.corp-letterhead');
    if (lh) {
      lh.setAttribute('contenteditable', 'false');
      lh.setAttribute('data-branding', '1');
      lh.style.borderBottomColor = accent;
      lh.innerHTML = buildLetterheadInnerHtml(b);
    } else if (state.currentPage === 'editor') {
      const div = document.createElement('div');
      div.className = 'corp-letterhead';
      div.setAttribute('contenteditable', 'false');
      div.setAttribute('data-branding', '1');
      div.style.borderBottomColor = accent;
      div.innerHTML = buildLetterheadInnerHtml(b);
      editor.prepend(div);
    }

    editor.querySelectorAll('.corp-subject-banner').forEach((el) => {
      el.style.backgroundColor = banner;
    });
    editor.querySelectorAll('.corp-table th').forEach((el) => {
      el.style.backgroundColor = banner;
    });
    protectCorporateLetterhead();
    markDocDirty();
  }

  async function uploadBrandingLogoFile(file) {
    if (!file) return;
    if (file.size > 5 * 1024 * 1024) {
      showIsland('ไฟล์โลโก้ต้องมีขนาดไม่เกิน 5 MB', 'error', 3600);
      return;
    }
    showIsland('กำลังอัปโหลดโลโก้องค์กร...', 'loading');
    try {
      const fd = new FormData();
      fd.append('file', file);
      const res = await api('/api/branding/logo', { method: 'POST', body: fd });
      if (res?.branding) state.branding = { ...state.branding, ...res.branding };
      updateBrandingPreview();
      if ($('a4-editor')?.querySelector('.corp-letterhead')) {
        applyBrandingToCurrentEditor();
      }
      loadTemplates();
      showIsland('อัปโหลดโลโก้องค์กรเรียบร้อยแล้ว', 'success', 2800);
    } catch (err) {
      showIsland(`อัปโหลดโลโก้ไม่สำเร็จ: ${err.message}`, 'error', 4200);
    }
  }

  /* ==================== NAVIGATION ==================== */
  function navigateTo(page) {
    if (!PAGE_META[page]) page = 'summarize';
    state.currentPage = page;

    document.querySelectorAll('.page-section').forEach((sec) => {
      const match = sec.id === `page-${page}`;
      sec.classList.toggle('hidden', !match);
      sec.classList.toggle('active', match);
    });

    document.querySelectorAll('.nav-item, .m-tab').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.page === page);
    });

    $('topbar-title').textContent = PAGE_META[page].title;
    $('topbar-subtitle').textContent = PAGE_META[page].subtitle;

    if (page !== 'editor' && state.focusMode) {
      setFocusMode(false);
    }
    if (page === 'docs') { loadDocuments(); loadUploads(true); }
    if (page === 'editor' && state.pageView) requestAnimationFrame(() => renderPageView());
    if (page === 'templates') loadTemplates();
    if (page === 'admin') {
      loadHealth();
      if (state.user?.role === 'admin') {
        loadAdminOverview();
        loadAdminUsers();
        loadAdminSettings();
      }
    }
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  /* ==================== MODALS & DRAWERS ==================== */
  function openModal(id) {
    $(id)?.classList.remove('hidden');
  }

  function closeModal(id) {
    $(id)?.classList.add('hidden');
  }

  function openVersionsDrawer() {
    closeVerifyDrawer();
    $('versions-drawer-backdrop').classList.remove('hidden');
    $('versions-drawer').classList.remove('hidden');
  }

  function closeVersionsDrawer() {
    $('versions-drawer-backdrop').classList.add('hidden');
    $('versions-drawer').classList.add('hidden');
  }

  function openVerifyDrawer(tab = 'verify') {
    closeVersionsDrawer();
    $('verify-drawer-backdrop').classList.remove('hidden');
    $('verify-drawer').classList.remove('hidden');
    switchVerifyDrawerTab(tab);
    renderSourceDrawer();
  }

  function closeVerifyDrawer() {
    $('verify-drawer-backdrop').classList.add('hidden');
    $('verify-drawer').classList.add('hidden');
  }

  function switchVerifyDrawerTab(tab) {
    document.querySelectorAll('[data-vdrawer-tab]').forEach((b) => {
      b.classList.toggle('active', b.dataset.vdrawerTab === tab);
    });
    $('vdrawer-pane-verify').classList.toggle('hidden', tab !== 'verify');
    $('vdrawer-pane-source').classList.toggle('hidden', tab !== 'source');
  }

  /* ==================== PAGE 1: AI SUMMARIZER HUB ==================== */
  function setSumSource(source) {
    state.sumSource = source;
    document.querySelectorAll('.source-switcher .seg-btn').forEach((b) => {
      b.classList.toggle('active', b.dataset.source === source);
    });
    ['text', 'file', 'url', 'audio'].forEach((s) => {
      const panel = $(`source-panel-${s}`);
      if (panel) {
        panel.classList.toggle('hidden', s !== source);
        panel.classList.toggle('active', s === source);
      }
    });
  }

  function setSumMode(mode) {
    state.sumMode = mode;
    document.querySelectorAll('#mode-cards-grid .mode-card').forEach((c) => {
      c.classList.toggle('active', c.dataset.mode === mode);
    });
    $('custom-prompt-wrap').classList.toggle('hidden', mode !== 'custom');
  }

  function updateSumTextStats() {
    const text = $('sum-text-input').value || '';
    const words = countWords(text);
    $('sum-text-stats').textContent = `${words.toLocaleString()} คำ · ${text.length.toLocaleString()} ตัวอักษร`;
  }

  const MAX_UPLOAD_BYTES = 150 * 1024 * 1024; // 150 MB

  function uploadWithProgress(url, formData, onProgress) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', url, true);
      xhr.withCredentials = true;
      xhr.timeout = 600000; // 10 min for 150MB upload + whisper/AI
      if (xhr.upload && typeof onProgress === 'function') {
        xhr.upload.onprogress = (ev) => {
          if (ev.lengthComputable && ev.total > 0) {
            const pct = Math.min(100, Math.round((ev.loaded / ev.total) * 100));
            onProgress(pct, ev.loaded, ev.total);
          }
        };
      }
      xhr.onload = () => {
        let data = null;
        try {
          data = xhr.responseText ? JSON.parse(xhr.responseText) : null;
        } catch (_) {
          data = null;
        }
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve(data);
        } else {
          const msg = (data && (data.detail || data.message)) || `HTTP ${xhr.status}`;
          reject(new Error(msg));
        }
      };
      xhr.onerror = () => reject(new Error('เชื่อมต่อเซิร์ฟเวอร์ไม่สำเร็จระหว่างอัปโหลดไฟล์'));
      xhr.ontimeout = () => reject(new Error('การอัปโหลดหรือประมวลผลไฟล์ใช้เวลานานเกินกำหนด'));
      xhr.send(formData);
    });
  }

  function handleSelectedFile(file) {
    if (!file) return;
    if (file.size > MAX_UPLOAD_BYTES) {
      showIsland('ไฟล์เอกสารมีขนาดใหญ่เกิน 150MB', 'error', 4000);
      return;
    }
    state.selectedFile = file;
    state.reusedFileUpload = null;
    if ($('reuse-file-select')) $('reuse-file-select').value = '';
    const ext = (file.name.split('.').pop() || 'FILE').toUpperCase();
    $('selected-file-ext').textContent = ext;
    $('selected-file-name').textContent = file.name;
    $('selected-file-size').textContent = formatBytes(file.size);
    $('selected-file-card').classList.remove('hidden');
  }

  function clearSelectedFile() {
    state.selectedFile = null;
    state.reusedFileUpload = null;
    $('sum-file-input').value = '';
    if ($('reuse-file-select')) $('reuse-file-select').value = '';
    $('selected-file-card').classList.add('hidden');
  }

  function selectReusedUpload(uploadObj, switchView = false) {
    if (!uploadObj || !uploadObj.id) return;
    const isAudio = uploadObj.file_type === 'audio';
    const ext = (uploadObj.original_name?.split('.').pop() || (isAudio ? 'AUDIO' : 'FILE')).toUpperCase().slice(0, 6);
    if (isAudio) {
      if (state.audioPreviewUrl) {
        URL.revokeObjectURL(state.audioPreviewUrl);
        state.audioPreviewUrl = null;
      }
      state.selectedAudioFile = null;
      state.reusedAudioUpload = uploadObj;
      $('sum-audio-file-input').value = '';
      if ($('reuse-audio-select')) $('reuse-audio-select').value = String(uploadObj.id);
      $('selected-audio-ext').textContent = ext;
      $('selected-audio-name').textContent = `${uploadObj.original_name} (ไฟล์บนเซิร์ฟเวอร์)`;
      $('selected-audio-size').textContent = `${formatBytes(uploadObj.size_bytes || 0)} · พร้อมวิเคราะห์ทันที`;
      $('audio-preview-player').src = `/api/uploads/${uploadObj.id}/download`;
      $('selected-audio-card').classList.remove('hidden');
      $('sum-audio-transcript').value = '';
      $('audio-status-line').textContent = `เลือกไฟล์เดิม "${uploadObj.original_name}" แล้ว — กด "ถอดเสียงก่อนสรุป" หรือกดปุ่มสรุปด้านขวาได้ทันที (ไม่ต้องอัปโหลดใหม่)`;
      if (switchView) {
        navigateTo('summarize');
        setSumSource('audio');
        showIsland(`นำไฟล์เสียง "${uploadObj.original_name}" กลับมาพร้อมวิเคราะห์แล้ว`, 'success', 3200);
      }
    } else {
      state.selectedFile = null;
      state.reusedFileUpload = uploadObj;
      $('sum-file-input').value = '';
      if ($('reuse-file-select')) $('reuse-file-select').value = String(uploadObj.id);
      $('selected-file-ext').textContent = ext;
      $('selected-file-name').textContent = `${uploadObj.original_name} (ไฟล์บนเซิร์ฟเวอร์)`;
      $('selected-file-size').textContent = `${formatBytes(uploadObj.size_bytes || 0)} · พร้อมวิเคราะห์ทันที`;
      $('selected-file-card').classList.remove('hidden');
      if (switchView) {
        navigateTo('summarize');
        setSumSource('file');
        showIsland(`นำไฟล์ "${uploadObj.original_name}" กลับมาพร้อมวิเคราะห์แล้ว`, 'success', 3200);
      }
    }
  }

  /* All-Format Audio Upload & Transcribe First (v2) */
  function handleSelectedAudioFile(file) {
    if (!file) return;
    if (file.size > MAX_UPLOAD_BYTES) {
      showIsland('ไฟล์เสียงมีขนาดใหญ่เกิน 150MB', 'error', 4000);
      return;
    }
    if (state.audioPreviewUrl) {
      URL.revokeObjectURL(state.audioPreviewUrl);
    }
    state.selectedAudioFile = file;
    state.reusedAudioUpload = null;
    if ($('reuse-audio-select')) $('reuse-audio-select').value = '';
    state.audioPreviewUrl = URL.createObjectURL(file);

    const ext = (file.name.split('.').pop() || 'AUDIO').toUpperCase();
    $('selected-audio-ext').textContent = ext;
    $('selected-audio-name').textContent = file.name;
    $('selected-audio-size').textContent = formatBytes(file.size);
    $('audio-preview-player').src = state.audioPreviewUrl;
    $('selected-audio-card').classList.remove('hidden');
    $('audio-status-line').textContent = `เลือกไฟล์ "${file.name}" แล้ว — กด "ถอดเสียงก่อนสรุป" เพื่อตรวจข้อความ หรือกดปุ่มสรุปด้านขวาได้ทันที`;
  }

  function clearSelectedAudioFile() {
    if (state.audioPreviewUrl) {
      URL.revokeObjectURL(state.audioPreviewUrl);
      state.audioPreviewUrl = null;
    }
    state.selectedAudioFile = null;
    state.reusedAudioUpload = null;
    $('sum-audio-file-input').value = '';
    if ($('reuse-audio-select')) $('reuse-audio-select').value = '';
    $('audio-preview-player').removeAttribute('src');
    $('selected-audio-card').classList.add('hidden');
  }

  async function transcribeAudioFirst() {
    if (!state.selectedAudioFile && !state.reusedAudioUpload) {
      showIsland('กรุณาเลือกไฟล์เสียงก่อนถอดเสียง', 'error');
      return;
    }
    const btn = $('btn-transcribe-first');
    btn.disabled = true;
    showIsland('กำลังส่งงานถอดเสียงไปที่ Colab GPU (ai.nutthawut.dev)...', 'loading');
    $('audio-status-line').textContent = 'กำลังเริ่มงานถอดเสียงเบื้องหลังด้วย Whisper...';

    try {
      const lang = $('audio-transcribe-lang').value || 'th';
      let res;
      if (state.reusedAudioUpload && !state.selectedAudioFile) {
        res = await api('/api/jobs/transcribe', {
          method: 'POST',
          body: { upload_id: state.reusedAudioUpload.id, language: lang },
        });
      } else {
        const fd = new FormData();
        fd.append('file', state.selectedAudioFile);
        if (lang) fd.append('language', lang);
        res = await uploadWithProgress('/api/jobs/transcribe', fd, (pct, loaded, total) => {
          if (pct < 100) {
            const label = `กำลังอัปโหลดไฟล์เสียง ${pct}% (${formatBytes(loaded)} / ${formatBytes(total)})...`;
            showIsland(label, 'loading');
            $('audio-status-line').textContent = label;
            showUploadProgressOnBgCard(`ถอดเสียง: ${state.selectedAudioFile.name}`, pct, loaded, total);
          } else {
            showIsland('อัปโหลดครบแล้ว กำลังประมวลผลเบื้องหลังด้วย Whisper...', 'loading');
            $('audio-status-line').textContent = 'อัปโหลดครบ 100% — ระบบกำลังถอดเสียงเบื้องหลัง สามารถใช้งานหน้าอื่นรอได้';
          }
        });
      }
      if (res?.job?.id) {
        startTrackingBgJob(res.job);
      }
    } catch (err) {
      $('audio-status-line').textContent = `ถอดเสียงไม่สำเร็จ: ${err.message}`;
      showIsland(`ถอดเสียงไม่สำเร็จ: ${err.message}`, 'error', 4500);
    } finally {
      btn.disabled = false;
    }
  }

  /* Live recording: capture high-quality audio (MediaRecorder) + optional live Web Speech draft,
     then re-transcribe the real recording server-side with Whisper Large-v3 for maximum accuracy. */
  function pickRecorderMime() {
    const cands = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4'];
    if (!window.MediaRecorder || !MediaRecorder.isTypeSupported) return '';
    return cands.find((m) => MediaRecorder.isTypeSupported(m)) || '';
  }

  function stopVoiceRecording() {
    const rec = state.recognition;
    state.recognition = null;
    try { rec?.stop(); } catch (_) { /* ignore */ }
    try {
      if (state.mediaRecorder && state.mediaRecorder.state !== 'inactive') state.mediaRecorder.stop();
    } catch (_) { /* ignore */ }
  }

  async function toggleVoiceRecording() {
    if (state.isRecording) {
      stopVoiceRecording();
      return;
    }
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      showIsland('เบราว์เซอร์นี้ไม่รองรับการอัดเสียง (แนะนำ Chrome / Edge / Safari รุ่นใหม่)', 'error', 4000);
      return;
    }

    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          sampleRate: 48000,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
    } catch (err) {
      showIsland(`ไม่สามารถเปิดไมโครโฟนได้: ${err.message || err.name}`, 'error', 4000);
      return;
    }

    const mime = pickRecorderMime();
    const recorder = new MediaRecorder(stream, mime ? { mimeType: mime, audioBitsPerSecond: 128000 } : undefined);
    const chunks = [];
    const startedAt = Date.now();
    state.mediaRecorder = recorder;
    state.isRecording = true;

    recorder.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
    recorder.onstop = async () => {
      clearInterval(state.recTimer);
      stream.getTracks().forEach((t) => t.stop());
      state.isRecording = false;
      state.mediaRecorder = null;
      $('btn-toggle-mic').classList.remove('recording');
      $('mic-btn-label').textContent = 'เริ่มอัดเสียงสด';

      const secs = Math.round((Date.now() - startedAt) / 1000);
      if (!chunks.length || secs < 1) {
        $('audio-status-line').textContent = 'ไม่ได้รับเสียงจากไมโครโฟน';
        return;
      }
      const type = recorder.mimeType || mime || 'audio/webm';
      const ext = type.includes('mp4') ? 'm4a' : type.includes('ogg') ? 'ogg' : 'webm';
      const ts = new Date();
      const stamp = `${ts.getFullYear()}${String(ts.getMonth() + 1).padStart(2, '0')}${String(ts.getDate()).padStart(2, '0')}_${String(ts.getHours()).padStart(2, '0')}${String(ts.getMinutes()).padStart(2, '0')}`;
      const file = new File([new Blob(chunks, { type })], `บันทึกเสียงสด_${stamp}.${ext}`, { type });

      handleSelectedAudioFile(file);
      const langSel = $('audio-transcribe-lang');
      const micLang = ($('audio-lang-select')?.value || 'th-TH').slice(0, 2).toLowerCase();
      if (langSel && [...langSel.options].some((o) => o.value === micLang)) langSel.value = micLang;
      $('audio-status-line').textContent = `อัดเสียงเสร็จ (${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, '0')}) — กำลังถอดเสียงความแม่นยำสูงด้วย Whisper Large-v3 แทนข้อความร่าง...`;
      await transcribeAudioFirst();
    };

    recorder.start(1000);
    $('btn-toggle-mic').classList.add('recording');
    $('audio-status-line').textContent = 'กำลังอัดเสียงคุณภาพสูง (ลดเสียงรบกวน + ปรับระดับเสียงอัตโนมัติ) — กดหยุดเมื่อพูดจบ ระบบจะถอดเสียงด้วย Whisper Large-v3 ให้อัตโนมัติ';
    showIsland('เริ่มอัดเสียงแล้ว', 'info', 2000);
    state.recTimer = setInterval(() => {
      const s = Math.round((Date.now() - startedAt) / 1000);
      $('mic-btn-label').textContent = `หยุดอัดเสียง (${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')})`;
    }, 1000);

    // Optional live draft via Web Speech API (replaced by the Whisper result after stopping)
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (SpeechRec) {
      try {
        const rec = new SpeechRec();
        rec.lang = $('audio-lang-select').value || 'th-TH';
        rec.continuous = true;
        rec.interimResults = true;
        let baseText = '';
        rec.onresult = (event) => {
          let finalChunk = '';
          let interimChunk = '';
          for (let i = event.resultIndex; i < event.results.length; i++) {
            const t = event.results[i][0].transcript;
            if (event.results[i].isFinal) finalChunk += `${t} `;
            else interimChunk += t;
          }
          if (finalChunk) baseText += finalChunk;
          $('sum-audio-transcript').value = `[ร่างสด — จะถูกแทนที่ด้วยผล Whisper]\n${(baseText + interimChunk).trim()}`;
        };
        rec.onend = () => { if (state.isRecording && state.recognition === rec) { try { rec.start(); } catch (_) { /* ignore */ } } };
        rec.onerror = () => { /* live draft is best-effort only */ };
        state.recognition = rec;
        rec.start();
      } catch (_) {
        state.recognition = null;
      }
    }
  }

  function toggleVoiceRecordingLegacy() {
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      showIsland('เบราว์เซอร์นี้ไม่รองรับ Web Speech API (แนะนำ Chrome / Edge)', 'error', 4000);
      return;
    }

    if (state.isRecording && state.recognition) {
      state.recognition.stop();
      return;
    }

    const rec = new SpeechRec();
    rec.lang = $('audio-lang-select').value || 'th-TH';
    rec.continuous = true;
    rec.interimResults = true;

    let baseText = $('sum-audio-transcript').value.trim();
    if (baseText) baseText += ' ';

    rec.onstart = () => {
      state.isRecording = true;
      $('btn-toggle-mic').classList.add('recording');
      $('mic-btn-label').textContent = 'หยุดอัดเสียง';
      $('audio-status-line').textContent = `กำลังรับเสียงพูด (${rec.lang})...`;
      showIsland('กำลังบันทึกเสียงพูดแบบเรียลไทม์...', 'info', 2400);
    };

    rec.onresult = (event) => {
      let finalChunk = '';
      let interimChunk = '';
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const transcript = event.results[i][0].transcript;
        if (event.results[i].isFinal) {
          finalChunk += transcript + ' ';
        } else {
          interimChunk += transcript;
        }
      }
      if (finalChunk) baseText += finalChunk;
      $('sum-audio-transcript').value = (baseText + interimChunk).trim();
    };

    rec.onerror = (ev) => {
      $('audio-status-line').textContent = `ไมโครโฟนขัดข้อง: ${ev.error}`;
      showIsland(`ไมโครโฟนขัดข้อง: ${ev.error}`, 'error', 3500);
    };

    rec.onend = () => {
      state.isRecording = false;
      $('btn-toggle-mic').classList.remove('recording');
      $('mic-btn-label').textContent = 'เริ่มอัดเสียงสด';
      $('audio-status-line').textContent = 'หยุดอัดเสียงแล้ว — ตรวจสอบข้อความด้านล่างแล้วกดสรุปได้เลย';
    };

    state.recognition = rec;
    try {
      rec.start();
    } catch (_) {
      showIsland('ไม่สามารถเปิดไมโครโฟนได้', 'error', 3000);
    }
  }

  async function runSummarize() {
    const btn = $('btn-run-summarize');
    const source = state.sumSource;
    const mode = state.sumMode;
    const title = ($('sum-doc-title').value || '').trim();
    const folderId = $('sum-folder-select').value || '';
    const customPrompt = ($('sum-custom-prompt').value || '').trim();
    const detailLevel = $('sum-detail-level').value || 'deep';
    const tone = $('sum-tone').value || 'human_natural';
    const templateId = $('sum-template-select').value || '';
    const templateIdPayload = templateId === 'ppg_context' ? 'ppg_context' : (templateId ? Number(templateId) : undefined);
    const webEnrich = Boolean($('sum-web-enrich')?.checked);

    if (mode === 'custom' && !customPrompt) {
      showIsland('กรุณากรอกคำสั่งกำหนดเอง (Custom Prompt)', 'error');
      $('sum-custom-prompt').focus();
      return;
    }

    const requestOpts = { method: 'POST' };
    let loadingLabel = 'กำลังสรุปเนื้อหาด้วย AI...';

    if (source === 'file') {
      if (!state.selectedFile && !state.reusedFileUpload) {
        showIsland('กรุณาเลือกไฟล์ PDF, DOCX, TXT หรือ MD หรือเลือกไฟล์ที่เคยอัปโหลดไว้ก่อน', 'error');
        return;
      }
      if (state.reusedFileUpload && !state.selectedFile) {
        requestOpts.body = {
          source_type: 'file',
          upload_id: state.reusedFileUpload.id,
          mode,
          detail_level: detailLevel,
          tone,
          template_id: templateIdPayload,
          web_enrich: webEnrich,
          title: title || undefined,
          folder_id: folderId ? Number(folderId) : undefined,
          custom_prompt: customPrompt || undefined,
        };
      } else {
        const fd = new FormData();
        fd.append('source_type', 'file');
        fd.append('mode', mode);
        fd.append('detail_level', detailLevel);
        fd.append('tone', tone);
        fd.append('file', state.selectedFile);
        if (templateId) fd.append('template_id', templateId);
        fd.append('web_enrich', webEnrich ? '1' : '0');
        if (title) fd.append('title', title);
        if (folderId) fd.append('folder_id', folderId);
        if (customPrompt) fd.append('custom_prompt', customPrompt);
        requestOpts.body = fd;
      }
    } else if (source === 'text') {
      const text = ($('sum-text-input').value || '').trim();
      if (!text) {
        showIsland('กรุณาวางข้อความที่ต้องการสรุป', 'error');
        $('sum-text-input').focus();
        return;
      }
      requestOpts.body = {
        source_type: 'text',
        mode,
        detail_level: detailLevel,
        tone,
        template_id: templateId ? Number(templateId) : undefined,
        text,
        title: title || undefined,
        folder_id: folderId ? Number(folderId) : undefined,
        custom_prompt: customPrompt || undefined,
      };
    } else if (source === 'url') {
      const urlVal = ($('sum-url-input').value || '').trim();
      if (!urlVal || !/^https?:\/\//i.test(urlVal)) {
        showIsland('กรุณากรอกลิงก์ URL ที่ขึ้นต้นด้วย http:// หรือ https://', 'error');
        $('sum-url-input').focus();
        return;
      }
      requestOpts.body = {
        source_type: 'url',
        mode,
        detail_level: detailLevel,
        tone,
        template_id: templateId ? Number(templateId) : undefined,
        url: urlVal,
        title: title || undefined,
        folder_id: folderId ? Number(folderId) : undefined,
        custom_prompt: customPrompt || undefined,
      };
    } else if (source === 'audio') {
      if (state.isRecording) {
        stopVoiceRecording();
        showIsland('กำลังหยุดอัดเสียงและถอดเสียงด้วย Whisper — กดสรุปอีกครั้งเมื่อถอดเสียงเสร็จ', 'info', 4500);
        return;
      }
      // Drop the live Web-Speech draft marker line if the Whisper result has not replaced it yet
      const transcript = ($('sum-audio-transcript').value || '').replace(/^\[ร่างสด[^\]]*\]\s*/, '').trim();
      if (state.reusedAudioUpload && !state.selectedAudioFile && !transcript) {
        loadingLabel = 'กำลังส่งไฟล์เสียงเดิมไปถอดเสียงและสรุปด้วย AI...';
        const lang = $('audio-transcribe-lang').value || 'th';
        requestOpts.body = {
          source_type: 'audio',
          upload_id: state.reusedAudioUpload.id,
          language: lang,
          mode,
          detail_level: detailLevel,
          tone,
          template_id: templateIdPayload,
          web_enrich: webEnrich,
          title: title || undefined,
          folder_id: folderId ? Number(folderId) : undefined,
          custom_prompt: customPrompt || undefined,
        };
      } else if (state.selectedAudioFile && !transcript) {
        loadingLabel = 'กำลังถอดเสียงไฟล์และสรุปด้วย AI...';
        const fd = new FormData();
        fd.append('source_type', 'audio');
        fd.append('mode', mode);
        fd.append('detail_level', detailLevel);
        fd.append('tone', tone);
        fd.append('file', state.selectedAudioFile);
        const lang = $('audio-transcribe-lang').value || 'th';
        if (lang) fd.append('language', lang);
        if (templateId) fd.append('template_id', templateId);
        fd.append('web_enrich', webEnrich ? '1' : '0');
        if (title) fd.append('title', title);
        if (folderId) fd.append('folder_id', folderId);
        if (customPrompt) fd.append('custom_prompt', customPrompt);
        requestOpts.body = fd;
      } else if (transcript) {
        requestOpts.body = {
          source_type: 'audio',
          mode,
          detail_level: detailLevel,
          tone,
          template_id: templateIdPayload,
          web_enrich: webEnrich,
          text: transcript,
          transcript,
          title: title || undefined,
          folder_id: folderId ? Number(folderId) : undefined,
          custom_prompt: customPrompt || undefined,
        };
      } else {
        showIsland('กรุณาอัปโหลดไฟล์เสียงหรืออัดเสียงพูดก่อนสรุป', 'error');
        return;
      }
    }

    btn.disabled = true;
    showIsland(loadingLabel, 'loading');

    try {
      let res;
      if (requestOpts.body instanceof FormData) {
        const upFile = state.selectedAudioFile || state.selectedFile;
        const jobLabel = title || (upFile ? `สรุป: ${upFile.name}` : 'สรุปเนื้อหาด้วย AI');
        res = await uploadWithProgress('/api/jobs/summarize', requestOpts.body, (pct, loaded, total) => {
          if (pct < 100) {
            showIsland(`กำลังอัปโหลดไฟล์ ${pct}% (${formatBytes(loaded)} / ${formatBytes(total)})...`, 'loading');
            showUploadProgressOnBgCard(jobLabel, pct, loaded, total);
          } else {
            showIsland('อัปโหลดครบแล้ว กำลังเริ่มงานประมวลผลเบื้องหลัง...', 'loading');
          }
        });
      } else {
        res = await api('/api/jobs/summarize', requestOpts);
      }
      if (res?.job?.id) {
        startTrackingBgJob(res.job);
        showIsland('เริ่มประมวลผลเบื้องหลังแล้ว — ดูความคืบหน้าทีละขั้นตอนด้านบน', 'info', 3000);
      }
    } catch (err) {
      showIsland(`เริ่มงานสรุปไม่สำเร็จ: ${err.message}`, 'error', 4800);
    } finally {
      btn.disabled = false;
    }
  }

  /* ==================== PAGE 2: WORD ONLINE A4 EDITOR ==================== */
  function updateEditorStats() {
    const editor = $('a4-editor');
    const text = (editor.innerText || editor.textContent || '').trim();
    const words = countWords(text);
    const chars = text.length;
    const mins = Math.max(1, Math.ceil(words / 220));

    const pageEl = $('editor-page-count');
    if (pageEl && !state.pageView) {
      const paper = $('a4-paper');
      const isLandscape = paper && paper.classList.contains('landscape');
      // 1 A4 portrait page at 96dpi ≈ 1122px; landscape ≈ 794px
      const pagePx = isLandscape ? 794 : 1122;
      const explicitBreaks = editor.querySelectorAll('.a4-page-break').length;
      const heightPages = paper ? Math.max(1, Math.ceil(paper.scrollHeight / pagePx)) : 1;
      const pages = Math.max(heightPages, explicitBreaks + 1);
      pageEl.textContent = `~${pages} หน้า A4`;
    }

    $('editor-word-count').textContent = `${words.toLocaleString()} คำ`;
    $('editor-char-count').textContent = `${chars.toLocaleString()} ตัวอักษร`;
    $('editor-read-time').textContent = `อ่าน ~${mins} นาที`;
  }

  function setAutoSaveBadge(status, text) {
    const badge = $('autosave-badge');
    const label = $('autosave-text');
    const focusLabel = $('focus-autosave-text');
    if (badge) badge.className = `autosave-badge ${status}`;
    if (label) label.textContent = text;
    if (focusLabel) focusLabel.textContent = text;
  }

  function markDocDirty() {
    state.isDirty = true;
    setAutoSaveBadge('dirty', 'ยังไม่บันทึก');
    updateEditorStats();
    schedulePageRender();
  }

  function applyOrientation(orientation) {
    const orient = orientation === 'landscape' ? 'landscape' : 'portrait';
    state.currentDoc.page_orientation = orient;
    const paper = $('a4-paper');
    paper.classList.toggle('landscape', orient === 'landscape');
    paper.classList.toggle('portrait', orient === 'portrait');

    const btn = $('btn-toggle-orientation');
    if (btn) btn.textContent = orient === 'landscape' ? 'แนวนอน A4' : 'แนวตั้ง A4';
    const badge = $('editor-orientation-badge');
    if (badge) {
      badge.textContent = orient === 'landscape' ? 'A4 แนวนอน (297×210 mm)' : 'A4 แนวตั้ง (210×297 mm)';
    }

    let styleEl = $('dynamic-print-page-style');
    if (!styleEl) {
      styleEl = document.createElement('style');
      styleEl.id = 'dynamic-print-page-style';
      document.head.appendChild(styleEl);
    }
    styleEl.textContent = `@page { size: A4 ${orient}; margin: 15mm; }`;
    if (state.pageView) schedulePageRender();
  }

  /* ==================== WORD-LIKE A4 PAGE VIEW (smart pagination) ==================== */
  const PAGE_BREAK_MIN_SPACE_MM = 22; // only split a block if at least ~3 lines of space remain on the page
  const ATOMIC_BLOCK_RE = /(^|\s)(corp-[\w-]+|a4-page-break)(\s|$)/;

  function mmToPx(mm) { return (mm * 96) / 25.4; }

  function isKeepWithNext(el) {
    if (!el || el.nodeType !== 1) return false;
    if (/^H[1-6]$/.test(el.tagName)) return true;
    if (el.tagName === 'P') {
      const t = (el.textContent || '').trim();
      if (!t) return false;
      if (t.length < 100 && /[:：]$/.test(t)) return true; // lead-in line ("ประเด็นสำคัญ:")
      const fe = el.firstElementChild;
      if (el.children.length === 1 && fe && fe.tagName === 'STRONG' && fe.textContent.trim() === t && t.length < 120) return true;
    }
    return false;
  }

  function flattenBlocks(container) {
    const out = [];
    const walk = (node) => {
      Array.from(node.childNodes).forEach((n) => {
        if (n.nodeType === 3) {
          if (n.textContent.trim()) {
            const p = document.createElement('p');
            p.textContent = n.textContent.trim();
            out.push(p);
          }
          return;
        }
        if (n.nodeType !== 1) return;
        if (['META', 'TITLE', 'LINK', 'HEAD', 'STYLE', 'SCRIPT', 'NOSCRIPT'].includes(n.tagName)) return;
        const cls = typeof n.className === 'string' ? n.className : '';
        const isWrapper = ['DIV', 'SECTION', 'ARTICLE', 'MAIN'].includes(n.tagName)
          && !ATOMIC_BLOCK_RE.test(cls) && !n.getAttribute('style') && n.children.length > 1;
        if (isWrapper) { walk(n); return; }
        out.push(n);
      });
    };
    walk(container);
    return out;
  }

  function createSheet(host, orient) {
    const sheet = document.createElement('div');
    sheet.className = `a4-sheet ${orient}`;
    const body = document.createElement('div');
    body.className = 'a4-sheet-body a4-editor';
    body.contentEditable = 'true';
    body.spellcheck = true;
    const foot = document.createElement('div');
    foot.className = 'a4-sheet-footer';
    sheet.append(body, foot);
    host.appendChild(sheet);
    return { sheet, body, foot };
  }

  const overflows = (body, limit) => body.scrollHeight > limit + 1;

  function splitRows(table, body, limit, force = false) {
    const rows = Array.from(table.tBodies[0]?.rows || []);
    if (rows.length < 2) return null;
    const thead = table.tHead;
    const part = table.cloneNode(false);
    if (thead) part.appendChild(thead.cloneNode(true));
    const tb = document.createElement('tbody');
    part.appendChild(tb);
    body.appendChild(part);
    let moved = 0;
    for (const r of rows) {
      tb.appendChild(r.cloneNode(true));
      if (overflows(body, limit)) { tb.removeChild(tb.lastChild); break; }
      moved++;
    }
    if (moved < 1 || (!force && moved < 2 && rows.length >= 3)) { body.removeChild(part); return null; }
    if (moved === rows.length) return { rest: null };
    const rest = table.cloneNode(false);
    if (thead) rest.appendChild(thead.cloneNode(true)); // repeat header row on the next page (like Word)
    const tb2 = document.createElement('tbody');
    rows.slice(moved).forEach((r) => tb2.appendChild(r.cloneNode(true)));
    rest.appendChild(tb2);
    return { rest };
  }

  function splitListItems(list, body, limit, force = false) {
    const items = Array.from(list.children).filter((c) => c.tagName === 'LI');
    if (items.length === 0) return null;
    const part = list.cloneNode(false);
    body.appendChild(part);
    let moved = 0;
    for (const li of items) {
      part.appendChild(li.cloneNode(true));
      if (overflows(body, limit)) { part.removeChild(part.lastChild); break; }
      moved++;
    }
    // If no full <li> fits (e.g. a single giant <li> with nested list or long prose), try splitting that first <li>
    if (moved === 0 && force && items.length >= 1) {
      const firstLi = items[0];
      const nestedList = Array.from(firstLi.children).find((c) => c.tagName === 'UL' || c.tagName === 'OL');
      if (nestedList) {
        const liHead = firstLi.cloneNode(true);
        const nlInHead = Array.from(liHead.children).find((c) => c.tagName === nestedList.tagName);
        if (nlInHead) nlInHead.remove();
        part.appendChild(liHead);
        if (!overflows(body, limit)) {
          const spNested = splitListItems(nestedList, liHead, limit, true);
          const rest = list.cloneNode(false);
          if (spNested && spNested.rest) {
            const contLi = document.createElement('li');
            contLi.className = 'a4-cont-li';
            contLi.appendChild(spNested.rest);
            rest.appendChild(contLi);
          } else {
            const contLi = document.createElement('li');
            contLi.className = 'a4-cont-li';
            contLi.appendChild(nestedList.cloneNode(true));
            rest.appendChild(contLi);
          }
          items.slice(1).forEach((li) => rest.appendChild(li.cloneNode(true)));
          return { rest: rest.children.length ? rest : null };
        }
        part.removeChild(liHead);
      }
      body.removeChild(part);
      return null;
    }
    if (moved < 1) { body.removeChild(part); return null; }
    // Keep at least 1 item on the next page only if it's a tiny orphan on a non-forced split
    if (!force && moved >= 2 && items.length - moved === 1 && items[items.length - 1].textContent.trim().length < 60) {
      part.removeChild(part.lastChild);
      moved--;
    }
    if (moved === items.length) return { rest: null };
    const rest = list.cloneNode(false);
    if (list.tagName === 'OL') rest.setAttribute('start', String((parseInt(list.getAttribute('start') || '1', 10) || 1) + moved));
    items.slice(moved).forEach((li) => rest.appendChild(li.cloneNode(true)));
    return { rest };
  }

  function sliceTextRange(src, start, end) {
    const clone = src.cloneNode(true);
    const walker = document.createTreeWalker(clone, NodeFilter.SHOW_TEXT);
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    let pos = 0;
    nodes.forEach((tn) => {
      const len = tn.data.length;
      const a = Math.max(start, pos);
      const b = Math.min(end, pos + len);
      if (b <= a) tn.parentNode.removeChild(tn);
      else tn.data = tn.data.slice(a - pos, b - pos);
      pos += len;
    });
    clone.querySelectorAll('strong,b,em,i,u,mark,span,a,code').forEach((el) => {
      if (!el.textContent) el.remove();
    });
    return clone;
  }

  function splitParagraph(p, body, limit) {
    const full = p.textContent || '';
    if (full.length < 120) return null;
    // candidate break points: word boundaries (Intl.Segmenter handles Thai text without spaces), else whitespace
    const breaks = [];
    if (window.Intl && Intl.Segmenter) {
      try {
        const seg = new Intl.Segmenter('th', { granularity: 'word' });
        for (const s of seg.segment(full)) if (s.index > 0) breaks.push(s.index);
      } catch (_) { /* fall back below */ }
    }
    if (breaks.length < 4) {
      breaks.length = 0;
      for (let i = 1; i < full.length; i++) if (/\s/.test(full[i])) breaks.push(i);
    }
    if (breaks.length < 4) return null;
    let lo = 0;
    let hi = breaks.length - 1;
    let best = -1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      const part = sliceTextRange(p, 0, breaks[mid]);
      body.appendChild(part);
      const ok = !overflows(body, limit);
      body.removeChild(part);
      if (ok) { best = mid; lo = mid + 1; } else { hi = mid - 1; }
    }
    if (best < 0) return null;
    const cut = breaks[best];
    const lineH = parseFloat(getComputedStyle(body).lineHeight) || 20;
    const head = sliceTextRange(p, 0, cut);
    const tail = sliceTextRange(p, cut, full.length);
    body.appendChild(head);
    // widow/orphan control: need >= 2 lines on this page and a meaningful remainder
    if (head.offsetHeight < lineH * 1.9 || (full.length - cut) < 40) { body.removeChild(head); return null; }
    tail.classList.add('a4-cont');
    if (tail.firstChild && tail.firstChild.nodeType === 3) tail.firstChild.data = tail.firstChild.data.replace(/^\s+/, '');
    return { rest: tail };
  }

  function trySplit(el, body, limit, force = false) {
    state.splitSeq = (state.splitSeq || 0) + 1;
    const sid = el.dataset?.split || `s${state.splitSeq}`;
    let sp = null;
    if (el.tagName === 'TABLE') sp = splitRows(el, body, limit, force);
    else if (el.tagName === 'UL' || el.tagName === 'OL') sp = splitListItems(el, body, limit, force);
    else if (el.tagName === 'P' || el.tagName === 'BLOCKQUOTE') sp = splitParagraph(el, body, limit);
    if (sp && sp.rest) {
      // Tag both fragments so edits made in page view can be merged back into one block
      const part = body.lastElementChild;
      if (part) part.dataset.split = sid;
      sp.rest.dataset.split = sid;
    }
    return sp;
  }

  function mergeFragment(a, b) {
    if (a.tagName === 'TABLE') {
      const tbA = a.tBodies[0] || a.appendChild(document.createElement('tbody'));
      Array.from(b.tBodies[0]?.rows || []).forEach((r) => tbA.appendChild(r));
      return;
    }
    if (a.tagName === 'UL' || a.tagName === 'OL') {
      Array.from(b.children).forEach((li, idx) => {
        if (idx === 0 && li.classList.contains('a4-cont-li')) {
          const lastLi = a.lastElementChild;
          const nested = li.firstElementChild;
          const target = lastLi && nested && Array.from(lastLi.children).find((c) => c.tagName === nested.tagName);
          if (target) { Array.from(nested.children).forEach((x) => target.appendChild(x)); return; }
          if (lastLi && nested) { lastLi.appendChild(nested); return; }
        }
        a.appendChild(li);
      });
      return;
    }
    a.appendChild(document.createTextNode(' '));
    while (b.firstChild) a.appendChild(b.firstChild);
  }

  function collectPagesHtml() {
    const out = document.createElement('div');
    document.querySelectorAll('#a4-pages-scaler .a4-sheet').forEach((sheet, pi) => {
      if (pi > 0 && sheet.dataset.forcedBreak === '1') {
        const br = document.createElement('div');
        br.className = 'a4-page-break';
        br.setAttribute('contenteditable', 'false');
        br.innerHTML = '<span>ขึ้นหน้า A4 ใหม่</span>';
        out.appendChild(br);
      }
      const body = sheet.querySelector('.a4-sheet-body');
      Array.from(body?.childNodes || []).forEach((n) => {
        const node = n.cloneNode(true);
        const sid = node.nodeType === 1 ? node.dataset?.split : null;
        const last = out.lastElementChild;
        if (sid && last && last.dataset?.split === sid && last.tagName === node.tagName) {
          mergeFragment(last, node);
          return;
        }
        out.appendChild(node);
      });
    });
    out.querySelectorAll('[data-split]').forEach((e) => e.removeAttribute('data-split'));
    out.querySelectorAll('.a4-cont, .a4-cont-li').forEach((e) => {
      e.classList.remove('a4-cont', 'a4-cont-li');
      if (!e.className) e.removeAttribute('class');
    });
    return out.innerHTML;
  }

  function syncPagesToEditor() {
    if (!state.pageView) return;
    const scaler = $('a4-pages-scaler');
    if (!scaler || !scaler.querySelector('.a4-sheet-body')) return;
    const html = collectPagesHtml();
    const editor = $('a4-editor');
    if (!editor || editor.innerHTML === html) return;
    editor.innerHTML = html;
    state.suppressPageRender = true;
    try { markDocDirty(); } finally { state.suppressPageRender = false; }
  }

  function getActiveEditableRoot() {
    if (state.pageView) {
      const sel = window.getSelection();
      const node = sel && sel.rangeCount ? sel.anchorNode : null;
      const el = node ? (node.nodeType === 1 ? node : node.parentElement) : null;
      const body = el?.closest?.('.a4-sheet-body');
      if (body) return body;
      return $('a4-pages-scaler')?.querySelector('.a4-sheet-body') || $('a4-editor');
    }
    return $('a4-editor');
  }

  function focusActiveEditable() {
    const root = getActiveEditableRoot();
    if (!root) return;
    const sel = window.getSelection();
    if (sel && sel.rangeCount && root.contains(sel.anchorNode)) return; // caret already inside
    root.focus();
    if (state.pageView && sel) {
      const r = document.createRange();
      r.selectNodeContents(root);
      r.collapse(false);
      sel.removeAllRanges();
      sel.addRange(r);
    }
  }

  function paginateHtml(html, host, orient) {
    host.innerHTML = '';
    const src = document.createElement('div');
    src.innerHTML = html || '<p><br></p>';
    if (window.SarupA4Pager?.polishDocumentDom) window.SarupA4Pager.polishDocumentDom(src);
    const queue = flattenBlocks(src);
    const pages = [createSheet(host, orient)];
    let page = pages[0];
    const limit = page.body.clientHeight;
    if (!limit) return 0;
    const minSpace = mmToPx(PAGE_BREAK_MIN_SPACE_MM);
    const newPage = () => { page = createSheet(host, orient); pages.push(page); };
    let guard = 0;

    while (queue.length && guard++ < 5000) {
      const node = queue.shift();
      if (node.classList?.contains('a4-page-break')) {
        if (page.body.childNodes.length) newPage();
        if (pages.length > 1) page.sheet.dataset.forcedBreak = '1';
        continue;
      }
      // Never start a fresh page with a stray horizontal divider
      if (node.tagName === 'HR' && !page.body.childNodes.length) continue;
      const el = node.cloneNode(true);
      page.body.appendChild(el);
      if (!overflows(page.body, limit)) continue;
      page.body.removeChild(el);

      // 1) Split long tables / lists / paragraphs across the page boundary when enough space remains
      if (page.body.childNodes.length && (limit - page.body.scrollHeight) > minSpace) {
        const sp = trySplit(el, page.body, limit, false);
        if (sp) { if (sp.rest) { newPage(); queue.unshift(sp.rest); } continue; }
      }

      // 2) Keep headings / lead-in lines together with the block that follows them
      const carry = [];
      while (page.body.children.length > 1 && isKeepWithNext(page.body.lastElementChild)) {
        carry.unshift(page.body.lastElementChild);
        page.body.removeChild(page.body.lastElementChild);
      }
      if (page.body.childNodes.length) newPage();
      carry.forEach((c) => page.body.appendChild(c));
      page.body.appendChild(el);

      // 3) Block taller than a full page: force-split on the fresh page, otherwise let the sheet grow
      if (overflows(page.body, limit)) {
        page.body.removeChild(el);
        const sp2 = trySplit(el, page.body, limit, true);
        if (sp2) { if (sp2.rest) { newPage(); queue.unshift(sp2.rest); } continue; }
        page.body.appendChild(el);
        page.sheet.classList.add('overflow');
      }
    }

    // Clean up any trailing <hr> dividers sitting alone at the bottom of a page
    pages.forEach((p) => {
      while (p.body.lastElementChild && p.body.lastElementChild.tagName === 'HR') {
        p.body.lastElementChild.remove();
      }
    });

    const total = pages.length;
    pages.forEach((p, i) => { p.foot.textContent = `หน้า ${i + 1} / ${total}`; });
    return total;
  }

  function fitPagesToStage() {
    const wrap = $('a4-pages');
    const scaler = $('a4-pages-scaler');
    if (!wrap || !scaler || wrap.classList.contains('hidden')) return;
    if (window.SarupA4Pager?.fitPagesToStage) {
      window.SarupA4Pager.fitPagesToStage(wrap, scaler, $('a4-stage'));
      return;
    }
    scaler.style.transform = '';
    wrap.style.height = '';
    wrap.style.width = '';
    const sheetW = scaler.firstElementChild?.offsetWidth || 0;
    if (!sheetW) return;
    const stageW = $('a4-stage')?.clientWidth || window.innerWidth;
    const avail = Math.max(240, stageW - (stageW <= 480 ? 12 : 24));
    const s = Math.min(1, avail / sheetW);
    if (s < 1) {
      scaler.style.transform = `scale(${s})`;
      wrap.style.width = `${Math.floor(sheetW * s)}px`;
      wrap.style.height = `${Math.ceil(scaler.offsetHeight * s)}px`;
    }
  }

  function renderPageView(attempt = 0) {
    const scaler = $('a4-pages-scaler');
    if (!scaler || !state.pageView) return 0;
    const orient = state.currentDoc?.page_orientation === 'landscape' ? 'landscape' : 'portrait';
    scaler.style.transform = '';
    const n = paginateHtml($('a4-editor').innerHTML, scaler, orient);
    if (!n) {
      if (attempt < 20) setTimeout(() => renderPageView(attempt + 1), 150); // editor page not visible yet
      return 0;
    }
    fitPagesToStage();
    const pc = $('editor-page-count');
    if (pc) pc.textContent = `${n} หน้า A4`;
    return n;
  }

  let pageRenderTimer = null;
  function schedulePageRender() {
    if (!state.pageView || state.suppressPageRender) return;
    // While the user is typing inside a sheet, only sync the model; re-flow happens on blur
    if ($('a4-pages')?.contains(document.activeElement)) {
      clearTimeout(state.pageSyncTimer);
      state.pageSyncTimer = setTimeout(syncPagesToEditor, 300);
      return;
    }
    clearTimeout(pageRenderTimer);
    pageRenderTimer = setTimeout(() => renderPageView(), 250);
  }

  function setPageView(on) {
    if (state.pageView && !on) syncPagesToEditor();
    state.pageView = Boolean(on);
    try { localStorage.setItem('sarup_page_view', state.pageView ? '1' : '0'); } catch (_) { /* ignore */ }
    $('a4-paper')?.classList.toggle('hidden', state.pageView);
    $('a4-pages')?.classList.toggle('hidden', !state.pageView);
    const btn = $('btn-page-view');
    if (btn) {
      btn.textContent = state.pageView ? 'โหมดต่อเนื่อง' : 'มุมมองหน้า A4';
      btn.classList.toggle('active', state.pageView);
      btn.title = state.pageView ? 'สลับเป็นหน้าแก้ไขแบบต่อเนื่อง (ไม่แบ่งหน้า)' : 'แก้ไขบนหน้ากระดาษ A4 แบบ Word';
    }
    if (state.pageView) renderPageView();
    else updateEditorStats();
  }

  function loadDocIntoEditor(doc) {
    state.currentDoc = {
      id: doc.id ?? null,
      title: doc.title || 'เอกสารไม่มีชื่อ',
      folder_id: doc.folder_id ?? null,
      content_html: doc.content_html || '',
      page_orientation: doc.page_orientation || 'portrait',
      is_shared: Boolean(doc.is_shared),
      share_token: doc.share_token || null,
      source_text: doc.source_text || doc.transcript_text || '',
      transcript_text: doc.transcript_text || doc.source_text || '',
    };
    state.lastVerification = null;
    $('verify-results-wrap').classList.add('hidden');
    $('verify-empty-state').classList.remove('hidden');

    $('editor-doc-title').value = state.currentDoc.title;
    $('editor-folder-select').value = state.currentDoc.folder_id ? String(state.currentDoc.folder_id) : '';
    $('a4-editor').innerHTML = state.currentDoc.content_html || '<p><br></p>';
    protectCorporateLetterhead();
    $('editor-doc-id-badge').textContent = state.currentDoc.id ? `DOC #${state.currentDoc.id}` : 'ร่างใหม่';
    applyOrientation(state.currentDoc.page_orientation);
    state.isDirty = false;
    setAutoSaveBadge('saved', 'บันทึกแล้ว');
    updateEditorStats();
    hideAiPreview();
    renderSourceDrawer();
    if (state.pageView) renderPageView();
  }

  function createBlankEditorDoc() {
    loadDocIntoEditor({
      id: null,
      title: 'เอกสารใหม่',
      folder_id: state.activeFolderId ? Number(state.activeFolderId) : null,
      content_html: '<h1>เอกสารใหม่</h1><p>เริ่มพิมพ์เนื้อหาของคุณที่นี่...</p>',
      page_orientation: 'portrait',
      is_shared: false,
      share_token: null,
      source_text: '',
    });
    state.isDirty = true;
    setAutoSaveBadge('dirty', 'ร่างใหม่');
    navigateTo('editor');
    $('a4-editor').focus();
  }

  async function openDocumentById(docId) {
    showIsland('กำลังเปิดเอกสาร...', 'loading');
    try {
      const res = await api(`/api/documents/${docId}`);
      const doc = res?.document || res;
      if (doc && res?.source_text && !doc.source_text) doc.source_text = res.source_text;
      if (doc && res?.transcript_text && !doc.transcript_text) doc.transcript_text = res.transcript_text;
      loadDocIntoEditor(doc);
      navigateTo('editor');
      hideIsland();
    } catch (err) {
      showIsland(`เปิดเอกสารไม่สำเร็จ: ${err.message}`, 'error');
    }
  }

  async function saveCurrentDocument(createVersion = false, silent = false) {
    if (state.isSaving || !state.user) return null;
    if (state.pageView) syncPagesToEditor();
    const title = ($('editor-doc-title').value || '').trim() || 'เอกสารไม่มีชื่อ';
    const contentHtml = $('a4-editor').innerHTML;
    const contentText = stripHtml(contentHtml);
    const folderVal = $('editor-folder-select').value;
    const folderId = folderVal ? Number(folderVal) : null;

    state.isSaving = true;
    setAutoSaveBadge('saving', 'กำลังบันทึก...');

    try {
      let res;
      if (state.currentDoc.id) {
        res = await api(`/api/documents/${state.currentDoc.id}`, {
          method: 'PUT',
          body: {
            title,
            folder_id: folderId,
            clear_folder: folderId === null,
            content_html: contentHtml,
            page_orientation: state.currentDoc.page_orientation,
            create_version: Boolean(createVersion),
          },
        });
      } else {
        res = await api('/api/documents', {
          method: 'POST',
          body: {
            title,
            folder_id: folderId,
            content_html: contentHtml,
            content_text: contentText,
            source_type: 'manual',
            page_orientation: state.currentDoc.page_orientation,
          },
        });
      }

      const saved = res?.document || res;
      if (saved && saved.id) {
        state.currentDoc.id = saved.id;
        state.currentDoc.title = saved.title || title;
        state.currentDoc.folder_id = saved.folder_id ?? folderId;
        state.currentDoc.is_shared = Boolean(saved.is_shared);
        state.currentDoc.share_token = saved.share_token || state.currentDoc.share_token;
        $('editor-doc-id-badge').textContent = `DOC #${saved.id}`;
      }
      state.isDirty = false;
      setAutoSaveBadge('saved', 'บันทึกแล้ว');
      if (!silent) {
        showIsland(createVersion ? 'บันทึกเอกสารและสร้างเวอร์ชันแล้ว' : 'บันทึกอัตโนมัติแล้ว', 'success', 2200);
      } else {
        showIsland('บันทึกอัตโนมัติแล้ว', 'success', 1600);
      }
      loadDocuments(true);
      return state.currentDoc;
    } catch (err) {
      setAutoSaveBadge('dirty', 'บันทึกไม่สำเร็จ');
      if (!silent) showIsland(`บันทึกไม่สำเร็จ: ${err.message}`, 'error');
      return null;
    } finally {
      state.isSaving = false;
    }
  }

  function startAutoSave() {
    stopAutoSave();
    state.autoSaveTimer = setInterval(() => {
      if (state.isDirty && state.currentPage === 'editor' && state.user && !state.isSaving) {
        saveCurrentDocument(false, true);
      }
    }, 5000);
  }

  function stopAutoSave() {
    if (state.autoSaveTimer) {
      clearInterval(state.autoSaveTimer);
      state.autoSaveTimer = null;
    }
  }

  /* ==================== FACT & QUALITY VERIFICATION + SOURCE DRAWER (v2) ==================== */
  function renderSourceDrawer() {
    const src = (state.currentDoc.transcript_text || state.currentDoc.source_text || '').trim();
    const contentEl = $('source-drawer-content');
    const metaEl = $('source-drawer-meta');
    if (!contentEl) return;
    if (!src) {
      contentEl.textContent = 'ยังไม่มีข้อความต้นฉบับหรือไฟล์ถอดเสียงที่ผูกกับเอกสารนี้';
      if (metaEl) metaEl.textContent = 'ไม่มีต้นฉบับ';
      return;
    }
    contentEl.textContent = src;
    if (metaEl) {
      metaEl.textContent = `${countWords(src).toLocaleString()} คำ · ${src.length.toLocaleString()} ตัวอักษร`;
    }
  }

  function setScoreBar(barId, labelId, value) {
    const num = Math.max(0, Math.min(100, Math.round(Number(value) || 0)));
    const bar = $(barId);
    const lbl = $(labelId);
    if (lbl) lbl.textContent = `${num}%`;
    if (bar) {
      bar.style.width = `${num}%`;
      bar.className = `meter-fill ${num >= 80 ? 'ok' : num >= 60 ? 'warn' : 'err'}`;
    }
  }

  function renderVerifyList(sectionId, listId, items) {
    const sec = $(sectionId);
    const ul = $(listId);
    if (!sec || !ul) return;
    const arr = Array.isArray(items) ? items.filter(Boolean) : [];
    if (!arr.length) {
      sec.classList.add('hidden');
      ul.innerHTML = '';
      return;
    }
    sec.classList.remove('hidden');
    ul.innerHTML = arr.map((item) => `<li>${escapeHtml(item)}</li>`).join('');
  }

  function renderVerificationResults(data) {
    state.lastVerification = data;
    $('verify-empty-state').classList.add('hidden');
    $('verify-results-wrap').classList.remove('hidden');

    const total = Math.round(Number(data?.score ?? 0));
    $('v-score-total').textContent = `${total} / 100`;
    setScoreBar('v-bar-acc', 'v-score-acc', data?.accuracy_score ?? total);
    setScoreBar('v-bar-comp', 'v-score-comp', data?.completeness_score ?? total);
    setScoreBar('v-bar-nat', 'v-score-nat', data?.naturalness_score ?? total);

    renderVerifyList('v-section-warnings', 'v-list-warnings', data?.warnings);
    renderVerifyList('v-section-missing', 'v-list-missing', data?.missing_points);
    renderVerifyList('v-section-suggestions', 'v-list-suggestions', data?.suggestions);
    renderVerifyList('v-section-verified', 'v-list-verified', data?.verified_points);
  }

  async function verifyCurrentDocument() {
    if (!state.currentDoc.id || state.isDirty) {
      await saveCurrentDocument(false, true);
    }
    if (!state.currentDoc.id) {
      showIsland('กรุณาบันทึกเอกสารก่อนตรวจสอบความถูกต้อง', 'error');
      return;
    }
    openVerifyDrawer('verify');
    showIsland('กำลังตรวจสอบความถูกต้องเทียบต้นฉบับ...', 'loading');
    const btn1 = $('btn-run-verify-inside');
    const btn2 = $('btn-rerun-verify');
    if (btn1) btn1.disabled = true;
    if (btn2) btn2.disabled = true;

    try {
      const body = {};
      const src = (state.currentDoc.transcript_text || state.currentDoc.source_text || '').trim();
      if (src) body.source_text = src;
      const res = await api(`/api/documents/${state.currentDoc.id}/verify`, {
        method: 'POST',
        body,
      });
      renderVerificationResults(res);
      showIsland(`ตรวจสอบเสร็จสิ้น — คะแนนรวม ${Math.round(res?.score ?? 0)}/100`, 'success', 3200);
    } catch (err) {
      showIsland(`ตรวจสอบไม่สำเร็จ: ${err.message}`, 'error', 4200);
    } finally {
      if (btn1) btn1.disabled = false;
      if (btn2) btn2.disabled = false;
    }
  }

  async function autoRefineDocument() {
    if (!state.currentDoc.id) return;
    const btn = $('btn-auto-refine');
    btn.disabled = true;
    showIsland('กำลังปรับปรุงเอกสารตามผลตรวจ (Auto-Refine)...', 'loading');

    try {
      const v = state.lastVerification || {};
      const res = await api(`/api/documents/${state.currentDoc.id}/refine`, {
        method: 'POST',
        body: {
          missing_points: v.missing_points || [],
          warnings: v.warnings || [],
          suggestions: v.suggestions || [],
          source_text: (state.currentDoc.transcript_text || state.currentDoc.source_text || '').trim() || undefined,
        },
      });
      const doc = res?.document || res;
      if (doc && doc.content_html) {
        const keepSrc = state.currentDoc.source_text;
        const keepTrans = state.currentDoc.transcript_text;
        loadDocIntoEditor({
          ...doc,
          source_text: doc.source_text || keepSrc,
          transcript_text: doc.transcript_text || keepTrans,
        });
      }
      showIsland('ปรับปรุงเอกสารและบันทึกเวอร์ชันใหม่แล้ว', 'success', 3400);
      loadDocuments(true);
    } catch (err) {
      showIsland(`ปรับปรุงเอกสารไม่สำเร็จ: ${err.message}`, 'error', 4500);
    } finally {
      btn.disabled = false;
    }
  }

  /* Rich Editor Formatting */
  function execEditorCmd(cmd, val = null) {
    focusActiveEditable();
    if (cmd === 'formatBlock' && val) {
      document.execCommand('formatBlock', false, `<${val}>`);
    } else {
      document.execCommand(cmd, false, val);
    }
    markDocDirty();
  }

  function insertTable3x3() {
    const html = `
      <table>
        <thead>
          <tr><th>หัวข้อ 1</th><th>หัวข้อ 2</th><th>หัวข้อ 3</th></tr>
        </thead>
        <tbody>
          <tr><td>ข้อมูล 1.1</td><td>ข้อมูล 1.2</td><td>ข้อมูล 1.3</td></tr>
          <tr><td>ข้อมูล 2.1</td><td>ข้อมูล 2.2</td><td>ข้อมูล 2.3</td></tr>
        </tbody>
      </table><p><br></p>
    `;
    focusActiveEditable();
    document.execCommand('insertHTML', false, html);
    markDocDirty();
  }

  function insertDivider() {
    focusActiveEditable();
    document.execCommand('insertHTML', false, '<hr /><p><br></p>');
    markDocDirty();
  }

  function insertPageBreak() {
    if (!$('a4-editor')) return;
    focusActiveEditable();
    document.execCommand(
      'insertHTML',
      false,
      '<div class="a4-page-break" contenteditable="false"><span>ขึ้นหน้า A4 ใหม่</span></div><p><br></p>'
    );
    markDocDirty();
    updateEditorStats();
  }

  function toggleHighlightSelection() {
    const editor = getActiveEditableRoot();
    if (!editor) return;
    focusActiveEditable();
    const sel = window.getSelection();
    if (!sel || sel.rangeCount === 0 || sel.isCollapsed) {
      showToast('กรุณาคลุมข้อความที่ต้องการไฮไลต์ก่อน', 'info');
      return;
    }
    const range = sel.getRangeAt(0);
    if (!editor.contains(range.commonAncestorContainer)) return;
    // Double/triple-click often overshoots into the next paragraph: clamp the range to the starting block
    const BLOCK_SEL = 'p,li,h1,h2,h3,h4,h5,h6,td,th,blockquote,.a4-sheet-body,.a4-editor';
    const startEl = range.startContainer.nodeType === 1 ? range.startContainer : range.startContainer.parentElement;
    const startBlock = startEl?.closest(BLOCK_SEL);
    if (startBlock && !startBlock.contains(range.endContainer)) {
      const tw = document.createTreeWalker(startBlock, NodeFilter.SHOW_TEXT);
      let lastText = null;
      while (tw.nextNode()) lastText = tw.currentNode;
      if (lastText) range.setEnd(lastText, lastText.data.length);
    }
    if (range.collapsed) return;
    // If already inside a <mark>, unwrap it
    const parentMark = range.commonAncestorContainer.nodeType === 1
      ? range.commonAncestorContainer.closest?.('mark')
      : range.commonAncestorContainer.parentElement?.closest?.('mark');
    if (parentMark && editor.contains(parentMark)) {
      const frag = document.createDocumentFragment();
      while (parentMark.firstChild) frag.appendChild(parentMark.firstChild);
      parentMark.replaceWith(frag);
    } else {
      const mark = document.createElement('mark');
      mark.className = 'hl';
      try {
        range.surroundContents(mark);
      } catch (_) {
        // Selection crosses inline tags inside one block: wrap the extracted fragment (never re-insert as text)
        mark.appendChild(range.extractContents());
        range.insertNode(mark);
      }
      sel.removeAllRanges();
      const nr = document.createRange();
      nr.selectNodeContents(mark);
      sel.addRange(nr);
    }
    markDocDirty();
  }

  /* In-Editor AI Assistant */
  function captureEditorSelection() {
    const sel = window.getSelection();
    const editor = $('a4-editor');
    if (!sel || sel.rangeCount === 0 || !editor) return;
    const range = sel.getRangeAt(0);
    if (editor.contains(range.commonAncestorContainer)) {
      state.savedRange = range.cloneRange();
      const selectedStr = sel.toString().trim();
      $('ai-scope-hint').textContent = selectedStr
        ? `(เลือกไว้ ${selectedStr.length} ตัวอักษร)`
        : '(คลุมข้อความที่ต้องการ หรือทำทั้งเอกสาร)';
    }
  }

  function hideAiPreview() {
    state.pendingAi = null;
    $('ai-assist-preview').classList.add('hidden');
  }

  async function runAiAssist(action, customPrompt = '') {
    const editor = $('a4-editor');
    let selectedText = '';
    let hasSelection = false;

    if (state.savedRange && !state.savedRange.collapsed) {
      selectedText = state.savedRange.toString().trim();
      hasSelection = selectedText.length > 0;
    } else {
      const sel = window.getSelection();
      if (sel && sel.rangeCount > 0 && editor.contains(sel.anchorNode) && !sel.isCollapsed) {
        selectedText = sel.toString().trim();
        state.savedRange = sel.getRangeAt(0).cloneRange();
        hasSelection = selectedText.length > 0;
      }
    }

    const sourceText = hasSelection ? selectedText : stripHtml(editor.innerHTML);
    if (!sourceText && !customPrompt) {
      showIsland('กรุณาพิมพ์เนื้อหาในเอกสารหรือคลุมข้อความก่อนใช้ AI', 'error');
      return;
    }

    showIsland('กำลังเรียบเรียงข้อความด้วย AI...', 'loading');
    try {
      const res = await api('/api/ai/assist', {
        method: 'POST',
        body: {
          action,
          text: sourceText,
          custom_prompt: customPrompt || undefined,
        },
      });
      const resultHtml = res?.result_html || `<p>${escapeHtml(res?.result_text || '')}</p>`;
      state.pendingAi = { resultHtml, hasSelection };
      $('ai-preview-body').innerHTML = resultHtml;
      $('ai-preview-latency').textContent = res?.ai_latency_ms
        ? `${Math.round(res.ai_latency_ms)} ms`
        : '';
      $('ai-assist-preview').classList.remove('hidden');
      showIsland('เรียบเรียงเสร็จแล้ว — ตรวจสอบและกดนำไปใช้', 'success', 2800);
    } catch (err) {
      showIsland(`AI ช่วยเขียนขัดข้อง: ${err.message}`, 'error', 4000);
    }
  }

  function applyAiResult(mode) {
    if (!state.pendingAi) return;
    const editor = $('a4-editor');
    const { resultHtml, hasSelection } = state.pendingAi;

    if (mode === 'replace') {
      if (hasSelection && state.savedRange) {
        const sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(state.savedRange);
        editor.focus();
        document.execCommand('insertHTML', false, resultHtml);
      } else {
        editor.innerHTML = resultHtml;
      }
    } else {
      editor.innerHTML += `<hr />${resultHtml}`;
    }
    hideAiPreview();
    markDocDirty();
    showIsland('นำผลลัพธ์จาก AI ไปใช้ในเอกสารแล้ว', 'success', 2200);
  }

  /* Versions Drawer */
  async function loadVersions() {
    if (!state.currentDoc.id) {
      await saveCurrentDocument(true, true);
    }
    if (!state.currentDoc.id) {
      showIsland('กรุณาบันทึกเอกสารก่อนดูประวัติเวอร์ชัน', 'error');
      return;
    }
    openVersionsDrawer();
    $('versions-list').innerHTML = '<div class="empty-mini">กำลังโหลดประวัติเวอร์ชัน...</div>';
    try {
      const res = await api(`/api/documents/${state.currentDoc.id}/versions`);
      const list = Array.isArray(res) ? res : res?.versions || res?.items || [];
      if (!list.length) {
        $('versions-list').innerHTML = '<div class="empty-mini">ยังไม่มีประวัติเวอร์ชัน — กดปุ่ม "บันทึก" เพื่อสร้างเวอร์ชันใหม่</div>';
        return;
      }
      $('versions-list').innerHTML = list
        .map(
          (v) => `
          <div class="version-item">
            <div class="version-item-top">
              <span class="version-num">เวอร์ชัน v${escapeHtml(v.version_number ?? v.id)}</span>
              <span class="version-time">${escapeHtml(formatDateTH(v.created_at))}</span>
            </div>
            <div class="version-title">${escapeHtml(v.title || 'ไม่มีชื่อ')}</div>
            <button type="button" class="btn-outline xs" data-restore-version="${v.id}">กู้คืนเวอร์ชันนี้</button>
          </div>`
        )
        .join('');
    } catch (err) {
      $('versions-list').innerHTML = `<div class="empty-mini">โหลดไม่สำเร็จ: ${escapeHtml(err.message)}</div>`;
    }
  }

  async function restoreVersion(versionId) {
    if (!state.currentDoc.id) return;
    showIsland('กำลังกู้คืนเวอร์ชัน...', 'loading');
    try {
      const res = await api(`/api/documents/${state.currentDoc.id}/versions/${versionId}/restore`, {
        method: 'POST',
      });
      const doc = res?.document || res;
      if (doc) loadDocIntoEditor(doc);
      closeVersionsDrawer();
      showIsland('กู้คืนเวอร์ชันสำเร็จ', 'success');
    } catch (err) {
      showIsland(`กู้คืนไม่สำเร็จ: ${err.message}`, 'error');
    }
  }

  /* Share Modal */
  async function openShareModal() {
    if (!state.currentDoc.id || state.isDirty) {
      await saveCurrentDocument(false, true);
    }
    if (!state.currentDoc.id) {
      showIsland('ไม่สามารถบันทึกเอกสารเพื่อสร้างลิงก์แชร์ได้', 'error');
      return;
    }
    updateShareModalUI(state.currentDoc.is_shared, state.currentDoc.share_token);
    openModal('share-modal');
  }

  function updateShareModalUI(isShared, token) {
    $('share-toggle-checkbox').checked = Boolean(isShared);
    const box = $('share-link-box');
    if (isShared && token) {
      const url = `${window.location.origin}/share/${token}`;
      $('share-url-input').value = url;
      $('share-open-link').href = url;
      box.classList.remove('hidden');
    } else {
      box.classList.add('hidden');
    }
  }

  async function toggleShare(enabled) {
    if (!state.currentDoc.id) return;
    showIsland(enabled ? 'กำลังเปิดลิงก์แชร์สาธารณะ...' : 'กำลังปิดการแชร์...', 'loading');
    try {
      const res = await api(`/api/documents/${state.currentDoc.id}/share`, {
        method: 'POST',
        body: { is_shared: Boolean(enabled) },
      });
      const isShared = Boolean(res?.is_shared ?? enabled);
      const token = res?.share_token || res?.document?.share_token || null;
      state.currentDoc.is_shared = isShared;
      state.currentDoc.share_token = token;
      updateShareModalUI(isShared, token);
      showIsland(isShared ? 'เปิดแชร์ลิงก์สาธารณะแล้ว' : 'ปิดการแชร์สาธารณะแล้ว', 'success');
      loadDocuments(true);
    } catch (err) {
      $('share-toggle-checkbox').checked = !enabled;
      showIsland(`ตั้งค่าแชร์ไม่สำเร็จ: ${err.message}`, 'error');
    }
  }

  /* Exports */
  function buildInlineStyledHtml() {
    // Google Docs keeps inline styles on paste, but ignores our CSS classes — inline the key looks
    if (state.pageView) syncPagesToEditor();
    const root = document.createElement('div');
    root.innerHTML = $('a4-editor').innerHTML;
    root.querySelectorAll('[contenteditable]').forEach((e) => e.removeAttribute('contenteditable'));
    root.querySelectorAll('.a4-page-break').forEach((e) => {
      const br = document.createElement('div');
      br.style.cssText = 'page-break-before:always;break-before:page;';
      e.replaceWith(br);
    });
    root.querySelectorAll('mark').forEach((m) => {
      const bg = m.classList.contains('hl-green') ? '#BBF7D0' : m.classList.contains('hl-blue') ? '#BAE6FD' : '#FEF08A';
      m.style.backgroundColor = bg;
    });
    root.querySelectorAll('.unsure').forEach((s) => {
      s.style.cssText = 'background-color:#FFEDD5;color:#9A3412;text-decoration:underline dotted;';
      s.appendChild(document.createTextNode(' (?)'));
    });
    root.querySelectorAll('table').forEach((t) => {
      t.style.cssText = 'border-collapse:collapse;width:100%;';
      t.querySelectorAll('th,td').forEach((c) => {
        c.style.border = '1px solid #94A3B8';
        c.style.padding = '5px 8px';
        c.style.verticalAlign = 'top';
      });
      t.querySelectorAll('th').forEach((c) => { c.style.backgroundColor = '#D6EEF8'; c.style.fontWeight = '700'; });
    });
    root.querySelectorAll('.corp-exec-box, .corp-review-box, .corp-web-ref').forEach((b) => {
      b.style.cssText = `border:1px solid ${b.classList.contains('corp-review-box') ? '#FDBA74' : '#A7F3D0'};background:${b.classList.contains('corp-review-box') ? '#FFF7ED' : '#F0FDF4'};padding:10px 14px;margin:10px 0;`;
    });
    root.querySelectorAll('.corp-kpi-card').forEach((k) => { k.style.cssText = 'display:inline-block;border:1px solid #CBD5E1;padding:8px 12px;margin:4px;'; });
    root.querySelectorAll('.corp-subject-banner').forEach((b) => { b.style.cssText = 'background:#D6EEF8;text-align:center;font-weight:700;padding:6px;'; });
    return root.innerHTML;
  }

  async function exportToGoogleDocs() {
    $('export-dropdown')?.classList.add('hidden');
    // Open the new Google Doc synchronously (inside the click gesture) to avoid popup blockers
    const win = window.open('https://docs.new', '_blank');
    const html = buildInlineStyledHtml();
    const title = ($('editor-doc-title').value || 'Sarup AI Document').trim();
    const fullHtml = `<html><head><meta charset="utf-8"><title>${escapeHtml(title)}</title></head><body style="font-family:Prompt,Sarabun,sans-serif;font-size:11pt;">${html}</body></html>`;
    const plain = stripHtml(html);
    try {
      if (window.ClipboardItem && navigator.clipboard?.write) {
        await navigator.clipboard.write([
          new ClipboardItem({
            'text/html': new Blob([fullHtml], { type: 'text/html' }),
            'text/plain': new Blob([plain], { type: 'text/plain' }),
          }),
        ]);
      } else {
        throw new Error('clipboard-unsupported');
      }
      showIsland('คัดลอกเอกสารพร้อมรูปแบบแล้ว — กด Ctrl+V (หรือกดค้าง > วาง) ใน Google Docs ที่เปิดขึ้น', 'success', 7000);
      if (!win) showIsland('คัดลอกแล้ว — เบราว์เซอร์บล็อกหน้าต่างใหม่ กรุณาเปิด docs.new แล้ววาง (Ctrl+V)', 'info', 7000);
    } catch (_) {
      // Fallback: download .docx — Google Docs opens Word files directly (Drive > Upload > Open with Google Docs)
      if (win) win.close();
      showIsland('คัดลอกอัตโนมัติไม่ได้ — กำลังดาวน์โหลด .docx ให้อัปโหลดเข้า Google Drive แล้วเปิดด้วย Google Docs', 'info', 7000);
      await exportDocument('docx');
    }
  }
  async function exportDocument(kind) {
    $('export-dropdown').classList.add('hidden');
    if (kind === 'pdf') {
      const prevTitle = document.title;
      document.title = ($('editor-doc-title').value || 'Sarup-AI-Document').trim();
      showIsland('กำลังเปิดหน้าพิมพ์ / บันทึกเป็น PDF (แบ่งหน้า A4 ตรงตามตัวอย่าง)...', 'info', 2200);
      // Print exactly the paginated Word-like sheets (WYSIWYG): sheets carry their own 20mm margins
      const wasPageView = state.pageView;
      if (!wasPageView) setPageView(true);
      else renderPageView();
      const orient = state.currentDoc?.page_orientation === 'landscape' ? 'landscape' : 'portrait';
      const styleEl = $('dynamic-print-page-style');
      const prevCss = styleEl ? styleEl.textContent : '';
      if (styleEl) styleEl.textContent = `@page { size: A4 ${orient}; margin: 0; }`;
      document.body.classList.add('print-sheets');
      const restore = () => {
        document.body.classList.remove('print-sheets');
        if (styleEl) styleEl.textContent = prevCss;
        document.title = prevTitle;
        if (!wasPageView) setPageView(false);
        window.removeEventListener('afterprint', restore);
      };
      window.addEventListener('afterprint', restore);
      setTimeout(() => window.print(), 200);
      return;
    }

    if (!state.currentDoc.id || state.isDirty) {
      await saveCurrentDocument(false, true);
    }
    if (!state.currentDoc.id) {
      showIsland('กรุณาบันทึกเอกสารก่อนส่งออก', 'error');
      return;
    }

    const label = kind === 'docx' ? 'DOCX' : 'Markdown';
    showIsland(`กำลังส่งออกไฟล์ ${label}...`, 'loading');
    try {
      const res = await fetch(`/api/documents/${state.currentDoc.id}/export/${kind}`, {
        credentials: 'same-origin',
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      const safeName = (state.currentDoc.title || `document-${state.currentDoc.id}`).replace(/[\\/:*?"<>|]/g, '_');
      a.href = url;
      a.download = `${safeName}.${kind}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      showIsland(`ส่งออก ${label} สำเร็จ`, 'success', 2600);
    } catch (err) {
      showIsland(`ส่งออก ${label} ไม่สำเร็จ: ${err.message}`, 'error');
    }
  }

  /* ==================== PAGE 3: DOCUMENTS & FOLDERS ==================== */
  async function loadFolders() {
    try {
      const res = await api('/api/folders');
      state.folders = Array.isArray(res) ? res : res?.folders || res?.items || [];
      renderFolderControls();
    } catch (_) {
      state.folders = [];
    }
  }

  function renderFolderControls() {
    const optionsHtml =
      '<option value="">ไม่มีโฟลเดอร์ (หน้าหลัก)</option>' +
      state.folders.map((f) => `<option value="${f.id}">${escapeHtml(f.name)}</option>`).join('');

    const sumSel = $('sum-folder-select');
    const edSel = $('editor-folder-select');
    if (sumSel) {
      const prev = sumSel.value;
      sumSel.innerHTML = optionsHtml;
      sumSel.value = prev;
    }
    if (edSel) {
      edSel.innerHTML = optionsHtml;
      edSel.value = state.currentDoc.folder_id ? String(state.currentDoc.folder_id) : '';
    }

    const pills = $('folder-pills-bar');
    if (pills) {
      pills.innerHTML =
        `<button type="button" class="folder-pill ${state.activeFolderId === '' ? 'active' : ''}" data-folder-id="">ทั้งหมด</button>` +
        state.folders
          .map(
            (f) => `
          <button type="button" class="folder-pill ${String(state.activeFolderId) === String(f.id) ? 'active' : ''}" data-folder-id="${f.id}">
            ${escapeHtml(f.name)}
            <span class="folder-del-x" data-delete-folder="${f.id}" title="ลบโฟลเดอร์">✕</span>
          </button>`
          )
          .join('');
    }
  }

  async function loadDocuments(silent = false) {
    try {
      const params = new URLSearchParams();
      if (state.activeFolderId) params.set('folder_id', state.activeFolderId);
      if (state.docsSearch) params.set('search', state.docsSearch);
      const q = params.toString() ? `?${params.toString()}` : '';
      const res = await api(`/api/documents${q}`);
      state.documents = Array.isArray(res) ? res : res?.documents || res?.items || [];
      $('nav-docs-count').textContent = String(state.documents.length);
      renderDocsGrid();
      renderRecentDocs();
    } catch (err) {
      if (!silent) {
        $('docs-grid').innerHTML = `<div class="empty-state surface-card"><div class="empty-title">โหลดเอกสารไม่สำเร็จ: ${escapeHtml(err.message)}</div></div>`;
      }
    }
  }

  function sourceLabel(src) {
    const map = {
      text: 'ข้อความ',
      file: 'ไฟล์เอกสาร',
      url: 'ลิงก์เว็บ',
      audio: 'เสียง / ถอดเสียง',
      template: 'เทมเพลต',
      manual: 'สร้างเอง',
    };
    return map[src] || src || 'เอกสาร';
  }

  function renderDocsGrid() {
    const grid = $('docs-grid');
    if (!grid) return;
    if (!state.documents.length) {
      grid.innerHTML = `
        <div class="empty-state surface-card">
          <div class="empty-title">ยังไม่มีเอกสารในมุมมองนี้</div>
          <p class="card-desc">เริ่มสรุปเนื้อหาด้วย AI หรือสร้างเอกสาร A4 ใหม่ได้เลย</p>
        </div>`;
      return;
    }

    const folderMap = new Map(state.folders.map((f) => [String(f.id), f.name]));
    grid.innerHTML = state.documents
      .map((doc) => {
        const fname = doc.folder_id ? folderMap.get(String(doc.folder_id)) : '';
        const snippet = (doc.content_text || stripHtml(doc.content_html || '')).slice(0, 140) || 'ไม่มีเนื้อหาตัวอย่าง';
        return `
          <article class="surface-card doc-card">
            <div>
              <div class="doc-card-badges">
                <span class="pill-badge">${escapeHtml(sourceLabel(doc.source_type))}</span>
                ${fname ? `<span class="pill-badge">${escapeHtml(fname)}</span>` : ''}
                ${doc.is_shared ? '<span class="pill-badge ok">แชร์สาธารณะ</span>' : ''}
              </div>
              <h4 class="doc-card-title" style="margin-top:8px;">${escapeHtml(doc.title || 'เอกสารไม่มีชื่อ')}</h4>
              <p class="doc-card-snippet" style="margin-top:6px;">${escapeHtml(snippet)}</p>
            </div>
            <div class="doc-card-footer">
              <span class="doc-card-time">${escapeHtml(formatDateTH(doc.updated_at || doc.created_at))}</span>
              <div class="doc-card-actions">
                <button type="button" class="btn-primary xs" data-open-doc="${doc.id}">เปิดแก้ไข</button>
                <button type="button" class="btn-ghost xs danger-text" data-delete-doc="${doc.id}">ลบ</button>
              </div>
            </div>
          </article>`;
      })
      .join('');
  }

  function renderRecentDocs() {
    const list = $('recent-docs-list');
    if (!list) return;
    const top5 = state.documents.slice(0, 5);
    if (!top5.length) {
      list.innerHTML = '<div class="empty-mini">ยังไม่มีเอกสารล่าสุด</div>';
      return;
    }
    list.innerHTML = top5
      .map(
        (d) => `
        <button type="button" class="recent-doc-item" data-open-doc="${d.id}">
          <span class="recent-doc-title">${escapeHtml(d.title || 'เอกสารไม่มีชื่อ')}</span>
          <span class="recent-doc-time">${escapeHtml(formatDateTH(d.updated_at || d.created_at))}</span>
        </button>`
      )
      .join('');
  }

  async function deleteDocument(docId) {
    if (!window.confirm('ต้องการลบเอกสารนี้ใช่หรือไม่?')) return;
    showIsland('กำลังลบเอกสาร...', 'loading');
    try {
      await api(`/api/documents/${docId}`, { method: 'DELETE' });
      if (String(state.currentDoc.id) === String(docId)) {
        state.currentDoc.id = null;
        $('editor-doc-id-badge').textContent = 'ร่างใหม่';
      }
      showIsland('ลบเอกสารเรียบร้อยแล้ว', 'success');
      loadDocuments();
    } catch (err) {
      showIsland(`ลบเอกสารไม่สำเร็จ: ${err.message}`, 'error');
    }
  }

  async function deleteFolder(folderId) {
    if (!window.confirm('ต้องการลบโฟลเดอร์นี้ใช่หรือไม่? (เอกสารภายในจะไม่ถูกลบ)')) return;
    try {
      await api(`/api/folders/${folderId}`, { method: 'DELETE' });
      if (String(state.activeFolderId) === String(folderId)) state.activeFolderId = '';
      showIsland('ลบโฟลเดอร์แล้ว', 'success');
      await loadFolders();
      loadDocuments();
    } catch (err) {
      showIsland(`ลบโฟลเดอร์ไม่สำเร็จ: ${err.message}`, 'error');
    }
  }

  /* ==================== PAGE 4: TEMPLATES LIBRARY ==================== */
  async function loadTemplates() {
    try {
      const res = await api('/api/templates');
      state.templates = Array.isArray(res) ? res : res?.templates || res?.items || [];
      renderTemplateCategories();
      renderTemplatesGrid();
      renderSummarizerTemplateDropdown();
    } catch (err) {
      $('templates-grid').innerHTML = `<div class="empty-state surface-card"><div class="empty-title">โหลดเทมเพลตไม่สำเร็จ: ${escapeHtml(err.message)}</div></div>`;
    }
  }

  function renderSummarizerTemplateDropdown() {
    const sel = $('sum-template-select');
    if (!sel) return;
    const prev = sel.value;

    sel.innerHTML =
      '<option value="ppg_context">รายงานบันทึกการประชุมละเอียด (หัวกระดาษ PPG + สรุปตามบริบทจริง — แนะนำ)</option>' +
      '<option value="">สรุปอิสระละเอียดตามบริบทจริง (ไม่ใส่หัวกระดาษองค์กร)</option>' +
      state.templates
        .map((t) => {
          const prefix = t.is_primary ? '★ [องค์กร] ' : '';
          return `<option value="${t.id}">${prefix}${escapeHtml(t.name)}${t.category ? ` (${escapeHtml(t.category)})` : ''}</option>`;
        })
        .join('');

    if (prev === 'ppg_context' || (prev && state.templates.some((t) => String(t.id) === String(prev)))) {
      sel.value = prev;
    } else if (state.templateUserChanged && prev === '') {
      sel.value = '';
    } else {
      sel.value = 'ppg_context';
    }
  }

  function renderTemplateCategories() {
    const cats = [...new Set(state.templates.map((t) => t.category).filter(Boolean))];
    const bar = $('template-category-pills');
    if (!bar) return;
    bar.innerHTML =
      `<button type="button" class="folder-pill ${state.activeTemplateCat === '' ? 'active' : ''}" data-category="">ทั้งหมด</button>` +
      cats
        .map(
          (c) =>
            `<button type="button" class="folder-pill ${state.activeTemplateCat === c ? 'active' : ''}" data-category="${escapeHtml(c)}">${escapeHtml(c)}</button>`
        )
        .join('');
  }

  function renderTemplatesGrid() {
    const grid = $('templates-grid');
    if (!grid) return;
    const items = state.activeTemplateCat
      ? state.templates.filter((t) => t.category === state.activeTemplateCat)
      : state.templates;

    if (!items.length) {
      grid.innerHTML = '<div class="empty-state surface-card"><div class="empty-title">ยังไม่มีเทมเพลตในหมวดหมู่นี้</div></div>';
      return;
    }

    grid.innerHTML = items
      .map((tpl) => {
        const canDel = !tpl.is_global || state.user?.role === 'admin';
        const isCorp = isPoonpholTemplate(tpl);
        const b = state.branding || {};
        const miniLogoHtml = b.has_custom_logo && b.logo_data_url
          ? `<img src="${b.logo_data_url}" alt="Logo" style="height:22px; width:auto; max-width:130px; object-fit:contain;" />`
          : DEFAULT_CORP_LOGO_HTML;
        const corpPreviewHtml = isCorp
          ? `
            <div class="tpl-corp-preview" style="border-bottom-color:${escapeHtml(b.accent_color || '#007A5E')};" aria-hidden="true">
              <span class="tpl-corp-logos">${miniLogoHtml}</span>
              <span class="tpl-corp-tag" style="color:${escapeHtml(b.accent_color || '#007A5E')};">${escapeHtml(b.hashtag || '#NET ZERO TO SUSTAINABILITY')}</span>
            </div>`
          : '';
        return `
          <article class="surface-card template-card ${tpl.is_primary ? 'is-primary-tpl' : ''}">
            <div>
              ${corpPreviewHtml}
              <div class="doc-card-badges">
                ${isCorp ? '<span class="pill-badge corp">เทมเพลตหลักองค์กร</span>' : ''}
                <span class="pill-badge">${escapeHtml(tpl.category || 'ทั่วไป')}</span>
                ${tpl.is_global && !isCorp ? '<span class="pill-badge">มาตรฐานระบบ</span>' : !tpl.is_global ? '<span class="pill-badge ok">กำหนดเอง</span>' : ''}
              </div>
              <h4 class="doc-card-title" style="margin-top:8px;">${escapeHtml(tpl.name)}</h4>
              <p class="doc-card-snippet" style="margin-top:6px;">${escapeHtml(tpl.description || stripHtml(tpl.content_html).slice(0, 120))}</p>
            </div>
            <div class="doc-card-footer">
              <button type="button" class="btn-primary xs" data-use-template="${tpl.id}">ใช้เทมเพลตนี้</button>
              ${canDel ? `<button type="button" class="btn-ghost xs danger-text" data-delete-template="${tpl.id}">ลบ</button>` : ''}
            </div>
          </article>`;
      })
      .join('');
  }

  async function useTemplate(templateId) {
    const tpl = state.templates.find((t) => String(t.id) === String(templateId));
    if (!tpl) return;

    const today = formatTodayTH();
    const todayBE = formatTodayThaiBE();
    const author = state.user?.display_name || state.user?.username || 'ผู้ใช้งาน';
    const title = tpl.name || 'เอกสารจากเทมเพลต';
    const html = (tpl.content_html || '')
      .replace(/\{\{\s*date_th\s*\}\}/gi, escapeHtml(todayBE))
      .replace(/\{\{\s*date\s*\}\}/gi, escapeHtml(today))
      .replace(/\{\{\s*author\s*\}\}/gi, escapeHtml(author))
      .replace(/\{\{\s*title\s*\}\}/gi, escapeHtml(title));

    showIsland('กำลังสร้างเอกสารจากเทมเพลต...', 'loading');
    try {
      const res = await api('/api/documents', {
        method: 'POST',
        body: {
          title,
          content_html: html,
          content_text: stripHtml(html),
          source_type: 'template',
          page_orientation: 'portrait',
        },
      });
      const doc = res?.document || res;
      loadDocIntoEditor(doc);
      navigateTo('editor');
      loadDocuments(true);
      showIsland('สร้างเอกสารจากเทมเพลตเรียบร้อย', 'success');
    } catch (err) {
      showIsland(`สร้างเอกสารไม่สำเร็จ: ${err.message}`, 'error');
    }
  }

  async function deleteTemplate(templateId) {
    if (!window.confirm('ต้องการลบเทมเพลตนี้ใช่หรือไม่?')) return;
    try {
      await api(`/api/templates/${templateId}`, { method: 'DELETE' });
      showIsland('ลบเทมเพลตเรียบร้อยแล้ว', 'success');
      loadTemplates();
    } catch (err) {
      showIsland(`ลบเทมเพลตไม่สำเร็จ: ${err.message}`, 'error');
    }
  }

  /* ==================== PAGE 5: HEALTH & ADMIN ==================== */
  async function loadHealth() {
    const t0 = performance.now();
    try {
      const data = await api('/api/health');
      const rtt = Math.round(performance.now() - t0);

      const backendInfo = data?.checks?.backend || data?.backend || {};
      const backendOk = backendInfo.ok !== false && data?.status !== 'error';
      const dbInfo = data?.checks?.database || data?.database || {};
      const aiInfo = data?.checks?.ai_gateway || data?.ai_gateway || {};

      const dbOk = dbInfo.ok === true || dbInfo.status === 'ok' || dbInfo.status === 'connected';
      const aiOk = aiInfo.ok === true || aiInfo.status === 'ok' || aiInfo.status === 'connected';

      setHealthCard('backend', backendOk, `FastAPI v${backendInfo.version || '2.0'}`, `${rtt} ms RTT`);
      setHealthCard(
        'db',
        dbOk,
        dbInfo.db || dbInfo.engine || dbInfo.host || 'db.nutthawut.dev / sarup_db',
        dbInfo.latency_ms != null ? `${Math.round(dbInfo.latency_ms)} ms` : dbOk ? 'Connected' : dbInfo.error || 'Error'
      );
      setHealthCard(
        'ai',
        aiOk,
        aiInfo.model || aiInfo.base_url || 'ai.nutthawut.dev/v1',
        aiInfo.latency_ms != null ? `${Math.round(aiInfo.latency_ms)} ms` : aiOk ? 'Ready' : aiInfo.error || 'Error'
      );

      const allOk = backendOk && dbOk && aiOk;
      $('topbar-health-dot').className = `health-dot ${allOk ? 'ok' : 'err'}`;
      $('topbar-health-text').textContent = allOk ? 'ระบบปกติ (3/3)' : 'ตรวจสอบสถานะระบบ';
    } catch (err) {
      setHealthCard('backend', false, 'ไม่สามารถติดต่อเซิร์ฟเวอร์', err.message);
      $('topbar-health-dot').className = 'health-dot err';
      $('topbar-health-text').textContent = 'เซิร์ฟเวอร์ขัดข้อง';
    }
  }

  function setHealthCard(key, ok, detail, metric) {
    const statusEl = $(`hc-${key}-status`);
    const detailEl = $(`hc-${key}-detail`);
    const metricEl = $(`hc-${key}-latency`);
    if (statusEl) {
      statusEl.textContent = ok ? 'ปกติ' : 'ขัดข้อง';
      statusEl.className = `status-pill ${ok ? 'ok' : 'err'}`;
    }
    if (detailEl) detailEl.textContent = detail || '—';
    if (metricEl) metricEl.textContent = metric || '—';
  }

  async function loadAdminOverview() {
    try {
      const data = await api('/api/admin/overview');
      const stats = data?.stats || data || {};
      $('kpi-users').textContent = String(stats.total_users ?? stats.users_count ?? 0);
      $('kpi-docs').textContent = String(stats.total_documents ?? stats.documents_count ?? 0);
      $('kpi-jobs').textContent = String(stats.total_summary_jobs ?? stats.total_jobs ?? stats.summary_jobs_count ?? 0);
      const avgLat = stats.avg_ai_latency_ms ?? stats.avg_latency_ms ?? 0;
      $('kpi-latency').textContent = `${Math.round(avgLat)} ms`;

      const logs = data?.recent_logs || data?.system_logs || data?.logs || [];
      const tbody = $('admin-logs-tbody');
      if (!logs.length) {
        tbody.innerHTML = '<tr><td colspan="5" class="muted-cell">ยังไม่มีบันทึกการทำงาน</td></tr>';
        return;
      }
      tbody.innerHTML = logs
        .map(
          (l) => `
          <tr>
            <td class="mono-text">${escapeHtml(formatDateTH(l.created_at))}</td>
            <td><strong>${escapeHtml(l.action || '—')}</strong></td>
            <td><span class="status-pill ${(l.status_code || 200) < 400 ? 'ok' : 'err'}">${escapeHtml(l.status_code ?? 200)}</span></td>
            <td class="mono-text">${l.ai_latency_ms != null ? `${Math.round(l.ai_latency_ms)} ms` : '—'}</td>
            <td>${escapeHtml(l.details || '—')}</td>
          </tr>`
        )
        .join('');
    } catch (_) {
      // ignore if non-admin
    }
  }

  async function loadAdminUsers() {
    try {
      const res = await api('/api/admin/users');
      const users = Array.isArray(res) ? res : res?.users || res?.items || [];
      const tbody = $('admin-users-tbody');
      if (!users.length) {
        tbody.innerHTML = '<tr><td colspan="6" class="muted-cell">ไม่พบผู้ใช้งาน</td></tr>';
        return;
      }
      tbody.innerHTML = users
        .map((u) => {
          const isActive = u.is_active !== false && u.is_active !== 0;
          const isSelf = state.user && String(state.user.id) === String(u.id);
          return `
            <tr>
              <td class="mono-text">#${u.id}</td>
              <td><strong>${escapeHtml(u.username)}</strong></td>
              <td>${escapeHtml(u.display_name || '—')}<br><span class="meta-hint">${escapeHtml(u.email || '')}</span></td>
              <td><span class="pill-badge">${escapeHtml(u.role)}</span></td>
              <td><span class="status-pill ${isActive ? 'ok' : 'err'}">${isActive ? 'ใช้งานอยู่' : 'ปิดใช้งาน'}</span></td>
              <td>
                ${
                  isSelf
                    ? '<span class="meta-hint">บัญชีปัจจุบัน</span>'
                    : `
                  <button type="button" class="btn-outline xs" data-toggle-role="${u.id}" data-next-role="${u.role === 'admin' ? 'user' : 'admin'}">
                    สลับเป็น ${u.role === 'admin' ? 'User' : 'Admin'}
                  </button>
                  <button type="button" class="btn-ghost xs" data-toggle-active="${u.id}" data-next-active="${isActive ? '0' : '1'}">
                    ${isActive ? 'ระงับ' : 'เปิดใช้'}
                  </button>`
                }
              </td>
            </tr>`;
        })
        .join('');
    } catch (_) {
      // ignore
    }
  }

  async function loadAdminSettings() {
    try {
      const res = await api('/api/admin/settings');
      const s = res?.settings || res || {};
      if ($('set-ai-provider')) $('set-ai-provider').value = s.ai_provider || 'ai_gateway';
      $('set-ai-base-url').value = s.ai_base_url || s.SARUP_AI_BASE_URL || 'https://ai.nutthawut.dev/v1';
      $('set-ai-model').value = s.ai_model || s.SARUP_AI_MODEL || 'qwen2.5:7b';
      $('set-system-prompt').value = s.prompt_executive || s.system_prompt || '';
      $('set-ai-api-key').value = '';
      if (s.ai_api_key_masked || s.has_ai_api_key || s.has_api_key) {
        $('set-ai-key-hint').textContent = `คีย์ปัจจุบัน: ${s.ai_api_key_masked || 'ตั้งค่าแล้ว (ซ่อนไว้)'}`;
      }
      if ($('set-groq-api-key')) $('set-groq-api-key').value = '';
      if ($('set-groq-key-hint')) {
        $('set-groq-key-hint').textContent =
          s.groq_api_key_masked || s.has_groq_api_key
            ? `คีย์ปัจจุบัน: ${s.groq_api_key_masked || 'ตั้งค่าแล้ว (ซ่อนไว้)'}`
            : 'ยังไม่ได้ตั้งค่า Groq API Key';
      }
      if ($('set-groq-llm-model')) $('set-groq-llm-model').value = s.groq_llm_model || 'llama-3.3-70b-versatile';
      if ($('set-groq-whisper-model')) $('set-groq-whisper-model').value = s.groq_whisper_model || 'whisper-large-v3-turbo';
      if ($('set-whisper-engine')) $('set-whisper-engine').value = s.whisper_engine || 'auto';
      if ($('set-web-enrich-default')) $('set-web-enrich-default').checked = Boolean(s.web_enrich_default);
      if ($('sum-web-enrich') && !state.webEnrichUserTouched) {
        $('sum-web-enrich').checked = Boolean(s.web_enrich_default);
      }
    } catch (_) {
      // ignore
    }
  }

  /* ==================== EVENT BINDINGS ==================== */
  function bindEvents() {
    ['btn-auth-theme', 'btn-theme-toggle', 'btn-mobile-theme'].forEach((id) => {
      $(id)?.addEventListener('click', toggleTheme);
    });

    $('btn-toggle-sidebar')?.addEventListener('click', () => {
      state.sidebarCollapsed = !state.sidebarCollapsed;
      applySidebarState();
    });

    $('sidebar-brand-click')?.addEventListener('click', () => navigateTo('summarize'));

    // Auth tabs
    document.querySelectorAll('[data-auth-tab]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const tab = btn.dataset.authTab;
        document.querySelectorAll('[data-auth-tab]').forEach((b) => b.classList.toggle('active', b === btn));
        $('login-form').classList.toggle('hidden', tab !== 'login');
        $('register-form').classList.toggle('hidden', tab !== 'register');
      });
    });

    // Login
    $('login-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const errEl = $('login-error');
      errEl.classList.add('hidden');
      const btn = $('btn-login-submit');
      btn.disabled = true;
      try {
        const res = await api('/api/auth/login', {
          method: 'POST',
          body: {
            username: $('login-username').value.trim(),
            password: $('login-password').value,
          },
        });
        showIsland('เข้าสู่ระบบสำเร็จ', 'success', 2000);
        showAppShell(res?.user || res);
      } catch (err) {
        errEl.textContent = err.message || 'ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง';
        errEl.classList.remove('hidden');
      } finally {
        btn.disabled = false;
      }
    });

    // Register
    $('register-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const errEl = $('register-error');
      errEl.classList.add('hidden');
      const btn = $('btn-register-submit');
      btn.disabled = true;
      try {
        const res = await api('/api/auth/register', {
          method: 'POST',
          body: {
            username: $('reg-username').value.trim(),
            display_name: $('reg-display-name').value.trim() || undefined,
            email: $('reg-email').value.trim() || undefined,
            password: $('reg-password').value,
          },
        });
        showIsland('สมัครสมาชิกสำเร็จ', 'success', 2400);
        showAppShell(res?.user || res);
      } catch (err) {
        errEl.textContent = err.message || 'ไม่สามารถสมัครสมาชิกได้';
        errEl.classList.remove('hidden');
      } finally {
        btn.disabled = false;
      }
    });

    // Logout
    ['btn-logout', 'btn-mobile-logout'].forEach((id) => {
      $(id)?.addEventListener('click', async () => {
        stopBgJobTimers();
        state.activeBgJob = null;
        try {
          localStorage.removeItem('sarup_active_job_id');
        } catch (_) {}
        $('bg-job-card')?.classList.add('hidden');
        $('topbar-bg-job-pill')?.classList.add('hidden');
        try {
          await api('/api/auth/logout', { method: 'POST' });
        } catch (_) {
          // ignore
        }
        showIsland('ออกจากระบบแล้ว', 'info', 2000);
        showAuthScreen();
      });
    });

    // Profile / Change Password
    $('btn-open-profile')?.addEventListener('click', () => {
      $('cp-error').classList.add('hidden');
      $('change-password-form').reset();
      openModal('password-modal');
    });

    $('change-password-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const errEl = $('cp-error');
      errEl.classList.add('hidden');
      try {
        await api('/api/auth/change-password', {
          method: 'POST',
          body: {
            current_password: $('cp-current').value,
            new_password: $('cp-new').value,
          },
        });
        closeModal('password-modal');
        showIsland('เปลี่ยนรหัสผ่านสำเร็จ', 'success');
      } catch (err) {
        errEl.textContent = err.message;
        errEl.classList.remove('hidden');
      }
    });

    // Navigation
    document.querySelectorAll('[data-page]').forEach((btn) => {
      btn.addEventListener('click', () => navigateTo(btn.dataset.page));
    });
    $('btn-topbar-health')?.addEventListener('click', () => navigateTo('admin'));
    $('btn-goto-all-docs')?.addEventListener('click', () => navigateTo('docs'));
    $('btn-sidebar-new-doc')?.addEventListener('click', createBlankEditorDoc);
    $('btn-docs-new-doc')?.addEventListener('click', createBlankEditorDoc);
    $('btn-editor-new')?.addEventListener('click', createBlankEditorDoc);

    // Summarizer source & mode
    document.querySelectorAll('.source-switcher .seg-btn').forEach((btn) => {
      btn.addEventListener('click', () => setSumSource(btn.dataset.source));
    });
    document.querySelectorAll('#mode-cards-grid .mode-card').forEach((card) => {
      card.addEventListener('click', () => setSumMode(card.dataset.mode));
    });
    $('sum-web-enrich')?.addEventListener('change', () => {
      state.webEnrichUserTouched = true;
    });
    $('sum-template-select')?.addEventListener('change', (e) => {
      state.templateUserChanged = true;
      const chosen = state.templates.find((t) => String(t.id) === String(e.target.value));
      const toneSel = $('sum-tone');
      if (chosen && isPoonpholTemplate(chosen) && toneSel) {
        toneSel.value = 'corporate_memo';
        showIsland('เลือกเทมเพลต Poonphol Group — ปรับโทนเป็นบันทึกข้อความองค์กรแล้ว', 'info', 2600);
      }
    });
    $('sum-tone')?.addEventListener('change', () => {
      state.toneUserChanged = true;
    });

    $('sum-text-input')?.addEventListener('input', updateSumTextStats);
    $('btn-clear-text')?.addEventListener('click', () => {
      $('sum-text-input').value = '';
      updateSumTextStats();
    });
    $('btn-paste-sample')?.addEventListener('click', () => {
      $('sum-text-input').value =
        'การประชุมวางแผนพัฒนาแพลตฟอร์ม Sarup AI ประจำไตรมาส 2/2026\n' +
        'ผู้เข้าร่วม: คุณณัฐวุฒิ (Product Lead), ทีมพัฒนา Backend, ทีมออกแบบ Editorial UI\n' +
        'สรุปสาระสำคัญ: ทีมเห็นพ้องในการอัปเกรดระบบเป็นเวอร์ชัน 2 ให้รองรับการอัปโหลดไฟล์เสียงทุกฟอร์แมต (.mp3, .m4a, .wav, .mp4) เพื่อถอดเสียงพร้อมเวลา [MM:SS] การอัปโหลดเอกสารตัวอย่างขององค์กรเป็นเทมเพลต และระบบตรวจสอบความถูกต้อง (Fact Verification) เทียบกับต้นฉบับ\n' +
        'กำหนดการดำเนินงาน:\n' +
        '1. ทีม Backend ติดตั้ง ffmpeg และ faster-whisper พร้อมเปิด endpoint ถอดเสียงและตรวจสอบความถูกต้องภายในสัปดาห์นี้\n' +
        '2. ทีม Frontend ปรับโฉมหน้าตาแบบ Editorial Minimalist เน้นความเรียบหรู อ่านสบายตา รองรับ Galaxy Z Fold 7\n' +
        '3. ทีม QA ตรวจสอบคุณภาพการสรุปภาษาไทยและการส่งออกไฟล์ DOCX/PDF แบบครบวงจร';
      updateSumTextStats();
    });

    // Document File Dropzone
    const dz = $('file-dropzone');
    const fileInput = $('sum-file-input');
    dz?.addEventListener('click', () => fileInput.click());
    dz?.addEventListener('dragover', (e) => { e.preventDefault(); dz.classList.add('dragover'); });
    dz?.addEventListener('dragleave', () => dz.classList.remove('dragover'));
    dz?.addEventListener('drop', (e) => {
      e.preventDefault();
      dz.classList.remove('dragover');
      if (e.dataTransfer?.files?.length) handleSelectedFile(e.dataTransfer.files[0]);
    });
    fileInput?.addEventListener('change', () => {
      if (fileInput.files?.length) handleSelectedFile(fileInput.files[0]);
    });
    $('btn-remove-file')?.addEventListener('click', clearSelectedFile);

    // All-Format Audio Dropzone (v2)
    const adz = $('audio-dropzone');
    const audioInput = $('sum-audio-file-input');
    adz?.addEventListener('click', () => audioInput.click());
    adz?.addEventListener('dragover', (e) => { e.preventDefault(); adz.classList.add('dragover'); });
    adz?.addEventListener('dragleave', () => adz.classList.remove('dragover'));
    adz?.addEventListener('drop', (e) => {
      e.preventDefault();
      adz.classList.remove('dragover');
      if (e.dataTransfer?.files?.length) handleSelectedAudioFile(e.dataTransfer.files[0]);
    });
    audioInput?.addEventListener('change', () => {
      if (audioInput.files?.length) handleSelectedAudioFile(audioInput.files[0]);
    });
    $('btn-remove-audio-file')?.addEventListener('click', clearSelectedAudioFile);
    $('btn-transcribe-first')?.addEventListener('click', transcribeAudioFirst);

    // Voice Recording
    $('btn-toggle-mic')?.addEventListener('click', toggleVoiceRecording);
    $('btn-clear-audio')?.addEventListener('click', () => { $('sum-audio-transcript').value = ''; });

    // Run summarize
    $('btn-run-summarize')?.addEventListener('click', runSummarize);

    // Editor controls
    $('editor-doc-title')?.addEventListener('input', markDocDirty);
    $('editor-folder-select')?.addEventListener('change', markDocDirty);
    $('a4-editor')?.addEventListener('input', markDocDirty);
    $('a4-editor')?.addEventListener('mouseup', captureEditorSelection);
    $('a4-editor')?.addEventListener('keyup', captureEditorSelection);
    $('a4-editor')?.addEventListener('click', (e) => {
      if (e.target.closest('.corp-letterhead')) {
        e.preventDefault();
        openBrandingModal();
      }
    });

    // Corporate Branding & Logo Modal (v3.1)
    $('btn-editor-branding')?.addEventListener('click', openBrandingModal);
    $('btn-admin-open-branding')?.addEventListener('click', openBrandingModal);

    const bdz = $('brand-logo-dropzone');
    const bInput = $('brand-logo-input');
    bdz?.addEventListener('click', () => bInput.click());
    bdz?.addEventListener('dragover', (e) => { e.preventDefault(); bdz.classList.add('dragover'); });
    bdz?.addEventListener('dragleave', () => bdz.classList.remove('dragover'));
    bdz?.addEventListener('drop', (e) => {
      e.preventDefault();
      bdz.classList.remove('dragover');
      if (e.dataTransfer?.files?.length) uploadBrandingLogoFile(e.dataTransfer.files[0]);
    });
    bInput?.addEventListener('change', () => {
      if (bInput.files?.length) uploadBrandingLogoFile(bInput.files[0]);
      bInput.value = '';
    });

    $('btn-brand-reset-logo')?.addEventListener('click', async () => {
      showIsland('กำลังรีเซ็ตโลโก้เริ่มต้น...', 'loading');
      try {
        const res = await api('/api/branding/logo', { method: 'DELETE' });
        if (res?.branding) state.branding = { ...state.branding, ...res.branding };
        updateBrandingPreview();
        if ($('a4-editor')?.querySelector('.corp-letterhead')) {
          applyBrandingToCurrentEditor();
        }
        loadTemplates();
        showIsland('รีเซ็ตเป็นโลโก้เริ่มต้นแล้ว', 'success', 2400);
      } catch (err) {
        showIsland(`รีเซ็ตไม่สำเร็จ: ${err.message}`, 'error');
      }
    });

    $('brand-height-slider')?.addEventListener('input', updateBrandingPreview);
    $('brand-hashtag-input')?.addEventListener('input', updateBrandingPreview);
    $('brand-accent-picker')?.addEventListener('input', (e) => {
      $('brand-accent-input').value = e.target.value;
      updateBrandingPreview();
    });
    $('brand-accent-input')?.addEventListener('input', (e) => {
      if (/^#[0-9a-fA-F]{6}$/.test(e.target.value)) $('brand-accent-picker').value = e.target.value;
      updateBrandingPreview();
    });
    $('brand-banner-picker')?.addEventListener('input', (e) => {
      $('brand-banner-input').value = e.target.value;
      updateBrandingPreview();
    });
    $('brand-banner-input')?.addEventListener('input', (e) => {
      if (/^#[0-9a-fA-F]{6}$/.test(e.target.value)) $('brand-banner-picker').value = e.target.value;
      updateBrandingPreview();
    });

    $('branding-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const btn = $('btn-brand-save');
      btn.disabled = true;
      showIsland('กำลังบันทึกหัวกระดาษและโลโก้องค์กร...', 'loading');
      try {
        const res = await api('/api/branding', {
          method: 'PUT',
          body: {
            logo_height: Number($('brand-height-slider').value || 42),
            hashtag: $('brand-hashtag-input').value.trim(),
            department: $('brand-dept-input').value.trim(),
            accent_color: $('brand-accent-input').value.trim(),
            banner_color: $('brand-banner-input').value.trim(),
          },
        });
        if (res?.branding) state.branding = { ...state.branding, ...res.branding };
        if (state.currentPage === 'editor' || $('a4-editor')?.querySelector('.corp-letterhead')) {
          applyBrandingToCurrentEditor();
          if (state.currentDoc.id) saveCurrentDocument(false, true);
        }
        loadTemplates();
        closeModal('branding-modal');
        showIsland('บันทึกและอัปเดตหัวกระดาษองค์กรแล้ว', 'success', 2800);
      } catch (err) {
        showIsland(`บันทึกไม่สำเร็จ: ${err.message}`, 'error', 4000);
      } finally {
        btn.disabled = false;
      }
    });

    // Slash command `/ai <prompt>`
    $('a4-editor')?.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        const sel = window.getSelection();
        const node = sel?.anchorNode;
        const text = node?.textContent || '';
        const trimmed = text.trim();
        if (trimmed.toLowerCase().startsWith('/ai ')) {
          e.preventDefault();
          const prompt = trimmed.slice(4).trim();
          if (node.nodeType === Node.TEXT_NODE) node.textContent = '';
          if (prompt) runAiAssist('custom', prompt);
        }
      }
    });

    // Formatting toolbar
    document.querySelectorAll('.editor-toolbar [data-cmd]').forEach((btn) => {
      btn.addEventListener('mousedown', (e) => e.preventDefault());
      btn.addEventListener('click', () => execEditorCmd(btn.dataset.cmd, btn.dataset.val || null));
    });
    $('btn-insert-table')?.addEventListener('click', insertTable3x3);
    $('btn-insert-hr')?.addEventListener('click', insertDivider);
    $('btn-page-view')?.addEventListener('click', () => setPageView(!state.pageView));
    // Editable page view: typing directly on A4 sheets syncs to the document; re-flow when leaving the pages
    $('a4-pages')?.addEventListener('input', () => {
      clearTimeout(state.pageSyncTimer);
      state.pageSyncTimer = setTimeout(syncPagesToEditor, 350);
    });
    $('a4-pages')?.addEventListener('focusout', (e) => {
      const pages = $('a4-pages');
      if (pages && e.relatedTarget && pages.contains(e.relatedTarget)) return;
      setTimeout(() => {
        if (pages && pages.contains(document.activeElement)) return;
        syncPagesToEditor();
        renderPageView();
      }, 120);
    });
    document.querySelector('.editor-toolbar')?.addEventListener('mousedown', (e) => {
      const b = e.target.closest('button');
      // Keep the caret inside the A4 sheet while using toolbar buttons in page view
      if (state.pageView && b && b.id !== 'btn-page-view' && b.id !== 'btn-toggle-orientation' && b.id !== 'btn-focus-mode') {
        e.preventDefault();
      }
    }, true);
    window.addEventListener('resize', () => { if (state.pageView) fitPagesToStage(); });
    window.addEventListener('orientationchange', () => setTimeout(() => { if (state.pageView) renderPageView(); }, 200));
    try { state.pageView = localStorage.getItem('sarup_page_view') !== '0'; } catch (_) { state.pageView = true; }
    setPageView(state.pageView);
    $('btn-toggle-highlight')?.addEventListener('mousedown', (e) => e.preventDefault());
    $('btn-toggle-highlight')?.addEventListener('click', toggleHighlightSelection);
    $('btn-insert-pagebreak')?.addEventListener('click', insertPageBreak);
    $('btn-toggle-orientation')?.addEventListener('click', () => {
      applyOrientation(state.currentDoc.page_orientation === 'landscape' ? 'portrait' : 'landscape');
      markDocDirty();
    });
    $('btn-focus-mode')?.addEventListener('click', () => setFocusMode(!state.focusMode));
    $('btn-exit-focus')?.addEventListener('click', () => setFocusMode(false));

    // AI Assistant bar — preserve selection on mousedown before running AI
    document.querySelectorAll('.ai-chip[data-ai-action]').forEach((chip) => {
      chip.addEventListener('mousedown', (e) => {
        captureEditorSelection();
        e.preventDefault();
      });
      chip.addEventListener('click', () => runAiAssist(chip.dataset.aiAction));
    });
    $('btn-ai-inline-run')?.addEventListener('mousedown', () => captureEditorSelection());
    $('btn-ai-inline-run')?.addEventListener('click', () => {
      const raw = ($('ai-inline-prompt').value || '').trim();
      if (!raw) {
        showIsland('กรุณาพิมพ์คำสั่งให้ AI ก่อน', 'error');
        return;
      }
      runAiAssist('custom', raw.replace(/^\/ai\s+/i, ''));
    });
    $('ai-inline-prompt')?.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); $('btn-ai-inline-run').click(); }
    });
    $('btn-ai-apply-replace')?.addEventListener('click', () => applyAiResult('replace'));
    $('btn-ai-apply-append')?.addEventListener('click', () => applyAiResult('append'));
    $('btn-ai-discard')?.addEventListener('click', hideAiPreview);

    // Verification & Source Drawer (v2)
    $('btn-editor-verify')?.addEventListener('click', verifyCurrentDocument);
    $('btn-editor-source')?.addEventListener('click', () => openVerifyDrawer('source'));
    $('btn-close-verify-drawer')?.addEventListener('click', closeVerifyDrawer);
    $('verify-drawer-backdrop')?.addEventListener('click', closeVerifyDrawer);
    document.querySelectorAll('[data-vdrawer-tab]').forEach((btn) => {
      btn.addEventListener('click', () => switchVerifyDrawerTab(btn.dataset.vdrawerTab));
    });
    $('btn-run-verify-inside')?.addEventListener('click', verifyCurrentDocument);
    $('btn-rerun-verify')?.addEventListener('click', verifyCurrentDocument);
    $('btn-auto-refine')?.addEventListener('click', autoRefineDocument);
    $('btn-copy-source-text')?.addEventListener('click', async () => {
      const txt = $('source-drawer-content').textContent || '';
      try {
        await navigator.clipboard.writeText(txt);
        showIsland('คัดลอกข้อความต้นฉบับแล้ว', 'success', 2000);
      } catch (_) {
        showIsland('ไม่สามารถคัดลอกได้', 'error');
      }
    });

    // Save & Versions
    $('btn-editor-save')?.addEventListener('click', () => saveCurrentDocument(true, false));
    $('btn-editor-versions')?.addEventListener('click', loadVersions);
    $('btn-close-versions')?.addEventListener('click', closeVersionsDrawer);
    $('versions-drawer-backdrop')?.addEventListener('click', closeVersionsDrawer);
    $('versions-list')?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-restore-version]');
      if (btn) restoreVersion(btn.dataset.restoreVersion);
    });

    // Share
    $('btn-editor-share')?.addEventListener('click', openShareModal);
    $('share-toggle-checkbox')?.addEventListener('change', (e) => toggleShare(e.target.checked));
    $('btn-copy-share-url')?.addEventListener('click', async () => {
      const val = $('share-url-input').value;
      try {
        await navigator.clipboard.writeText(val);
        showIsland('คัดลอกลิงก์แชร์แล้ว', 'success', 2000);
      } catch (_) {
        $('share-url-input').select();
        document.execCommand('copy');
        showIsland('คัดลอกลิงก์แชร์แล้ว', 'success', 2000);
      }
    });

    // Export dropdown
    $('btn-export-menu')?.addEventListener('click', (e) => {
      e.stopPropagation();
      $('export-dropdown').classList.toggle('hidden');
    });
    document.addEventListener('click', () => $('export-dropdown')?.classList.add('hidden'));
    $('btn-export-pdf')?.addEventListener('click', () => exportDocument('pdf'));
    $('btn-export-docx')?.addEventListener('click', () => exportDocument('docx'));
    $('btn-export-gdocs')?.addEventListener('click', exportToGoogleDocs);
    $('btn-export-md')?.addEventListener('click', () => exportDocument('md'));
    $('btn-save-as-template')?.addEventListener('click', () => {
      $('export-dropdown').classList.add('hidden');
      $('template-modal-title').textContent = 'บันทึกเอกสารนี้เป็นเทมเพลต';
      $('tpl-name').value = ($('editor-doc-title').value || '').trim();
      $('tpl-category').value = 'กำหนดเอง';
      $('tpl-description').value = 'สร้างจากเอกสารใน A4 Editor';
      $('tpl-html').value = $('a4-editor').innerHTML;
      openModal('template-modal');
    });

    // Docs search & folders
    let searchTimer = null;
    $('docs-search-input')?.addEventListener('input', (e) => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        state.docsSearch = e.target.value.trim();
        loadDocuments();
      }, 280);
    });

    $('folder-pills-bar')?.addEventListener('click', (e) => {
      const delBtn = e.target.closest('[data-delete-folder]');
      if (delBtn) { e.stopPropagation(); deleteFolder(delBtn.dataset.deleteFolder); return; }
      const pill = e.target.closest('[data-folder-id]');
      if (pill) {
        state.activeFolderId = pill.dataset.folderId;
        renderFolderControls();
        loadDocuments();
      }
    });

    $('btn-new-folder')?.addEventListener('click', () => {
      $('new-folder-form').reset();
      openModal('folder-modal');
    });

    $('new-folder-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const name = $('new-folder-name').value.trim();
      if (!name) return;
      try {
        await api('/api/folders', { method: 'POST', body: { name } });
        closeModal('folder-modal');
        showIsland(`สร้างโฟลเดอร์ "${name}" แล้ว`, 'success');
        loadFolders();
      } catch (err) {
        showIsland(`สร้างโฟลเดอร์ไม่สำเร็จ: ${err.message}`, 'error');
      }
    });

    // Upload Sample Document as Template (v2)
    $('btn-open-upload-template')?.addEventListener('click', () => {
      $('upload-template-form').reset();
      $('utpl-category').value = 'เอกสารองค์กร';
      openModal('upload-template-modal');
    });

    $('utpl-file')?.addEventListener('change', (e) => {
      const f = e.target.files?.[0];
      if (f && !$('utpl-name').value.trim()) {
        $('utpl-name').value = f.name.replace(/\.[^.]+$/, '');
      }
    });

    $('upload-template-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const file = $('utpl-file').files?.[0];
      if (!file) {
        showIsland('กรุณาเลือกไฟล์เอกสารตัวอย่าง', 'error');
        return;
      }
      const btn = $('btn-utpl-submit');
      btn.disabled = true;
      showIsland('กำลังวิเคราะห์โครงสร้างเอกสารและสร้างเทมเพลต...', 'loading');

      try {
        const fd = new FormData();
        fd.append('file', file);
        fd.append('name', $('utpl-name').value.trim());
        fd.append('category', $('utpl-category').value.trim() || 'เอกสารองค์กร');
        fd.append('description', $('utpl-description').value.trim());
        await api('/api/templates/from-file', { method: 'POST', body: fd });
        closeModal('upload-template-modal');
        showIsland('อัปโหลดและสร้างเทมเพลตจากเอกสารตัวอย่างแล้ว', 'success', 3200);
        loadTemplates();
      } catch (err) {
        showIsland(`สร้างเทมเพลตไม่สำเร็จ: ${err.message}`, 'error', 4200);
      } finally {
        btn.disabled = false;
      }
    });

    // Delegated clicks
    document.addEventListener('click', (e) => {
      const openBtn = e.target.closest('[data-open-doc]');
      if (openBtn) { openDocumentById(openBtn.dataset.openDoc); return; }
      const delBtn = e.target.closest('[data-delete-doc]');
      if (delBtn) { deleteDocument(delBtn.dataset.deleteDoc); return; }
      const useTpl = e.target.closest('[data-use-template]');
      if (useTpl) { useTemplate(useTpl.dataset.useTemplate); return; }
      const delTpl = e.target.closest('[data-delete-template]');
      if (delTpl) { deleteTemplate(delTpl.dataset.deleteTemplate); return; }
      const closeM = e.target.closest('[data-close-modal]');
      if (closeM) closeModal(closeM.dataset.closeModal);
    });

    // Templates category & manual create
    $('template-category-pills')?.addEventListener('click', (e) => {
      const pill = e.target.closest('[data-category]');
      if (!pill) return;
      state.activeTemplateCat = pill.dataset.category;
      renderTemplateCategories();
      renderTemplatesGrid();
    });

    $('btn-open-new-template')?.addEventListener('click', () => {
      $('template-modal-title').textContent = 'สร้างเทมเพลตใหม่';
      $('template-form').reset();
      $('tpl-category').value = 'ทั่วไป';
      openModal('template-modal');
    });

    $('template-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        await api('/api/templates', {
          method: 'POST',
          body: {
            name: $('tpl-name').value.trim(),
            category: $('tpl-category').value.trim() || 'ทั่วไป',
            description: $('tpl-description').value.trim(),
            content_html: $('tpl-html').value,
          },
        });
        closeModal('template-modal');
        showIsland('บันทึกเทมเพลตเรียบร้อยแล้ว', 'success');
        loadTemplates();
      } catch (err) {
        showIsland(`บันทึกเทมเพลตไม่สำเร็จ: ${err.message}`, 'error');
      }
    });

    // Admin
    $('btn-test-ai-llm')?.addEventListener('click', runLiveAiLlmTest);
    $('btn-bg-job-dismiss')?.addEventListener('click', () => {
      $('bg-job-card')?.classList.add('hidden');
    });
    $('btn-bg-job-kill')?.addEventListener('click', killActiveBgJob);
    $('btn-copy-bg-transcript')?.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      const txt = $('bg-job-transcript-text')?.textContent || '';
      if (!txt) return;
      navigator.clipboard?.writeText(txt).then(
        () => showIsland('คัดลอกข้อความถอดเสียงแล้ว', 'success', 2000),
        () => showIsland('ไม่สามารถคัดลอกได้', 'error')
      );
    });
    $('btn-bg-job-open-doc')?.addEventListener('click', () => {
      const docId = state.activeBgJob?.document_id || state.activeBgJob?.result?.document_id;
      if (docId) openDocumentById(docId);
    });
    $('topbar-bg-job-pill')?.addEventListener('click', () => {
      const docId = state.activeBgJob?.document_id || state.activeBgJob?.result?.document_id;
      if (state.activeBgJob?.status === 'completed' && docId) {
        openDocumentById(docId);
      } else {
        navigateTo('summarize');
        $('bg-job-card')?.classList.remove('hidden');
      }
    });

    $('btn-refresh-health')?.addEventListener('click', () => {
      showIsland('กำลังตรวจสอบสถานะระบบ 3 จุด...', 'loading');
      loadHealth().then(() => showIsland('อัปเดตสถานะระบบแล้ว', 'success', 1800));
    });

    document.querySelectorAll('[data-admin-tab]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const tab = btn.dataset.adminTab;
        document.querySelectorAll('[data-admin-tab]').forEach((b) => b.classList.toggle('active', b === btn));
        ['overview', 'users', 'settings'].forEach((t) => {
          const pane = $(`admin-tab-${t}`);
          if (pane) {
            pane.classList.toggle('hidden', t !== tab);
            pane.classList.toggle('active', t === tab);
          }
        });
        if (tab === 'overview') loadAdminOverview();
        if (tab === 'users') loadAdminUsers();
        if (tab === 'settings') loadAdminSettings();
      });
    });

    $('btn-reload-admin-overview')?.addEventListener('click', loadAdminOverview);
    $('btn-reload-admin-users')?.addEventListener('click', loadAdminUsers);

    $('admin-users-tbody')?.addEventListener('click', async (e) => {
      const roleBtn = e.target.closest('[data-toggle-role]');
      if (roleBtn) {
        const uid = roleBtn.dataset.toggleRole;
        const role = roleBtn.dataset.nextRole;
        try {
          await api(`/api/admin/users/${uid}`, { method: 'PATCH', body: { role } });
          showIsland(`อัปเดตสิทธิ์ผู้ใช้ #${uid} เป็น ${role} แล้ว`, 'success');
          loadAdminUsers();
        } catch (err) {
          showIsland(`อัปเดตไม่สำเร็จ: ${err.message}`, 'error');
        }
        return;
      }
      const actBtn = e.target.closest('[data-toggle-active]');
      if (actBtn) {
        const uid = actBtn.dataset.toggleActive;
        const isActive = actBtn.dataset.nextActive === '1';
        try {
          await api(`/api/admin/users/${uid}`, { method: 'PATCH', body: { is_active: isActive } });
          showIsland(isActive ? 'เปิดใช้งานผู้ใช้แล้ว' : 'ระงับผู้ใช้แล้ว', 'success');
          loadAdminUsers();
        } catch (err) {
          showIsland(`อัปเดตไม่สำเร็จ: ${err.message}`, 'error');
        }
      }
    });

    $('btn-test-sarup-groq')?.addEventListener('click', async () => {
      const btn = $('btn-test-sarup-groq');
      const out = $('sarup-groq-test-result');
      const body = {};
      const keyVal = ($('set-groq-api-key')?.value || '').trim();
      const modelVal = ($('set-groq-llm-model')?.value || '').trim();
      if (keyVal) body.groq_api_key = keyVal;
      if (modelVal) body.groq_llm_model = modelVal;

      btn.disabled = true;
      showIsland('กำลังทดสอบการเชื่อมต่อ Groq API...', 'loading');
      try {
        const res = await api('/api/admin/test-groq', { method: 'POST', body });
        const ms = res?.latency_ms != null ? `${Math.round(res.latency_ms)} ms` : '';
        const reply = (res?.reply || '').trim();
        if (out) {
          out.textContent = `Groq OK (${ms})${reply ? ` · ตอบกลับ: ${reply}` : ''}`;
          out.classList.remove('hidden');
        }
        showIsland(`เชื่อมต่อ Groq สำเร็จ (${ms})`, 'success', 3200);
      } catch (err) {
        if (out) {
          out.textContent = `ทดสอบไม่ผ่าน: ${err.message}`;
          out.classList.remove('hidden');
        }
        showIsland(`ทดสอบ Groq ไม่สำเร็จ: ${err.message}`, 'error', 4200);
      } finally {
        btn.disabled = false;
      }
    });

    $('admin-settings-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const body = {
        ai_provider: $('set-ai-provider')?.value || 'ai_gateway',
        ai_base_url: $('set-ai-base-url').value.trim(),
        ai_model: $('set-ai-model').value.trim(),
        groq_llm_model: ($('set-groq-llm-model')?.value || '').trim() || 'llama-3.3-70b-versatile',
        groq_whisper_model: $('set-groq-whisper-model')?.value || 'whisper-large-v3-turbo',
        whisper_engine: $('set-whisper-engine')?.value || 'auto',
        web_enrich_default: Boolean($('set-web-enrich-default')?.checked),
        prompt_executive: $('set-system-prompt').value.trim() || undefined,
      };
      const apiKey = $('set-ai-api-key').value.trim();
      if (apiKey) body.ai_api_key = apiKey;
      const groqKey = ($('set-groq-api-key')?.value || '').trim();
      if (groqKey) body.groq_api_key = groqKey;

      showIsland('กำลังบันทึกการตั้งค่า AI...', 'loading');
      try {
        await api('/api/admin/settings', { method: 'PATCH', body });
        showIsland('บันทึกการตั้งค่า AI เรียบร้อยแล้ว', 'success');
        loadAdminSettings();
        loadHealth();
      } catch (err) {
        showIsland(`บันทึกไม่สำเร็จ: ${err.message}`, 'error');
      }
    });

    // Docs subtabs (เอกสาร A4 vs ไฟล์ที่อัปโหลด)
    document.querySelectorAll('.docs-subtabs .seg-btn').forEach((btn) => {
      btn.addEventListener('click', () => switchDocsSubtab(btn.dataset.docsTab));
    });

    $('btn-refresh-uploads')?.addEventListener('click', () => loadUploads(false));
    $('btn-delete-selected-uploads')?.addEventListener('click', () => bulkDeleteUploads(false));
    $('btn-clear-all-uploads')?.addEventListener('click', () => bulkDeleteUploads(true));

    $('uploads-type-pills')?.addEventListener('click', (e) => {
      const pill = e.target.closest('[data-upload-type]');
      if (!pill) return;
      state.uploadsFilterType = pill.dataset.uploadType || '';
      document.querySelectorAll('#uploads-type-pills .folder-pill').forEach((p) => {
        p.classList.toggle('active', p === pill);
      });
      loadUploads(false);
    });

    $('chk-select-all-uploads')?.addEventListener('change', (e) => {
      const checked = e.target.checked;
      state.selectedUploadIds.clear();
      if (checked) {
        state.uploads.forEach((f) => state.selectedUploadIds.add(f.id));
      }
      renderUploads();
    });

    $('uploads-list')?.addEventListener('change', (e) => {
      const chk = e.target.closest('[data-upload-chk]');
      if (!chk) return;
      const id = Number(chk.dataset.uploadChk);
      if (chk.checked) state.selectedUploadIds.add(id);
      else state.selectedUploadIds.delete(id);
      updateSelectedUploadsUI();
    });

    $('reuse-file-select')?.addEventListener('change', (e) => {
      const uid = Number(e.target.value);
      if (!uid) {
        clearSelectedFile();
        return;
      }
      const found = state.uploads.find((u) => u.id === uid);
      if (found) selectReusedUpload(found, false);
    });

    $('reuse-audio-select')?.addEventListener('change', (e) => {
      const uid = Number(e.target.value);
      if (!uid) {
        clearSelectedAudioFile();
        return;
      }
      const found = state.uploads.find((u) => u.id === uid);
      if (found) selectReusedUpload(found, false);
    });

    $('uploads-list')?.addEventListener('click', (e) => {
      const reuseBtn = e.target.closest('[data-reuse-upload]');
      if (reuseBtn) {
        const uid = Number(reuseBtn.dataset.reuseUpload);
        const found = state.uploads.find((u) => u.id === uid);
        if (found) selectReusedUpload(found, true);
        return;
      }
      const delBtn = e.target.closest('[data-del-upload]');
      if (delBtn) {
        deleteUpload(Number(delBtn.dataset.delUpload), delBtn.dataset.uploadName || '');
        return;
      }
      const openDocBtn = e.target.closest('[data-open-upload-doc]');
      if (openDocBtn) {
        openDocumentById(Number(openDocBtn.dataset.openUploadDoc));
      }
    });

    // Keyboard shortcuts
    document.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        if (state.currentPage === 'editor' && state.user) {
          e.preventDefault();
          saveCurrentDocument(true, false);
        }
      } else if (e.key === 'Escape') {
        if (state.focusMode) setFocusMode(false);
        closeVersionsDrawer();
        closeVerifyDrawer();
        document.querySelectorAll('.modal-overlay').forEach((m) => m.classList.add('hidden'));
      }
    });
  }

  /* ==================== UPLOADED FILES STORAGE MANAGER ==================== */
  function switchDocsSubtab(tab) {
    state.docsSubtab = tab === 'uploads' ? 'uploads' : 'docs';
    document.querySelectorAll('.docs-subtabs .seg-btn').forEach((b) => {
      b.classList.toggle('active', b.dataset.docsTab === state.docsSubtab);
    });
    $('docs-panel-main')?.classList.toggle('hidden', state.docsSubtab !== 'docs');
    $('docs-panel-uploads')?.classList.toggle('hidden', state.docsSubtab !== 'uploads');
    if (state.docsSubtab === 'uploads') {
      loadUploads(false);
    }
  }

  function updateSelectedUploadsUI() {
    const count = state.selectedUploadIds.size;
    const btn = $('btn-delete-selected-uploads');
    const span = $('uploads-selected-count');
    if (span) span.textContent = String(count);
    if (btn) btn.classList.toggle('hidden', count === 0);
    const allChk = $('chk-select-all-uploads');
    if (allChk) {
      allChk.checked = state.uploads.length > 0 && count === state.uploads.length;
    }
  }

  async function loadUploads(silent = false) {
    try {
      const q = state.uploadsFilterType ? `?file_type=${encodeURIComponent(state.uploadsFilterType)}` : '';
      const data = await api(`/api/uploads${q}`);
      state.uploads = data?.files || [];
      const existingIds = new Set(state.uploads.map((f) => f.id));
      state.selectedUploadIds.forEach((id) => {
        if (!existingIds.has(id)) state.selectedUploadIds.delete(id);
      });

      const countBadge = $('docs-uploads-count');
      if (countBadge) countBadge.textContent = String(data?.total_count ?? state.uploads.length);

      const summaryEl = $('uploads-storage-summary');
      if (summaryEl) {
        const usedStr = formatBytes(data?.total_bytes || 0);
        const freeStr = data?.disk_free_bytes ? ` · พื้นที่ว่างเซิร์ฟเวอร์ ${formatBytes(data.disk_free_bytes)}` : '';
        summaryEl.textContent = `${data?.total_count || 0} ไฟล์ · ใช้พื้นที่ ${usedStr}${freeStr}`;
      }
      renderUploads();
      renderReuseUploadDropdowns();
    } catch (err) {
      if (!silent) showIsland(`โหลดรายการไฟล์ไม่สำเร็จ: ${err.message}`, 'error');
    }
  }

  function renderUploads() {
    const container = $('uploads-list');
    if (!container) return;
    updateSelectedUploadsUI();

    if (!state.uploads.length) {
      container.innerHTML = `
        <div class="empty-state surface-card">
          <div class="empty-title">ยังไม่มีไฟล์อัปโหลดที่จัดเก็บไว้</div>
          <p class="card-desc">ไฟล์เสียง เอกสาร หรือเทมเพลตที่คุณอัปโหลด (สูงสุด 150 MB) จะแสดงที่นี่เพื่อให้ดาวน์โหลดหรือลบคืนพื้นที่ได้ทุกเมื่อ</p>
        </div>
      `;
      return;
    }

    const typeLabels = { audio: 'ไฟล์เสียง', document: 'เอกสาร', template: 'เทมเพลต' };
    container.innerHTML = state.uploads
      .map((f) => {
        const ext = (f.original_name?.split('.').pop() || 'FILE').toUpperCase().slice(0, 6);
        const checked = state.selectedUploadIds.has(f.id) ? 'checked' : '';
        const typeLabel = typeLabels[f.file_type] || f.file_type || 'ไฟล์';
        const reuseBtn = f.exists_on_disk
          ? `<button type="button" class="btn-primary xs" data-reuse-upload="${f.id}">วิเคราะห์ด้วย AI</button>`
          : '';
        const docBtn = f.document_id
          ? `<button type="button" class="btn-ghost xs" data-open-upload-doc="${f.document_id}">เปิดเอกสาร</button>`
          : '';
        const dlBtn = f.exists_on_disk
          ? `<a class="btn-outline xs" href="/api/uploads/${f.id}/download" download>ดาวน์โหลด</a>`
          : `<span class="meta-hint">ไม่มีไฟล์บนดิสก์</span>`;
        return `
          <div class="surface-card upload-item-card">
            <div class="upload-item-left">
              <input type="checkbox" data-upload-chk="${f.id}" ${checked} aria-label="เลือกไฟล์" />
              <span class="file-badge mono-text">${escapeHtml(ext)}</span>
              <div class="upload-item-meta">
                <div class="upload-item-name" title="${escapeHtml(f.original_name)}">${escapeHtml(f.original_name)}</div>
                <div class="upload-item-sub">
                  <span>${escapeHtml(typeLabel)}</span>
                  <span>·</span>
                  <span class="mono-text">${formatBytes(f.size_bytes || 0)}</span>
                  <span>·</span>
                  <span>${escapeHtml(f.created_at || '')}</span>
                </div>
              </div>
            </div>
            <div class="upload-item-actions">
              ${reuseBtn}
              ${docBtn}
              ${dlBtn}
              <button type="button" class="btn-outline xs danger-text" data-del-upload="${f.id}" data-upload-name="${escapeHtml(f.original_name)}">ลบไฟล์</button>
            </div>
          </div>
        `;
      })
      .join('');
  }

  function renderReuseUploadDropdowns() {
    const onDisk = (state.uploads || []).filter((f) => f.exists_on_disk);
    const docSel = $('reuse-file-select');
    if (docSel) {
      const cur = docSel.value;
      const docFiles = onDisk.filter((f) => f.file_type !== 'audio');
      docSel.innerHTML =
        '<option value="">— ไม่เลือก (อัปโหลดไฟล์ใหม่ด้านบน) —</option>' +
        docFiles
          .map((f) => `<option value="${f.id}">${escapeHtml(f.original_name)} (${formatBytes(f.size_bytes || 0)})</option>`)
          .join('');
      if (cur && docFiles.some((f) => String(f.id) === cur)) docSel.value = cur;
    }
    const audSel = $('reuse-audio-select');
    if (audSel) {
      const cur = audSel.value;
      const audFiles = onDisk.filter((f) => f.file_type === 'audio');
      audSel.innerHTML =
        '<option value="">— ไม่เลือก (อัปโหลดไฟล์เสียงใหม่ด้านบน) —</option>' +
        audFiles
          .map((f) => `<option value="${f.id}">${escapeHtml(f.original_name)} (${formatBytes(f.size_bytes || 0)})</option>`)
          .join('');
      if (cur && audFiles.some((f) => String(f.id) === cur)) audSel.value = cur;
    }
  }

  async function deleteUpload(uploadId, fileName) {
    if (!window.confirm(`ต้องการลบไฟล์ "${fileName || '#' + uploadId}" ออกจากเซิร์ฟเวอร์ถาวรใช่หรือไม่?`)) return;
    try {
      const res = await api(`/api/uploads/${uploadId}`, { method: 'DELETE' });
      state.selectedUploadIds.delete(uploadId);
      const freed = formatBytes(res?.freed_bytes || 0);
      showIsland(`ลบไฟล์เรียบร้อยแล้ว (คืนพื้นที่ ${freed})`, 'success', 3200);
      loadUploads(true);
    } catch (err) {
      showIsland(`ลบไฟล์ไม่สำเร็จ: ${err.message}`, 'error');
    }
  }

  async function bulkDeleteUploads(deleteAll) {
    const ids = Array.from(state.selectedUploadIds);
    const msg = deleteAll
      ? 'ต้องการล้างไฟล์ที่อัปโหลดทั้งหมดออกจากเซิร์ฟเวอร์ถาวรใช่หรือไม่? (เอกสาร A4 ที่สรุปไว้แล้วจะยังอยู่ครบ)'
      : `ต้องการลบไฟล์ที่เลือกจำนวน ${ids.length} ไฟล์ออกจากเซิร์ฟเวอร์ถาวรใช่หรือไม่?`;
    if (!deleteAll && !ids.length) return;
    if (!window.confirm(msg)) return;

    showIsland('กำลังลบไฟล์ออกจากเซิร์ฟเวอร์...', 'loading');
    try {
      const res = await api('/api/uploads/bulk-delete', {
        method: 'POST',
        body: deleteAll ? { all: true } : { ids },
      });
      state.selectedUploadIds.clear();
      const cnt = res?.deleted_count || 0;
      const freed = formatBytes(res?.freed_bytes || 0);
      showIsland(`ลบแล้ว ${cnt} ไฟล์ (คืนพื้นที่ ${freed})`, 'success', 3500);
      loadUploads(true);
    } catch (err) {
      showIsland(`ลบไฟล์ไม่สำเร็จ: ${err.message}`, 'error');
    }
  }

  /* ==================== BACKGROUND PROCESS & LIVE PROGRESS STEPPER ==================== */
  function formatElapsedSec(sec) {
    const s = Math.max(0, Math.floor(sec));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return `${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
  }

  function showUploadProgressOnBgCard(title, pct, loaded, total) {
    const card = $('bg-job-card');
    if (!card) return;
    card.classList.remove('hidden');
    $('bg-job-title').textContent = title || 'กำลังอัปโหลดไฟล์...';
    const pill = $('bg-job-status-pill');
    if (pill) {
      pill.textContent = 'กำลังอัปโหลด';
      pill.className = 'status-pill';
    }
    $('bg-job-pct').textContent = `${pct}%`;
    $('bg-progress-fill').style.width = `${pct}%`;
    $('bg-progress-fill').classList.remove('err');
    $('bg-job-error')?.classList.add('hidden');
    $('btn-bg-job-open-doc')?.classList.add('hidden');
    $('bg-steps-list').innerHTML = `
      <div class="bg-step-item running">
        <span class="bg-step-icon">↑</span>
        <div class="bg-step-body">
          <div class="bg-step-label">กำลังอัปโหลดไฟล์ขึ้นเซิร์ฟเวอร์</div>
          <div class="bg-step-detail">${formatBytes(loaded)} / ${formatBytes(total)} (${pct}%)</div>
        </div>
      </div>
    `;
    const topPill = $('topbar-bg-job-pill');
    if (topPill) {
      topPill.classList.remove('hidden');
      $('topbar-bg-job-text').textContent = `อัปโหลด ${pct}%`;
    }
  }

  function renderBgJob(job) {
    if (!job) return;
    state.activeBgJob = job;
    const card = $('bg-job-card');
    if (card) card.classList.remove('hidden');

    $('bg-job-title').textContent = job.title || 'งานประมวลผลเบื้องหลัง';
    const pct = Math.max(0, Math.min(100, Number(job.progress_pct || 0)));
    $('bg-job-pct').textContent = `${pct}%`;
    const fill = $('bg-progress-fill');
    if (fill) {
      fill.style.width = `${pct}%`;
      fill.classList.toggle('err', job.status === 'failed' || job.status === 'cancelled');
      fill.classList.toggle('running', job.status === 'running' || job.status === 'queued');
    }

    const pill = $('bg-job-status-pill');
    if (pill) {
      if (job.status === 'completed') {
        pill.textContent = 'เสร็จสมบูรณ์';
        pill.className = 'status-pill ok';
      } else if (job.status === 'cancelled') {
        pill.textContent = 'ยกเลิกแล้ว (Killed)';
        pill.className = 'status-pill err';
      } else if (job.status === 'failed') {
        pill.textContent = 'ผิดพลาด';
        pill.className = 'status-pill err';
      } else {
        pill.textContent = `ขั้นตอน ${job.step_index || 1}/${job.total_steps || 5}`;
        pill.className = 'status-pill';
      }
    }

    const isRunning = job.status === 'running' || job.status === 'queued';
    $('btn-bg-job-kill')?.classList.toggle('hidden', !isRunning);

    const liveMsg = $('bg-job-live-msg');
    if (liveMsg) {
      const stepsArr = Array.isArray(job.steps) ? job.steps : [];
      const curStep = stepsArr.find((s) => s.status === 'running') || stepsArr[(job.step_index || 1) - 1];
      liveMsg.textContent = (curStep && curStep.detail) || job.step_label || '';
    }

    const docId = job.document_id || job.result?.document_id;
    $('btn-bg-job-open-doc')?.classList.toggle('hidden', !(job.status === 'completed' && docId));

    const trWrap = $('bg-job-transcript-wrap');
    const trText = job.result?.transcript || job.result?.transcript_preview || '';
    if (trWrap) {
      if (trText) {
        const totalLen = Number(job.result?.transcript_length || trText.length);
        $('bg-job-transcript-title').textContent = `ดูข้อความที่ถอดเสียงได้ (${totalLen.toLocaleString()} ตัวอักษร)`;
        $('bg-job-transcript-text').textContent = trText + (totalLen > trText.length ? '\n\n... (เปิดดูฉบับเต็มได้ที่ปุ่ม "ถอดเสียง / ต้นฉบับ" ในหน้า A4 Editor)' : '');
        trWrap.classList.remove('hidden');
      } else {
        trWrap.classList.add('hidden');
      }
    }

    const errBox = $('bg-job-error');
    if (errBox) {
      if ((job.status === 'failed' || job.status === 'cancelled') && job.error_msg) {
        errBox.textContent = `${job.status === 'cancelled' ? 'สถานะ:' : 'รายละเอียดข้อผิดพลาด:'} ${job.error_msg}`;
        errBox.classList.remove('hidden');
      } else {
        errBox.classList.add('hidden');
      }
    }

    const steps = Array.isArray(job.steps) ? job.steps : [];
    const listEl = $('bg-steps-list');
    if (listEl) {
      listEl.innerHTML = steps
        .map((s) => {
          const st = s.status || 'pending';
          const ico = st === 'done' ? '✓' : st === 'error' ? '!' : String(s.step || '');
          const detailHtml = s.detail ? `<div class="bg-step-detail">${escapeHtml(s.detail)}</div>` : '';
          return `
            <div class="bg-step-item ${escapeHtml(st)}">
              <span class="bg-step-icon">${ico}</span>
              <div class="bg-step-body">
                <div class="bg-step-label">${escapeHtml(s.label || '')}</div>
                ${detailHtml}
              </div>
            </div>
          `;
        })
        .join('');
    }

    const topPill = $('topbar-bg-job-pill');
    if (topPill) {
      if (job.status === 'running' || job.status === 'queued') {
        topPill.classList.remove('hidden');
        $('topbar-bg-job-text').textContent = `${job.job_type === 'transcribe' ? 'ถอดเสียง' : 'กำลังสรุป'} ${pct}%`;
      } else if (job.status === 'completed' && docId) {
        topPill.classList.remove('hidden');
        $('topbar-bg-job-text').textContent = 'สรุปเสร็จแล้ว · เปิด A4';
      } else {
        topPill.classList.add('hidden');
      }
    }
  }

  function stopBgJobTimers() {
    if (state.bgPollTimer) {
      clearInterval(state.bgPollTimer);
      state.bgPollTimer = null;
    }
    if (state.bgElapsedTimer) {
      clearInterval(state.bgElapsedTimer);
      state.bgElapsedTimer = null;
    }
  }

  function startTrackingBgJob(job) {
    stopBgJobTimers();
    state.bgStartMs = Date.now();
    try {
      localStorage.setItem('sarup_active_job_id', job.id);
    } catch (_) {}
    renderBgJob(job);

    state.bgElapsedTimer = setInterval(() => {
      const el = $('bg-job-elapsed');
      if (el) el.textContent = formatElapsedSec((Date.now() - state.bgStartMs) / 1000);
    }, 1000);

    const pollOnce = async () => {
      try {
        const res = await api(`/api/jobs/${encodeURIComponent(job.id)}`);
        const latest = res?.job;
        if (!latest) return;
        renderBgJob(latest);

        if (latest.status === 'completed') {
          stopBgJobTimers();
          try {
            localStorage.removeItem('sarup_active_job_id');
          } catch (_) {}
          loadDocuments(true);
          loadUploads(true);

          if (latest.job_type === 'transcribe') {
            const tr = latest.result?.transcript || '';
            if ($('sum-audio-transcript')) $('sum-audio-transcript').value = tr;
            const dur = latest.result?.duration_sec ? `${Math.round(latest.result.duration_sec)} วินาที` : '';
            const detected = latest.result?.language ? `ภาษา: ${latest.result.language}` : '';
            if ($('audio-status-line')) {
              $('audio-status-line').textContent = `ถอดเสียงสำเร็จ ${[detected, dur].filter(Boolean).join(' · ')} — ตรวจสอบข้อความแล้วกดสรุปได้เลย`;
            }
            showIsland('ถอดเสียงเบื้องหลังเรียบร้อยแล้ว', 'success', 3500);
          } else {
            const docId = latest.document_id || latest.result?.document_id;
            const modelUsed = latest.result?.model_used ? ` (${latest.result.model_used})` : '';
            showIsland(`สรุปเอกสาร A4 สำเร็จ${modelUsed}`, 'success', 4000);
            if (docId && state.currentPage === 'summarize') {
              openDocumentById(docId);
            }
          }
        } else if (latest.status === 'failed' || latest.status === 'cancelled') {
          stopBgJobTimers();
          try {
            localStorage.removeItem('sarup_active_job_id');
          } catch (_) {}
          showIsland(
            latest.status === 'cancelled'
              ? 'หยุดกระบวนการ (Kill Process) เรียบร้อยแล้ว'
              : `งานเบื้องหลังไม่สำเร็จ: ${latest.error_msg || 'Unknown error'}`,
            latest.status === 'cancelled' ? 'info' : 'error',
            4500
          );
        }
      } catch (_) {}
    };

    state.bgPollTimer = setInterval(pollOnce, 1200);
    pollOnce();
  }

  async function resumePendingBgJob() {
    try {
      const savedId = localStorage.getItem('sarup_active_job_id');
      if (!savedId) return;
      const res = await api(`/api/jobs/${encodeURIComponent(savedId)}`);
      if (res?.job) {
        if (res.job.status === 'running' || res.job.status === 'queued') {
          startTrackingBgJob(res.job);
        } else {
          renderBgJob(res.job);
          localStorage.removeItem('sarup_active_job_id');
        }
      }
    } catch (_) {
      try {
        localStorage.removeItem('sarup_active_job_id');
      } catch (__) {}
    }
  }

  async function killActiveBgJob() {
    const job = state.activeBgJob;
    if (!job || !job.id) return;
    if (!window.confirm('ต้องการสั่งหยุด (Kill Process) งานที่กำลังประมวลผลอยู่ใช่หรือไม่?')) return;
    const btn = $('btn-bg-job-kill');
    if (btn) btn.disabled = true;
    showIsland('กำลังสั่ง Kill Process ทั้งบนเซิร์ฟเวอร์และ Colab GPU...', 'loading');
    try {
      const res = await api(`/api/jobs/${encodeURIComponent(job.id)}/cancel`, { method: 'POST' });
      stopBgJobTimers();
      try {
        localStorage.removeItem('sarup_active_job_id');
      } catch (_) {}
      if (res?.job) renderBgJob(res.job);
      showIsland('หยุดกระบวนการ (Kill Process) เรียบร้อยแล้ว', 'success', 3500);
    } catch (err) {
      showIsland(`สั่งหยุดงานไม่สำเร็จ: ${err.message}`, 'error');
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function runLiveAiLlmTest() {
    const btn = $('btn-test-ai-llm');
    if (btn) btn.disabled = true;
    showIsland('กำลังส่งคำสั่งทดสอบ AI LLM จริง (ai.nutthawut.dev)...', 'loading');
    try {
      const res = await api('/api/ai/test', { method: 'POST' });
      const ms = Math.round(res?.latency_ms || 0);
      showIsland(`AI LLM ทำงานปกติ! โมเดล ${res?.model_used} (${ms} ms): "${res?.reply || 'OK'}"`, 'success', 6000);
      loadHealth();
    } catch (err) {
      showIsland(`ทดสอบ AI LLM ไม่ผ่าน: ${err.message}`, 'error', 6000);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function init() {
    applyTheme(state.theme);
    applySidebarState();
    bindEvents();
    checkAuth();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();

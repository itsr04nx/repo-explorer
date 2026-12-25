/* GitHub.com-faithful web file editor & Commit changes modal for repo-explorer */
(function () {
  function initEditor() {
    var root = document.getElementById('gh-editor-root');
    if (!root || root.dataset.edInit === '1') return;
    root.dataset.edInit = '1';

    var repoId = root.dataset.repo;
    var baseBranch = root.dataset.branch || 'main';
    var mode = root.dataset.mode || 'edit';
    var origPath = root.dataset.origPath || '';
    var textarea = document.getElementById('ed-textarea');
    var gutter = document.getElementById('ed-gutter');
    var nameInput = document.getElementById('ed-path-input');
    var dirtyPill = document.getElementById('ed-dirty-pill');
    var editorGrid = document.getElementById('ed-editor-grid');
    var previewPane = document.getElementById('ed-preview-pane');
    var tabEdit = document.getElementById('ed-tab-edit');
    var tabPreview = document.getElementById('ed-tab-preview');
    var openModalBtn = document.getElementById('ed-open-commit');
    var modal = document.getElementById('ed-commit-modal');
    var closeBtns = modal ? modal.querySelectorAll('[data-ed-close]') : [];
    var msgInput = document.getElementById('ed-commit-msg');
    var descInput = document.getElementById('ed-commit-desc');
    var newBranchWrap = document.getElementById('ed-new-branch-wrap');
    var newBranchInput = document.getElementById('ed-new-branch-name');
    var errBox = document.getElementById('ed-modal-err');
    var submitBtn = document.getElementById('ed-commit-submit');
    var radios = modal ? modal.querySelectorAll('input[name="ed_target"]') : [];
    var origContent = textarea ? textarea.value : '';

    function syncGutter() {
      if (!textarea || !gutter) return;
      var lines = textarea.value.split('\n').length;
      var buf = [];
      for (var i = 1; i <= lines; i++) buf.push(i);
      gutter.textContent = buf.join('\n');
      gutter.scrollTop = textarea.scrollTop;
    }

    function updateDirty() {
      if (!textarea || !dirtyPill) return;
      var pChanged = nameInput && nameInput.value.trim() !== origPath;
      var cChanged = textarea.value !== origContent;
      var isDirty = (mode === 'new') ? (textarea.value.length > 0 || (nameInput && nameInput.value.trim().length > 0)) : (pChanged || cChanged);
      dirtyPill.classList.toggle('show', !!isDirty);
    }

    if (textarea) {
      syncGutter();
      textarea.addEventListener('input', function () { syncGutter(); updateDirty(); });
      textarea.addEventListener('scroll', function () { if (gutter) gutter.scrollTop = textarea.scrollTop; });
      textarea.addEventListener('keydown', function (e) {
        if (e.key === 'Tab') {
          e.preventDefault();
          var start = textarea.selectionStart;
          var end = textarea.selectionEnd;
          textarea.value = textarea.value.substring(0, start) + '    ' + textarea.value.substring(end);
          textarea.selectionStart = textarea.selectionEnd = start + 4;
          syncGutter();
          updateDirty();
        } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
          e.preventDefault();
          openModal();
        }
      });
    }
    if (nameInput) nameInput.addEventListener('input', updateDirty);

    function switchTab(which) {
      if (which === 'edit') {
        tabEdit.classList.add('active');
        tabPreview.classList.remove('active');
        editorGrid.classList.remove('hidden');
        previewPane.classList.remove('active');
      } else {
        tabPreview.classList.add('active');
        tabEdit.classList.remove('active');
        editorGrid.classList.add('hidden');
        previewPane.classList.add('active');
        previewPane.innerHTML = '<div style="color:var(--gh-fg-muted);font-size:13px;">Generating live preview…</div>';
        fetch('/api/repo/' + encodeURIComponent(repoId) + '/preview', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            path: nameInput ? nameInput.value.trim() : origPath,
            orig_path: origPath,
            content: textarea ? textarea.value : '',
            ref: baseBranch,
          }),
        })
          .then(function (r) { return r.json(); })
          .then(function (d) {
            if (d.html) previewPane.innerHTML = d.html;
            else previewPane.innerHTML = '<div style="color:var(--gh-fg-muted);font-size:13px;">' + (d.error || 'No changes to preview.') + '</div>';
          })
          .catch(function (err) {
            previewPane.innerHTML = '<div style="color:var(--gh-danger);font-size:13px;">Preview failed: ' + err + '</div>';
          });
      }
    }
    if (tabEdit && tabPreview) {
      tabEdit.addEventListener('click', function () { switchTab('edit'); });
      tabPreview.addEventListener('click', function () { switchTab('preview'); });
    }

    function openModal() {
      if (!modal) return;
      var curPath = nameInput ? nameInput.value.trim() : origPath;
      var baseName = (curPath || 'file').split('/').pop() || 'file';
      if (msgInput && !msgInput.value.trim()) {
        msgInput.value = (mode === 'new' ? 'Create ' : 'Update ') + baseName;
      }
      if (newBranchInput && !newBranchInput.value.trim()) {
        newBranchInput.value = 'patch-' + baseName.replace(/[^a-zA-Z0-9_-]/g, '-').slice(0, 28).toLowerCase() + '-' + Math.floor(Date.now() / 1000).toString().slice(-4);
      }
      if (errBox) { errBox.classList.remove('show'); errBox.textContent = ''; }
      modal.classList.add('open');
      if (msgInput) setTimeout(function () { msgInput.focus(); msgInput.select(); }, 30);
    }
    function closeModal() { if (modal) modal.classList.remove('open'); }

    if (openModalBtn) openModalBtn.addEventListener('click', openModal);
    closeBtns.forEach(function (b) { b.addEventListener('click', closeModal); });
    if (modal) {
      modal.addEventListener('click', function (e) { if (e.target === modal) closeModal(); });
    }
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && modal && modal.classList.contains('open')) closeModal();
    });

    radios.forEach(function (r) {
      r.addEventListener('change', function () {
        if (newBranchWrap) newBranchWrap.classList.toggle('show', r.value === 'new_branch' && r.checked);
      });
    });

    if (submitBtn) {
      submitBtn.addEventListener('click', function () {
        var curPath = nameInput ? nameInput.value.trim().replace(/^\/+/, '') : origPath;
        if (!curPath) {
          errBox.textContent = 'File path is required.';
          errBox.classList.add('show');
          return;
        }
        var targetMode = 'direct';
        radios.forEach(function (r) { if (r.checked) targetMode = r.value; });
        var targetBranch = baseBranch;
        if (targetMode === 'new_branch') {
          targetBranch = (newBranchInput.value || '').trim();
          if (!targetBranch) {
            errBox.textContent = 'Please enter a new branch name.';
            errBox.classList.add('show');
            return;
          }
        }
        submitBtn.disabled = true;
        submitBtn.textContent = 'Committing…';
        errBox.classList.remove('show');

        fetch('/api/repo/' + encodeURIComponent(repoId) + '/commit', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            path: curPath,
            orig_path: origPath,
            mode: mode,
            content: textarea ? textarea.value : '',
            message: (msgInput.value || '').trim() || ((mode === 'new' ? 'Create ' : 'Update ') + curPath.split('/').pop()),
            description: (descInput.value || '').trim(),
            branch_mode: targetMode,
            branch: targetBranch,
            base_branch: baseBranch,
          }),
        })
          .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
          .then(function (res) {
            if (!res.ok || !res.d.ok) {
              throw new Error(res.d.error || 'Commit failed');
            }
            window.location.href = res.d.redirect_url || ('/repo/' + encodeURIComponent(repoId) + '/blob/' + encodeURIComponent(res.d.branch || baseBranch) + '/' + curPath);
          })
          .catch(function (err) {
            errBox.textContent = err.message || String(err);
            errBox.classList.add('show');
            submitBtn.disabled = false;
            submitBtn.textContent = 'Commit changes';
          });
      });
    }
  }

  document.addEventListener('DOMContentLoaded', initEditor);
  document.addEventListener('spa:navigated', initEditor);
  setTimeout(initEditor, 80);
  // Also re-init on DOM mutations from SPA navigation
  try {
    var mo = new MutationObserver(function () { initEditor(); });
    mo.observe(document.documentElement, { childList: true, subtree: true });
  } catch (e) {}
})();

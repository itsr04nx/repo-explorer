/* Sourcegraph Deep Search / Cody-style AI Chat frontend for repo-explorer */
(function () {
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c];
    });
  }

  function renderMd(md) {
    var src = String(md || '');
    var blocks = [];
    src = src.replace(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g, function (_, lang, code) {
      var idx = blocks.length;
      blocks.push('<pre><code>' + esc(code.replace(/\n$/, '')) + '</code></pre>');
      return '\x00BLK' + idx + '\x00';
    });
    var lines = src.split('\n');
    var out = [];
    var inList = false;
    function closeList() { if (inList) { out.push('</ul>'); inList = false; } }
    function inline(t) {
      return esc(t)
        .replace(/`([^`]+)`/g, '<code>$1</code>')
        .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
        .replace(/\[([^\]]+)\]\(([^)]+)\)/g, function (_, label, url) {
          var safe = /^(https?:\/\/|\/)/.test(url) ? url : '#';
          return '<a href="' + safe + '">' + label + '</a>';
        });
    }
    for (var i = 0; i < lines.length; i++) {
      var ln = lines[i];
      var mBlk = ln.match(/^\x00BLK(\d+)\x00$/);
      if (mBlk) { closeList(); out.push(blocks[parseInt(mBlk[1], 10)]); continue; }
      var mH = ln.match(/^(#{1,3})\s+(.*)$/);
      if (mH) { closeList(); out.push('<h' + mH[1].length + '>' + inline(mH[2]) + '</h' + mH[1].length + '>'); continue; }
      var mLi = ln.match(/^\s*[-*]\s+(.*)$/);
      if (mLi) { if (!inList) { out.push('<ul>'); inList = true; } out.push('<li>' + inline(mLi[1]) + '</li>'); continue; }
      var mNum = ln.match(/^\s*\d+\.\s+(.*)$/);
      if (mNum) { if (!inList) { out.push('<ul>'); inList = true; } out.push('<li>' + inline(mNum[1]) + '</li>'); continue; }
      if (!ln.trim()) { closeList(); continue; }
      closeList();
      out.push('<p>' + inline(ln) + '</p>');
    }
    closeList();
    return out.join('\n').replace(/\x00BLK(\d+)\x00/g, function (_, k) { return blocks[parseInt(k, 10)]; });
  }

  function initChat() {
    var root = document.getElementById('sgc-root');
    if (!root || root.dataset.init === '1') return;
    root.dataset.init = '1';

    var msgsEl = document.getElementById('sgc-messages');
    var inputEl = document.getElementById('sgc-input');
    var sendBtn = document.getElementById('sgc-send');
    var clearBtn = document.getElementById('sgc-clear');
    var modelSel = document.getElementById('sgc-model');
    var ctxBar = document.getElementById('sgc-ctx-bar');
    var repoBtns = root.querySelectorAll('.sgc-repo-opt');
    var starterBtns = root.querySelectorAll('.sgc-starter');

    var history = [];
    var pinnedRepos = [];
    var busy = false;

    function renderCtx() {
      if (!ctxBar) return;
      if (!pinnedRepos.length) {
        ctxBar.innerHTML = '<span style="font-size:11.5px;color:var(--gh-fg-muted);">Scope: <strong>All 15 repositories</strong> (click any repo on the right to pin context)</span>';
      } else {
        ctxBar.innerHTML = pinnedRepos.map(function (r) {
          return '<span class="sgc-ctx-chip">@' + esc(r) + '<button type="button" data-rm="' + esc(r) + '">&times;</button></span>';
        }).join('');
        ctxBar.querySelectorAll('[data-rm]').forEach(function (b) {
          b.addEventListener('click', function () {
            var rm = b.getAttribute('data-rm');
            pinnedRepos = pinnedRepos.filter(function (x) { return x !== rm; });
            syncRepoBtns();
            renderCtx();
          });
        });
      }
    }

    function syncRepoBtns() {
      repoBtns.forEach(function (b) {
        b.classList.toggle('active', pinnedRepos.indexOf(b.dataset.repo) !== -1);
      });
    }

    repoBtns.forEach(function (b) {
      b.addEventListener('click', function () {
        var r = b.dataset.repo;
        var idx = pinnedRepos.indexOf(r);
        if (idx === -1) pinnedRepos.push(r);
        else pinnedRepos.splice(idx, 1);
        syncRepoBtns();
        renderCtx();
      });
    });

    function clearEmpty() {
      var emp = document.getElementById('sgc-empty-state');
      if (emp) emp.remove();
    }

    function scrollBottom() {
      if (msgsEl) msgsEl.scrollTop = msgsEl.scrollHeight;
    }

    function appendUser(text, repos) {
      clearEmpty();
      var ctxHtml = repos.length ? '<div class="sgc-msg-ctx">' + repos.map(function (r) { return '<span class="sgc-ctx-chip">@' + esc(r) + '</span>'; }).join('') + '</div>' : '';
      var div = document.createElement('div');
      div.className = 'sgc-msg';
      div.innerHTML = ctxHtml + '<div class="sgc-msg-user">' + esc(text) + '</div>';
      msgsEl.appendChild(div);
      scrollBottom();
    }

    function appendThinking() {
      var div = document.createElement('div');
      div.className = 'sgc-msg';
      div.innerHTML = '<div class="sgc-msg-ai"><span class="sgc-spinner"></span> <span style="margin-left:6px;color:var(--gh-fg-muted);">Searching code &amp; Graphify knowledge graph…</span></div>';
      msgsEl.appendChild(div);
      scrollBottom();
      return div;
    }

    function renderAiResponse(holder, data) {
      var trace = Array.isArray(data.trace) ? data.trace : [];
      var cites = Array.isArray(data.citations) ? data.citations : [];
      var stepsHtml = '';
      if (trace.length) {
        var rows = trace.map(function (t) {
          var argStr = '';
          try { argStr = JSON.stringify(t.args || {}).slice(0, 88); } catch (e) {}
          return '<div class="sgc-step-row"><span class="sgc-step-tool">' + esc(t.tool) + '</span><span>' + esc(argStr) + '</span><span class="sgc-step-ms">' + esc(t.ms) + ' ms</span></div>';
        }).join('');
        stepsHtml = '<details class="sgc-steps"><summary><span>Deep Search investigated ' + trace.length + ' step' + (trace.length === 1 ? '' : 's') + '</span><span style="font-weight:400;">' + esc(data.tool_ms || 0) + ' ms tools</span></summary><div class="sgc-step-list">' + rows + '</div></details>';
      }
      var citesHtml = '';
      if (cites.length) {
        citesHtml = '<div class="sgc-cites"><span class="sgc-cites-lbl">Sources:</span>' + cites.map(function (c) {
          var url = '/repo/' + encodeURIComponent(c.repo_id) + '/blob/HEAD/' + encodeURI(c.path) + (c.line ? ('#L' + c.line) : '');
          var lbl = c.repo_id + '/' + c.path + (c.line ? (':' + c.line) : '');
          return '<a class="sgc-cite-pill" href="' + url + '" target="_blank" rel="noopener">' + esc(lbl) + '</a>';
        }).join('') + '</div>';
      }
      var meta = '<div class="sgc-meta">' + esc(data.model || 'firm/auto') + ' &middot; ' + esc(data.total_ms || 0) + ' ms &middot; ' + esc(data.tokens_in || 0) + ' in / ' + esc(data.tokens_out || 0) + ' out tok</div>';
      holder.innerHTML = '<div class="sgc-msg-ai">' + stepsHtml + '<div class="sgc-md">' + renderMd(data.answer || data.error || 'No response.') + '</div>' + citesHtml + meta + '</div>';
      scrollBottom();
    }

    function sendQuery(forcedText) {
      if (busy) return;
      var q = (forcedText != null ? forcedText : (inputEl.value || '')).trim();
      if (!q) return;
      busy = true;
      sendBtn.disabled = true;
      if (forcedText == null) inputEl.value = '';
      var reposNow = pinnedRepos.slice();
      appendUser(q, reposNow);
      var holder = appendThinking();

      fetch('/api/intel/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          message: q,
          history: history,
          repos: reposNow,
          model: modelSel ? modelSel.value : 'firm/auto',
        }),
      })
        .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
        .then(function (res) {
          if (!res.ok && !res.d.answer) {
            holder.innerHTML = '<div class="sgc-msg-ai" style="border-color:var(--gh-danger);color:var(--gh-danger);">' + esc(res.d.error || 'Chat request failed') + '</div>';
          } else {
            renderAiResponse(holder, res.d);
            history.push({ role: 'user', content: q });
            if (res.d.answer) history.push({ role: 'assistant', content: res.d.answer });
            if (history.length > 16) history = history.slice(-16);
          }
        })
        .catch(function (err) {
          holder.innerHTML = '<div class="sgc-msg-ai" style="border-color:var(--gh-danger);color:var(--gh-danger);">Request failed: ' + esc(err) + '</div>';
        })
        .finally(function () {
          busy = false;
          sendBtn.disabled = false;
          if (inputEl) inputEl.focus();
        });
    }

    sendBtn.addEventListener('click', function () { sendQuery(); });
    inputEl.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        sendQuery();
      }
    });
    if (clearBtn) {
      clearBtn.addEventListener('click', function () {
        history = [];
        window.location.href = '/search?mode=chat';
      });
    }
    starterBtns.forEach(function (b) {
      b.addEventListener('click', function () { sendQuery(b.dataset.q || b.textContent); });
    });
    renderCtx();

    // Support direct deep-link ?mode=chat&q=...
    if (root.dataset.initialQ && root.dataset.initialQ.trim()) {
      sendQuery(root.dataset.initialQ.trim());
    }
  }

  document.addEventListener('DOMContentLoaded', initChat);
  document.addEventListener('spa:navigated', initChat);
  setTimeout(initChat, 80);
  try {
    var mo = new MutationObserver(function () { initChat(); });
    mo.observe(document.documentElement, { childList: true, subtree: true });
  } catch (e) {}
})();

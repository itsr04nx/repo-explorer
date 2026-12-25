/* Sourcegraph Deep Search / Cody-inspired AI Chat frontend */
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
    var tbl = [];
    function closeList() { if (inList) { out.push('</ul>'); inList = false; } }
    function flushTbl() {
      if (!tbl.length) return;
      var html = '<table>';
      tbl.forEach(function (row, idx) {
        if (/^[\s|:-]+$/.test(row)) return;
        var cells = row.replace(/^\|/, '').replace(/\|$/, '').split('|');
        var tag = idx === 0 ? 'th' : 'td';
        html += '<tr>' + cells.map(function (c) { return '<' + tag + '>' + inline(c.trim()) + '</' + tag + '>'; }).join('') + '</tr>';
      });
      out.push(html + '</table>');
      tbl = [];
    }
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
      if (/^\s*\|.*\|\s*$/.test(ln)) { closeList(); tbl.push(ln.trim()); continue; }
      flushTbl();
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
    flushTbl();
    closeList();
    return out.join('\n').replace(/\x00BLK(\d+)\x00/g, function (_, k) { return blocks[parseInt(k, 10)]; });
  }

  function initChat() {
    var root = document.getElementById('sgc-root');
    if (!root || root.dataset.init === '1') return;
    root.dataset.init = '1';

    var reposList = [];
    try { reposList = JSON.parse(root.dataset.repos || '[]'); } catch (e) {}

    var msgsEl = document.getElementById('sgc-messages');
    var inputEl = document.getElementById('sgc-input');
    var sendBtn = document.getElementById('sgc-send');
    var chevBtn = document.getElementById('sgc-send-chev');
    var runMenu = document.getElementById('sgc-run-menu');
    var atBtn = document.getElementById('sgc-at-btn');
    var atPop = document.getElementById('sgc-at-pop');
    var promptBtn = document.getElementById('sgc-prompt-btn');
    var promptPop = document.getElementById('sgc-prompt-pop');
    var clearBtn = document.getElementById('sgc-clear');
    var modelSel = document.getElementById('sgc-model');
    var ctxRow = document.getElementById('sgc-ctx-row');

    var history = [];
    var pinnedRepos = [];
    var busy = false;

    function closeAllPopovers() {
      [runMenu, atPop, promptPop].forEach(function (el) { if (el) el.classList.remove('open'); });
    }

    function renderChips() {
      if (!ctxRow) return;
      ctxRow.innerHTML = pinnedRepos.map(function (r) {
        return '<span class="ds-chip">@' + esc(r) + '<button type="button" data-rm="' + esc(r) + '">&times;</button></span>';
      }).join('');
      ctxRow.querySelectorAll('[data-rm]').forEach(function (b) {
        b.addEventListener('click', function () {
          var rm = b.getAttribute('data-rm');
          pinnedRepos = pinnedRepos.filter(function (x) { return x !== rm; });
          renderChips();
        });
      });
    }

    function pinRepo(r) {
      if (r && pinnedRepos.indexOf(r) === -1) {
        pinnedRepos.push(r);
        renderChips();
      }
      closeAllPopovers();
      if (inputEl) inputEl.focus();
    }

    function buildAtMenu(filter) {
      if (!atPop) return;
      var f = (filter || '').toLowerCase();
      var matches = reposList.filter(function (r) { return !f || r.toLowerCase().indexOf(f) !== -1; });
      if (!matches.length) {
        atPop.innerHTML = '<div style="padding:8px 10px;font-size:12px;color:var(--gh-fg-muted);">No matching repositories</div>';
        return;
      }
      atPop.innerHTML = matches.map(function (r) {
        var pinned = pinnedRepos.indexOf(r) !== -1;
        return '<button type="button" class="ds-pop-item" data-pin="' + esc(r) + '"><span class="ds-pop-l"><span style="opacity:0.7;">&#128193;</span><span class="mono">@' + esc(r) + '</span></span>' + (pinned ? '<span class="ds-pop-beta">pinned</span>' : '') + '</button>';
      }).join('');
      atPop.querySelectorAll('[data-pin]').forEach(function (b) {
        b.addEventListener('click', function () { pinRepo(b.getAttribute('data-pin')); });
      });
    }

    if (atBtn && atPop) {
      atBtn.addEventListener('click', function (e) {
        e.stopPropagation();
        var open = atPop.classList.contains('open');
        closeAllPopovers();
        if (!open) { buildAtMenu(''); atPop.classList.add('open'); }
      });
    }
    if (promptBtn && promptPop) {
      promptBtn.addEventListener('click', function (e) {
        e.stopPropagation();
        var open = promptPop.classList.contains('open');
        closeAllPopovers();
        if (!open) promptPop.classList.add('open');
      });
      promptPop.querySelectorAll('[data-q]').forEach(function (b) {
        b.addEventListener('click', function () {
          closeAllPopovers();
          sendQuery(b.getAttribute('data-q'));
        });
      });
    }
    if (chevBtn && runMenu) {
      chevBtn.addEventListener('click', function (e) {
        e.stopPropagation();
        var open = runMenu.classList.contains('open');
        closeAllPopovers();
        if (!open) runMenu.classList.add('open');
      });
      var runChatOpt = document.getElementById('sgc-opt-chat');
      var runSearchOpt = document.getElementById('sgc-opt-search');
      if (runChatOpt) runChatOpt.addEventListener('click', function () { closeAllPopovers(); sendQuery(); });
      if (runSearchOpt) runSearchOpt.addEventListener('click', function () { closeAllPopovers(); runAsSearch(); });
    }
    document.addEventListener('click', function (e) {
      if (!e.target.closest('.ds-popover') && !e.target.closest('#sgc-at-btn') && !e.target.closest('#sgc-prompt-btn') && !e.target.closest('#sgc-send-chev')) {
        closeAllPopovers();
      }
    });

    // Live @ trigger in textarea
    inputEl.addEventListener('input', function () {
      var val = inputEl.value.slice(0, inputEl.selectionStart || 0);
      var m = val.match(/(?:^|\s)@([a-zA-Z0-9_-]*)$/);
      if (m && atPop) {
        buildAtMenu(m[1]);
        atPop.classList.add('open');
      } else if (atPop && atPop.classList.contains('open')) {
        atPop.classList.remove('open');
      }
    });

    function runAsSearch() {
      var q = (inputEl.value || '').trim();
      var prefix = pinnedRepos.map(function (r) { return 'repo:' + r; }).join(' ');
      var full = (prefix ? prefix + ' ' : '') + q;
      window.location.href = '/search?mode=search&q=' + encodeURIComponent(full.trim());
    }

    function appendUser(text, repos) {
      root.classList.add('has-messages');
      var ctxHtml = repos.length ? '<div class="ds-msg-ctx">' + repos.map(function (r) { return '<span class="ds-chip">@' + esc(r) + '</span>'; }).join('') + '</div>' : '';
      var div = document.createElement('div');
      div.className = 'ds-msg-user-wrap';
      div.innerHTML = ctxHtml + '<div class="ds-msg-user">' + esc(text) + '</div>';
      msgsEl.appendChild(div);
      msgsEl.scrollTop = msgsEl.scrollHeight;
    }

    function appendThinking() {
      var div = document.createElement('div');
      div.className = 'ds-msg-ai';
      div.innerHTML = '<span class="sgc-spinner"></span> <span style="margin-left:6px;color:var(--gh-fg-muted);">Deep Search is exploring your codebases &amp; Graphify graph…</span>';
      msgsEl.appendChild(div);
      msgsEl.scrollTop = msgsEl.scrollHeight;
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
      holder.innerHTML = stepsHtml + '<div class="sgc-md">' + renderMd(data.answer || data.error || 'No response.') + '</div>' + citesHtml + meta;
      msgsEl.scrollTop = msgsEl.scrollHeight;
    }

    function sendQuery(forcedText) {
      if (busy) return;
      var raw = (forcedText != null ? forcedText : (inputEl.value || '')).trim();
      if (!raw) return;
      // Extract inline @repo tokens from prompt text automatically
      var reposNow = pinnedRepos.slice();
      var cleaned = raw.replace(/(?:^|\s)@([a-zA-Z0-9_-]+)/g, function (m, r) {
        if (reposList.indexOf(r) !== -1) {
          if (reposNow.indexOf(r) === -1) reposNow.push(r);
          return '';
        }
        return m;
      }).trim() || raw;

      busy = true;
      sendBtn.disabled = true;
      if (forcedText == null) inputEl.value = '';
      closeAllPopovers();
      appendUser(raw, reposNow);
      var holder = appendThinking();

      fetch('/api/intel/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          message: cleaned,
          history: history,
          repos: reposNow,
          model: modelSel ? modelSel.value : 'firm/auto',
        }),
      })
        .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
        .then(function (res) {
          if (!res.ok && !res.d.answer) {
            holder.style.borderColor = 'var(--gh-danger)';
            holder.style.color = 'var(--gh-danger)';
            holder.textContent = res.d.error || 'Chat request failed';
          } else {
            renderAiResponse(holder, res.d);
            history.push({ role: 'user', content: cleaned });
            if (res.d.answer) history.push({ role: 'assistant', content: res.d.answer });
            if (history.length > 16) history = history.slice(-16);
          }
        })
        .catch(function (err) {
          holder.style.borderColor = 'var(--gh-danger)';
          holder.style.color = 'var(--gh-danger)';
          holder.textContent = 'Request failed: ' + err;
        })
        .finally(function () {
          busy = false;
          sendBtn.disabled = false;
          if (inputEl) inputEl.focus();
        });
    }

    sendBtn.addEventListener('click', function () { sendQuery(); });
    inputEl.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && e.altKey) {
        e.preventDefault();
        runAsSearch();
      } else if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        sendQuery();
      }
    });
    document.addEventListener('keydown', function (e) {
      if ((e.ctrlKey || e.metaKey) && e.key === '.') {
        e.preventDefault();
        window.location.href = '/search?mode=chat';
      }
    });
    if (clearBtn) clearBtn.addEventListener('click', function () { window.location.href = '/search?mode=chat'; });
    root.querySelectorAll('[data-q]').forEach(function (b) {
      b.addEventListener('click', function () { sendQuery(b.getAttribute('data-q')); });
    });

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

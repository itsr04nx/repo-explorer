/* Full-Screen Claude Desktop Deep Search Frontend (Persistent History + Live SSE Tool Calls + Custom Model Picker) */
(function () {
  var MODELS = [
    { id: 'firm/auto', label: 'Firm Auto', sub: 'Balanced pool with auto tier fallback' },
    { id: 'firm/fast', label: 'Firm Fast', sub: 'Lowest latency (Groq / GLM / CF)' },
    { id: 'firm/coding', label: 'Firm Coding', sub: 'Code generation & tool calling pool' },
    { id: 'firm/reasoning', label: 'Firm Reasoning', sub: 'Deep analysis & multi-step synthesis' }
  ];

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c];
    });
  }

  function toolIcon(name) {
    if (name === 'code_search') return '?';
    if (name === 'find_symbols') return 'ƒ';
    if (name === 'find_references') return '↗';
    if (name === 'correlate_entity') return '⇄';
    if (name === 'read_file_slice') return '≡';
    if (name && name.indexOf('graphify_') === 0) return '◈';
    return '•';
  }

  function fmtJson(obj) {
    if (obj == null) return '';
    if (typeof obj === 'string') return obj;
    try { return JSON.stringify(obj, null, 2); } catch (e) { return String(obj); }
  }

  function relTime(ts) {
    var d = Math.max(0, (Date.now() / 1000) - (ts || 0));
    if (d < 60) return 'just now';
    if (d < 3600) return Math.floor(d / 60) + 'm ago';
    if (d < 86400) return Math.floor(d / 3600) + 'h ago';
    return Math.floor(d / 86400) + 'd ago';
  }

  function dayBucket(ts) {
    var now = new Date();
    var startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime() / 1000;
    if (ts >= startToday) return 'Today';
    if (ts >= startToday - 86400) return 'Yesterday';
    if (ts >= startToday - 7 * 86400) return 'Previous 7 days';
    return 'Older';
  }

  function greetingPrefix() {
    var h = new Date().getHours();
    if (h < 12) return 'Good morning';
    if (h < 17) return 'Good afternoon';
    return 'Good evening';
  }

  function highlightCode(raw, lang) {
    var l = String(lang || '').toLowerCase().trim();
    var text = String(raw || '');
    if (l === 'diff' || l === 'patch') {
      return text.split('\n').map(function (ln) {
        if (ln.indexOf('+') === 0 && ln.indexOf('+++') !== 0) return '<span class="hl-add">' + esc(ln) + '</span>';
        if (ln.indexOf('-') === 0 && ln.indexOf('---') !== 0) return '<span class="hl-del">' + esc(ln) + '</span>';
        if (ln.indexOf('@@') === 0) return '<span class="hl-kw">' + esc(ln) + '</span>';
        return esc(ln);
      }).join('\n');
    }

    var isPy = (l === 'py' || l === 'python');
    var isJs = (l === 'js' || l === 'javascript' || l === 'ts' || l === 'typescript' || l === 'jsx' || l === 'tsx' || l === 'mjs');
    var isJson = (l === 'json' || l === 'jsonc');
    var isSql = (l === 'sql' || l === 'sqlite');
    var isSh = (l === 'sh' || l === 'bash' || l === 'shell' || l === 'zsh' || l === 'console' || l === 'powershell' || l === 'ps1');
    var isYaml = (l === 'yaml' || l === 'yml' || l === 'toml' || l === 'ini' || l === 'env');
    var isNginx = (l === 'nginx' || l === 'conf');
    var isCss = (l === 'css' || l === 'scss');
    var isHtml = (l === 'html' || l === 'xml' || l === 'svg');

    if (isJson) {
      return esc(text).replace(
        /(&quot;(?:\\.|[^&]|&(?!quot;))*?&quot;)(\s*:)?|\b(true|false|null)\b|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/g,
        function (m, str, colon, lit, num) {
          if (str) return colon ? '<span class="hl-key">' + str + '</span>' + colon : '<span class="hl-str">' + str + '</span>';
          if (lit) return '<span class="hl-num">' + lit + '</span>';
          if (num) return '<span class="hl-num">' + num + '</span>';
          return m;
        }
      );
    }

    if (isHtml) {
      return esc(text).replace(
        /(&lt;!--[\s\S]*?--&gt;)|(&lt;\/?)([a-zA-Z0-9:_-]+)([\s\S]*?)(\/?&gt;)/g,
        function (m, cmt, open, tag, attrs, close) {
          if (cmt) return '<span class="hl-cmt">' + cmt + '</span>';
          var a = (attrs || '').replace(/([a-zA-Z_:][-a-zA-Z0-9_:.]*)(=)(&quot;[^&]*?&quot;|&#39;[^&]*?&#39;)/g,
            '<span class="hl-attr">$1</span>$2<span class="hl-str">$3</span>');
          return open + '<span class="hl-tag">' + tag + '</span>' + a + close;
        }
      );
    }

    var kwList = [];
    if (isPy) {
      kwList = ['def', 'class', 'import', 'from', 'as', 'return', 'if', 'elif', 'else', 'for', 'while', 'try', 'except', 'finally', 'with', 'raise', 'yield', 'async', 'await', 'lambda', 'pass', 'break', 'continue', 'in', 'is', 'not', 'and', 'or', 'True', 'False', 'None', 'global', 'nonlocal', 'assert'];
    } else if (isJs) {
      kwList = ['function', 'const', 'let', 'var', 'return', 'if', 'else', 'for', 'while', 'do', 'switch', 'case', 'default', 'try', 'catch', 'finally', 'throw', 'new', 'class', 'extends', 'import', 'export', 'from', 'as', 'async', 'await', 'true', 'false', 'null', 'undefined', 'this', 'typeof', 'instanceof', 'in', 'of'];
    } else if (isSql) {
      kwList = ['SELECT', 'FROM', 'WHERE', 'JOIN', 'LEFT', 'RIGHT', 'INNER', 'ON', 'AS', 'AND', 'OR', 'NOT', 'IN', 'IS', 'NULL', 'INSERT', 'INTO', 'VALUES', 'UPDATE', 'SET', 'DELETE', 'CREATE', 'TABLE', 'INDEX', 'IF', 'EXISTS', 'ORDER', 'BY', 'GROUP', 'LIMIT', 'DESC', 'ASC', 'PRAGMA', 'PRIMARY', 'KEY', 'FOREIGN', 'REFERENCES', 'TEXT', 'INTEGER', 'REAL'];
    } else if (isSh) {
      kwList = ['if', 'then', 'else', 'elif', 'fi', 'for', 'do', 'done', 'while', 'case', 'esac', 'export', 'local', 'return', 'echo', 'exit', 'set', 'sudo', 'cd', 'ls', 'cat', 'grep', 'curl', 'ssh', 'scp', 'systemctl', 'docker', 'python3', 'git'];
    } else if (isNginx) {
      kwList = ['server', 'location', 'proxy_pass', 'proxy_set_header', 'proxy_buffering', 'proxy_cache', 'proxy_read_timeout', 'proxy_send_timeout', 'proxy_intercept_errors', 'proxy_http_version', 'server_name', 'listen', 'ssl_certificate', 'ssl_certificate_key', 'include', 'return', 'error_page', 'auth_request', 'auth_request_set', 'add_header', 'if', 'on', 'off'];
    } else if (isYaml) {
      kwList = ['true', 'false', 'null', 'yes', 'no', 'on', 'off'];
    } else if (isCss) {
      kwList = ['important', 'px', 'rem', 'em', 'vh', 'vw', 'none', 'auto', 'flex', 'grid', 'block', 'inline', 'relative', 'absolute', 'fixed', 'sticky', 'solid'];
    } else {
      // Auto fallback for unlabeled code blocks
      kwList = ['def', 'class', 'import', 'from', 'return', 'function', 'const', 'let', 'var', 'if', 'elif', 'else', 'for', 'while', 'try', 'except', 'catch', 'with', 'async', 'await', 'SELECT', 'FROM', 'WHERE', 'true', 'false', 'null', 'True', 'False', 'None'];
    }

    var kwSet = {};
    kwList.forEach(function (k) { kwSet[isSql ? k.toUpperCase() : k] = true; });

    var parts = [];
    var re = (isJs || isCss)
      ? /("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`|\/\/[^\n]*|\/\*[\s\S]*?\*\/|\b\d+(?:\.\d+)?\b|\b[a-zA-Z_][a-zA-Z0-9_-]*\b(?=\s*:)|\b[a-zA-Z_][a-zA-Z0-9_]*\b)/g
      : /("""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`|#[^\n]*|--[^\n]*|\/\*[\s\S]*?\*\/|@[a-zA-Z_][a-zA-Z0-9_.]*|\b\d+(?:\.\d+)?\b|\b[a-zA-Z_][a-zA-Z0-9_-]*\b(?=\s*:)|\b[a-zA-Z_][a-zA-Z0-9_]*\b)/g;
    var last = 0;
    var m;
    while ((m = re.exec(text)) !== null) {
      if (m.index > last) parts.push(esc(text.slice(last, m.index)));
      var tok = m[0];
      if ((isPy || isSh || isYaml || isNginx || !l) && tok.indexOf('#') === 0) {
        parts.push('<span class="hl-cmt">' + esc(tok) + '</span>');
      } else if ((isJs || isCss || !l) && (tok.indexOf('//') === 0 || tok.indexOf('/*') === 0)) {
        parts.push('<span class="hl-cmt">' + esc(tok) + '</span>');
      } else if (isSql && tok.indexOf('--') === 0) {
        parts.push('<span class="hl-cmt">' + esc(tok) + '</span>');
      } else if (tok.charAt(0) === '"' || tok.charAt(0) === "'" || tok.charAt(0) === '`') {
        parts.push('<span class="hl-str">' + esc(tok) + '</span>');
      } else if (tok.charAt(0) === '@' && isPy) {
        parts.push('<span class="hl-dec">' + esc(tok) + '</span>');
      } else if (/^\d/.test(tok)) {
        parts.push('<span class="hl-num">' + esc(tok) + '</span>');
      } else if (kwSet[isSql ? tok.toUpperCase() : tok]) {
        parts.push('<span class="hl-kw">' + esc(tok) + '</span>');
      } else if ((isYaml || isCss) && text.slice(m.index + tok.length).match(/^\s*:/)) {
        parts.push('<span class="hl-key">' + esc(tok) + '</span>');
      } else if (text.slice(m.index + tok.length).match(/^\s*\(/)) {
        parts.push('<span class="hl-fn">' + esc(tok) + '</span>');
      } else if (/^[A-Z][a-zA-Z0-9_]+$/.test(tok) && !isSql) {
        parts.push('<span class="hl-cls">' + esc(tok) + '</span>');
      } else if (/^[A-Z][A-Z0-9_]{2,}$/.test(tok) && !isSql) {
        parts.push('<span class="hl-const">' + esc(tok) + '</span>');
      } else {
        parts.push(esc(tok));
      }
      last = m.index + tok.length;
    }
    if (last < text.length) parts.push(esc(text.slice(last)));
    return parts.join('');
  }

  function repoHref(repoId, relPath, startLine, endLine) {
    var cleanPath = String(relPath || '').replace(/^\/+/, '');
    var hash = '';
    if (startLine) {
      hash = '#L' + startLine + (endLine && endLine !== startLine ? ('-L' + endLine) : '');
    }
    return '/repo/' + encodeURIComponent(repoId) + '/blob/HEAD/' + cleanPath.split('/').map(encodeURIComponent).join('/') + hash;
  }

  function renderMd(md, reposList, collectRefs) {
    var repoSet = {};
    (reposList || []).forEach(function (r) { repoSet[r] = true; });
    var src = String(md || '');
    var blocks = [];
    src = src.replace(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g, function (_, lang, code) {
      var idx = blocks.length;
      var lLbl = lang ? lang : 'code';
      var cleanCode = code.replace(/\n$/, '');
      blocks.push(
        '<div class="ds-code-wrap">' +
          '<div class="ds-code-head"><span>' + esc(lLbl) + '</span><button type="button" class="ds-copy-btn" data-copy-code="1">Copy</button></div>' +
          '<pre><code>' + highlightCode(cleanCode, lang) + '</code></pre>' +
        '</div>'
      );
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
    function makeRefLink(rid, path, sLine, eLine) {
      var s = sLine ? parseInt(sLine, 10) : 0;
      var e = eLine ? parseInt(eLine, 10) : 0;
      var label = rid + '/' + path + (s ? (':' + s + (e && e !== s ? ('-' + e) : '')) : '');
      var url = repoHref(rid, path, s, e);
      if (collectRefs) {
        collectRefs({ repo_id: rid, path: path, line: s || 1, end_line: e || 0 });
      }
      return '<a class="ds-inline-ref" href="' + url + '" target="_blank" rel="noopener" title="Open ' + esc(label) + ' in Repo Explorer">' +
        '<svg class="ds-ref-ico" width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/></svg>' +
        '<span>' + esc(label) + '</span></a>';
    }
    function inline(t) {
      var refSlots = [];
      function stash(htmlStr) {
        var k = refSlots.length;
        refSlots.push(htmlStr);
        return '\x00REF' + k + '\x00';
      }
      var s = String(t || '');
      // 1. Backticked repo_id/path[:line[-end]] → compact inline clickable citation pill
      s = s.replace(/`([a-zA-Z0-9_-]+)\/([a-zA-Z0-9_.\-\/]+\.[a-zA-Z0-9]+)(?::(\d+)(?:-(\d+))?)?`/g, function (m, rid, path, ln1, ln2) {
        if (repoSet[rid]) return stash(makeRefLink(rid, path, ln1, ln2));
        return m;
      });
      // 2. Remaining markdown code / links / bold
      s = esc(s)
        .replace(/`([^`]+)`/g, function (_, codeTxt) { return stash('<code>' + codeTxt + '</code>'); })
        .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
        .replace(/\[([^\]]+)\]\(([^)]+)\)/g, function (_, label, url) {
          var safe = /^(https?:\/\/|\/)/.test(url) ? url : '#';
          return stash('<a class="ds-inline-link" href="' + safe + '" target="_blank" rel="noopener">' + label + '</a>');
        });
      // 3. Bare repo_id/path:line mentions outside code/links
      s = s.replace(/(^|[\s(])([a-zA-Z0-9_-]+)\/([a-zA-Z0-9_.\-\/]+\.[a-zA-Z0-9]+):(\d+)(?:-(\d+))?/g, function (m, pre, rid, path, ln1, ln2) {
        if (repoSet[rid]) return pre + stash(makeRefLink(rid, path, ln1, ln2));
        return m;
      });
      return s.replace(/\x00REF(\d+)\x00/g, function (_, idx) { return refSlots[parseInt(idx, 10)]; });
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

  function buildToolCardHtml(t, isRunning) {
    var status = isRunning ? 'running' : (t.status || 'ok');
    var badge = '';
    if (status === 'running') {
      badge = '<span class="ds-tc-badge running"><span class="sgc-spinner" style="width:10px;height:10px;border-width:1.6px;"></span> running</span>';
    } else if (status === 'error') {
      badge = '<span class="ds-tc-badge error">&#10007; error</span>';
    } else if (status === 'cached') {
      badge = '<span class="ds-tc-badge cached">cached</span>';
    } else {
      badge = '<span class="ds-tc-badge ok">&#10003; ' + esc(t.brief || 'ok') + '</span>';
    }
    var msHtml = isRunning ? '' : '<span>' + esc(t.ms != null ? t.ms : 0) + ' ms</span>';
    var summaryTxt = t.summary || '';
    if (!summaryTxt) {
      try { summaryTxt = JSON.stringify(t.args || {}).slice(0, 72); } catch (e) {}
    }
    var outBlock = '';
    if (!isRunning) {
      var outContent = t.error ? t.error : (t.result != null ? t.result : '');
      if (outContent) {
        outBlock = '<div><div class="ds-tc-sec-lbl">' + (t.error ? 'Error' : 'Output') + '</div><pre class="ds-tc-pre">' + esc(outContent) + '</pre></div>';
      }
    }
    return (
      '<details class="ds-tool-card" data-tc-idx="' + esc(t.index != null ? t.index : '') + '">' +
        '<summary>' +
          '<span class="ds-tc-ico">' + esc(toolIcon(t.tool)) + '</span>' +
          '<span class="ds-tc-name">' + esc(t.tool) + '</span>' +
          '<span class="ds-tc-arg">' + esc(summaryTxt) + '</span>' +
          '<span class="ds-tc-right">' + badge + msHtml + '</span>' +
        '</summary>' +
        '<div class="ds-tc-detail">' +
          '<div><div class="ds-tc-sec-lbl">Input</div><pre class="ds-tc-pre">' + esc(fmtJson(t.args || {})) + '</pre></div>' +
          outBlock +
        '</div>' +
      '</details>'
    );
  }

  function buildToolsGroupHtml(trace, totalMs, openByDefault, liveLabel) {
    var count = trace.length;
    var label = liveLabel || ('Used ' + count + ' tool' + (count === 1 ? '' : 's'));
    var rightTxt = totalMs != null ? (esc(totalMs) + ' ms') : '';
    var cards = trace.map(function (t) { return buildToolCardHtml(t, t._running); }).join('');
    return (
      '<details class="ds-tools-group"' + (openByDefault ? ' open' : '') + '>' +
        '<summary>' +
          '<span class="ds-tg-left">' +
            '<svg class="ds-tg-chev" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6"><path d="M9 6l6 6-6 6"/></svg>' +
            '<span>' + esc(label) + '</span>' +
          '</span>' +
          '<span class="ds-tg-right">' + rightTxt + '</span>' +
        '</summary>' +
        '<div class="ds-tools-body">' + cards + '</div>' +
      '</details>'
    );
  }

  function buildCitationsHtml(cites) {
    if (!cites || !cites.length) return '';
    return '<div class="sgc-cites"><span class="sgc-cites-lbl">References</span>' + cites.map(function (c, i) {
      var s = c.line || 0;
      var e = c.end_line || 0;
      var url = repoHref(c.repo_id, c.path, s, e);
      var lbl = c.repo_id + '/' + c.path + (s ? (':' + s + (e && e !== s ? ('-' + e) : '')) : '');
      return '<a class="sgc-cite-pill" href="' + url + '" target="_blank" rel="noopener" title="' + esc(lbl) + '"><span class="sgc-cite-num">' + (i + 1) + '</span><span>' + esc(lbl) + '</span></a>';
    }).join('') + '</div>';
  }

  function syncBodyMode() {
    var hasApp = !!document.getElementById('ds-app');
    document.body.classList.toggle('ds-mode', hasApp);
  }

  function initChat() {
    syncBodyMode();
    var app = document.getElementById('ds-app');
    if (!app || app.dataset.init === '1') return;
    app.dataset.init = '1';

    var sbList = document.getElementById('ds-sb-list');
    var sbFilter = document.getElementById('ds-sb-filter');
    var sbNew = document.getElementById('ds-sb-new');
    var sbToggle = document.getElementById('ds-sb-toggle');
    var sbOpenBtn = document.getElementById('ds-sb-open-btn');
    var sbBackdrop = document.getElementById('ds-sb-backdrop');
    var themeBtn = document.getElementById('ds-theme-btn');
    var titleEl = document.getElementById('ds-tb-title');
    var scrollEl = document.getElementById('ds-scroll');
    var msgsEl = document.getElementById('sgc-messages');
    var heroSlot = document.getElementById('ds-hero-composer-slot');
    var dockSlot = document.getElementById('ds-dock-composer-slot');
    var composer = document.getElementById('ds-composer');
    var greetEl = document.getElementById('ds-greeting-txt');

    var reposList = [];
    try { reposList = JSON.parse(app.dataset.repos || '[]'); } catch (e) {}

    if (greetEl) {
      var uname = (app.dataset.userName || 'Rohan').split(' ')[0];
      greetEl.textContent = greetingPrefix() + ', ' + uname;
    }

    var inputEl = document.getElementById('sgc-input');
    var sendBtn = document.getElementById('sgc-send');
    var chevBtn = document.getElementById('sgc-send-chev');
    var runMenu = document.getElementById('sgc-run-menu');
    var atBtn = document.getElementById('sgc-at-btn');
    var atPop = document.getElementById('sgc-at-pop');
    var promptBtn = document.getElementById('sgc-prompt-btn');
    var promptPop = document.getElementById('sgc-prompt-pop');
    var modelBtn = document.getElementById('sgc-model-btn');
    var modelLbl = document.getElementById('sgc-model-lbl');
    var modelPop = document.getElementById('sgc-model-pop');
    var ctxRow = document.getElementById('sgc-ctx-row');

    var currentChatId = app.dataset.chatId || '';
    var selectedModel = 'firm/auto';
    var history = [];
    var pinnedRepos = [];
    var allChats = [];
    var busy = false;

    function placeComposer(hasMsgs) {
      if (!composer) return;
      var target = hasMsgs ? dockSlot : heroSlot;
      if (target && composer.parentElement !== target) {
        target.appendChild(composer);
      }
      app.classList.toggle('has-messages', !!hasMsgs);
    }

    function autoGrow() {
      if (!inputEl) return;
      inputEl.style.height = 'auto';
      inputEl.style.height = Math.min(200, Math.max(52, inputEl.scrollHeight)) + 'px';
    }

    function scrollBottom() {
      if (scrollEl) scrollEl.scrollTop = scrollEl.scrollHeight;
    }

    function setModel(id) {
      var found = MODELS.filter(function (m) { return m.id === id; })[0] || MODELS[0];
      selectedModel = found.id;
      if (modelLbl) modelLbl.textContent = found.label;
      if (modelPop) {
        modelPop.innerHTML = MODELS.map(function (m) {
          return (
            '<button type="button" class="ds-model-opt" data-mid="' + esc(m.id) + '">' +
              '<div><div class="ds-model-opt-t">' + esc(m.label) + '</div><div class="ds-model-opt-s">' + esc(m.sub) + '</div></div>' +
              (m.id === selectedModel ? '<span class="ds-model-chk">&#10003;</span>' : '') +
            '</button>'
          );
        }).join('');
        modelPop.querySelectorAll('[data-mid]').forEach(function (b) {
          b.addEventListener('click', function () {
            setModel(b.getAttribute('data-mid'));
            closeAllPopovers();
          });
        });
      }
    }
    setModel('firm/auto');

    function syncThemeLbl() {
      if (!themeBtn) return;
      var cur = document.documentElement.getAttribute('data-theme') || 'dark';
      themeBtn.textContent = cur === 'dark' ? '☀ Light' : '☾ Dark';
    }
    syncThemeLbl();
    if (themeBtn) {
      themeBtn.addEventListener('click', function () {
        if (typeof window.toggleTheme === 'function') window.toggleTheme();
        syncThemeLbl();
      });
    }

    function updateUrl(cid) {
      try {
        var u = new URL(window.location.href);
        u.searchParams.set('mode', 'chat');
        if (cid) u.searchParams.set('chat', cid);
        else u.searchParams.delete('chat');
        u.searchParams.delete('q');
        window.history.replaceState({}, '', u.pathname + u.search);
      } catch (e) {}
    }

    function setSidebarCollapsed(collapsed) {
      app.classList.toggle('sidebar-collapsed', collapsed);
      try { localStorage.setItem('ds_sb_collapsed', collapsed ? '1' : '0'); } catch (e) {}
    }
    try {
      if (localStorage.getItem('ds_sb_collapsed') === '1' || window.innerWidth <= 860) {
        app.classList.add('sidebar-collapsed');
      }
    } catch (e) {}
    if (sbToggle) sbToggle.addEventListener('click', function () { setSidebarCollapsed(true); });
    if (sbOpenBtn) sbOpenBtn.addEventListener('click', function () { setSidebarCollapsed(false); });
    if (sbBackdrop) sbBackdrop.addEventListener('click', function () { setSidebarCollapsed(true); });

    function closeAllPopovers() {
      [runMenu, atPop, promptPop, modelPop].forEach(function (el) { if (el) el.classList.remove('open'); });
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
    if (modelBtn && modelPop) {
      modelBtn.addEventListener('click', function (e) {
        e.stopPropagation();
        var open = modelPop.classList.contains('open');
        closeAllPopovers();
        if (!open) modelPop.classList.add('open');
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
      if (!e.target.closest('.ds-popover') && !e.target.closest('#sgc-at-btn') && !e.target.closest('#sgc-prompt-btn') && !e.target.closest('#sgc-send-chev') && !e.target.closest('#sgc-model-btn')) {
        closeAllPopovers();
      }
      var copyCodeBtn = e.target.closest('[data-copy-code]');
      if (copyCodeBtn) {
        var codeEl = copyCodeBtn.closest('.ds-code-wrap') && copyCodeBtn.closest('.ds-code-wrap').querySelector('pre code');
        if (codeEl && navigator.clipboard) {
          navigator.clipboard.writeText(codeEl.textContent || '').then(function () {
            copyCodeBtn.textContent = 'Copied!';
            setTimeout(function () { copyCodeBtn.textContent = 'Copy'; }, 1400);
          }).catch(function () {});
        }
      }
      var copyAnsBtn = e.target.closest('[data-copy-ans]');
      if (copyAnsBtn) {
        var txt = copyAnsBtn.getAttribute('data-copy-ans') || '';
        if (navigator.clipboard) {
          navigator.clipboard.writeText(txt).then(function () {
            copyAnsBtn.textContent = 'Copied!';
            setTimeout(function () { copyAnsBtn.textContent = 'Copy answer'; }, 1400);
          }).catch(function () {});
        }
      }
      var retryBtn = e.target.closest('[data-retry-q]');
      if (retryBtn) {
        var rq = retryBtn.getAttribute('data-retry-q') || '';
        if (rq && !busy) sendQuery(rq);
      }
    });

    inputEl.addEventListener('input', function () {
      autoGrow();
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

    function resetConversation() {
      if (busy) return;
      currentChatId = '';
      history = [];
      pinnedRepos = [];
      renderChips();
      msgsEl.innerHTML = '';
      if (titleEl) titleEl.textContent = '';
      placeComposer(false);
      if (inputEl) { inputEl.value = ''; autoGrow(); inputEl.focus(); }
      updateUrl('');
      renderHistoryList();
    }

    function renderHistoryList() {
      if (!sbList) return;
      var q = (sbFilter ? sbFilter.value : '').trim().toLowerCase();
      var items = allChats.filter(function (c) {
        return !q || (c.title || '').toLowerCase().indexOf(q) !== -1;
      });
      if (!items.length) {
        sbList.innerHTML = '<div class="ds-sb-empty">' + (q ? 'No matching chats.' : 'No saved chats yet.<br>Ask a question to start one.') + '</div>';
        return;
      }
      var lastBucket = '';
      var html = '';
      items.forEach(function (c) {
        var b = dayBucket(c.updated_at);
        if (b !== lastBucket) {
          html += '<div class="ds-sb-grp">' + esc(b) + '</div>';
          lastBucket = b;
        }
        var active = c.id === currentChatId ? ' active' : '';
        var metaParts = [relTime(c.updated_at)];
        if (c.msg_count) metaParts.push(c.msg_count + ' msg' + (c.msg_count === 1 ? '' : 's'));
        html += (
          '<div class="ds-sb-item' + active + '" data-open-chat="' + esc(c.id) + '">' +
            '<div class="ds-sb-item-body">' +
              '<div class="ds-sb-item-title">' + esc(c.title) + '</div>' +
              '<div class="ds-sb-item-meta">' + esc(metaParts.join(' · ')) + '</div>' +
            '</div>' +
            '<button type="button" class="ds-sb-del" title="Delete chat" data-del-chat="' + esc(c.id) + '">&times;</button>' +
          '</div>'
        );
      });
      sbList.innerHTML = html;
      sbList.querySelectorAll('[data-open-chat]').forEach(function (el) {
        el.addEventListener('click', function (e) {
          if (e.target.closest('[data-del-chat]')) return;
          loadChat(el.getAttribute('data-open-chat'));
        });
      });
      sbList.querySelectorAll('[data-del-chat]').forEach(function (btn) {
        btn.addEventListener('click', function (e) {
          e.stopPropagation();
          var did = btn.getAttribute('data-del-chat');
          fetch('/api/intel/chats/' + encodeURIComponent(did), { method: 'DELETE' })
            .then(function () {
              allChats = allChats.filter(function (x) { return x.id !== did; });
              if (did === currentChatId) resetConversation();
              else renderHistoryList();
            });
        });
      });
    }

    function refreshHistory() {
      fetch('/api/intel/chats')
        .then(function (r) { return r.text(); })
        .then(function (txt) {
          var d = JSON.parse(txt);
          allChats = (d && Array.isArray(d.chats)) ? d.chats : [];
          renderHistoryList();
        })
        .catch(function () {});
    }
    if (sbFilter) sbFilter.addEventListener('input', renderHistoryList);

    function appendUser(text, repos) {
      placeComposer(true);
      var ctxHtml = (repos && repos.length) ? '<div class="ds-msg-ctx">' + repos.map(function (r) { return '<span class="ds-chip">@' + esc(r) + '</span>'; }).join('') + '</div>' : '';
      var div = document.createElement('div');
      div.className = 'ds-msg-user-wrap';
      div.innerHTML = ctxHtml + '<div class="ds-msg-user">' + esc(text) + '</div>';
      msgsEl.appendChild(div);
      scrollBottom();
    }

    function aiHeaderHtml() {
      return (
        '<div class="ds-ai-head">' +
          '<span class="ds-ai-dot">' +
            '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4"/><circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none"/></svg>' +
          '</span>' +
          '<span>Deep Search</span>' +
        '</div>'
      );
    }

    function renderAiResponse(holder, data, openTools) {
      var trace = Array.isArray(data.trace) ? data.trace : [];
      var baseCites = Array.isArray(data.citations) ? data.citations : [];
      var seenRef = {};
      var mergedCites = [];
      function addRef(c) {
        if (!c || !c.repo_id || !c.path) return;
        var k = c.repo_id + '/' + c.path + ':' + (c.line || 1) + '-' + (c.end_line || 0);
        if (seenRef[k] || mergedCites.length >= 24) return;
        seenRef[k] = true;
        mergedCites.push(c);
      }
      var stepsHtml = trace.length ? buildToolsGroupHtml(trace, data.tool_ms || 0, !!openTools) : '';
      var rawAns = data.answer || data.content || '';
      var fbTag = data.fallback_used ? '<span class="sgc-fallback-tag">auto-fallback from ' + esc(data.requested_model || 'firm/auto') + '</span>' : '';
      var bodyHtml = '';
      if (data.error && !rawAns) {
        bodyHtml = '<div class="ds-err-box">' + esc(data.error) +
          (data.retry_text ? ' <button type="button" class="ds-copy-btn" style="margin-left:8px;border:1px solid rgba(248,81,73,0.4);color:inherit;" data-retry-q="' + esc(data.retry_text) + '">Retry</button>' : '') +
          '</div>';
      } else {
        bodyHtml = '<div class="sgc-md">' + renderMd(rawAns || 'No response.', reposList, addRef) + '</div>';
      }
      baseCites.forEach(addRef);
      var citesHtml = buildCitationsHtml(mergedCites);
      var copyBtn = rawAns ? '<button type="button" class="ds-copy-btn" data-copy-ans="' + esc(rawAns) + '">Copy answer</button>' : '';
      var meta = (
        '<div class="sgc-meta">' +
          '<span class="sgc-meta-l">' +
            '<span>' + esc(data.model || selectedModel) + ' &middot; ' + esc(data.total_ms || 0) + ' ms &middot; ' + esc(data.tokens_in || 0) + ' in / ' + esc(data.tokens_out || 0) + ' out tok</span>' +
            fbTag +
          '</span>' +
          copyBtn +
        '</div>'
      );
      holder.innerHTML = aiHeaderHtml() + stepsHtml + bodyHtml + citesHtml + meta;
      scrollBottom();
    }

    function loadChat(cid) {
      if (!cid || busy) return;
      fetch('/api/intel/chats/' + encodeURIComponent(cid))
        .then(function (r) {
          if (!r.ok) throw new Error('HTTP ' + r.status);
          return r.json();
        })
        .then(function (c) {
          currentChatId = c.id;
          history = [];
          pinnedRepos = Array.isArray(c.pinned_repos) ? c.pinned_repos.slice() : [];
          renderChips();
          if (c.model) setModel(c.model);
          if (titleEl) titleEl.textContent = c.title || '';
          msgsEl.innerHTML = '';
          if (c.messages && c.messages.length) {
            placeComposer(true);
            c.messages.forEach(function (m) {
              if (m.role === 'user') {
                appendUser(m.content, m.repos || []);
                history.push({ role: 'user', content: m.content });
              } else {
                var holder = document.createElement('div');
                holder.className = 'ds-msg-ai';
                msgsEl.appendChild(holder);
                renderAiResponse(holder, m, false);
                if (m.content) history.push({ role: 'assistant', content: m.content });
              }
            });
          } else {
            placeComposer(false);
          }
          updateUrl(c.id);
          renderHistoryList();
          if (window.innerWidth <= 860) setSidebarCollapsed(true);
        })
        .catch(function () {
          resetConversation();
        });
    }

    function sendQuery(forcedText) {
      if (busy) return;
      var raw = (forcedText != null ? forcedText : (inputEl.value || '')).trim();
      if (!raw) return;

      var reposNow = pinnedRepos.slice();
      raw.replace(/(?:^|\s)@([a-zA-Z0-9_-]+)/g, function (m, r) {
        if (reposList.indexOf(r) !== -1 && reposNow.indexOf(r) === -1) {
          reposNow.push(r);
        }
        return m;
      });
      var cleaned = raw;

      busy = true;
      sendBtn.disabled = true;
      if (forcedText == null) { inputEl.value = ''; autoGrow(); }
      closeAllPopovers();
      appendUser(raw, reposNow);

      var holder = document.createElement('div');
      holder.className = 'ds-msg-ai';
      var liveTrace = [];
      var liveStatus = 'Connecting to Deep Search…';
      var liveCites = [];

      function paintLive() {
        var grp = liveTrace.length
          ? buildToolsGroupHtml(liveTrace, null, true, 'Investigating · ' + liveTrace.length + ' tool call' + (liveTrace.length === 1 ? '' : 's'))
          : '';
        holder.innerHTML = aiHeaderHtml() + grp + '<div class="ds-live-status"><span class="sgc-spinner"></span><span>' + esc(liveStatus) + '</span></div>';
        scrollBottom();
      }

      msgsEl.appendChild(holder);
      paintLive();

      fetch('/api/intel/chat/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Accept': 'text/event-stream' },
        body: JSON.stringify({
          chat_id: currentChatId,
          message: cleaned,
          history: history,
          repos: reposNow,
          model: selectedModel,
        }),
      })
        .then(function (resp) {
          var ct = (resp.headers.get('Content-Type') || '').toLowerCase();
          if (!resp.ok || ct.indexOf('text/event-stream') === -1) {
            return resp.text().then(function (txt) {
              var msg = 'HTTP ' + resp.status;
              try {
                var j = JSON.parse(txt);
                if (j && j.error) msg = j.error;
              } catch (e) {
                var clean = txt.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
                msg += clean ? (' — ' + clean.slice(0, 220)) : ' (non-JSON response from gateway)';
              }
              throw new Error(msg);
            });
          }

          var reader = resp.body.getReader();
          var dec = new TextDecoder();
          var buf = '';
          var gotFinal = false;

          function handleEvent(evName, data) {
            if (evName === 'meta') {
              currentChatId = data.chat_id || currentChatId;
              if (titleEl && data.title) titleEl.textContent = data.title;
              updateUrl(currentChatId);
              refreshHistory();
            } else if (evName === 'status') {
              liveStatus = data.text || liveStatus;
              paintLive();
            } else if (evName === 'tool_start') {
              liveTrace.push({
                index: data.index, tool: data.tool, args: data.args,
                summary: data.summary, _running: true, status: 'running',
              });
              liveStatus = 'Running ' + data.tool + '…';
              paintLive();
            } else if (evName === 'tool_end') {
              var matched = false;
              for (var k = 0; k < liveTrace.length; k++) {
                if (liveTrace[k].index === data.index) {
                  liveTrace[k] = data;
                  matched = true;
                  break;
                }
              }
              if (!matched) liveTrace.push(data);
              if (Array.isArray(data.citations)) liveCites = data.citations;
              liveStatus = 'Reviewing ' + data.tool + ' output…';
              paintLive();
            } else if (evName === 'answer') {
              gotFinal = true;
              renderAiResponse(holder, data, false);
              history.push({ role: 'user', content: cleaned });
              if (data.answer) history.push({ role: 'assistant', content: data.answer });
              if (history.length > 16) history = history.slice(-16);
              refreshHistory();
            } else if (evName === 'error') {
              gotFinal = true;
              renderAiResponse(holder, {
                trace: data.trace || liveTrace,
                citations: data.citations || liveCites,
                error: data.error || 'Chat request failed',
                tool_ms: data.tool_ms || 0,
                total_ms: data.total_ms || 0,
                model: selectedModel,
                retry_text: raw,
              }, true);
              refreshHistory();
            }
          }

          function pump() {
            return reader.read().then(function (chunk) {
              if (chunk.done) {
                if (!gotFinal) {
                  // Recover from persisted DB if server finished right as socket closed
                  if (currentChatId) {
                    return fetch('/api/intel/chats/' + encodeURIComponent(currentChatId))
                      .then(function (cr) { return cr.ok ? cr.json() : null; })
                      .then(function (ch) {
                        var lastM = ch && ch.messages && ch.messages[ch.messages.length - 1];
                        if (lastM && lastM.role === 'assistant' && lastM.content) {
                          renderAiResponse(holder, lastM, false);
                          refreshHistory();
                          return;
                        }
                        renderAiResponse(holder, {
                          trace: liveTrace,
                          citations: liveCites,
                          error: 'Connection interrupted before the final answer finished (the service may have restarted).',
                          retry_text: raw,
                        }, liveTrace.length > 0);
                      })
                      .catch(function () {
                        renderAiResponse(holder, {
                          trace: liveTrace,
                          citations: liveCites,
                          error: 'Stream ended before final answer was received.',
                          retry_text: raw,
                        }, liveTrace.length > 0);
                      });
                  }
                  renderAiResponse(holder, {
                    trace: liveTrace,
                    citations: liveCites,
                    error: 'Stream ended before final answer was received.',
                    retry_text: raw,
                  }, true);
                }
                return;
              }
              buf += dec.decode(chunk.value, { stream: true });
              var sep;
              while ((sep = buf.indexOf('\n\n')) !== -1) {
                var block = buf.slice(0, sep);
                buf = buf.slice(sep + 2);
                var evName = 'message';
                var dataStr = '';
                block.split('\n').forEach(function (ln) {
                  if (ln.indexOf('event: ') === 0) evName = ln.slice(7).trim();
                  else if (ln.indexOf('data: ') === 0) dataStr += ln.slice(6);
                });
                if (dataStr) {
                  try { handleEvent(evName, JSON.parse(dataStr)); } catch (e) {}
                }
              }
              return pump();
            });
          }
          return pump();
        })
        .catch(function (err) {
          renderAiResponse(holder, {
            trace: liveTrace,
            citations: liveCites,
            error: 'Request failed: ' + (err && err.message ? err.message : String(err)),
            retry_text: raw,
          }, liveTrace.length > 0);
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
        resetConversation();
      }
    });
    if (sbNew) sbNew.addEventListener('click', resetConversation);
    app.querySelectorAll('[data-q]').forEach(function (b) {
      b.addEventListener('click', function () { sendQuery(b.getAttribute('data-q')); });
    });

    placeComposer(false);
    refreshHistory();
    var initCid = currentChatId;
    try {
      var qp = new URLSearchParams(window.location.search);
      if (!initCid && qp.get('chat')) initCid = qp.get('chat');
    } catch (e) {}
    if (initCid) {
      loadChat(initCid);
    } else if (app.dataset.initialQ && app.dataset.initialQ.trim()) {
      sendQuery(app.dataset.initialQ.trim());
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

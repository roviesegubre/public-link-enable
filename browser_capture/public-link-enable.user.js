// ==UserScript==
// @name         Public Link Enable — Save to Workspace
// @namespace    https://github.com/roviesegubre/public-link-enable
// @version      0.5.0
// @description  1-tap capture of signed-in Gemini, ChatGPT, and Claude share links to Google Drive Docs and Google Tasks via Apps Script (bypasses Trusted Types CSP & CORS).
// @author       roviesegubre
// @match        https://gemini.google.com/*
// @match        https://share.gemini.google/*
// @match        https://chatgpt.com/share/*
// @match        https://claude.ai/share/*
// @grant        GM_xmlhttpRequest
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_registerMenuCommand
// @connect      script.google.com
// @connect      script.googleusercontent.com
// @run-at       document-idle
// ==/UserScript==

(function () {
  'use strict';

  const BUTTON_ID = 'ple-save-workspace-btn';

  function cleanText(node) {
    if (!node) return '';
    return (node.innerText || node.textContent || '')
      .split(/\r?\n/)
      .map((line) => line.replace(/\s+/g, ' ').trim())
      .filter(Boolean)
      .join('\n');
  }

  function extractPage() {
    const geminiNodes = Array.from(document.querySelectorAll('user-query, model-response'));
    let turns = geminiNodes
      .map((node) => ({
        role: node.tagName.toLowerCase() === 'user-query' ? 'User' : 'Gemini',
        text: cleanText(node)
      }))
      .filter((t) => t.text);

    if (!turns.length) {
      turns = Array.from(document.querySelectorAll('[data-message-author-role]'))
        .map((node) => ({
          role: node.getAttribute('data-message-author-role') === 'user' ? 'User' : 'Assistant',
          text: cleanText(node)
        }))
        .filter((t) => t.text);
    }

    const content = turns.length
      ? turns.map((t) => '### ' + t.role + '\n\n' + t.text).join('\n\n')
      : cleanText(document.querySelector('main') || document.querySelector('article') || document.body);

    const h1 = cleanText(document.querySelector('h1'));
    const title = (h1 || document.title || location.href).replace(/\s+/g, ' ').trim().slice(0, 200);

    return {
      url: location.href,
      sourceType: location.hostname.includes('gemini') ? 'gemini_share' : 'chat_share',
      title,
      excerpt: content.replace(/\s+/g, ' ').trim().slice(0, 500),
      turns,
      content,
      createDriveDoc: true,
      createTask: true,
      sendChat: true
    };
  }

  function getOrPromptEndpoint(forcePrompt) {
    let endpoint = String(GM_getValue('ple_endpoint', '') || '').trim();
    if (forcePrompt || !endpoint || !endpoint.startsWith('https://script.google.com/')) {
      const entered = window.prompt(
        'Paste your Apps Script Web App URL (ends with /exec — saved once):',
        endpoint
      );
      if (!entered || !entered.trim()) {
        return '';
      }
      endpoint = entered.trim();
      GM_setValue('ple_endpoint', endpoint);
    }
    return endpoint;
  }

  if (typeof GM_registerMenuCommand === 'function') {
    GM_registerMenuCommand('Set Apps Script Web App URL', () => {
      getOrPromptEndpoint(true);
    });
    GM_registerMenuCommand('Set Shared Secret (optional)', () => {
      const current = String(GM_getValue('ple_secret', '') || '');
      const entered = window.prompt('Optional BRIDGE_SHARED_SECRET (leave blank if unused):', current);
      if (entered !== null) {
        GM_setValue('ple_secret', entered.trim());
      }
    });
  }

  function setButtonState(btn, label, bg) {
    btn.textContent = label;
    btn.style.backgroundColor = bg;
  }

  function handleSave(btn) {
    const endpoint = getOrPromptEndpoint(false);
    if (!endpoint) {
      return;
    }

    const payload = extractPage();
    const secret = String(GM_getValue('ple_secret', '') || '').trim();
    if (secret) {
      payload.secret = secret;
    }

    btn.disabled = true;
    setButtonState(btn, 'Saving...', '#475569');

    GM_xmlhttpRequest({
      method: 'POST',
      url: endpoint,
      headers: { 'Content-Type': 'text/plain;charset=utf-8' },
      data: JSON.stringify(payload),
      onload: function (res) {
        btn.disabled = false;
        try {
          const parsed = JSON.parse(res.responseText || '{}');
          if (parsed && parsed.ok) {
            setButtonState(btn, 'Saved to Drive ✓', '#16a34a');
            setTimeout(() => setButtonState(btn, 'Save to Workspace', '#1a73e8'), 4000);
          } else {
            const msg = (parsed && parsed.error) || 'HTTP ' + res.status;
            setButtonState(btn, 'Save failed', '#dc2626');
            window.alert('Public Link Enable error: ' + msg);
            setTimeout(() => setButtonState(btn, 'Save to Workspace', '#1a73e8'), 3500);
          }
        } catch (err) {
          setButtonState(btn, 'Save failed', '#dc2626');
          window.alert('Unexpected response (HTTP ' + res.status + '). Make sure Web App access is Anyone and authorize() was run.');
          setTimeout(() => setButtonState(btn, 'Save to Workspace', '#1a73e8'), 3500);
        }
      },
      onerror: function () {
        btn.disabled = false;
        setButtonState(btn, 'Network error', '#dc2626');
        window.alert('Network error sending to Apps Script Web App.');
        setTimeout(() => setButtonState(btn, 'Save to Workspace', '#1a73e8'), 3500);
      }
    });
  }

  function mountButton() {
    if (document.getElementById(BUTTON_ID)) return;
    if (!document.body) return;

    const btn = document.createElement('button');
    btn.id = BUTTON_ID;
    btn.type = 'button';
    btn.textContent = 'Save to Workspace';
    btn.style.position = 'fixed';
    btn.style.right = '14px';
    btn.style.bottom = '76px';
    btn.style.zIndex = '2147483647';
    btn.style.padding = '10px 14px';
    btn.style.borderRadius = '999px';
    btn.style.border = '0';
    btn.style.backgroundColor = '#1a73e8';
    btn.style.color = '#ffffff';
    btn.style.fontFamily = 'system-ui, -apple-system, sans-serif';
    btn.style.fontSize = '13px';
    btn.style.fontWeight = '600';
    btn.style.boxShadow = '0 4px 14px rgba(0,0,0,0.35)';
    btn.style.cursor = 'pointer';

    btn.addEventListener('click', () => handleSave(btn));
    document.body.appendChild(btn);
  }

  mountButton();
  setInterval(mountButton, 2000);
})();

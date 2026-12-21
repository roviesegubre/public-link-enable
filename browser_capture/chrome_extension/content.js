/* Content script: extracts full rendered conversation or research content from the active tab. */

(function () {
  const ACTION_REGEX = /^(?:[-*•]\s*\[[ ]\]|\[\s*\]|TODO:|ACTION:|NEXT STEP:)\s*(.+)$/i;

  function readNodeText(node) {
    if (!node) return '';
    const raw = typeof node.innerText === 'string' ? node.innerText : node.textContent || '';
    return raw
      .split(/\r?\n/)
      .map((line) => line.replace(/\s+/g, ' ').trim())
      .filter(Boolean)
      .join('\n');
  }

  function classifySourceType(url) {
    try {
      const host = new URL(url).hostname.toLowerCase();
      if (host === 'share.gemini.google' || host === 'gemini.google.com' || host === 'g.co') {
        return 'gemini_share';
      }
      if (host === 'chatgpt.com' || host === 'chat.openai.com') return 'chatgpt_share';
      if (host === 'claude.ai') return 'claude_share';
      if (host === 'docs.google.com') return 'google_doc';
    } catch {
      return 'web_article';
    }
    return 'web_article';
  }

  function extractActionItems(text) {
    const seen = new Set();
    const items = [];
    for (const rawLine of String(text || '').split(/\r?\n/)) {
      const match = rawLine.trim().match(ACTION_REGEX);
      if (!match) continue;
      const item = match[1].trim();
      const key = item.toLowerCase();
      if (item && !seen.has(key)) {
        seen.add(key);
        items.push(item);
        if (items.length >= 12) break;
      }
    }
    return items;
  }

  function captureActivePage() {
    const url = window.location.href;
    const sourceType = classifySourceType(url);

    let turns = [];
    const geminiNodes = Array.from(document.querySelectorAll('user-query, model-response'));
    if (geminiNodes.length) {
      turns = geminiNodes
        .map((node) => ({
          role: node.tagName.toLowerCase() === 'user-query' ? 'User' : 'Gemini',
          text: readNodeText(node)
        }))
        .filter((t) => t.text);
    } else {
      const roleNodes = Array.from(document.querySelectorAll('[data-message-author-role]'));
      if (roleNodes.length) {
        turns = roleNodes
          .map((node) => {
            const r = (node.getAttribute('data-message-author-role') || 'Message').toLowerCase();
            return {
              role: r === 'user' ? 'User' : r === 'assistant' ? 'Assistant' : r,
              text: readNodeText(node)
            };
          })
          .filter((t) => t.text);
      }
    }

    let content = '';
    if (turns.length) {
      content = turns.map((t) => `### ${t.role}\n\n${t.text}`).join('\n\n');
    } else {
      const container = document.querySelector('main') || document.querySelector('article') || document.body;
      content = readNodeText(container);
    }

    const h1Text = readNodeText(document.querySelector('h1'));
    const docTitle = String(document.title || '').replace(/^[\u200e\u200f]+/, '').trim();
    const isGeneric = /^(gemini|gemini - direct access to google ai|chatgpt|claude)$/i.test(docTitle);
    const firstUser = (turns.find((t) => t.role === 'User') || {}).text || '';
    const firstUserLine = firstUser.split('\n')[0] || '';
    const title = (h1Text || (!isGeneric && docTitle) || firstUserLine || url)
      .replace(/\s+/g, ' ')
      .trim()
      .slice(0, 200);

    return {
      url,
      sourceType,
      title,
      excerpt: content.replace(/\s+/g, ' ').trim().slice(0, 500),
      turns,
      content,
      actionItems: extractActionItems(content)
    };
  }

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg && msg.type === 'CAPTURE_PAGE') {
      sendResponse({ ok: true, payload: captureActivePage() });
    }
  });
})();

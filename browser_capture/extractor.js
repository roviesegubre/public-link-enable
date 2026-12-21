/**
 * Shared DOM extractor for full multi-turn Gemini, ChatGPT, Claude, and research pages.
 * Runs inside the user's already-signed-in browser (Chrome Extension or Bookmarklet)
 * so Google's sign-in gate on share.gemini.google / gemini.google.com is bypassed naturally.
 */

const ACTION_REGEX = /^(?:[-*•]\s*\[[ ]\]|\[\s*\]|TODO:|ACTION:|NEXT STEP:)\s*(.+)$/i;

export function classifySourceType(url) {
  let host = '';
  let path = '';
  try {
    const parsed = new URL(url);
    host = parsed.hostname.toLowerCase();
    path = parsed.pathname.toLowerCase();
  } catch {
    return 'web_article';
  }
  if (host === 'share.gemini.google' || host === 'gemini.google.com' || host === 'g.co') {
    return 'gemini_share';
  }
  if (host === 'chatgpt.com' || host === 'chat.openai.com') {
    return 'chatgpt_share';
  }
  if (host === 'claude.ai') {
    return 'claude_share';
  }
  if (host === 'docs.google.com' && path.includes('/document/d/')) {
    return 'google_doc';
  }
  return 'web_article';
}

export function extractActionItems(text, limit = 12) {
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
      if (items.length >= limit) break;
    }
  }
  return items;
}

function readNodeText(node) {
  if (!node) return '';
  const raw = typeof node.innerText === 'string' ? node.innerText : node.textContent || '';
  return raw
    .split(/\r?\n/)
    .map((line) => line.replace(/\s+/g, ' ').trim())
    .filter(Boolean)
    .join('\n');
}

function extractGeminiTurns(doc) {
  const nodes = Array.from(doc.querySelectorAll('user-query, model-response'));
  const turns = [];
  for (const node of nodes) {
    const tag = (node.tagName || '').toLowerCase();
    const text = readNodeText(node);
    if (!text) continue;
    turns.push({
      role: tag === 'user-query' ? 'User' : 'Gemini',
      text
    });
  }
  return turns;
}

function extractAuthorRoleTurns(doc) {
  const nodes = Array.from(doc.querySelectorAll('[data-message-author-role]'));
  const turns = [];
  for (const node of nodes) {
    const rawRole = (node.getAttribute('data-message-author-role') || 'Message').toLowerCase();
    const text = readNodeText(node);
    if (!text) continue;
    const role = rawRole === 'user' ? 'User' : rawRole === 'assistant' ? 'Assistant' : rawRole;
    turns.push({ role, text });
  }
  return turns;
}

export function extractPagePayload(doc, locationHref) {
  const url = locationHref || (doc.location && doc.location.href) || '';
  const sourceType = classifySourceType(url);

  let turns = extractGeminiTurns(doc);
  if (!turns.length) {
    turns = extractAuthorRoleTurns(doc);
  }

  let content = '';
  if (turns.length) {
    content = turns.map((t) => `### ${t.role}\n\n${t.text}`).join('\n\n');
  } else {
    const container =
      doc.querySelector('main') || doc.querySelector('article') || doc.body || doc.documentElement;
    content = readNodeText(container);
  }

  const h1Text = readNodeText(doc.querySelector('h1'));
  const docTitle = String(doc.title || '')
    .replace(/^[\u200e\u200f]+/, '')
    .trim();
  const isGenericTitle = /^(gemini|gemini - direct access to google ai|chatgpt|claude)$/i.test(
    docTitle
  );
  const firstUserLine = turns.find((t) => t.role === 'User')?.text.split('\n')[0] || '';
  const title = (h1Text || (!isGenericTitle && docTitle) || firstUserLine || url || 'Captured Page')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 200);

  const excerpt = content.replace(/\s+/g, ' ').trim().slice(0, 500);
  const actionItems = extractActionItems(content);

  return {
    url,
    sourceType,
    title,
    excerpt,
    turns,
    content,
    actionItems
  };
}

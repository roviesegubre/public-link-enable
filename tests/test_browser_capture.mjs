import assert from 'node:assert/strict';
import test from 'node:test';

import {
  classifySourceType,
  extractActionItems,
  extractPagePayload
} from '../browser_capture/extractor.js';

function makeNode(tagName, text, attrs = {}) {
  return {
    tagName,
    innerText: text,
    textContent: text,
    getAttribute(name) {
      return attrs[name] ?? null;
    }
  };
}

function makeFakeDocument({ title = '', h1 = null, geminiNodes = [], roleNodes = [], main = null }) {
  return {
    title,
    body: main || makeNode('BODY', ''),
    querySelector(selector) {
      if (selector === 'h1') return h1;
      if (selector === 'main') return main;
      if (selector === 'article') return null;
      return null;
    },
    querySelectorAll(selector) {
      if (selector === 'user-query, model-response') return geminiNodes;
      if (selector === '[data-message-author-role]') return roleNodes;
      return [];
    }
  };
}

test('classifySourceType recognizes Gemini, ChatGPT, Claude, Docs, and web', () => {
  assert.equal(classifySourceType('https://share.gemini.google/me3qRX5WK5oo'), 'gemini_share');
  assert.equal(classifySourceType('https://gemini.google.com/app/abc123'), 'gemini_share');
  assert.equal(classifySourceType('https://chatgpt.com/share/xyz'), 'chatgpt_share');
  assert.equal(classifySourceType('https://claude.ai/share/xyz'), 'claude_share');
  assert.equal(classifySourceType('https://docs.google.com/document/d/123/edit'), 'google_doc');
  assert.equal(classifySourceType('https://example.com/research'), 'web_article');
});

test('extractPagePayload captures multi-turn Gemini conversation and action items', () => {
  const doc = makeFakeDocument({
    title: '\u200eGemini - direct access to Google AI',
    h1: makeNode('H1', 'Grid Battery Deep Dive'),
    geminiNodes: [
      makeNode('USER-QUERY', 'Compare LFP and sodium-ion storage costs.'),
      makeNode(
        'MODEL-RESPONSE',
        'LFP leads utility-scale deployments.\nTODO: Confirm 2026 pack pricing\n- [ ] Share with ops team'
      )
    ]
  });

  const payload = extractPagePayload(doc, 'https://share.gemini.google/me3qRX5WK5oo');
  assert.equal(payload.sourceType, 'gemini_share');
  assert.equal(payload.title, 'Grid Battery Deep Dive');
  assert.equal(payload.turns.length, 2);
  assert.equal(payload.turns[0].role, 'User');
  assert.equal(payload.turns[1].role, 'Gemini');
  assert.deepEqual(payload.actionItems, ['Confirm 2026 pack pricing', 'Share with ops team']);
  assert.ok(payload.content.includes('### User'));
  assert.ok(payload.content.includes('### Gemini'));
});

test('extractPagePayload falls back to data-message-author-role and main content', () => {
  const chatgptDoc = makeFakeDocument({
    title: 'Architecture Review',
    roleNodes: [
      makeNode('DIV', 'How should we cache responses?', { 'data-message-author-role': 'user' }),
      makeNode('DIV', 'Use a short TTL with stale-while-revalidate.', {
        'data-message-author-role': 'assistant'
      })
    ]
  });
  const chatPayload = extractPagePayload(chatgptDoc, 'https://chatgpt.com/share/abc');
  assert.equal(chatPayload.turns.length, 2);
  assert.equal(chatPayload.turns[1].role, 'Assistant');

  const articleDoc = makeFakeDocument({
    title: 'Research Summary',
    main: makeNode('MAIN', 'Key findings from the benchmark.\nACTION: Update deck')
  });
  const articlePayload = extractPagePayload(articleDoc, 'https://example.com/paper');
  assert.equal(articlePayload.turns.length, 0);
  assert.deepEqual(extractActionItems(articlePayload.content), ['Update deck']);
});

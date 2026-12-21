/**
 * Google Apps Script companion for public-link-enable.
 *
 * Setup:
 * 1. Open https://script.google.com and create a new project.
 * 2. Paste this file into Code.gs.
 * 3. In "Services" (+), enable the "Google Tasks API" (identifier: Tasks).
 * 4. Optional: in Project Settings -> Script Properties, set:
 *    - GOOGLE_CHAT_WEBHOOK_URL (for outgoing Space notifications)
 *    - GOOGLE_TASKS_LIST_ID (defaults to "@default")
 * 5. Optional: deploy as a Google Chat App so pasting a public link in Chat
 *    automatically reads it, replies with a summary card, and saves a Google Task.
 */

const URL_PATTERN = /https?:\/\/[^\s<>()"']+/g;
const GOOGLE_DOC_PATTERN = /\/document\/d\/([a-zA-Z0-9_-]+)/;

/**
 * Google Chat App handler: triggers when someone sends a message containing a public link.
 */
function onMessage(event) {
  const rawText = (event && event.message && (event.message.argumentText || event.message.text)) || '';
  const urls = extractPublicUrls_(rawText);
  if (!urls.length) {
    return {
      text: 'Paste a public link (chat share, Google Doc, or research page) and I will read it and add it to Google Tasks.'
    };
  }

  const doc = readPublicLink(urls[0]);
  const task = saveLinkAsGoogleTask(doc);
  return buildChatCard_(doc, task);
}

/**
 * Manual or Web App helper: reads a public link, creates a Google Task,
 * and optionally posts to a configured Google Chat Incoming Webhook.
 */
function ingestPublicLink(url) {
  const doc = readPublicLink(url);
  const task = saveLinkAsGoogleTask(doc);
  const webhookUrl = PropertiesService.getScriptProperties().getProperty('GOOGLE_CHAT_WEBHOOK_URL');
  let chatResult = null;
  if (webhookUrl) {
    const resp = UrlFetchApp.fetch(webhookUrl, {
      method: 'post',
      contentType: 'application/json',
      payload: JSON.stringify(buildChatCard_(doc, task)),
      muteHttpExceptions: true
    });
    chatResult = { statusCode: resp.getResponseCode(), body: resp.getContentText() };
  }
  return { document: doc, task: task, chat: chatResult };
}

/**
 * Fetches a public http(s) URL and extracts title and readable text excerpt.
 */
function readPublicLink(url) {
  if (!/^https?:\/\//i.test(url)) {
    throw new Error('Only public http:// and https:// links are supported.');
  }

  let fetchUrl = url;
  const docMatch = url.match(GOOGLE_DOC_PATTERN);
  if (url.indexOf('docs.google.com') !== -1 && docMatch) {
    fetchUrl = 'https://docs.google.com/document/d/' + docMatch[1] + '/export?format=txt';
  }

  const response = UrlFetchApp.fetch(fetchUrl, {
    followRedirects: true,
    muteHttpExceptions: true,
    headers: {
      'User-Agent': 'public-link-enable-apps-script/0.2'
    }
  });

  const code = response.getResponseCode();
  if (code < 200 || code >= 300) {
    throw new Error('HTTP ' + code + ' fetching public link: ' + url);
  }

  const body = response.getContentText('UTF-8') || '';
  const contentType = (response.getHeaders()['Content-Type'] || '').toLowerCase();
  let title = url;
  let excerpt = '';

  if (contentType.indexOf('html') !== -1 || body.slice(0, 500).toLowerCase().indexOf('<html') !== -1) {
    const ogTitle = body.match(/<meta[^>]+property=["']og:title["'][^>]+content=["']([^"']+)["']/i);
    const titleTag = body.match(/<title[^>]*>([\s\S]*?)<\/title>/i);
    title = cleanWhitespace_((ogTitle && ogTitle[1]) || (titleTag && titleTag[1]) || url);

    const stripped = body
      .replace(/<(script|style|noscript|svg|nav|footer)[\s\S]*?<\/\1>/gi, ' ')
      .replace(/<[^>]+>/g, ' ');
    excerpt = cleanWhitespace_(stripped).slice(0, 500);
  } else {
    const lines = body.split(/\r?\n/).map(cleanWhitespace_).filter(Boolean);
    title = (lines[0] || url).slice(0, 120);
    excerpt = lines.join(' ').slice(0, 500);
  }

  return { url: url, fetchUrl: fetchUrl, title: title, excerpt: excerpt };
}

/**
 * Creates a Google Task via the Advanced Google Tasks Service.
 */
function saveLinkAsGoogleTask(doc) {
  const listId =
    PropertiesService.getScriptProperties().getProperty('GOOGLE_TASKS_LIST_ID') || '@default';
  const notes = ['Source: ' + doc.url, '', 'Summary:', doc.excerpt || '(No text excerpt)'].join('\n');
  return Tasks.Tasks.insert({ title: doc.title.slice(0, 1024), notes: notes }, listId);
}

function buildChatCard_(doc, task) {
  const widgets = [];
  if (doc.excerpt) {
    widgets.push({ textParagraph: { text: doc.excerpt } });
  }
  if (task && task.title) {
    widgets.push({
      decoratedText: {
        topLabel: 'Google Task Created',
        text: task.title,
        wrapText: true
      }
    });
  }
  widgets.push({
    buttonList: {
      buttons: [{ text: 'Open Public Link', onClick: { openLink: { url: doc.url } } }]
    }
  });

  return {
    text: doc.title + ' — ' + doc.url,
    cardsV2: [
      {
        cardId: 'public-link-card',
        card: {
          header: { title: doc.title.slice(0, 200), subtitle: 'Public Link Reader' },
          sections: [{ widgets: widgets }]
        }
      }
    ]
  };
}

function extractPublicUrls_(text) {
  const matches = text.match(URL_PATTERN) || [];
  return matches.map(function (m) {
    return m.replace(/[.,;:!?)\]}]+$/, '');
  });
}

function cleanWhitespace_(text) {
  return String(text || '').replace(/\s+/g, ' ').trim();
}

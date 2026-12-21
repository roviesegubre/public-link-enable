/**
 * Google Apps Script Web App & Workspace Bridge for public-link-enable.
 *
 * Zero OAuth token management: runs natively as your Google account with permanent
 * access to Google Drive, Google Docs, and Google Tasks.
 *
 * Setup (2 minutes):
 * 1. Open https://script.google.com and create a new project.
 * 2. Paste this file into Code.gs.
 * 3. In "Services" (+), enable the "Google Tasks API" (identifier: Tasks).
 * 4. Optional: in Project Settings -> Script Properties, set:
 *    - BRIDGE_SHARED_SECRET      (recommended: random secret checked on doPost)
 *    - GOOGLE_DRIVE_FOLDER_ID    (folder ID for archived Google Docs)
 *    - GOOGLE_TASKS_LIST_ID      (defaults to "@default")
 *    - GOOGLE_CHAT_WEBHOOK_URL   (Space Incoming Webhook for Chat cards)
 * 5. Click Deploy -> New deployment -> Web app:
 *    - Execute as: Me
 *    - Who has access: Anyone (protected by BRIDGE_SHARED_SECRET)
 *    Copy the Web App URL into the Chrome Extension or bookmarklet.html.
 */

const URL_PATTERN = /https?:\/\/[^\s<>()"']+/g;
const GOOGLE_DOC_PATTERN = /\/document\/d\/([a-zA-Z0-9_-]+)/;

/**
 * Healthcheck endpoint for GET requests to the deployed Web App.
 */
function doGet() {
  return jsonResponse_({
    ok: true,
    service: 'public-link-enable',
    message: 'POST a captured conversation or public link payload to this Web App URL.'
  });
}

/**
 * Receives captured conversations from the Chrome Extension / Bookmarklet
 * (sent as text/plain or application/json to avoid CORS preflight) and
 * archives them to Google Drive Doc, Google Tasks, and Google Chat.
 */
function doPost(e) {
  try {
    const raw = (e && e.postData && e.postData.contents) || '{}';
    const payload = JSON.parse(raw);

    const expectedSecret = PropertiesService.getScriptProperties().getProperty(
      'BRIDGE_SHARED_SECRET'
    );
    if (expectedSecret && payload.secret !== expectedSecret) {
      return jsonResponse_({ ok: false, error: 'Unauthorized: invalid BRIDGE_SHARED_SECRET.' });
    }

    const doc = normalizeIncomingDocument_(payload);
    const shouldDrive = payload.createDriveDoc !== false;
    const shouldTask = payload.createTask !== false;
    const shouldChat = payload.sendChat !== false;

    const driveDoc = shouldDrive ? archiveDocumentToGoogleDoc_(doc) : null;
    const task = shouldTask ? saveLinkAsGoogleTask(doc, driveDoc, payload.due || null) : null;
    const chat = shouldChat ? postToGoogleChatWebhook_(doc, task, driveDoc) : null;

    return jsonResponse_({
      ok: true,
      title: doc.title,
      url: doc.url,
      driveDoc: driveDoc,
      task: task ? { id: task.id, title: task.title } : null,
      chat: chat
    });
  } catch (err) {
    return jsonResponse_({ ok: false, error: String(err && err.message ? err.message : err) });
  }
}

/**
 * Google Chat App handler: triggers when someone sends a message containing a public link.
 */
function onMessage(event) {
  const rawText = (event && event.message && (event.message.argumentText || event.message.text)) || '';
  const urls = extractPublicUrls_(rawText);
  if (!urls.length) {
    return {
      text: 'Paste a public link (or use the browser extension for Gemini chats) to archive it to Drive, Chat, and Tasks.'
    };
  }

  const doc = readPublicLink(urls[0]);
  const driveDoc = archiveDocumentToGoogleDoc_(doc);
  const task = saveLinkAsGoogleTask(doc, driveDoc, null);
  return buildChatCard_(doc, task, driveDoc);
}

/**
 * Manual helper: reads a static/Google Doc public link and routes to Drive, Tasks, and Chat.
 */
function ingestPublicLink(url) {
  const doc = readPublicLink(url);
  const driveDoc = archiveDocumentToGoogleDoc_(doc);
  const task = saveLinkAsGoogleTask(doc, driveDoc, null);
  const chat = postToGoogleChatWebhook_(doc, task, driveDoc);
  return { document: doc, driveDoc: driveDoc, task: task, chat: chat };
}

/**
 * Normalizes either a pre-captured browser payload or fetches a public URL directly.
 */
function normalizeIncomingDocument_(payload) {
  const url = String(payload.url || '').trim();
  const hasCapturedBody =
    (Array.isArray(payload.turns) && payload.turns.length > 0) ||
    Boolean(payload.content && String(payload.content).trim());

  if (hasCapturedBody) {
    const turns = Array.isArray(payload.turns) ? payload.turns : [];
    const content = String(
      payload.content ||
        turns
          .map(function (t) {
            return '### ' + (t.role || 'Message') + '\n\n' + (t.text || '');
          })
          .join('\n\n')
    ).trim();
    const title = cleanWhitespace_(payload.title || url || 'Captured Conversation').slice(0, 200);
    const excerpt = cleanWhitespace_(payload.excerpt || content).slice(0, 500);
    const actionItems = Array.isArray(payload.actionItems) ? payload.actionItems.slice(0, 12) : [];
    return {
      url: url || 'https://gemini.google.com/',
      sourceType: String(payload.sourceType || 'gemini_share'),
      title: title,
      excerpt: excerpt,
      content: content,
      turns: turns,
      actionItems: actionItems
    };
  }

  if (!url) {
    throw new Error('Payload must include captured turns/content or a public url.');
  }
  return readPublicLink(url);
}

/**
 * Fetches a public http(s) URL (static HTML or public Google Doc) and extracts readable text.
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
    headers: { 'User-Agent': 'public-link-enable-apps-script/0.4' }
  });

  const code = response.getResponseCode();
  if (code < 200 || code >= 300) {
    throw new Error('HTTP ' + code + ' fetching public link: ' + url);
  }

  const body = response.getContentText('UTF-8') || '';
  const contentType = (response.getHeaders()['Content-Type'] || '').toLowerCase();
  let title = url;
  let content = '';

  if (contentType.indexOf('html') !== -1 || body.slice(0, 500).toLowerCase().indexOf('<html') !== -1) {
    const ogTitle = body.match(/<meta[^>]+property=["']og:title["'][^>]+content=["']([^"']+)["']/i);
    const titleTag = body.match(/<title[^>]*>([\s\S]*?)<\/title>/i);
    title = cleanWhitespace_((ogTitle && ogTitle[1]) || (titleTag && titleTag[1]) || url);

    const stripped = body
      .replace(/<(script|style|noscript|svg|nav|footer)[\s\S]*?<\/\1>/gi, ' ')
      .replace(/<[^>]+>/g, '\n');
    content = stripped
      .split(/\r?\n/)
      .map(cleanWhitespace_)
      .filter(Boolean)
      .join('\n');
  } else {
    const lines = body.split(/\r?\n/).map(cleanWhitespace_).filter(Boolean);
    title = (lines[0] || url).slice(0, 120);
    content = lines.join('\n');
  }

  return {
    url: url,
    fetchUrl: fetchUrl,
    sourceType: 'web_article',
    title: title,
    excerpt: cleanWhitespace_(content).slice(0, 500),
    content: content,
    turns: [],
    actionItems: []
  };
}

/**
 * Creates a full-text Google Doc in Drive so long conversations never get truncated
 * and can be read natively by any other Gemini chat or Task.
 */
function archiveDocumentToGoogleDoc_(doc) {
  const gdoc = DocumentApp.create(doc.title.slice(0, 180));
  const body = gdoc.getBody();
  body.appendParagraph(doc.title).setHeading(DocumentApp.ParagraphHeading.HEADING1);
  body.appendParagraph('Source URL: ' + doc.url);
  body.appendParagraph('Captured: ' + new Date().toISOString());

  if (doc.actionItems && doc.actionItems.length) {
    body.appendParagraph('Action Items').setHeading(DocumentApp.ParagraphHeading.HEADING2);
    doc.actionItems.forEach(function (item) {
      body.appendListItem(String(item));
    });
  }

  body.appendParagraph('Full Conversation / Content').setHeading(
    DocumentApp.ParagraphHeading.HEADING2
  );

  if (doc.turns && doc.turns.length) {
    doc.turns.forEach(function (turn) {
      body
        .appendParagraph(String(turn.role || 'Message'))
        .setHeading(DocumentApp.ParagraphHeading.HEADING3);
      body.appendParagraph(String(turn.text || ''));
    });
  } else if (doc.content) {
    body.appendParagraph(String(doc.content));
  }

  gdoc.saveAndClose();

  const folderId = PropertiesService.getScriptProperties().getProperty('GOOGLE_DRIVE_FOLDER_ID');
  if (folderId) {
    try {
      const file = DriveApp.getFileById(gdoc.getId());
      const folder = DriveApp.getFolderById(folderId);
      file.moveTo(folder);
    } catch (moveErr) {
      // Keep file in root Drive if folder ID is inaccessible.
    }
  }

  return { id: gdoc.getId(), name: gdoc.getName(), webViewLink: gdoc.getUrl() };
}

/**
 * Creates a Google Task via the Advanced Google Tasks Service.
 */
function saveLinkAsGoogleTask(doc, driveDoc, due) {
  const listId =
    PropertiesService.getScriptProperties().getProperty('GOOGLE_TASKS_LIST_ID') || '@default';
  const lines = ['Source: ' + doc.url];
  if (driveDoc && driveDoc.webViewLink) {
    lines.push('Full Archive (Google Doc): ' + driveDoc.webViewLink);
  }
  if (doc.excerpt) {
    lines.push('', 'Summary:', doc.excerpt);
  }
  if (doc.actionItems && doc.actionItems.length) {
    lines.push('', 'Action Items:');
    doc.actionItems.forEach(function (item) {
      lines.push('- ' + item);
    });
  }

  const taskBody = {
    title: doc.title.slice(0, 1024),
    notes: lines.join('\n').slice(0, 8000)
  };
  if (due) {
    taskBody.due = due.length === 10 ? due + 'T00:00:00.000Z' : due;
  }
  return Tasks.Tasks.insert(taskBody, listId);
}

function postToGoogleChatWebhook_(doc, task, driveDoc) {
  const webhookUrl = PropertiesService.getScriptProperties().getProperty(
    'GOOGLE_CHAT_WEBHOOK_URL'
  );
  if (!webhookUrl) {
    return null;
  }
  const resp = UrlFetchApp.fetch(webhookUrl, {
    method: 'post',
    contentType: 'application/json',
    payload: JSON.stringify(buildChatCard_(doc, task, driveDoc)),
    muteHttpExceptions: true
  });
  return { statusCode: resp.getResponseCode(), body: resp.getContentText().slice(0, 300) };
}

function buildChatCard_(doc, task, driveDoc) {
  const widgets = [];
  if (doc.excerpt) {
    widgets.push({ textParagraph: { text: doc.excerpt } });
  }
  if (doc.actionItems && doc.actionItems.length) {
    widgets.push({
      decoratedText: {
        topLabel: 'Detected Action Items',
        text: doc.actionItems
          .slice(0, 5)
          .map(function (i) {
            return '• ' + i;
          })
          .join('\n'),
        wrapText: true
      }
    });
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

  const buttons = [{ text: 'Open Public Link', onClick: { openLink: { url: doc.url } } }];
  if (driveDoc && driveDoc.webViewLink) {
    buttons.push({
      text: 'Open Full Google Doc',
      onClick: { openLink: { url: driveDoc.webViewLink } }
    });
  }
  widgets.push({ buttonList: { buttons: buttons } });

  return {
    text: doc.title + ' — ' + (driveDoc && driveDoc.webViewLink ? driveDoc.webViewLink : doc.url),
    cardsV2: [
      {
        cardId: 'public-link-card',
        card: {
          header: { title: doc.title.slice(0, 200), subtitle: 'Public Link Bridge' },
          sections: [{ widgets: widgets }]
        }
      }
    ]
  };
}

function jsonResponse_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(
    ContentService.MimeType.JSON
  );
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

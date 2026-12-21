const endpointEl = document.getElementById('endpoint');
const secretEl = document.getElementById('secret');
const driveEl = document.getElementById('opt-drive');
const taskEl = document.getElementById('opt-task');
const chatEl = document.getElementById('opt-chat');
const previewEl = document.getElementById('preview');
const statusEl = document.getElementById('status');
const sendBtn = document.getElementById('send-btn');

let capturedPayload = null;

function setStatus(html) {
  statusEl.innerHTML = html;
}

async function loadSettings() {
  const saved = await chrome.storage.sync.get([
    'endpoint',
    'secret',
    'createDriveDoc',
    'createTask',
    'sendChat'
  ]);
  if (saved.endpoint) endpointEl.value = saved.endpoint;
  if (saved.secret) secretEl.value = saved.secret;
  if (typeof saved.createDriveDoc === 'boolean') driveEl.checked = saved.createDriveDoc;
  if (typeof saved.createTask === 'boolean') taskEl.checked = saved.createTask;
  if (typeof saved.sendChat === 'boolean') chatEl.checked = saved.sendChat;
}

async function saveSettings() {
  await chrome.storage.sync.set({
    endpoint: endpointEl.value.trim(),
    secret: secretEl.value.trim(),
    createDriveDoc: driveEl.checked,
    createTask: taskEl.checked,
    sendChat: chatEl.checked
  });
}

async function captureCurrentTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !tab.id) {
    previewEl.textContent = 'No active tab found.';
    return;
  }
  try {
    const resp = await chrome.tabs.sendMessage(tab.id, { type: 'CAPTURE_PAGE' });
    if (resp && resp.ok && resp.payload) {
      capturedPayload = resp.payload;
      const turnsCount = (capturedPayload.turns || []).length;
      const chars = (capturedPayload.content || '').length;
      previewEl.textContent = `${capturedPayload.title} (${turnsCount} turns, ${chars.toLocaleString()} chars)`;
    } else {
      previewEl.textContent = 'Could not capture this page. Try reloading the tab.';
    }
  } catch {
    previewEl.textContent = 'Reload this tab once after installing the extension, then try again.';
  }
}

sendBtn.addEventListener('click', async () => {
  const endpoint = endpointEl.value.trim();
  if (!endpoint.startsWith('https://script.google.com/')) {
    setStatus('Enter your deployed Google Apps Script Web App URL (https://script.google.com/...).');
    return;
  }
  if (!capturedPayload) {
    await captureCurrentTab();
    if (!capturedPayload) return;
  }

  await saveSettings();
  sendBtn.disabled = true;
  setStatus('Sending full conversation to your Google Workspace…');

  try {
    const body = {
      ...capturedPayload,
      secret: secretEl.value.trim(),
      createDriveDoc: driveEl.checked,
      createTask: taskEl.checked,
      sendChat: chatEl.checked
    };
    // Send as text/plain to avoid CORS preflight with Google Apps Script Web Apps.
    const resp = await fetch(endpoint, {
      method: 'POST',
      headers: { 'Content-Type': 'text/plain;charset=utf-8' },
      body: JSON.stringify(body)
    });
    const data = await resp.json();
    if (!data.ok) {
      setStatus(`Error: ${data.error || 'Unknown Apps Script error'}`);
    } else {
      const parts = ['<strong>Sent to Workspace!</strong>'];
      if (data.driveDoc && data.driveDoc.webViewLink) {
        parts.push(
          `<br><a href="${data.driveDoc.webViewLink}" target="_blank" rel="noopener">Open Full Google Doc</a>`
        );
      }
      if (data.task && data.task.title) {
        parts.push(`<br>Google Task created: ${data.task.title}`);
      }
      setStatus(parts.join(''));
    }
  } catch (err) {
    setStatus(`Request failed: ${err && err.message ? err.message : String(err)}`);
  } finally {
    sendBtn.disabled = false;
  }
});

loadSettings();
captureCurrentTab();

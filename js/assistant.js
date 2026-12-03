/* QueueSmart Smart Assistant */
(function () {
  'use strict';

  if (!window.currentUser || currentUser.role !== 'student') return;

  const widget = document.createElement('div');
  widget.id = 'qs-assistant';

  widget.innerHTML = `
    <button id="qs-chat-toggle" aria-expanded="false"
      aria-controls="qs-chat-panel">
      <span>✦</span> Smart Assistant
    </button>

    <section id="qs-chat-panel"
      aria-label="QueueSmart Smart Assistant" hidden>

      <div class="qs-chat-header">
        <div>
          <strong>✦ QueueSmart Assistant</strong>
          <small>Smart student support</small>
        </div>
        <button id="qs-chat-close"
          aria-label="Close assistant">×</button>
      </div>

      <div id="qs-chat-messages"
        role="log" aria-live="polite">
        <div class="qs-message assistant">
          Hi! I'm your QueueSmart Assistant.
          I can help you find services, check waiting times,
          and track your queue position.
        </div>
      </div>

      <div class="qs-suggestions">
        <button type="button">
          What services are available?
        </button>
        <button type="button">
          What is my queue position?
        </button>
        <button type="button">
          Which queue has the shortest wait?
        </button>
      </div>

      <form id="qs-chat-form">
        <input id="qs-chat-input"
          type="text"
          placeholder="Ask me a question..."
          aria-label="Your question"
          maxlength="500"
          autocomplete="off"
          required>
        <button id="qs-chat-send" type="submit">
          Send
        </button>
      </form>

      <div class="qs-chat-footer">
        Rule-based assistant · Live queue information
      </div>
    </section>
  `;

  document.body.appendChild(widget);

  const toggle = document.getElementById('qs-chat-toggle');
  const panel = document.getElementById('qs-chat-panel');
  const close = document.getElementById('qs-chat-close');
  const messages = document.getElementById('qs-chat-messages');
  const form = document.getElementById('qs-chat-form');
  const input = document.getElementById('qs-chat-input');
  const send = document.getElementById('qs-chat-send');
  const suggestions = widget.querySelectorAll('.qs-suggestions button');

  let busy = false;

  function setOpen(open) {
    panel.hidden = !open;
    toggle.setAttribute('aria-expanded', String(open));

    if (open) {
      input.focus();
    } else {
      toggle.focus();
    }
  }

  toggle.addEventListener('click', () => {
    setOpen(panel.hidden);
  });

  close.addEventListener('click', () => {
    setOpen(false);
  });

  panel.addEventListener('keydown', event => {
    if (event.key === 'Escape') setOpen(false);
  });

  function scrollToBottom() {
    messages.scrollTop = messages.scrollHeight;
  }

  function addMessage(text, role) {
    const message = document.createElement('div');
    message.className = `qs-message ${role}`;
    message.textContent = text;

    messages.appendChild(message);
    scrollToBottom();

    return message;
  }

  function addServiceCard(service) {
    const card = document.createElement('div');
    card.className = 'qs-service-card';

    const name = document.createElement('strong');
    name.textContent = service.name;

    const status = document.createElement('div');
    status.className = service.open
      ? 'qs-status-open'
      : 'qs-status-closed';

    status.textContent = service.open
      ? '● Open'
      : '● Closed';

    const count = document.createElement('div');
    count.textContent = `${service.count} people waiting`;

    const wait = document.createElement('div');
    wait.textContent = service.open
      ? `Estimated wait: ${service.estimated_wait_minutes} minutes`
      : 'Estimated wait unavailable';

    card.append(name, status, count, wait);

    if (service.open && service.join_url) {
      const link = document.createElement('a');

      link.href = 'join-queue.html?service=' +
        encodeURIComponent(service.service_id);

      link.className = 'qs-join-link';
      link.textContent = 'View / Join Queue';

      card.appendChild(link);
    }

    messages.appendChild(card);
    scrollToBottom();
  }

  function setBusy(value) {
    busy = value;
    send.disabled = value;
    input.disabled = value;

    suggestions.forEach(button => {
      button.disabled = value;
    });
  }

  async function askQuestion(question) {
    question = question.trim();

    if (!question || busy) return;

    addMessage(question, 'student');
    input.value = '';
    setBusy(true);

    const loading = addMessage(
      'Checking queue information...',
      'assistant'
    );

    try {
      const response = await Api.post('/api/assistant', {
        question: question
      });

      loading.remove();

      addMessage(response.message, 'assistant');

      (response.services || []).forEach(addServiceCard);

    } catch (error) {
      loading.remove();

      addMessage(
        error.message ||
          'Unable to reach the assistant. Please try again.',
        'assistant'
      );

    } finally {
      setBusy(false);

      if (!panel.hidden) input.focus();

      scrollToBottom();
    }
  }

  form.addEventListener('submit', event => {
    event.preventDefault();
    askQuestion(input.value);
  });

  suggestions.forEach(button => {
    button.addEventListener('click', () => {
      askQuestion(button.textContent);
    });
  });

})();
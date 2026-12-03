'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const root = path.join(__dirname, '..');

const source = fs.readFileSync(
  path.join(root, 'js', 'assistant.js'),
  'utf8'
);

function element() {
  return {
    children: [],
    handlers: {},
    attributes: {},
    hidden: false,
    disabled: false,
    value: '',
    textContent: '',

    addEventListener(type, handler) {
      this.handlers[type] = handler;
    },

    fire(type, event = {}) {
      this.handlers[type]?.({
        preventDefault() {},
        ...event
      });
    },

    setAttribute(name, value) {
      this.attributes[name] = value;
    },

    appendChild(child) {
      child.parent = this;
      this.children.push(child);
    },

    append(...children) {
      children.forEach(child => this.appendChild(child));
    },

    remove() {
      if (this.parent) {
        this.parent.children =
          this.parent.children.filter(child => child !== this);
      }
    },

    focus() {
      this.focused = true;
    }
  };
}

function setup({ post, role = 'student' } = {}) {
  const elements = new Map();
  const calls = [];
  const body = element();
  const suggestion = element();

  suggestion.textContent = 'What services are available?';

  const context = {
    currentUser: { role },

    document: {
      body,

      getElementById(id) {
        return elements.get(id);
      },

      createElement() {
        const node = element();

        Object.defineProperty(node, 'innerHTML', {
          set(html) {
            for (const match of html.matchAll(/\bid="([^"]+)"/g)) {
              elements.set(match[1], element());
            }

            elements.get('qs-chat-panel').hidden = true;
          }
        });

        node.querySelectorAll = () => [suggestion];

        return node;
      }
    },

    Api: {
      async post(endpoint, data) {
        calls.push({
          endpoint,
          question: data.question
        });

        return post
          ? post(endpoint, data)
          : { message: 'Assistant response', services: [] };
      }
    }
  };

  context.window = context;

  vm.createContext(context);
  vm.runInContext(source, context);

  return {
    body,
    calls,
    suggestion,
    el: id => elements.get(id),

    messages: () =>
      elements.get('qs-chat-messages').children,

    submit(question) {
      elements.get('qs-chat-input').value = question;
      elements.get('qs-chat-form').fire('submit');
    },

    tick: () => new Promise(resolve => setImmediate(resolve))
  };
}

test('assistant opens and closes', () => {
  const t = setup();

  assert.equal(t.el('qs-chat-panel').hidden, true);

  t.el('qs-chat-toggle').fire('click');

  assert.equal(t.el('qs-chat-panel').hidden, false);
  assert.equal(
    t.el('qs-chat-toggle').attributes['aria-expanded'],
    'true'
  );

  t.el('qs-chat-close').fire('click');

  assert.equal(t.el('qs-chat-panel').hidden, true);
});

test('assistant sends questions to the backend', async () => {
  const t = setup();

  t.submit('I forgot my password');

  await t.tick();

  assert.equal(t.calls.length, 1);
  assert.equal(t.calls[0].endpoint, '/api/assistant');
  assert.equal(t.calls[0].question, 'I forgot my password');

  assert.ok(t.messages().some(
    message => message.textContent === 'Assistant response'
  ));
});

test('empty questions are ignored', async () => {
  const t = setup();

  t.submit('   ');

  await t.tick();

  assert.equal(t.calls.length, 0);
});

test('suggested questions are submitted', async () => {
  const t = setup();

  t.suggestion.fire('click');

  await t.tick();

  assert.equal(
    t.calls[0].question,
    'What services are available?'
  );
});

test('open service includes a join link', async () => {
  const t = setup({
    post: () => ({
      message: 'Password Reset matches your request.',
      services: [{
        service_id: 1,
        name: 'Password Reset',
        open: true,
        count: 0,
        estimated_wait_minutes: 10,
        join_url: 'join-queue.html?service=1'
      }]
    })
  });

  t.submit('Password Reset');

  await t.tick();

  const card = t.messages().find(
    node => node.className === 'qs-service-card'
  );

  assert.ok(card);

  const link = card.children.find(
    child => child.className === 'qs-join-link'
  );

  assert.equal(link.href, 'join-queue.html?service=1');
});

test('closed service has no join link', async () => {
  const t = setup({
    post: () => ({
      message: 'Printing is closed.',
      services: [{
        service_id: 3,
        name: 'Printing',
        open: false,
        count: 0,
        estimated_wait_minutes: null,
        join_url: null
      }]
    })
  });

  t.submit('Printing');

  await t.tick();

  const card = t.messages().find(
    node => node.className === 'qs-service-card'
  );

  assert.ok(card);

  assert.ok(!card.children.some(
    child => child.className === 'qs-join-link'
  ));
});

test('server errors are handled correctly', async () => {
  const t = setup({
    post: () => {
      throw new Error('Server unavailable');
    }
  });

  t.submit('Password Reset');

  await t.tick();

  assert.ok(t.messages().some(
    message => message.textContent === 'Server unavailable'
  ));

  assert.equal(t.el('qs-chat-send').disabled, false);
  assert.equal(t.el('qs-chat-input').disabled, false);
});

test('assistant is not displayed for staff', () => {
  const t = setup({ role: 'staff' });

  assert.equal(t.body.children.length, 0);
});

test('all three student pages include the assistant', () => {
  const pages = [
    'user-dashboard.html',
    'join-queue.html',
    'queue-status.html'
  ];

  for (const page of pages) {
    const html = fs.readFileSync(
      path.join(root, page),
      'utf8'
    );

    assert.ok(html.includes('css/assistant.css'));
    assert.ok(html.includes('js/assistant.js'));
  }
});
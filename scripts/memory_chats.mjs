// The browser checks fill the page with made-up conversations.  The page now
// writes conversations to data/聊天记录/, so these checks must answer
// /api/chats* inside the page: nothing made up may reach the user's files.
export const STUB = `(() => {
  if (window.__chatStub) return; window.__chatStub = true;
  const real = window.fetch, KEY = '__test_chats';
  const reply = body => new Response(JSON.stringify(body), {headers: {'Content-Type': 'application/json'}});
  window.fetch = function(url, options) {
    if (!String(url).startsWith('/api/chats')) return real.apply(this, arguments);
    const all = JSON.parse(localStorage.getItem(KEY) || '[]'), body = options && options.body ? JSON.parse(options.body) : {};
    if (String(url) === '/api/chats') return Promise.resolve(reply({sessions: all, damaged: [], unreadable: 0}));
    const id = body.id || body.session.id, old = all.find(x => x.session.id === id), rest = all.filter(x => x !== old);
    if (body.session) rest.unshift({session: body.session, rev: (old ? old.rev : 0) + 1});
    localStorage.setItem(KEY, JSON.stringify(rest));
    return Promise.resolve(reply({state: body.session ? 'saved' : 'deleted', id, title: body.session && body.session.title, rev: body.session ? rest[0].rev : 0}));
  };
})();`;

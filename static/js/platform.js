(() => {
  'use strict';
  const toggle = document.querySelector('.menu-toggle');
  const sidebar = document.querySelector('.sidebar');
  document.querySelectorAll('.tabs a').forEach(link => {
    if (link.href === window.location.href) link.setAttribute('aria-current', 'page');
  });
  const setOpen = open => {
    sidebar?.classList.toggle('open', open);
    toggle?.setAttribute('aria-expanded', String(open));
  };
  toggle?.addEventListener('click', () => setOpen(toggle.getAttribute('aria-expanded') !== 'true'));
  document.addEventListener('keydown', e => { if (e.key === 'Escape') setOpen(false); });
  document.addEventListener('click', e => {
    if (sidebar?.classList.contains('open') && !sidebar.contains(e.target) && !toggle?.contains(e.target)) setOpen(false);
  });
  document.querySelectorAll('form[method="post"]').forEach(form => {
    form.addEventListener('submit', () => {
      const button = form.querySelector('button[type="submit"], button:not([type])');
      if (button) { button.disabled = true; button.setAttribute('aria-busy', 'true'); }
      const busy = document.getElementById('busy');
      if (busy) busy.hidden = false;
    });
  });
  window.addEventListener('pageshow', () => {
    document.querySelectorAll('button[aria-busy]').forEach(button => { button.disabled = false; button.removeAttribute('aria-busy'); });
    const busy = document.getElementById('busy');
    if (busy) busy.hidden = true;
  });
})();

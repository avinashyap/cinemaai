// Toggle the nav from transparent-over-hero to solid once the page has
// scrolled past the first section. Passive listener + rAF throttle keeps
// this off the main-thread critical path.
(() => {
  const nav = document.getElementById('nav');
  if (!nav) return;

  let ticking = false;

  const update = () => {
    nav.classList.toggle('nav--solid', window.scrollY > window.innerHeight * 0.6);
    ticking = false;
  };

  window.addEventListener(
    'scroll',
    () => {
      if (!ticking) {
        requestAnimationFrame(update);
        ticking = true;
      }
    },
    { passive: true }
  );

  update();
})();

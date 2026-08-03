// Toggle the nav from transparent-over-hero to solid once it's about to
// overlap non-hero content (the footer) rather than a fixed scroll
// distance — so the nav stays transparent over every full-bleed hero
// section, not just the first. Passive listener + rAF throttle keeps
// this off the main-thread critical path.
(() => {
  const nav = document.getElementById('nav');
  const main = document.querySelector('main');
  if (!nav || !main) return;

  let ticking = false;

  const update = () => {
    const heroBottom = main.offsetHeight;
    nav.classList.toggle('nav--solid', window.scrollY + nav.offsetHeight > heroBottom);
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

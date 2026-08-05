# Avi Weddings landing page

Static, dependency-free (no build step, no framework) so it loads fast on
mobile. Open `index.html` directly or serve the `landing/` folder from any
static host.

## No hero images, by design

Both sections are currently plain full-screen color panels (light for
Portfolio, inverted dark for About Us) with no photo — `landing/img/` still
has `hero-portfolio.jpg` and `hero-about.jpg` from an earlier pass, but
neither is referenced in `index.html` anymore.

To bring a photo back into a section, add an `<img class="hero__img">`
inside that `<section class="hero">` in `index.html` (see git history for
the exact markup/CSS that was removed) and re-add the `.hero__img` /
`.hero__scrim` rules to `css/style.css`.

## Editing links

The Portfolio and About Us URLs appear in two places each in `index.html`:
the fixed nav bar and the CTA link under each headline. Currently set to
`/portfolio` and `/about` — update both to wherever those pages actually
live.

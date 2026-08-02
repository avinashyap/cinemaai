# Avi Weddings landing page

Static, dependency-free (no build step, no framework) so it loads fast on
mobile. Open `index.html` directly or serve the `landing/` folder from any
static host.

## Adding your hero images

Drop two files into `landing/img/`:

- `hero-portfolio.jpg` — top section, links to `/portfolio`
- `hero-about.jpg` — second section, links to `/about`

Tips for speed:
- Export around 1800px on the long edge, compressed (`.jpg` or `.webp`,
  under ~300KB each). Full-bleed hero images are the biggest thing on the
  page, so their file size is what "fast" mostly comes down to here.
- Portrait or square crops work best — the images are shown full-bleed with
  `object-fit: cover`, so the center of the image is what stays visible on
  narrow phone screens.
- If you use `.webp` instead of `.jpg`, update the two `src` paths in
  `index.html` to match.

## Editing links

The Portfolio and About Us URLs appear in two places each in `index.html`:
the fixed nav bar and the CTA link under each headline. Currently set to
`/portfolio` and `/about` — update both to wherever those pages actually
live.

# Calendario

Renders a 600x800 greyscale weather + calendar screen for a jailbroken Kindle 4
with GitHub Actions and publishes it with GitHub Pages. Each run pre-renders the current 6-hour slot and the
following 7 days (nothing is published if weather or calendar fail), so the Kindle (`kindle/kdash.sh`) only needs one WiFi connection per slot.

Calendar links and location live in the `KINDLE_CONFIG` repository secret (JSON, same shape as
`config.example.json`). Nothing private is stored in this repository.

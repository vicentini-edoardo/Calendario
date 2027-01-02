# Calendario

Renders a 600x800 greyscale weather + calendar screen for a jailbroken Kindle 4
with GitHub Actions and publishes it with GitHub Pages. Each run pre-renders the current 6-hour slot and the
following 7 days (nothing is published if weather or calendar fail), so the Kindle (`kindle/kdash.sh`) only needs
three short WiFi connections a day. It keeps up to 7 days of slots, so it also works through a network outage: images shown
more than a day after they were rendered carry a "DATI FERMI" banner. After changing WiFi network, create an empty
`kdash/setup` file on the Kindle over USB and reboot: the normal UI stays on (15 min at most) to pick the network.

Calendar links and location live in the `KINDLE_CONFIG` repository secret (JSON, same shape as
`config.example.json`). Nothing private is stored in this repository.

GitHub's own schedule is irregular, so an external cron service should start the workflow shortly before 06, 12 and 18
(Europe/Madrid) with `POST https://api.github.com/repos/<owner>/<repo>/actions/workflows/render.yml/dispatches`,
body `{"ref":"main"}` and a fine-grained token limited to this repository (Actions: read and write).

# StampyCat

A self-hosted virtual stamp album. Photograph a stamp, block, miniature sheet, presentation pack or first day cover. A local vision model suggests what it is and asks about the details a photo can't settle. You confirm or correct it, and it's filed in your album with a rough value.

Runs entirely on your own hardware with a local model (Ollama) if you have a suitable GPU. Your photos never leave your machine.

## What it does

- **Upload from a phone or computer.** On a phone, "Take photo" opens the camera directly.
- **Identification as candidates, not verdicts.** The model records what it can see (text, currency, portrait style), proposes up to three candidates with reasoning, and lists the questions a photo can't answer (watermark, perforation gauge, phosphor bands, gum). Each question has a *How do I check this?* guide and a *Can't tell* option.
- **It tells you when it can't read the value.** The value is read three more times, from copies of the photo rotated 90°, 180° and 270° (about half a second each). If the readings differ, you get *"The AI read this value 3 different ways in 4 attempts"*, with a button for each reading and a *type it* option. This is a better guide than the model's own confidence, which it reports as ~95% whether right or wrong.
- **Corrections feed back in.** If it misreads something (usually a small denomination), fix that field and click *Re-identify using my corrections*. Your values are treated as fact.
- **Your own catalogue, with counts.** Each stamp variety you confirm becomes one catalogue entry, and further copies join it rather than duplicating it (matched by Colnect ID, or by country, title, year and value). A stamp page shows *"You also have 3 more of this stamp"* with links. When you're identifying a stamp, **In your collection** lists matching entries from your own catalogue first (no Colnect requests), with **Same as this one**.
- **Recognises stamps you've already identified.** Every new photo is compared, by printed design, against the stamps you've confirmed. A different copy of the same stamp (different postmark, background, lighting or rotation) is offered as **Matches your stamp** above the AI's suggestion. The same design in a different colour is shown as *probably another value in the same series*. This uses classic computer vision (OpenCV) on the CPU, so no extra model download and no GPU memory.
- **Printable PDF album.** *Export PDF…* on the album page (it follows the album and country filters). Options: A4 or US Letter, portrait or landscape, 2–5 stamps per row, a printed-album look with a box round each stamp, a custom title, cover page on or off, grouping by album or country, and which caption lines to show (catalogue numbers, condition, quantity, notes, rough values). Your last choices are remembered in your browser.
- **Duplicate detection, rotation suggestions, albums, filters and a rough collection value.**
- **Every value shows where it came from:** typed by you, suggested by the AI, or copied from a stamp you confirmed earlier, so you know which fields to double-check.

## What it doesn't do (yet)

Be realistic about what a vision model can and can't do:

- **It can't see watermarks, perforation gauges, phosphor bands, paper or gum.** These are often what separates a common stamp from a valuable variety. The app asks you instead.
- **Catalogue numbers suggested by the model are often invented.** They're labelled "model-suggested, verify".
- **Values are rough interest figures only.** They aren't suitable for insurance or selling.
- **Accuracy depends on the model and the photo.** In testing, an 8B local model reliably got the country and design right, usually got the year right, and misread small denominations on low-resolution images. Your own phone photos are much better input than small web images.
- **No user accounts.** It's designed for a home network or a VPN such as Tailscale. Don't expose it to the internet.
- **Collection gaps / set lists:** planned (will use Colnect series lists when Colnect is configured).

## Colnect catalogue (optional)

With a Colnect API key, an unconfirmed stamp gets a **Look up in Colnect** button. It searches Colnect for the country, year and value in the form and lists the matching records. If several varieties exist, it also shows **what tells them apart**: watermark, perforation, gum, paper, printing, colour. That gives you real catalogue questions instead of the AI's guesses. **Use this record** copies the catalogue numbers (SG, Scott, Michel…), title, year and value onto the stamp, tagged **Colnect**.

- **Setting it up:** set `COLNECT_APP_ID` and `COLNECT_API_KEY` in `.env`. Leave them blank and the app works exactly as without Colnect. A wrong or expired key just makes lookups report an error.
- **Your own key:** each installation needs its own. Colnect issues keys per application and they must be kept confidential (Colnect Terms of Service, section 10). [Apply here](https://colnect.com/en/capi/apply_for_key).
- **What follows the licence:** lookups happen only when you click; there's no background syncing, market prices or image search. Colnect's attribution is shown wherever its data appears.
- **Saving requests:** results are stored in the database, so repeating a lookup costs nothing. Only what you've looked up is stored.
  - **Stamp records** are kept until you clear them (`COLNECT_ITEM_CACHE_DAYS=0`, the default; set a number of days to refresh them).
  - **Lists** of a country's, year's or series' stamps are kept for `COLNECT_LIST_CACHE_HOURS` (20 by default, and never more than 24 unless you set `0`). Colnect asks for its internal IDs in these lists not to be kept beyond 24 hours, because they change. **`0` keeps lists until you clear them: that goes beyond Colnect's guidance, so it's your decision for your key**, and a stale list can show the wrong stamps for a series until cleared.
- **Daily limit:** set `COLNECT_DAILY_LIMIT` to your plan's limit (e.g. 80). The app counts its own requests and refuses new lookups before reaching it; stored answers keep working.
- **The Colnect page** (header link) shows today's requests, what's stored, a connection check, **Clear stored results**, and **Remove all Colnect data**.
- **If your key or membership lapses:** Colnect's terms say content derived from Colnect must be deleted. Every Colnect-derived field and every stored Colnect response is tracked, so one command removes it all and leaves your own entries:
  ```bash
  docker compose exec backend python -m app.purge colnect          # dry run
  docker compose exec backend python -m app.purge colnect --yes
  ```

## Requirements

- Docker with Compose
- For local identification: an NVIDIA GPU with 8 GB+ VRAM (6 GB works with the 4B model), the NVIDIA driver, and `nvidia-container-toolkit`
- Without a GPU, use `VISION_PROVIDER=anthropic` (paid API; images are sent to Anthropic) or `stub` (manual entry only)

## Quick start

```bash
git clone https://github.com/devoidx/stampycat.git
cd stampycat
cp .env.example .env          # set POSTGRES_PASSWORD at minimum
docker compose --profile ollama up -d --build
docker compose exec ollama ollama pull qwen3-vl:8b-instruct
```

Open `http://<your-server>:8099`.

Without the local model:

```bash
# in .env: VISION_PROVIDER=anthropic and ANTHROPIC_API_KEY=...
docker compose up -d --build
```

## GPU setup notes

Check, in order:

```bash
nvidia-smi                                        # 1. driver works on the host
docker run --rm --gpus all ubuntu nvidia-smi      # 2. containers can see the GPU
docker compose exec ollama ollama ps              # 3. after one identification: PROCESSOR should be 100% GPU
```

- If **1** fails on Ubuntu after a kernel update, the NVIDIA module may not exist for the new kernel yet. Check `apt-cache policy linux-modules-nvidia-<ver>-open-$(uname -r)` and upgrade the driver and kernel together (`apt full-upgrade`). Consider holding the kernel metapackages until the matching NVIDIA modules are published.
- If **2** fails, install `nvidia-container-toolkit`, run `nvidia-ctk runtime configure --runtime=docker`, and restart Docker. Newer Docker versions use CDI: `nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml`.
- If **3** shows a CPU/GPU split, the model doesn't fit in VRAM. Lower `OLLAMA_NUM_CTX`, use a smaller model, or free VRAM (a desktop session uses a few hundred MB).
- If `ollama pull` says *requires a newer version of Ollama*, run `docker compose pull ollama` and recreate the container.

| VRAM | Model | Notes |
|---|---|---|
| 6 GB | `qwen3-vl:4b-instruct` | Fast, but weaker at knowing which issue a stamp is |
| 8 GB | `qwen3-vl:8b-instruct` + `OLLAMA_NUM_CTX=4096` | Recommended; about 10–15 s per stamp on an RTX 2080 SUPER |
| 24 GB+ | `qwen3-vl:32b` | Not tested |

Use the `-instruct` variants. The "thinking" variants produce long reasoning before the JSON answer.

## Taking good photos

- Plain, dark background; the stamp fills most of the frame
- Daylight, no flash (avoids glare)
- Phone held flat above the stamp, not at an angle
- For covers and packs, add a photo of the back: pack numbers and cachet details are often there

## Configuration

All settings are in `.env`; see `.env.example`. The main ones:

| Variable | Default | Purpose |
|---|---|---|
| `VISION_PROVIDER` | `ollama` | `ollama`, `anthropic` or `stub` |
| `OLLAMA_MODEL` | `qwen3-vl:8b-instruct` | Local model tag |
| `OLLAMA_NUM_CTX` | `4096` | Context window; images are sent at 1024 px, about 1,000–1,300 tokens |
| `FOCUS_COUNTRIES` | GB, CA, US, AU, NZ | Biases the prompt |
| `VALUE_CURRENCY` | `GBP` | Currency for rough values |
| `VALUE_CHECK` | `true` | Read the value four times (upright plus three rotations) and warn when the readings differ; adds three short model calls, about 1.5 s per stamp |
| `DESIGN_MATCHING` | `true` | Compare new photos with your confirmed stamps by printed design |
| `DESIGN_MATCH_MIN_DETAILS` | `40` | Matching details needed to call two photos the same design; raise it if unrelated stamps match |
| `COLNECT_APP_ID`, `COLNECT_API_KEY` | (blank) | Optional Colnect catalogue key; see above |
| `COLNECT_DAILY_LIMIT` | `0` (no guard) | Stop before this many Colnect requests per UTC day |
| `COLNECT_LIST_CACHE_HOURS` | `20` | How long stored lists are reused; `0` = until cleared (beyond Colnect's guidance) |
| `AUTO_ROTATE` | `false` | `false`: offer to rotate photos the AI thinks are on their side. `true`: rotate automatically (models sometimes get this wrong) |

## Development

```bash
cd backend && pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q
DATABASE_URL=sqlite:///./dev.db MEDIA_ROOT=./media VISION_PROVIDER=stub uvicorn app.main:app --port 8000
cd ../frontend && npm install && npm run dev     # proxies /api to :8000
```

```
backend/app/
  models.py              Album, Item, Image, Candidate, CatalogueEntry
  routers/items.py       upload, list, detail, edit, identify, confirm, rotate, stats, images
  routers/albums.py
  services/vision.py     Ollama / Anthropic / stub providers and the identification prompt
  services/identify.py   pipeline: local hash match → vision model → catalogue enrichment
  services/catalogue.py  local catalogue (+ placeholder for external sources)
  services/images.py     storage, thumbnails, perceptual hashes, rotation
  migrate.py             runs migrations at startup; adopts pre-migration databases
backend/migrations/      Alembic migration scripts
frontend/src/
  pages/                 Collection, Upload, ItemDetail
  checkGuides.js         the "How do I check this?" guides
```

Stack: FastAPI, SQLAlchemy, PostgreSQL 16, React 18, Chakra UI, Ollama.

### Removing data from one source

Each item records where each field came from. To remove everything that came from one source (for example, if an external catalogue licence ends):

```bash
docker compose exec backend python -m app.purge colnect          # dry run
docker compose exec backend python -m app.purge colnect --yes    # delete
```

Only fields from that source are cleared; your own entries are left alone.

### Database migrations

The schema is managed with Alembic and migrations run automatically when the backend starts. Databases created before migrations existed are detected and adopted at the baseline revision without being changed.

After changing `models.py`, generate and review a migration:

```bash
cd backend
DATABASE_URL=postgresql+psycopg://user:pass@host/db alembic revision --autogenerate -m "describe the change"
```

`tests/test_migrations.py` fails if the models and migrations get out of step. Set `PG_TEST_URL` to also run the migration tests against Postgres.

Known technical debt: identification runs as in-process background tasks. Design matching compares a new photo with one photo of each confirmed design, at about 20 ms each on a typical CPU; beyond a few thousand designs it will want a pre-filter.

## Contributing

Issues and pull requests are welcome, especially:
- identification prompt rules for countries other than GB that hold across many stamps (not fixes for a single stamp)
- corrections to the *How do I check this?* guides

## Licence

MIT. See [LICENSE](LICENSE).

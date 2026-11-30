# wagtail-localize-dashboard Example Project

This is an example Django/Wagtail project demonstrating the wagtail-localize-dashboard package.

## Features Demonstrated

- Multi-language Wagtail site with support for 40 locales
- Translatable page models with various field types
- A seeded example: twelve source pages and five snippets, each left in a
  different translation state, so every dashboard feature is visible at once
- Automatic cache updates when translations are saved
- Filtering by language and search functionality
- **Large-scale testing**: Generate 1000 pages with 40 locales (40,000 total pages)

## Quick Start

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Run Setup Script

```bash
./setup.sh
```

This will:
- Offer to delete an existing `db.sqlite3` first (answer anything but `y` and it
  exits without touching the database)
- Run database migrations
- Create a superuser (admin/admin)
- Create the five core locales (English, German, Spanish, French, Italian)
- Seed twelve source pages and five snippets, each in a distinct translation
  state, and print a list of what to look at
- Build the translation progress cache

The whole script takes well under a minute. The seed does not clean up after
a previous run, which is why the script offers to delete the database instead;
running `setup_demo` on its own against a populated database stops with an
error rather than half-seeding it.

### 3. Start the Development Server

```bash
python manage.py runserver
```

### 4. Access the Site

- **Admin Interface**: http://localhost:8000/admin/
- **Translation Dashboard**: http://localhost:8000/admin/translations/
- **Login**: admin / admin

## What to Try

`setup_demo` prints the full list when it runs. Each page below is named after
the one state it demonstrates.

### On the page dashboard (`/admin/translations/`)

- **The colour bands.** Rows 1 to 4 cover all three: green at 100%, amber at
  80-99%, red below 80% (including 0%). Each badge is one locale.
- **The `(N% live)` badge.** Row 2 is fully translated but only half of it was
  pushed to the live page, so its German badge carries a `(N% live)` suffix.
- **"Exists in language".** This filters *rows*. "Core languages" keeps only
  pages that exist in **every** locale listed in
  `WAGTAIL_LOCALIZE_DASHBOARD_CORE_LANGUAGES` — row 1 is the one page seeded
  into all five, so it is the only result.
- **"Show languages".** This filters *columns*. The "Spanish languages" option
  comes from `WAGTAIL_LOCALIZE_DASHBOARD_COLUMN_FILTER_OPTIONS`.

### In Manage Translations (page action menu, or the dashboard row)

- **"Not created yet"** - row 6. The page was submitted for translation but
  the target page has never been created.
- **"(alias)"** - row 7. The German page is a Wagtail alias of the English one.
- **"Never synced: created outside the translation workflow"** - row 8. A
  German page exists but wagtail-localize does not know about it.
- **"Syncing was stopped"** - row 9, plus the "Restart syncing" bulk action.
- **"Translated via"** - row 10. German was translated by a tool ("Demo MT"),
  Spanish by a person ("Manual").
- **Page status** - row 11 is a draft target, row 12 is live with unpublished
  changes. This column reflects the *target* page; the Status column on the
  main dashboard reports the source page instead, so it stays live.

### On the snippet dashboard (`/admin/translations/snippets/`)

- **Navigation menus** - one fully translated, one half translated, one
  untranslated. `NavigationMenu` has no draft/live workflow, so its Status
  column stays empty.
- **Site alerts** - one published translation and one saved as a draft.
  `SiteAlert` uses `DraftStateMixin`, so the draft translation is marked with a
  draft icon on its badge. (The Status column reports the *source* snippet,
  which stays live in both cases.)

### Then change something

Edit a translation in Wagtail Localize and reload the dashboard - the cached
progress is updated by signals, so the badge moves without any manual rebuild.

## Project Structure

```
example/
├── manage.py              # Django management script
├── setup.sh               # Setup script
├── requirements.txt       # Python dependencies
├── demo/                  # Django project
│   ├── settings.py        # Django settings
│   ├── urls.py            # URL configuration
│   └── wsgi.py            # WSGI entry point
└── home/                  # Demo app
    ├── models.py          # Translatable page models
    ├── templates/         # Page templates
    └── management/
        └── commands/
            └── setup_demo.py  # Demo setup command
```

## Configuration Notes

The example includes several configuration options in `demo/settings.py`:

```python
# Enable the dashboard
WAGTAIL_LOCALIZE_DASHBOARD_ENABLED = True

# Auto-update cache when translations change
WAGTAIL_LOCALIZE_DASHBOARD_AUTO_UPDATE = True

# Track Pages (enabled)
WAGTAIL_LOCALIZE_DASHBOARD_TRACK_PAGES = True

# Show in admin menu
WAGTAIL_LOCALIZE_DASHBOARD_SHOW_IN_MENU = True
```

## Large-Scale Performance Testing

The example project now supports testing with **1000 pages** across **40 locales** (40,000 total page instances).

### Quick Start for Large-Scale Testing

1. **Set up the base demo**:
   ```bash
   python manage.py setup_demo
   ```

2. **Create all 40 locales**:
   ```bash
   python manage.py setup_locales
   ```

3. **Generate 1000 pages with translations**:
   ```bash
   python manage.py generate_pages
   ```
   This creates 1000 source pages in English and translates them into 39 other locales (39,000 translations).

4. **Build the translation progress cache**:
   ```bash
   python manage.py rebuild_translation_progress
   ```

5. **View the dashboard** at http://localhost:8000/admin/translations/

### Available Commands

- `setup_demo` - Create the example demo site: superuser, five core locales,
  twelve source pages and five snippets, each in a distinct translation state
- `setup_locales` - Create all 40 configured locales in the database
- `generate_pages` - Generate many pages for performance testing
  - `--pages N` - Number of pages to create (default: 1000)
  - `--skip-translations` - Only create source pages
  - `--batch-size N` - Batch size for progress reporting
- `generate_snippets` - Generate sample snippets for testing the snippet dashboard
- `rebuild_translation_progress` - Rebuild the translation progress cache

### Supported Locales (40 total)

English, German, Spanish, French, Italian, Portuguese, Dutch, Polish, Russian, Japanese, Chinese (Simplified & Traditional), Korean, Arabic, Turkish, Swedish, Norwegian, Danish, Finnish, Czech, Hungarian, Romanian, Ukrainian, Greek, Hebrew, Hindi, Thai, Vietnamese, Indonesian, Malay, Tagalog, Bengali, Persian, Urdu, Swahili, Tamil, Telugu, Marathi, Punjabi, Gujarati

### Detailed Testing Guide

See [TESTING_LARGE_SCALE.md](TESTING_LARGE_SCALE.md) for comprehensive information on:
- Performance testing scenarios
- Benchmarking tips
- Expected metrics
- Troubleshooting
- Advanced testing scripts

## Development

To reset the database and start fresh:

```bash
./setup.sh
```

The script notices the existing `db.sqlite3` and asks before deleting it.

Or for large-scale testing:

```bash
rm db.sqlite3
python manage.py migrate
python manage.py setup_demo
python manage.py setup_locales
python manage.py generate_pages
python manage.py generate_snippets
python manage.py rebuild_translation_progress
```

## License

This example project is released under the MIT License, same as wagtail-localize-dashboard.

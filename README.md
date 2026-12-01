# wagtail-localize-dashboard

A translation dashboard for Wagtail sites using [wagtail-localize](https://github.com/wagtail/wagtail-localize).

![translation-dashboard](https://raw.githubusercontent.com/lincolnloop/wagtail-localize-dashboard/main/docs/images/translation-dashboard.png)

## Features

- **Page Dashboard**: Visual overview of translation progress for all pages
- **Translation Management**: Detailed table of translations and their progress for each page
- **Snippet Dashboard**: Opt-in dashboard for translatable snippet models
- **Auto-Updates**: Signals automatically update percentages when translations change
- **Performance**: Translation percentages are stored in the database, for fast loading
- **Filtering**: Search by title, filter by language, translation key, or language group
- **Color-Coded Status**: Green (100% translated), Amber (80-99%), Red (<80%)
- **Publish Tracking**: Indicators with a `(N% live)` badge mark translations saved but not yet published to the live page or snippet
- **Admin Integration**: Adds menu item to Wagtail admin
- **Configurable**: Enable/disable features via Django settings

## Installation

```bash
pip install wagtail-localize-dashboard
```

## Quick Start

### 1. Add to INSTALLED_APPS

```python
# settings.py

INSTALLED_APPS = [
    # ... other apps
    "wagtail_localize",
    "wagtail_localize_dashboard",  # Add after wagtail-localize
    # ... other apps
]
```

### 2. Run Migrations

```bash
python manage.py migrate wagtail_localize_dashboard
```

### 3. Calculate Percentages

```bash
python manage.py rebuild_translation_progress
```

### 4. Access Dashboard

Navigate to `/translations/` in your Wagtail admin, or click "Translations" in the admin menu.

## Configuration

Customize behavior in your Django settings:

```python
# settings.py
from django.utils.translation import gettext_lazy as _

# Enable/disable the entire feature (default: True)
WAGTAIL_LOCALIZE_DASHBOARD_ENABLED = True

# Enable automatic TranslationProgress updates via signals (default: True)
WAGTAIL_LOCALIZE_DASHBOARD_AUTO_UPDATE = True

# Track translation progress for Pages (default: True)
WAGTAIL_LOCALIZE_DASHBOARD_TRACK_PAGES = True

# Show dashboard in Wagtail admin menu (default: True)
WAGTAIL_LOCALIZE_DASHBOARD_SHOW_IN_MENU = True

# Menu item configuration (default label is translated via i18n;
# use gettext_lazy to keep it translatable when overriding)
WAGTAIL_LOCALIZE_DASHBOARD_MENU_LABEL = _("Translations")
WAGTAIL_LOCALIZE_DASHBOARD_MENU_ICON = "wagtail-localize-language"
WAGTAIL_LOCALIZE_DASHBOARD_MENU_ORDER = 800

# Items per page in dashboard (default: 50)
WAGTAIL_LOCALIZE_DASHBOARD_ITEMS_PER_PAGE = 50

# Column filter: group locales into named sets so users can filter
# which language columns are visible on the dashboard (default: [])
# Each tuple is (id, label, list_of_locale_codes).
WAGTAIL_LOCALIZE_DASHBOARD_COLUMN_FILTER_OPTIONS = [
    ("spanish", "Spanish", ["es-es", "es-ar", "es-mx", "es-cl"]),
    ("french", "French", ["fr-fr", "fr-ca", "fr-be"]),
]

# Core languages: languages that are considered mandatory/complete.
# When set, a "Core languages" filter option appears on the dashboard,
# letting users filter for pages that exist in all of these languages.
# Each entry is a (language_code, language_name) tuple (default: not set).
WAGTAIL_LOCALIZE_DASHBOARD_CORE_LANGUAGES = [
    ("en", "English"),
    ("de", "German"),
]

# Snippet models to track (default: [], snippets are opt-in).
# Each entry must be an "app_label.ModelName" string for a model that is a
# subclass of TranslatableMixin. An ImproperlyConfigured error is raised at
# startup if a string cannot be resolved or the model is not translatable.
WAGTAIL_LOCALIZE_DASHBOARD_TRACKED_SNIPPETS = [
    "myapp.NavigationMenu",
    "myapp.SiteAlert",
]

# Preserve StringTranslation.updated_at at its stored value when a save
# changes neither the text nor the error state (default: True). If set to False,
# a user who opens a segment and saves it without making any changes results in
# a lower published percentage for the page.
WAGTAIL_LOCALIZE_DASHBOARD_PRESERVE_TIMESTAMP_ON_NOOP_SAVES = True
```

When `WAGTAIL_LOCALIZE_DASHBOARD_COLUMN_FILTER_OPTIONS` is configured, a "Show languages" dropdown appears on the dashboard. Selecting a group limits the displayed language columns to the locales in that group. Rows are not hidden — pages with no translations in the selected group will still appear.

When `WAGTAIL_LOCALIZE_DASHBOARD_TRACKED_SNIPPETS` is configured, a separate Snippet dashboard becomes available and the admin menu item expands into a submenu with "Pages" and "Snippets" entries. If the setting is empty (the default), the menu item links directly to the page dashboard as before.

## Usage

### Dashboard

The dashboard shows:
- All original pages (not translations)
- Translation progress for each locale (0-100%)
- Color-coded status badges
- Quick links to edit pages or manage their translations

### Translation Management

The translation management view for a page shows:
- Details on all translations for the page
  - Translation progress
  - Publish status
  - Whether each translation is syncing with its source
  - How segments were translated
- Bulk actions on translations: publish, unpublish, download PO files (as a
  ZIP), stop syncing, and restart syncing
- Actions to sync translations, translate into additional locales, and upload
  PO files to import translations (each file is matched to a translation by its
  `X-WagtailLocalize-TranslationID` header)

### Management Commands

Three commands are available depending on what you need to rebuild:

```bash
# Rebuild progress for pages and all tracked snippets (recommended after bulk imports)
python manage.py rebuild_translation_progress

# Rebuild progress for pages only
python manage.py rebuild_translation_progress_for_pages

# Rebuild progress for tracked snippets only
python manage.py rebuild_translation_progress_for_snippets
```

Use the targeted commands when you know only one type of content has changed, to avoid unnecessary work.

### Programmatic API

```python
from wagtail_localize_dashboard.utils import (
    get_translation_progress,
    create_page_translation_progress,
    create_snippet_translation_progress,
    rebuild_all_progress,
    rebuild_all_progress_for_pages,
    rebuild_all_snippet_progress,
)

# Get translation progress for a specific locale (works for pages and snippets)
from wagtail.models import Locale

locale_de = Locale.objects.get(language_code="de")
progress = get_translation_progress(source_object, locale_de, translated_object)
percent_translated, percent_published, has_unpublished_translations = progress

# Rebuild the stored progress for one object. Pass only_locale to rebuild a
# single target locale; omit it to rebuild every locale.
create_page_translation_progress(source_page)  # all Locales
create_page_translation_progress(source_page, only_locale=locale_de)  # only 1 locale
create_snippet_translation_progress(
    source_snippet, only_locale=locale_de
)  # only 1 locale

# Rebuild progress selectively
page_stats = rebuild_all_progress_for_pages()
snippet_stats = rebuild_all_snippet_progress()

# Or rebuild everything at once
stats = rebuild_all_progress()
print(
    f"Pages: {stats['pages']}, Snippets: {stats['snippets']}, Errors: {stats['errors']}"
)
```

### When progress is rebuilt

With auto-update on (the default), progress rows are rebuilt by signals as
translations are saved. Two rules decide how much work one save causes:

- Only the locale that changed is rebuilt
- Identical rebuilds inside one database transaction happen once

After a bulk import that bypassed signals entirely, rebuild by hand with the
management commands above.

## Snippet Translation Dashboard

Snippet tracking is **opt-in**. By default only pages are tracked, so existing sites are unaffected after upgrading.

### Enabling snippet tracking

Add the models you want to track to `WAGTAIL_LOCALIZE_DASHBOARD_TRACKED_SNIPPETS` in your Django settings:

```python
WAGTAIL_LOCALIZE_DASHBOARD_TRACKED_SNIPPETS = [
    "myapp.NavigationMenu",
    "myapp.SiteAlert",
]
```

Each entry must be an `"app_label.ModelName"` string. The model must be a subclass of `TranslatableMixin`. If a string cannot be resolved, or the model is not translatable, Django raises `ImproperlyConfigured` at startup — so misconfiguration is caught immediately rather than silently at runtime.

Once the setting is non-empty:

- A **Snippets** dashboard is available at `/translations/snippets/`.
- The admin menu item expands into a **Translations** submenu with separate **Pages** and **Snippets** entries. Sites that leave `TRACKED_SNIPPETS` empty see no change to the menu.

### Building the initial cache

After adding snippets to `TRACKED_SNIPPETS` for the first time, populate the progress cache:

```bash
python manage.py rebuild_translation_progress_for_snippets
```

This only needs to be run once. After that, progress is kept up to date automatically by signals whenever a translation or snippet is saved.

### The Status column

The snippet dashboard includes a **Status** column that shows whether a snippet is live, in draft, or both. This column is only populated for snippet models that use Wagtail's `DraftStateMixin`. For snippet types without a draft/live workflow the cell is empty — a note below the table explains this.

## Internationalization (i18n)

All user-facing strings in the dashboard are translatable using Django's standard i18n framework. The package ships with English, Spanish, and Russian translations.

### Adding a new translation

1. Generate the `.po` file for your locale (e.g. `fr` for French):

```bash
cd wagtail_localize_dashboard
django-admin makemessages -l fr --no-wrap
```

2. Edit `locale/fr/LC_MESSAGES/django.po` and fill in the `msgstr` values.

3. Compile the translations:

```bash
django-admin compilemessages -l fr
```

4. Restart the dev server to pick up the new translations.

### Updating translations after code changes

If you add or change translatable strings, re-run `makemessages` for each locale:

```bash
cd wagtail_localize_dashboard
django-admin makemessages --all --no-wrap
django-admin compilemessages
```

## How It Works

1. **Database Tables**: `TranslationProgress` stores pre-calculated percentages for pages; `SnippetTranslationProgress` does the same for tracked snippets.
2. **Signals**: Listen for translation changes and update the relevant table
   automatically when a translation or tracked snippet is saved.
3. **Views**: Display cached progress data — one dashboard for pages, one dashboard for
   snippets, one view of translations per page.
4. **Management Commands**: Rebuild the cache on demand after bulk imports or initial setup.

## Requirements

- Python 3.10+
- Django 5.2+
- Wagtail 7.0+
- wagtail-localize 1.14+

These track what `wagtail-localize` itself supports.

## Contributing

Contributions are welcome!

## Development

### Setting Up for Development

1. Clone the repository:
```bash
git clone https://github.com/lincolnloop/wagtail-localize-dashboard.git
cd wagtail-localize-dashboard
```

2. Install the package with development dependencies:
```bash
pip install -e ".[dev]"
```

This installs the package in editable mode along with testing tools.

3. (optional) Install the dependencies for accessibility tests. This is optional, and also requires installing a browser such as Chrome (Selenium manages the driver itself), but CI will run accessibility tests, so it's probably a good idea to run them locally too:
```bash
pip install -e ".[accessibility]"
```

### Running Tests

Run the test suite with pytest:
```bash
pip install -e ".[dev]"
pytest
pytest --cov=wagtail_localize_dashboard   # with coverage
pytest tests/test_utils.py                # one file
```

To run a specific supported combination of dependencies, use the hatch matrix
declared in `pyproject.toml`. This needs no installation beyond `uv`:

```bash
uvx hatch==1.18.1 env show                        # list the combinations
uvx hatch==1.18.1 run test.py3.12-django6.0-wagtail7.4:run
uvx hatch==1.18.1 run +py=3.12 test:run           # by interpreter instead
```

Run accessibility tests:
```bash
pip install -e ".[accessibility]"
pytest -m accessibility
```

### Code Quality

Check code with ruff:
```bash
uv run ruff check .
```

Format with ruff:
```bash
uv run ruff format .
```

### Pre-commit hooks

The hooks catch all of the above at commit time. Install pre-commit:

```bash
uv tool install pre-commit --with pre-commit-uv
```

Then install the git hook:

```bash
pre-commit install
```

To run every hook against the whole repo:

```bash
pre-commit run --all-files
```

## Release

In order to make a release, we add a git tag and push it to GitHub. We have a GitHub Action that releases the code to PyPI when we add a new tag.

## License

MIT License - see [LICENSE](LICENSE) file for details.

## Credits

Created by [Lincoln Loop](https://lincolnloop.com/) for the Wagtail community.

Inspired by the translation dashboard in the Springfield CMS.

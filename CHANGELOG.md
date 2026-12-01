# Changelog

## Unreleased

### Added

- Page "Manage Translations" view which shows a row with details for each of a
  page's translations and allows for bulk publishing, unpublishing, downloading
  PO files, uploading PO files, and updating synchronization status.

### Changed

- The "Manage Translations" page action and page link from the dashboard have
  been changed to point to the new page "Manage Translations" view.

## 0.6.0

### Removed

- Support for Django 4.2-5.1 and Wagtail 5.2-6.x. Those versions are not
  supported by the current `wagtail-localize`, so we don't (explicitly) support
  them here.
- The unused `docs` extra (mkdocs, mkdocs-material, mkdocstrings), and the
  unused `black`, `flake8`, `isort` and `mypy` entries in the `dev` extra.

### Added

- Translation rows now show how much of a translation is actually live, not
  just how much has been translated. Where the two differ, the row is marked
  with an inset ring, an upload icon and a `(N% live)` badge.
- `TranslationProgress.to_dict()` and `SnippetTranslationProgress.to_dict()`
  gain two keys, `percent_published` (`int | None`) and
  `has_unpublished_translations` (`bool`).
- `get_translation_progress`, which returns a tuple of `percent_translated`,
  `percent_published`, and `has_unpublished_translations`.
- `WAGTAIL_LOCALIZE_DASHBOARD_PRESERVE_TIMESTAMP_ON_NOOP_SAVES` (default
  `True`) preserves `StringTranslation.updated_at` at its stored value when a
  save alters neither the text nor the error state. This behavior exists to
  avoid lowering the published translated percentage when a user updates a
  segment without making any changes to the segment.
- A supported matrix is now declared in `pyproject.toml` as hatch
  environments and tested in CI: Django 5.2/6.0/6.1 against Wagtail
  7.0/7.4/8.0 on Python 3.10 through 3.14.
- `dev` now installs the `test` extra plus a pinned `ruff`.
- We now define `ruff` (lint) rules specifically, and upgrade `ruff` version.
- Pre-commit hooks for linting, and a `pre-commit` CI workflow.

### Fixed

- Progress was silently never rebuilt for objects whose rich text contained the
  same phrase twice: the `StringTranslation` signal handlers raised
  `MultipleObjectsReturned` into a bare `except`.
- The amber status color (`#faa500`) failed WCAG AA against white text at
  2.01:1 and is now `#a06400` at 4.86:1.
- A few color contrast issues (white text on amber in the 80-99% translation
  badge, grey text in the "No translations" message)
- Wagtail's profile language setting is now applied to the dashboard views.

### Changed

- Submitting a page for translation now uses fewer function and database calls.
- `create_page_translation_progress()` and `create_snippet_translation_progress()`
  take an optional `only_locale` argument.

### Deprecated

- `get_translation_percentages` deprecated in favor of
  `get_translation_progress`.

### Upgrading

- Remove `wagtail_localize_dashboard.urls` from URL patterns since they are now
  automatically registered. E.g. remove the following from your root `urls.py`:

      path("translations/", include("wagtail_localize_dashboard.urls")),

- Existing progress rows have no published percentage until they are recomputed,
  and render exactly as before until then. Rows refresh automatically when a page
  or snippet is edited. To populate them all at once:

      python manage.py rebuild_translation_progress

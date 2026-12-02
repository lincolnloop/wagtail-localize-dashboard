"""
Management command to set up the demo site with sample data.

When run through ``./setup.sh``, this command produces a database in which
every feature of wagtail-localize-dashboard is visible without hunting
for it:

* on the page dashboard - the three colour bands and the ``(N% live)`` badge;
* in a page's "Manage Translations" view - alias targets, pages created
  outside the workflow, stopped syncing, targets that were never created, and
  the "Translated via" breakdown;
* on the snippet dashboard - full, partial and absent translations, a draft
  translation of a ``SiteAlert`` (which uses ``DraftStateMixin``) and the
  empty Status column for ``NavigationMenu``, which has no draft/live
  workflow.
"""

from datetime import date
from decimal import Decimal
from typing import Any

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Model
from wagtail.models import Locale, Page, Site
from wagtail_localize.models import (
    StringSegment,
    StringTranslation,
    Translation,
    TranslationSource,
)

from home.models import ArticlePage, HomePage, NavigationMenu, ProductPage, SiteAlert
from wagtail_localize_dashboard.models import TranslationProgress

User = get_user_model()

# Must match WAGTAIL_LOCALIZE_DASHBOARD_CORE_LANGUAGES in demo/settings.py, or
# the "Core languages" column filter has nothing to show.
LOCALE_CODES = ["en", "de", "es", "fr", "it"]

# (key, title, what this row demonstrates). Rows 1-4 are ProductPage, which
# carries eleven segments - enough for the amber and red bands to be distinct
# from each other and from 0% and 100%.
PRODUCT_ROWS = [
    (
        "row-01-published",
        "1. Fully translated and published",
        "the green band; the only page present in all five core languages, so "
        'it is what the "Core languages" filter returns',
    ),
    (
        "row-02-unpublished-translations",
        "2. Translated, but only half of it is live",
        'the "(N% live)" badge - fully translated, half of it pushed live',
    ),
    (
        "row-03-amber",
        "3. Almost complete",
        "the amber band, in two locales",
    ),
    (
        "row-04-red",
        "4. Barely started",
        "the red band, in three locales",
    ),
]

# Rows 5-12 are ArticlePage (six segments); they demonstrate states rather
# than percentages, so the exact segment count does not matter.
ARTICLE_ROWS = [
    (
        "row-05-zero-percent",
        "5. Target created, nothing translated yet",
        "a 0% badge - the translation exists but no segment has been written",
    ),
    (
        "row-06-not-created",
        "6. Submitted for translation, never synced",
        '"Not created yet" in Manage Translations - no target page exists',
    ),
    (
        "row-07-alias",
        "7. Target is an alias of the English page",
        'the "(alias)" suffix on the locale in Manage Translations',
    ),
    (
        "row-08-untracked",
        "8. German page created outside the workflow",
        '"Never synced: created outside the translation workflow"',
    ),
    (
        "row-09-stopped",
        "9. Syncing was stopped",
        'the warning icon and "Syncing was stopped" in the Syncing column',
    ),
    (
        "row-10-translated-via",
        "10. Machine translation next to human translation",
        '"Translated via": German shows "Demo MT", Spanish shows "Manual"',
    ),
    (
        "row-11-draft",
        "11. Target saved as a draft",
        'the Page status column in Manage Translations reading "draft"',
    ),
    (
        "row-12-live-plus-draft",
        "12. Live target with unpublished changes",
        'the Page status column in Manage Translations reading "live + draft"',
    ),
]


# The colour the dashboard gives a percentage (dashboard.html: 100% is
# btn-success, >= 80% btn-warning, anything lower btn-danger).
def band(percent: int) -> str:
    """The colour band the dashboard will render for ``percent``."""
    if percent == 100:
        return "green"
    if percent >= 80:
        return "amber"
    return "red"


# What PRODUCT_ROWS' text promises, checked against what the seed produced.
# A fraction is rounded against the live segment count, so a model with fewer
# fields can quietly land a row in the wrong band - round(2 * 0.9) == 2 reads
# as 100%, not amber - and nothing else would show it.
EXPECTED_BANDS = {
    ("row-01-published", "de"): "green",
    ("row-02-unpublished-translations", "de"): "green",
    ("row-03-amber", "de"): "amber",
    ("row-03-amber", "fr"): "amber",
    ("row-04-red", "de"): "red",
    ("row-04-red", "es"): "red",
}


def segment_count(source: TranslationSource) -> int:
    """Number of translatable segments in ``source``."""
    return StringSegment.objects.filter(source=source).count()


def seed_translation(
    obj: Model, locale: Locale
) -> tuple[TranslationSource, Translation]:
    """Get or create the TranslationSource and Translation for obj -> locale.

    Does not push a target; call ``publish_target()`` for that.
    """
    source, __ = TranslationSource.get_or_create_from_instance(obj)
    translation, __ = Translation.objects.get_or_create(
        source=source, target_locale=locale
    )
    return source, translation


def translate_segments(
    source: TranslationSource,
    locale: Locale,
    count: int,
    *,
    start: int = 0,
    **defaults: Any,
) -> int:
    """Write StringTranslations for segments ``[start:start + count]``.

    Segments are taken in ``order``, so the same prefix is translated every
    run. Returns the number of segments written, which is what the dashboard's
    percentages are calculated from.
    """
    segments = StringSegment.objects.filter(source=source).order_by("order")
    written = 0
    for segment in segments[start : start + count]:
        StringTranslation.objects.update_or_create(
            translation_of=segment.string,
            context=segment.context,
            locale=locale,
            defaults={
                "data": f"{locale.language_code.upper()} {segment.string.data}",
                **defaults,
            },
        )
        written += 1
    return written


def translate_fraction(
    source: TranslationSource,
    locale: Locale,
    fraction: float,
    *,
    start: int = 0,
    **defaults: Any,
) -> int:
    """Translate ``fraction`` of the source's segments, counted at runtime."""
    return translate_segments(
        source,
        locale,
        round(segment_count(source) * fraction),
        start=start,
        **defaults,
    )


def publish_target(translation: Translation) -> None:
    """Push the current translations into a live target."""
    translation.save_target(publish=True)


def target_of(obj: Model, locale: Locale) -> Model | None:
    """The translated instance of ``obj`` in ``locale``, or None."""
    return (
        type(obj)
        .objects.filter(translation_key=obj.translation_key, locale=locale)
        .first()
    )


def build_product(key: str, title: str, index: int, locale: Locale) -> ProductPage:
    """A ProductPage with eleven translatable segments.

    title (1) + slug (1) + description (2 paragraphs) + sku (1) + three
    features (title + description each, 6) = 11. wagtail-localize treats the
    slug as a segment too, which is easy to forget when counting by eye.
    """
    return ProductPage(
        title=title,
        slug=key,
        description=(
            f"<p>{title}. This is one of twelve demo pages, each left in a "
            "different translation state.</p>"
            '<p>Open "Manage Translations" from the page action menu to see the '
            "per-locale detail behind the dashboard badges.</p>"
        ),
        price=Decimal("19.99") * index,
        sku=f"DEMO-PKG-{index:03d}",
        features=[
            (
                "feature",
                {
                    "title": "Progress at a glance",
                    "description": (
                        "Every locale a page is translated into gets its own "
                        "badge on the dashboard row."
                    ),
                },
            ),
            (
                "feature",
                {
                    "title": "Published versus translated",
                    "description": (
                        "Translated text only counts as live once it has been "
                        "pushed into a published target page."
                    ),
                },
            ),
            (
                "feature",
                {
                    "title": "Cached and kept current",
                    "description": (
                        "Progress is cached in the database and refreshed by "
                        "signals whenever a translation changes."
                    ),
                },
            ),
        ],
        locale=locale,
    )


def build_article(key: str, title: str, index: int, locale: Locale) -> ArticlePage:
    """An ArticlePage with six translatable segments.

    title (1) + slug (1) + intro (1) + body (2 paragraphs) + author (1) = 6.
    """
    return ArticlePage(
        title=title,
        slug=key,
        date=date(2026, 1, index),
        intro=(
            f"{title}. One of twelve demo pages, each left in a different "
            "translation state."
        ),
        body=(
            "<p>The translation dashboard reports on this page from the "
            "cached progress records it keeps for every source/target pair.</p>"
            '<p>Open "Manage Translations" from the page action menu to see '
            "the per-locale detail behind the dashboard badges.</p>"
        ),
        author="Demo Author",
        locale=locale,
    )


class Command(BaseCommand):
    """Seed the demo site with one page per dashboard state."""

    help = "Seed the demo site with a showcase of every dashboard state"

    def handle(self, *args: Any, **options: Any) -> None:
        if HomePage.objects.exists():
            # The seed builds a fixed set of pages and cannot merge into an
            # existing tree; add_child would fail on the duplicate "home" slug
            # with a bare traceback. setup.sh offers to delete the database,
            # so this only fires when the command is run on its own.
            raise CommandError(
                "Demo data already exists. Run ./setup.sh, which offers to "
                "delete db.sqlite3 and reseed, or delete db.sqlite3 yourself "
                "and re-run migrate first."
            )

        self.stdout.write("Setting up the showcase demo site...")

        self.admin_user = self.create_superuser()
        locales = self.create_locales()
        home_page = self.create_home_page(locales["en"])
        self.create_site(home_page)

        pages = self.create_source_pages(home_page, locales["en"])
        snippets = self.create_source_snippets(locales["en"])

        self.apply_page_states(pages, locales)
        self.apply_snippet_states(snippets, locales)

        self.print_summary()

    # ------------------------------------------------------------------
    # Site skeleton
    # ------------------------------------------------------------------

    def create_superuser(self) -> Any:
        """Return the admin user, creating it on first run."""
        user = User.objects.filter(username="admin").first()
        if user is None:
            user = User.objects.create_superuser(
                username="admin",
                email="admin@example.com",
                password="admin",  # noqa: S106
            )
            self.stdout.write(self.style.SUCCESS("Created superuser: admin/admin"))
        else:
            self.stdout.write("Superuser already exists")
        return user

    def create_locales(self) -> dict[str, Locale]:
        """Create the five core locales and return them keyed by code."""
        locales = {}
        for code in LOCALE_CODES:
            locale, created = Locale.objects.get_or_create(language_code=code)
            locales[code] = locale
            if created:
                self.stdout.write(
                    self.style.SUCCESS(f"Created locale: {locale.get_display_name()}")
                )
        return locales

    def create_home_page(self, locale: Locale) -> HomePage:
        """Replace Wagtail's placeholder home page with the demo home page."""
        root_page = Page.objects.get(depth=1)

        for page in Page.objects.filter(slug="home", depth=2):
            if not isinstance(page.specific, HomePage):
                page.delete()
                self.stdout.write("Deleted default Wagtail home page")
                # Refresh root from the database after the deletion.
                root_page = Page.objects.get(depth=1)
                break

        home_page = HomePage(
            title="Welcome to Our Site",
            slug="home",
            tagline="Demonstrating wagtail-localize-dashboard",
            intro=(
                "<p>Every page below sits in a different translation state, so "
                "the dashboard shows all of its features at once.</p>"
            ),
            body=[
                ("heading", "What this demo contains"),
                (
                    "paragraph",
                    (
                        "<p>Twelve source pages and five snippets, each left in "
                        "one distinct translation state. The translation "
                        "dashboard summarises them; each page's Manage "
                        "Translations view shows the detail.</p>"
                    ),
                ),
            ],
            locale=locale,
        )
        root_page.add_child(instance=home_page)
        home_page.save_revision().publish()
        self.stdout.write(self.style.SUCCESS(f"Created home page: {home_page.title}"))
        return home_page

    def create_site(self, home_page: HomePage) -> None:
        """Point the default Site at the demo home page."""
        site = Site.objects.filter(is_default_site=True).first()
        if site is None:
            Site.objects.create(
                hostname="localhost",
                port=8000,
                root_page=home_page,
                is_default_site=True,
                site_name="wagtail-localize-dashboard Example",
            )
            self.stdout.write(self.style.SUCCESS("Created default site"))
        elif site.root_page_id != home_page.id:
            site.root_page = home_page
            site.save()
            self.stdout.write(self.style.SUCCESS("Updated default site"))

    # ------------------------------------------------------------------
    # Source content
    # ------------------------------------------------------------------

    def create_source_pages(
        self, home_page: HomePage, locale: Locale
    ) -> dict[str, Page]:
        """Create and publish the twelve source pages, keyed by row."""
        pages: dict[str, Page] = {}
        index = 0
        for rows, build in (
            (PRODUCT_ROWS, build_product),
            (ARTICLE_ROWS, build_article),
        ):
            for key, title, __ in rows:
                index += 1
                page = build(key, title, index, locale)
                home_page.add_child(instance=page)
                page.save_revision().publish()
                pages[key] = page
        self.stdout.write(
            self.style.SUCCESS(f"Created {len(pages)} source pages under the home page")
        )
        return pages

    def create_source_snippets(self, locale: Locale) -> dict[str, list]:
        """Create the three navigation menus and two site alerts."""
        menus = []
        for title, cta_label in [
            ("Main Navigation", "Browse the catalogue"),
            ("Footer Links", "Read the privacy policy"),
            ("Mobile Navigation", "Open the menu"),
        ]:
            menu = NavigationMenu(title=title, cta_label=cta_label, locale=locale)
            menu.save()
            menus.append(menu)

        alerts = []
        for message in [
            "Welcome to our multilingual demo site.",
            "New translations are available - check the dashboard for progress.",
        ]:
            alert = SiteAlert(message=message, locale=locale)
            alert.save()
            alert.save_revision().publish()
            alerts.append(alert)

        self.stdout.write(
            self.style.SUCCESS(
                f"Created {len(menus)} navigation menus and {len(alerts)} site alerts"
            )
        )
        return {"menus": menus, "alerts": alerts}

    # ------------------------------------------------------------------
    # Translation states
    # ------------------------------------------------------------------

    @property
    def manual(self) -> dict[str, Any]:
        """Attribution for a translation a person typed in the admin."""
        return {
            "translation_type": StringTranslation.TRANSLATION_TYPE_MANUAL,
            "last_translated_by": self.admin_user,
        }

    @property
    def machine(self) -> dict[str, Any]:
        """Attribution for a translation a machine-translation tool produced."""
        return {
            "translation_type": StringTranslation.TRANSLATION_TYPE_MACHINE,
            "tool_name": "Demo MT",
        }

    def translate_and_publish(
        self, obj: Model, locale: Locale, fraction: float, **defaults: Any
    ) -> Translation:
        """Translate ``fraction`` of obj's segments into locale and push it live."""
        source, translation = seed_translation(obj, locale)
        translate_fraction(source, locale, fraction, **defaults)
        publish_target(translation)
        return translation

    def apply_page_states(
        self, pages: dict[str, Page], locales: dict[str, Locale]
    ) -> None:
        """Put each source page into the single state its row demonstrates."""
        de, es, fr, it = (locales[code] for code in ("de", "es", "fr", "it"))

        # Row 1: green 100%, with mid-range and empty locales beside it so the
        # badge row is not uniform. This is also the one page that exists in
        # every core language, which is what the "Core languages" filter looks
        # for - it intersects translation keys across all of LOCALE_CODES, so
        # without a page in all five it returns nothing.
        page = pages["row-01-published"]
        self.translate_and_publish(page, de, 1.0, **self.manual)
        self.translate_and_publish(page, es, 0.75, **self.manual)
        self.translate_and_publish(page, fr, 0.6, **self.manual)
        self.translate_and_publish(page, it, 0.0)

        # Row 2: the "(N% live)" badge. Translate half, push it live, then
        # translate the *remainder* only. Re-writing the first half would bump
        # its updated_at past the TranslationLog entry, which is what
        # count_published() compares against, dropping the live count to zero.
        page = pages["row-02-unpublished-translations"]
        source, translation = seed_translation(page, de)
        half = translate_fraction(source, de, 0.5, **self.manual)
        publish_target(translation)
        translate_segments(
            source, de, segment_count(source) - half, start=half, **self.manual
        )
        self.translate_and_publish(page, es, 1.0, **self.manual)

        # Row 3: the amber band.
        page = pages["row-03-amber"]
        self.translate_and_publish(page, de, 0.9, **self.manual)
        self.translate_and_publish(page, fr, 0.8, **self.manual)

        # Row 4: the red band.
        page = pages["row-04-red"]
        self.translate_and_publish(page, de, 0.3, **self.manual)
        self.translate_and_publish(page, es, 0.2, **self.manual)
        self.translate_and_publish(page, it, 0.5, **self.manual)

        # Row 5: a published target with nothing translated into it.
        self.translate_and_publish(pages["row-05-zero-percent"], de, 0.0)

        # Row 6: a Translation that was never pushed, so no target page exists.
        seed_translation(pages["row-06-not-created"], de)

        # Row 7: an alias target. The alias must exist before the Translation,
        # and publish_target() must never run for it - save_target() clears
        # alias_of and converts the page into an ordinary translation.
        page = pages["row-07-alias"]
        page.copy_for_translation(de, copy_parents=True, alias=True)
        seed_translation(page, de)

        # Row 8: a German page made outside wagtail-localize, with no
        # Translation record to sync it.
        pages["row-08-untracked"].copy_for_translation(de, copy_parents=True)

        # Row 9: fully translated, then syncing switched off.
        translation = self.translate_and_publish(
            pages["row-09-stopped"], de, 1.0, **self.manual
        )
        translation.enabled = False
        translation.save(update_fields=["enabled"])

        # Row 10: the same page translated by a tool and by a person.
        page = pages["row-10-translated-via"]
        self.translate_and_publish(page, de, 1.0, **self.machine)
        self.translate_and_publish(page, es, 1.0, **self.manual)

        # Row 11: a target saved as a draft rather than published.
        page = pages["row-11-draft"]
        source, translation = seed_translation(page, de)
        translate_fraction(source, de, 1.0, **self.manual)
        translation.save_target(publish=False)

        # Row 12: a live target carrying an unpublished revision on top.
        page = pages["row-12-live-plus-draft"]
        self.translate_and_publish(page, de, 1.0, **self.manual)
        target = target_of(page, de)
        target.intro = "DE Überarbeitete Einleitung, noch nicht veröffentlicht."
        target.save_revision()

        if TranslationProgress.objects.exists():
            self.verify_bands()
        self.stdout.write(self.style.SUCCESS("Applied the twelve page states"))

    def verify_bands(self) -> None:
        """Fail loudly if a row did not land in the band its text claims."""
        wrong = []
        for (key, code), expected in EXPECTED_BANDS.items():
            record = TranslationProgress.objects.filter(
                source_page__slug=key,
                source_page__locale__language_code="en",
                translated_page__locale__language_code=code,
            ).first()
            if record is None:
                wrong.append(f"{key}/{code}: no progress record")
            elif band(record.percent_translated) != expected:
                wrong.append(
                    f"{key}/{code}: {record.percent_translated}% is "
                    f"{band(record.percent_translated)}, expected {expected}"
                )
        if wrong:
            raise CommandError(
                "The seed did not produce the bands the row descriptions "
                "promise. The usual cause is a model gaining or losing a "
                "translatable field, which changes what each fraction rounds "
                "to:\n  " + "\n  ".join(wrong)
            )

    def apply_snippet_states(
        self, snippets: dict[str, list], locales: dict[str, Locale]
    ) -> None:
        """Put each snippet into one state."""
        de = locales["de"]
        full_menu, partial_menu, __ = snippets["menus"]
        published_alert, draft_alert = snippets["alerts"]

        # NavigationMenu has no DraftStateMixin, so its Status column stays
        # empty whatever the translation state.
        self.translate_and_publish(full_menu, de, 1.0, **self.manual)
        self.translate_and_publish(partial_menu, de, 0.5, **self.manual)
        # The third menu is left untranslated on purpose.

        # SiteAlert has DraftStateMixin, so the Status column shows live/draft.
        self.translate_and_publish(published_alert, de, 1.0, **self.manual)
        source, translation = seed_translation(draft_alert, de)
        translate_fraction(source, de, 1.0, **self.manual)
        translation.save_target(publish=False)

        self.stdout.write(self.style.SUCCESS("Applied the snippet states"))

    # ------------------------------------------------------------------
    # Output
    # ------------------------------------------------------------------

    @staticmethod
    def measured_badges(key: str) -> str:
        """The badges the dashboard will render for the row with this slug.

        Read back from the cached progress records rather than restated from
        the fractions the seed asked for, so the summary cannot drift out of
        step with what a developer actually sees.

        The records it reads are written by the dashboard's signals during the
        seed, so this needs WAGTAIL_LOCALIZE_DASHBOARD_AUTO_UPDATE to be on.
        print_summary() checks that before calling this.
        """
        records = TranslationProgress.objects.filter(
            source_page__slug=key, source_page__locale__language_code="en"
        ).select_related("translated_page__locale")
        badges = []
        for record in sorted(
            records, key=lambda r: r.translated_page.locale.language_code
        ):
            badge = (
                f"{record.translated_page.locale.language_code} "
                f"{record.percent_translated}%"
            )
            if record.has_unpublished_translations:
                badge += f" ({record.percent_published}% live)"
            badges.append(badge)
        return ", ".join(badges) if badges else "no target page"

    def print_summary(self) -> None:
        """Print what was created and what to look at."""
        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS("Showcase demo data created."))
        self.stdout.write("")
        cached = TranslationProgress.objects.exists()
        self.stdout.write("Pages, one state each:")
        for key, title, feature in [*PRODUCT_ROWS, *ARTICLE_ROWS]:
            self.stdout.write(f"  {title}")
            self.stdout.write(f"      shows:   {feature}")
            if cached:
                self.stdout.write(f"      badges:  {self.measured_badges(key)}")
        if not cached:
            self.stdout.write("")
            self.stdout.write(
                "  (No cached progress to report. Run "
                "rebuild_translation_progress to populate the dashboard; "
                "WAGTAIL_LOCALIZE_DASHBOARD_AUTO_UPDATE appears to be off.)"
            )
        self.stdout.write("")
        self.stdout.write("Snippets:")
        self.stdout.write(
            "  Navigation menus - fully translated, half translated and "
            "untranslated; no draft/live workflow, so the Status column is empty"
        )
        self.stdout.write(
            "  Site alerts - one published translation and one saved as a "
            "draft; SiteAlert uses DraftStateMixin, so the draft translation "
            "carries a draft icon (the Status column reports the source "
            "snippet, which stays live)"
        )
        self.stdout.write("")
        self.stdout.write("Where to look:")
        self.stdout.write("  Admin:             http://localhost:8000/admin/")
        self.stdout.write(
            "  Page dashboard:    http://localhost:8000/admin/translations/"
        )
        self.stdout.write(
            "  Snippet dashboard: http://localhost:8000/admin/translations/snippets/"
        )
        self.stdout.write("  Login:             admin / admin")

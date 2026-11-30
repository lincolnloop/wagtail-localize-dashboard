from datetime import datetime, timezone

import pytest
from bs4 import BeautifulSoup
from django.test import override_settings
from django.urls import reverse
from pytest_django.asserts import assertInHTML, assertRedirects
from wagtail.models import Locale, Page
from wagtail_localize.models import (
    StringSegment,
    StringTranslation,
    Translation,
    TranslationSource,
)

from tests.helpers import (
    NEVER_SYNCED,
    assert_not_syncing,
    assert_stopped,
    assert_syncing,
    create_untracked_page,
    give_page_permissions,
    give_submit_translation_permission,
    listed_locale_names,
    publish,
    table_row,
    target_of,
    translate_segments,
)
from tests.models import SegmentedPage


def give_page_edit_permission(user, page):
    give_page_permissions(user, page, "change")


@pytest.fixture
def segmented_page(home_page, locale_en):
    """A page with exactly 10 segments: title, slug and 8 paragraphs."""
    page = SegmentedPage(
        title="Segmented Page",
        slug="segmented-page",
        locale=locale_en,
        body="".join(f"<p>Paragraph {i}</p>" for i in range(1, 9)),
    )
    home_page.add_child(instance=page)
    return page


def source_of(page):
    return TranslationSource.objects.get_for_instance(page)


def translate_to_live_page(page, locale_fr, enabled):
    Translation.objects.filter(
        source=source_of(page), target_locale__language_code="de"
    ).update(enabled=enabled)
    return "German"


def translate_without_page(page, locale_fr, enabled):
    Translation.objects.create(
        source=source_of(page), target_locale=locale_fr, enabled=enabled
    )
    return "French"


def translate_to_alias_page(page, locale_fr, enabled):
    create_untracked_page(page, locale_fr, alias=True)
    return translate_without_page(page, locale_fr, enabled)


def translate_via_sibling_source(page, locale_fr, enabled):
    de_source, _ = TranslationSource.get_or_create_from_instance(
        target_of(page, Locale.objects.get(language_code="de"))
    )
    publish(
        Translation.objects.create(
            source=de_source, target_locale=locale_fr, enabled=enabled
        )
    )
    return "French"


def upload_po_files_url(page):
    return reverse("wagtail_localize_dashboard:upload_po_files", args=(page.pk,))


def header_action_html(action_label, action_url, action_icon):
    return f"""
        <a href="{action_url}" class="w-header-button button">
            <svg class="icon icon-{action_icon} icon" aria-hidden="true">
                <use href="#icon-{action_icon}"></use>
            </svg>
            {action_label}
        </a>"""


@pytest.fixture
def segmented_source(segmented_page):
    source, _ = TranslationSource.get_or_create_from_instance(segmented_page)
    assert StringSegment.objects.filter(source=source).count() == 10
    return source


class TestPageManagementView:
    """Tests for the page translation management view."""

    @staticmethod
    def url(page):
        return reverse(
            "wagtail_localize_dashboard:manage_translations", args=(page.pk,)
        )

    def test_url(self, test_page):
        test_page.pk = 999
        assert self.url(test_page) == "/admin/translations/manage/pages/999/"

    def test_requires_authentication(self, client, test_page):
        url = self.url(test_page)

        response = client.get(url)

        assert response.status_code == 302
        wagtail_login = reverse("wagtailadmin_login")
        assert response.url == f"{wagtail_login}?next={url}"

    def test_accessible_by_admin(self, admin_client, test_page_with_translations):
        url = self.url(test_page_with_translations)

        response = admin_client.get(url)

        assert response.status_code == 200
        assert b"Manage Translations" in response.content

    def test_unknown_page_is_404(self, admin_client, test_page_with_translations):
        test_page_with_translations.pk = 999999999
        url = self.url(test_page_with_translations)

        response = admin_client.get(url)

        assert response.status_code == 404

    def test_page_without_translations_shows_empty_state(self, admin_client, test_page):
        url = self.url(test_page)

        response = admin_client.get(url)

        assert response.status_code == 200
        assert "This page has no translations yet." in response.content.decode()
        assert "Sync translated pages" not in response.content.decode()

    def test_shows_translations_from_a_sibling_source(
        self, admin_client, test_page_with_translations, locale_de, locale_fr
    ):
        de_source, _ = TranslationSource.get_or_create_from_instance(
            target_of(test_page_with_translations, locale_de)
        )
        fr_translation = Translation.objects.create(
            source=de_source, target_locale=locale_fr
        )

        response = admin_client.get(self.url(test_page_with_translations))

        assert f'data-object-id="{fr_translation.pk}"' in response.content.decode()

    def test_translated_page_redirects_to_source(
        self, admin_client, test_page_with_translations, locale_de
    ):
        # The German page has no TranslationSource of its own, so the view falls
        # back to the dashboard's original: the lowest id for the translation key.
        de_page = target_of(test_page_with_translations, locale_de)

        response = admin_client.get(self.url(de_page))

        assertRedirects(response, self.url(test_page_with_translations))

    def test_alias_page_redirects_to_source(
        self, admin_client, test_page_with_translations, locale_fr
    ):
        fr_alias = test_page_with_translations.copy_for_translation(
            locale_fr, copy_parents=True, alias=True
        )

        response = admin_client.get(self.url(fr_alias))

        assertRedirects(response, self.url(test_page_with_translations))

    def test_translated_page_shows_source_translations(
        self, admin_client, test_page_with_translations, locale_de
    ):
        de_page = target_of(test_page_with_translations, locale_de)
        source = TranslationSource.objects.get_for_instance(test_page_with_translations)

        response = admin_client.get(self.url(de_page), follow=True)

        content = response.content.decode()
        assertInHTML(
            '<h1 class="w-sr-only">Manage Translations: Test Page</h1>', content
        )
        translations = Translation.objects.filter(source=source)
        assert translations.count() == 2
        for translation in translations:
            assert f'data-object-id="{translation.pk}"' in content

    def test_requires_submit_translation_permission(
        self, test_page_with_translations, wagtail_client, wagtail_user
    ):
        give_page_edit_permission(wagtail_user, test_page_with_translations)
        url = self.url(test_page_with_translations)

        response = wagtail_client.get(url)

        assert response.status_code == 403

    def test_requires_page_editing_permission(
        self, test_page_with_translations, wagtail_client, wagtail_user
    ):
        give_submit_translation_permission(wagtail_user)
        url = self.url(test_page_with_translations)

        response = wagtail_client.get(url)

        assert response.status_code == 403

    def test_accessible_to_wagtail_users(
        self, test_page_with_translations, wagtail_client, wagtail_user
    ):
        give_submit_translation_permission(wagtail_user)
        give_page_edit_permission(wagtail_user, test_page_with_translations)
        url = self.url(test_page_with_translations)

        response = wagtail_client.get(url)

        assert response.status_code == 200
        assert b"Manage Translations" in response.content

    @pytest.fixture
    def get_content(self, admin_client, test_page_with_translations):

        def _get_content(page=test_page_with_translations):
            url = self.url(page)

            response = admin_client.get(url)

            return response.content.decode()

        return _get_content

    def test_heading(self, get_content):
        content = get_content()

        assertInHTML(
            '<h1 class="w-sr-only">Manage Translations: Test Page</h1>', content
        )

    def test_heading_escapes_page_title(self, get_content, test_page_with_translations):
        test_page_with_translations.draft_title = "<b>Bold</b> Page"
        test_page_with_translations.save()

        content = get_content()

        assert "<b>Bold</b>" not in content
        assert "&lt;b&gt;Bold&lt;/b&gt; Page" in content

    def test_edit_page_header_button(self, get_content, test_page_with_translations):
        edit_page_url = reverse(
            "wagtailadmin_pages:edit", args=(test_page_with_translations.pk,)
        )
        edit_page_label = "Edit original page (English)"
        edit_page_action = header_action_html(edit_page_label, edit_page_url, "edit")

        content = get_content()

        assertInHTML(edit_page_action, content)

    def test_translate_more_header_button(
        self, get_content, test_page_with_translations, locale_fr
    ):
        translate_url = reverse(
            "wagtail_localize:submit_page_translation",
            args=(test_page_with_translations.pk,),
        )
        translate_action = header_action_html(
            "Translate", translate_url, "wagtail-localize-language"
        )

        content = get_content()

        assertInHTML(translate_action, content)

    def test_translate_more_header_button_shown_for_alias_locales(
        self, get_content, test_page_with_translations, locale_de
    ):
        translate_url = reverse(
            "wagtail_localize:submit_page_translation",
            args=(test_page_with_translations.pk,),
        )
        translate_action = header_action_html(
            "Translate", translate_url, "wagtail-localize-language"
        )
        Page.objects.filter(
            pk=target_of(test_page_with_translations, locale_de).pk
        ).update(alias_of=test_page_with_translations)
        Translation.objects.filter(target_locale=locale_de).delete()

        content = get_content()

        assertInHTML(translate_action, content)

    def test_translate_more_header_button_requires_an_untranslated_locale(
        self, get_content, test_page_with_translations
    ):
        translate_url = reverse(
            "wagtail_localize:submit_page_translation",
            args=(test_page_with_translations.pk,),
        )

        content = get_content()

        assert translate_url not in content

    def test_sync_translations_header_button(
        self, get_content, test_page_with_translations
    ):
        source = TranslationSource.objects.get_for_instance(test_page_with_translations)
        sync_translations_url = reverse(
            "wagtail_localize:update_translations", args=(source.pk,)
        )
        sync_translations_action = header_action_html(
            "Sync translated pages", sync_translations_url, "resubmit"
        )
        test_page_with_translations.title = "Changed Test Page"
        test_page_with_translations.save_revision().publish()

        content = get_content()

        assertInHTML(sync_translations_action, content)

    def test_sync_translations_header_button_requires_an_unsynced_source_change(
        self, get_content, test_page_with_translations
    ):
        source = TranslationSource.objects.get_for_instance(test_page_with_translations)
        sync_translations_url = reverse(
            "wagtail_localize:update_translations", args=(source.pk,)
        )
        sync_translations_label = "Sync translated pages"

        content = get_content()

        assert sync_translations_url not in content
        assert sync_translations_label not in content

    def test_sync_translations_header_button_requires_an_enabled_translation(
        self, get_content, test_page_with_translations
    ):
        source = TranslationSource.objects.get_for_instance(test_page_with_translations)
        sync_translations_url = reverse(
            "wagtail_localize:update_translations", args=(source.pk,)
        )
        sync_translations_label = "Sync translated pages"
        test_page_with_translations.title = "Changed Test Page"
        test_page_with_translations.save_revision().publish()
        Translation.objects.filter(source=source).update(enabled=False)

        content = get_content()

        assert sync_translations_url not in content
        assert sync_translations_label not in content

    def test_upload_po_files_header_button(
        self, get_content, test_page_with_translations
    ):
        upload_action = header_action_html(
            "Upload PO files",
            upload_po_files_url(test_page_with_translations),
            "upload",
        )

        content = get_content()

        assertInHTML(upload_action, content)

    @pytest.mark.parametrize(
        "locales_with_untracked_pages",
        [[], ["de"]],
        ids=["no-translations", "only-untracked-pages"],
    )
    def test_upload_po_files_header_button_requires_a_translation(
        self, admin_client, locale_de, locales_with_untracked_pages, test_page
    ):
        for code in locales_with_untracked_pages:
            create_untracked_page(test_page, Locale.objects.get(language_code=code))

        content = admin_client.get(self.url(test_page)).content.decode()

        assert "Upload PO files" not in content

    def test_upload_po_files_header_button_shown_for_translation_without_page(
        self, admin_client, locale_fr, test_page
    ):
        source, _ = TranslationSource.get_or_create_from_instance(test_page)
        Translation.objects.create(source=source, target_locale=locale_fr)
        upload_action = header_action_html(
            "Upload PO files", upload_po_files_url(test_page), "upload"
        )

        content = admin_client.get(self.url(test_page)).content.decode()

        assertInHTML(upload_action, content)

    def test_shows_bulk_action_controls(self, get_content):
        content = get_content()

        assert "data-bulk-action-select-all-checkbox" in content
        assert 'data-bulk-action-footer="TRANSLATION"' in content
        positions = []
        for action in (
            "publish",
            "unpublish",
            "download_po_files",
            "stop_syncing",
            "restart_syncing",
        ):
            url = reverse(
                "wagtail_bulk_action", args=("wagtail_localize", "translation", action)
            )
            # Older Wagtail (e.g. 7.0) appends ?next=... to the URL
            assert f'href="{url}' in content
            positions.append(content.index(f'href="{url}'))
        assert positions == sorted(positions)

    def test_column_headers(self, get_content):
        table = BeautifulSoup(get_content(), "html.parser").select_one("table.listing")

        assert [th.get_text(strip=True) for th in table.select("thead th")] == [
            "",
            "Locale",
            "Translated",
            "Published",
            "Page status",
            "Syncing",
            "Translated via",
        ]

    def test_does_not_show_source_locale(
        self, get_content, test_page_with_translations, locale_de, locale_en
    ):
        # Translating the German page back into English targets the source locale.
        de_source, _ = TranslationSource.get_or_create_from_instance(
            target_of(test_page_with_translations, locale_de)
        )
        back_translation = Translation.objects.create(
            source=de_source, target_locale=locale_en
        )
        source = TranslationSource.objects.get_for_instance(test_page_with_translations)

        content = get_content()

        assert f'data-object-id="{back_translation.pk}"' not in content
        for translation in Translation.objects.filter(source=source):
            assert f'data-object-id="{translation.pk}"' in content

    @override_settings(WAGTAILLOCALIZE_DISABLE_ON_DELETE=True)
    def test_shows_disabled_translations(
        self, get_content, test_page_with_translations, locale_de, locale_fr
    ):
        source = TranslationSource.objects.get_for_instance(test_page_with_translations)
        # Disabled by wagtail-localize when its page was deleted.
        target_of(test_page_with_translations, locale_de).delete()
        de_translation = Translation.objects.get(source=source, target_locale=locale_de)
        assert de_translation.enabled is False
        # Disabled, and its page was never created.
        fr_translation = Translation.objects.create(
            source=source, target_locale=locale_fr, enabled=False
        )

        content = get_content()

        for translation, name in (
            (de_translation, "German"),
            (fr_translation, "French"),
        ):
            assert f'data-object-id="{translation.pk}"' in content
            assert name in content
        assert content.count("Not created yet") == 2

    def test_shows_translation_checkboxes(
        self, get_content, test_page_with_translations, locale_fr
    ):
        source = TranslationSource.objects.get_for_instance(test_page_with_translations)
        Translation.objects.create(source=source, target_locale=locale_fr)  # no page

        content = get_content()

        translations = Translation.objects.filter(source=source)
        assert translations.count() == 3
        for translation in translations:
            assert f'data-object-id="{translation.pk}"' in content

    def test_shows_translation_names(
        self, get_content, test_page_with_translations, locale_es
    ):
        Translation.objects.filter(target_locale=locale_es).update(enabled=False)

        content = get_content()

        assert "German" in content
        assert "Spanish" in content

    def test_shows_translation_page_links(
        self, get_content, test_page_with_translations, locale_de, locale_es
    ):
        content = get_content()

        for locale in (locale_de, locale_es):
            translated_page = target_of(test_page_with_translations, locale)
            edit_url = reverse("wagtailadmin_pages:edit", args=(translated_page.pk,))
            assert f'href="{edit_url}"' in content

    def test_shows_translated_percentage(
        self,
        get_content,
        segmented_page,
        segmented_source,
        locale_de,
        locale_es,
        locale_fr,
        locale_it,
    ):
        for locale, translated in (
            (locale_de, 10),
            (locale_es, 8),
            (locale_fr, 5),
            (locale_it, 0),
        ):
            Translation.objects.create(source=segmented_source, target_locale=locale)
            translate_segments(segmented_source, locale, translated)

        content = get_content(segmented_page)

        assertInHTML(
            '<span class="text-success">100% (10 of 10)</span>', content, count=1
        )
        assertInHTML(
            '<span class="text-warning">80% (8 of 10)</span>', content, count=1
        )
        assertInHTML('<span class="text-danger">50% (5 of 10)</span>', content, count=1)
        assertInHTML('<span class="text-danger">0% (0 of 10)</span>', content, count=1)

    def test_shows_published_percentage(
        self,
        get_content,
        segmented_page,
        segmented_source,
        locale_de,
        locale_es,
        locale_fr,
        locale_it,
    ):
        # Every locale ends up 100% translated; only the first `published` are live.
        for locale, published in ((locale_de, 10), (locale_es, 8), (locale_fr, 5)):
            translation = Translation.objects.create(
                source=segmented_source, target_locale=locale
            )
            translate_segments(segmented_source, locale, published)
            publish(translation)
            translate_segments(segmented_source, locale, 10, start=published)
        # No target page, so nothing can be published.
        Translation.objects.create(source=segmented_source, target_locale=locale_it)
        translate_segments(segmented_source, locale_it, 10)

        content = get_content(segmented_page)

        # Four 100% translated, plus 100% published for German.
        assertInHTML(
            '<span class="text-success">100% (10 of 10)</span>', content, count=5
        )
        assertInHTML(
            '<span class="text-warning">80% (8 of 10)</span>', content, count=1
        )
        assertInHTML('<span class="text-danger">50% (5 of 10)</span>', content, count=1)
        assertInHTML("<span>-</span>", content, count=1)

    def test_shows_page_status(
        self, get_content, test_page_with_translations, locale_de, locale_es, locale_fr
    ):
        Page.objects.filter(
            pk=target_of(test_page_with_translations, locale_de).pk
        ).update(live=False)
        Page.objects.filter(
            pk=target_of(test_page_with_translations, locale_es).pk
        ).update(
            live=True,
            has_unpublished_changes=False,
            last_published_at=datetime(2026, 1, 1, 15, 9, tzinfo=timezone.utc),
        )
        source = TranslationSource.objects.get_for_instance(test_page_with_translations)
        Translation.objects.create(source=source, target_locale=locale_fr)  # no page

        content = get_content()

        assertInHTML(
            '<td><span class="w-status" role="status">draft</span></td>', content
        )
        assertInHTML(
            '<td><span class="w-status w-status--primary" role="status">live</span><br>Last published Jan 1, 2026</td>',
            content,
        )
        assertInHTML("<td>Not created yet</td>", content)

    def test_shows_translated_via(
        self,
        get_content,
        admin_user,
        segmented_page,
        segmented_source,
        locale_de,
        locale_es,
        locale_fr,
    ):
        de_translation = Translation.objects.create(
            source=segmented_source, target_locale=locale_de
        )
        translate_segments(
            segmented_source,
            locale_de,
            1,
            tool_name="PO file",
            last_translated_by=admin_user,
        )
        translate_segments(
            segmented_source,
            locale_de,
            3,
            start=1,
            tool_name="",
            last_translated_by=admin_user,
        )
        publish(de_translation)
        es_translation = Translation.objects.create(
            source=segmented_source, target_locale=locale_es
        )
        translate_segments(
            segmented_source, locale_es, 2, tool_name="", last_translated_by=None
        )
        publish(es_translation)
        Translation.objects.create(
            source=segmented_source, target_locale=locale_fr
        )  # no page

        content = get_content(segmented_page)

        assertInHTML("<ul><li>Manual (2)</li><li>PO file (1)</li></ul>", content)
        assertInHTML("<ul><li>Other tool (2)</li></ul>", content)
        assert "Not translated yet" in content

    def test_sibling_source_progress_uses_its_own_segments(
        self, get_content, segmented_page, segmented_source, locale_de, locale_fr
    ):
        de_translation = Translation.objects.create(
            source=segmented_source, target_locale=locale_de
        )
        translate_segments(segmented_source, locale_de, 10)
        publish(de_translation)
        de_source, _ = TranslationSource.get_or_create_from_instance(
            target_of(segmented_page, locale_de)
        )
        fr_translation = Translation.objects.create(
            source=de_source, target_locale=locale_fr
        )
        translate_segments(de_source, locale_fr, 3, tool_name="PO file")
        publish(fr_translation)

        content = get_content(segmented_page)

        assertInHTML("<ul><li>PO file (3)</li></ul>", content)
        # Translated and published, both counted against the German segments.
        assertInHTML('<span class="text-danger">30% (3 of 10)</span>', content, count=2)

    def test_translated_via_ignores_string_translated_in_another_context(
        self, get_content, segmented_page, segmented_source, locale_de
    ):
        # E.g. after two fields swap text: each string is still translated, but
        # in the other field's context, which is not a segment of this source.
        Translation.objects.create(source=segmented_source, target_locale=locale_de)
        first, second = StringSegment.objects.filter(source=segmented_source).order_by(
            "order"
        )[:2]
        StringTranslation.objects.create(
            translation_of=first.string,
            context=second.context,
            locale=locale_de,
            data="Mismatched",
        )

        content = get_content(segmented_page)

        assertInHTML('<span class="text-danger">0% (0 of 10)</span>', content)
        assert "Not translated yet" in content

    @pytest.mark.parametrize(
        ("setup_translation", "enabled", "assert_cell"),
        [
            (translate_to_live_page, True, assert_syncing),
            (translate_without_page, True, assert_syncing),
            (translate_to_alias_page, True, assert_syncing),
            (translate_via_sibling_source, True, assert_syncing),
            (translate_to_live_page, False, assert_stopped),
            (translate_without_page, False, assert_stopped),
            (translate_to_alias_page, False, assert_stopped),
        ],
        ids=[
            "enabled-live-page",
            "enabled-no-page",
            "enabled-alias-page",
            "enabled-sibling-source",
            "disabled-live-page",
            "disabled-no-page",
            "disabled-alias-page",
        ],
    )
    def test_translation_row_shows_syncing_state(
        self,
        assert_cell,
        enabled,
        get_content,
        locale_fr,
        setup_translation,
        test_page_with_translations,
    ):
        locale_name = setup_translation(
            test_page_with_translations, locale_fr, enabled=enabled
        )

        content = get_content()

        # table_row() also asserts the locale is not listed again as untracked.
        assert_cell(table_row(content, locale_name)["Syncing"])
        assert NEVER_SYNCED not in content

    def test_untracked_page_row_shows_link_and_status_but_no_translation_details(
        self, get_content, locale_fr, test_page_with_translations
    ):
        fr_page = create_untracked_page(test_page_with_translations, locale_fr)
        edit_url = reverse("wagtailadmin_pages:edit", args=(fr_page.pk,))

        row = table_row(get_content(), "French")

        assert not any(cell.select('input[type="checkbox"]') for cell in row.values())
        assert row["Locale"].select_one("a")["href"] == edit_url
        assertInHTML(
            '<span class="w-status" role="status">draft</span>',
            str(row["Page status"]),
        )
        for column in ("Translated", "Published", "Translated via"):
            assert row[column].get_text(strip=True) == "-"
        assert_not_syncing(row["Syncing"], NEVER_SYNCED)

    def test_original_without_translation_source_lists_untracked_pages(
        self, admin_client, locale_fr, test_page
    ):
        create_untracked_page(test_page, locale_fr)

        content = admin_client.get(self.url(test_page)).content.decode()

        assert "This page has no translations yet." not in content
        assert_not_syncing(table_row(content, "French")["Syncing"], NEVER_SYNCED)

    def test_untracked_sibling_source_page_is_listed_as_never_synced(
        self, admin_client, locale_de, locale_fr, test_page
    ):
        # German created outside wagtail-localize, then translated into French.
        de_page = create_untracked_page(test_page, locale_de)
        assert TranslationSource.objects.get_for_instance_or_none(test_page) is None
        de_source, _ = TranslationSource.get_or_create_from_instance(de_page)
        publish(Translation.objects.create(source=de_source, target_locale=locale_fr))

        content = admin_client.get(self.url(test_page)).content.decode()

        assert_not_syncing(table_row(content, "German")["Syncing"], NEVER_SYNCED)
        assert_syncing(table_row(content, "French")["Syncing"])
        assert "Sync translated pages" not in content

    def test_untracked_alias_page_is_not_listed(
        self, get_content, locale_it, test_page_with_translations
    ):
        create_untracked_page(test_page_with_translations, locale_it, alias=True)

        content = get_content()

        assert listed_locale_names(content) == ["German", "Spanish"]

    def test_rows_are_ordered_by_locale_across_translations_and_untracked_pages(
        self, get_content, locale_fr, locale_it, test_page_with_translations
    ):
        create_untracked_page(test_page_with_translations, locale_fr)
        Translation.objects.create(
            source=source_of(test_page_with_translations), target_locale=locale_it
        )

        content = get_content()

        assert listed_locale_names(content) == [
            "German",
            "Spanish",
            "French",
            "Italian",
        ]

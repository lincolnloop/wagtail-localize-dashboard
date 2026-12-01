import io
import uuid
import zipfile

import polib
import pytest
from bs4 import BeautifulSoup
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from pytest_django.asserts import assertRedirects
from wagtail_localize.models import StringTranslation, Translation, TranslationSource

from tests.helpers import (
    create_or_replace_page,
    create_sibling_translation,
    create_untracked_page,
    ensure_home_page,
    give_page_permissions,
    give_submit_translation_permission,
    messages_of,
    target_of,
    translate_segments,
)
from wagtail_localize_dashboard.models import TranslationProgress

NO_IMPORT = "No translations were imported."
INVALID = "Skipped files that aren't valid PO files"
UNMATCHED = "Skipped files that don't match a translation of this page"
DUPLICATE = "Skipped files with a duplicate translation ID"
NOT_SYNCING = "Skipped files for translations that aren't syncing"
NO_PERMISSION = "Skipped files you don't have permission to edit"


def upload_url(page):
    return reverse("wagtail_localize_dashboard:upload_po_files", args=(page.pk,))


def manage_url(page):
    return reverse("wagtail_localize_dashboard:manage_translations", args=(page.pk,))


def translated_po(translation, extra_entries=()):
    """The translation's export, with every entry translated, plus extra_entries."""
    po = translation.export_po()
    language_code = translation.target_locale.language_code
    for entry in po:
        entry.msgstr = f"{language_code} {entry.msgid}"
    po.extend(extra_entries)
    return po


def header_only_po(translation, *entries):
    po = polib.POFile()
    po.metadata = {"X-WagtailLocalize-TranslationID": str(translation.uuid)}
    po.extend(entries)
    return po


def raw_upload(name, content):
    return SimpleUploadedFile(name, content, content_type="text/x-gettext-translation")


def as_upload(po, name):
    return raw_upload(name, str(po).encode())


def po_upload(translation, name=None, extra_entries=()):
    name = name or f"{translation.target_locale.language_code}.po"
    return as_upload(translated_po(translation, extra_entries), name)


def unknown_string_entry(msgid="No such string"):
    return polib.POEntry(msgid=msgid, msgctxt="title", msgstr="x")


def unknown_context_entry():
    return polib.POEntry(msgid="Test Page", msgctxt="no.such.path", msgstr="x")


def string_not_used_in_context_entry():
    return polib.POEntry(msgid="Test Page", msgctxt="slug", msgstr="x")


def imported_strings(translation):
    """The translation's StringTranslations, as {source text: translated text}."""
    return {
        string_translation.translation_of.data: string_translation.data
        for string_translation in StringTranslation.objects.filter(
            locale=translation.target_locale,
            context__object_id=translation.source.object_id,
        ).select_related("translation_of")
    }


def uploaded_strings(translation):
    """What imported_strings() holds after uploading po_upload(translation)."""
    language_code = translation.target_locale.language_code
    return {
        entry.msgid: f"{language_code} {entry.msgid}"
        for entry in translation.export_po()
    }


@pytest.fixture
def upload(test_page_with_translations):
    def _upload(client, *files, page=test_page_with_translations, **kwargs):
        return client.post(upload_url(page), {"files": list(files)}, **kwargs)

    return _upload


@pytest.fixture
def page_editor_client(test_page_with_translations, wagtail_client, wagtail_user):
    """Logged in as a user with submit_translation who can edit only the original page."""
    give_submit_translation_permission(wagtail_user)
    give_page_permissions(wagtail_user, test_page_with_translations, "change")
    return wagtail_client


# Access


def test_url_pattern(test_page):
    test_page.pk = 999

    assert upload_url(test_page) == "/admin/translations/manage/pages/999/upload-po/"


def test_requires_authentication(client, test_page_with_translations):
    url = upload_url(test_page_with_translations)

    response = client.get(url)

    assert response.status_code == 302
    assert response.url == f"{reverse('wagtailadmin_login')}?next={url}"


def test_unknown_page_is_404(admin_client, test_page_with_translations):
    test_page_with_translations.pk = 999999999

    response = admin_client.get(upload_url(test_page_with_translations))

    assert response.status_code == 404


def test_requires_submit_translation_permission(
    test_page_with_translations, wagtail_client, wagtail_user
):
    give_page_permissions(wagtail_user, test_page_with_translations, "change")

    response = wagtail_client.get(upload_url(test_page_with_translations))

    assert response.status_code == 403


def test_requires_page_editing_permission(
    test_page_with_translations, wagtail_client, wagtail_user
):
    give_submit_translation_permission(wagtail_user)

    response = wagtail_client.get(upload_url(test_page_with_translations))

    assert response.status_code == 403


def test_accessible_to_wagtail_users_with_both_permissions(
    page_editor_client, test_page_with_translations
):
    response = page_editor_client.get(upload_url(test_page_with_translations))

    assert response.status_code == 200


def translated_page(page, locale_de, locale_fr):
    return target_of(page, locale_de)


def alias_page(page, locale_de, locale_fr):
    return create_untracked_page(page, locale_fr, alias=True)


@pytest.mark.parametrize(
    "make_page", [translated_page, alias_page], ids=["translated", "alias"]
)
def test_translated_or_alias_page_redirects_to_original_upload_view(
    admin_client, locale_de, locale_fr, make_page, test_page_with_translations
):
    page = make_page(test_page_with_translations, locale_de, locale_fr)

    response = admin_client.get(upload_url(page))

    assertRedirects(
        response,
        upload_url(test_page_with_translations),
        fetch_redirect_response=False,
    )


# Form


def test_shows_form_for_uploading_multiple_files(
    admin_client, test_page_with_translations
):
    response = admin_client.get(upload_url(test_page_with_translations))

    form = BeautifulSoup(response.content, "html.parser").select_one(
        'form[method="post" i]:has(input[type="file"])'
    )
    file_input = form.select_one('input[type="file"]')
    assert file_input["name"] == "files"
    assert file_input.has_attr("multiple")
    assert file_input["accept"] == ".po"
    assert form.select_one('input[name="csrfmiddlewaretoken"]')
    assert form.select_one('[type="submit"]')


def test_submitting_no_files_shows_required_error_and_imports_nothing(
    admin_client, upload
):
    response = upload(admin_client)

    assert response.status_code == 200
    assert "This field is required." in response.content.decode()
    assert not StringTranslation.objects.exists()
    assert messages_of(response) == []


# Importing


def no_existing_translation(translation):
    pass


def existing_translation_by_another_tool(translation):
    translate_segments(
        translation.source,
        translation.target_locale,
        1,  # the title
        data="old",
        tool_name="Other tool",
        translation_type=StringTranslation.TRANSLATION_TYPE_MACHINE,
    )


@pytest.mark.parametrize(
    "existing",
    [no_existing_translation, existing_translation_by_another_tool],
    ids=["new", "existing"],
)
def test_imports_strings_into_matching_translation(
    admin_client, admin_user, existing, translations, upload
):
    translation = translations["de"]
    existing(translation)

    upload(admin_client, po_upload(translation))

    imported = StringTranslation.objects.filter(
        locale=translation.target_locale,
        context__object_id=translation.source.object_id,
    )
    assert {
        (st.translation_of.data, st.data): (
            st.tool_name,
            st.last_translated_by,
            st.translation_type,
        )
        for st in imported
    } == {
        ("Test Page", "de Test Page"): ("PO File", admin_user, "manual"),
        ("test-page", "de test-page"): ("PO File", admin_user, "manual"),
    }


@pytest.mark.parametrize(
    ("codes", "message"),
    [
        (["de"], "1 PO file has been imported"),
        (["de", "es"], "2 PO files have been imported"),
    ],
    ids=["one", "two"],
)
def test_redirects_to_manage_view_with_success_message(
    admin_client, codes, message, test_page_with_translations, translations, upload
):
    response = upload(admin_client, *[po_upload(translations[code]) for code in codes])

    assert response.status_code == 302
    assert response.url == manage_url(test_page_with_translations)
    assert messages_of(response) == [message]
    assert {code: imported_strings(translations[code]) for code in codes} == {
        code: uploaded_strings(translations[code]) for code in codes
    }


def test_import_does_not_change_target_pages_or_syncing(
    admin_client, locale_de, test_page_with_translations, translations, upload
):
    de_page = target_of(test_page_with_translations, locale_de)
    revisions_before = de_page.revisions.count()

    upload(admin_client, po_upload(translations["de"]))

    de_page.refresh_from_db()
    assert (de_page.title, de_page.live) == ("Test Page", True)
    assert de_page.revisions.count() == revisions_before
    assert Translation.objects.get(pk=translations["de"].pk).enabled is True


def test_translation_that_is_not_syncing_is_skipped(admin_client, translations, upload):
    translation = translations["de"]
    Translation.objects.filter(pk=translation.pk).update(enabled=False)

    response = upload(admin_client, po_upload(translation, name="de.po"))

    assert imported_strings(translation) == {}
    assert messages_of(response) == [NO_IMPORT, f"{NOT_SYNCING}: de.po"]


def test_sibling_source_translation_is_imported(
    admin_client, locale_de, locale_fr, test_page_with_translations, upload
):
    sibling = create_sibling_translation(
        test_page_with_translations, locale_de, locale_fr
    )

    response = upload(admin_client, po_upload(sibling))

    assert imported_strings(sibling) == uploaded_strings(sibling)
    assert messages_of(response) == ["1 PO file has been imported"]


def test_import_updates_dashboard_translation_progress(
    admin_client,
    django_capture_on_commit_callbacks,
    locale_de,
    test_page_with_translations,
    translations,
    upload,
):
    with django_capture_on_commit_callbacks(execute=True):
        upload(admin_client, po_upload(translations["de"]))

    progress = TranslationProgress.objects.get(
        source_page=test_page_with_translations,
        translated_page=target_of(test_page_with_translations, locale_de),
    )
    assert progress.percent_translated == 100


# Skipping


def empty_file(translations, tmp_path):
    return raw_upload("x.po", b"")


def po_without_translation_header(translations, tmp_path):
    po = translated_po(translations["de"])
    del po.metadata["X-WagtailLocalize-TranslationID"]
    return as_upload(po, "x.po")


def po_with_unknown_translation_id(translations, tmp_path):
    po = translated_po(translations["de"])
    po.metadata["X-WagtailLocalize-TranslationID"] = str(uuid.uuid4())
    return as_upload(po, "x.po")


def po_for_another_pages_translation(translations, tmp_path):
    other_page = create_or_replace_page(ensure_home_page(), "other-page")
    source, __ = TranslationSource.get_or_create_from_instance(other_page)
    other_translation = Translation.objects.create(
        source=source, target_locale=translations["de"].target_locale
    )
    other_translation.save_target()
    return po_upload(other_translation, name="x.po")


@pytest.mark.parametrize(
    "make_file",
    [
        empty_file,
        po_without_translation_header,
        po_with_unknown_translation_id,
        po_for_another_pages_translation,
    ],
    ids=[
        "empty-file",
        "missing-header",
        "unknown-translation-id",
        "other-page-translation",
    ],
)
def test_unmatched_file_is_skipped(
    admin_client, make_file, tmp_path, translations, upload
):
    response = upload(admin_client, make_file(translations, tmp_path))

    assert response.status_code == 302
    assert messages_of(response) == [NO_IMPORT, f"{UNMATCHED}: x.po"]
    assert not StringTranslation.objects.exists()


def zip_file():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("de.po", 'msgid ""\nmsgstr ""\n')
    return raw_upload("x.zip", buffer.getvalue())


@pytest.mark.parametrize(
    "file",
    [
        raw_upload("x.zip", b"\xff\xfe not a po file"),
        raw_upload("x.zip", b'msgid "a"\nfoo bar\n'),
        zip_file(),
    ],
    ids=["undecodable", "syntax-error", "zip"],
)
def test_invalid_file_is_skipped(admin_client, file, translations, upload):
    response = upload(admin_client, file)

    assert response.status_code == 302
    assert messages_of(response) == [NO_IMPORT, f"{INVALID}: x.zip"]
    assert not StringTranslation.objects.exists()


def test_file_containing_a_path_to_a_po_file_is_not_read_from_that_path(
    admin_client, tmp_path, translations, upload
):
    path = tmp_path / "de.po"
    translated_po(translations["de"]).save(str(path))

    response = upload(admin_client, raw_upload("x.po", str(path).encode()))

    assert messages_of(response) == [NO_IMPORT, f"{INVALID}: x.po"]
    assert not StringTranslation.objects.exists()


def test_duplicate_translation_header_skips_every_file_with_it(
    admin_client, translations, upload
):
    response = upload(
        admin_client,
        po_upload(translations["de"], name="de-1.po"),
        po_upload(translations["de"], name="de-2.po"),
        po_upload(translations["es"]),
    )

    assert imported_strings(translations["de"]) == {}
    assert imported_strings(translations["es"]) == uploaded_strings(translations["es"])
    assert messages_of(response) == [
        "1 PO file has been imported",
        f"{DUPLICATE}: de-1.po, de-2.po",
    ]


@pytest.mark.parametrize(
    ("client_fixture", "code"),
    [("admin_client", "fr"), ("page_editor_client", "de")],
    ids=["no-target-page", "cannot-edit-target-page"],
)
def test_translation_without_edit_permission_is_skipped(
    client_fixture, code, request, translations, upload
):
    client = request.getfixturevalue(client_fixture)

    response = upload(client, po_upload(translations[code]))

    assert imported_strings(translations[code]) == {}
    assert messages_of(response) == [NO_IMPORT, f"{NO_PERMISSION}: {code}.po"]


def same_unknown_translation_id(translations):
    po = translated_po(translations["de"])
    po.metadata["X-WagtailLocalize-TranslationID"] = str(uuid.uuid4())
    return as_upload(po, "x-1.po"), as_upload(po, "x-2.po")


def same_translation_without_page(translations):
    return (
        po_upload(translations["fr"], name="x-1.po"),
        po_upload(translations["fr"], name="x-2.po"),
    )


@pytest.mark.parametrize(
    ("make_files", "reason"),
    [
        (same_unknown_translation_id, UNMATCHED),
        (same_translation_without_page, DUPLICATE),
    ],
    ids=["unmatched-over-duplicate", "duplicate-over-permission"],
)
def test_skip_reason_precedence(admin_client, make_files, reason, translations, upload):
    response = upload(admin_client, *make_files(translations))

    assert messages_of(response) == [NO_IMPORT, f"{reason}: x-1.po, x-2.po"]


def test_not_syncing_takes_precedence_over_permission(
    admin_client, translations, upload
):
    # The French translation has no target page, so it fails the permission check too.
    Translation.objects.filter(pk=translations["fr"].pk).update(enabled=False)

    response = upload(admin_client, po_upload(translations["fr"]))

    assert messages_of(response) == [NO_IMPORT, f"{NOT_SYNCING}: fr.po"]


# Messages


def test_messages_order_with_every_outcome(admin_client, translations, upload):
    response = upload(
        admin_client,
        po_upload(translations["de"], extra_entries=[unknown_string_entry()]),
        raw_upload("x.po", b"not a po file"),
        raw_upload("y.po", b""),
        po_upload(translations["es"], name="es-1.po"),
        po_upload(translations["es"], name="es-2.po"),
        po_upload(translations["fr"]),
    )

    assert messages_of(response) == [
        "1 PO file has been imported",
        f"{INVALID}: x.po",
        f"{UNMATCHED}: y.po",
        f"{DUPLICATE}: es-1.po, es-2.po",
        f"{NO_PERMISSION}: fr.po",
        "1 entry did not match this page's current content and was ignored",
    ]


def test_skipped_filenames_are_listed_in_upload_order(
    admin_client, translations, upload
):
    response = upload(
        admin_client,
        raw_upload("b.po", b""),
        raw_upload("a.po", b""),
    )

    assert messages_of(response) == [NO_IMPORT, f"{UNMATCHED}: b.po, a.po"]


@pytest.mark.parametrize(
    "make_entry",
    [unknown_string_entry, unknown_context_entry, string_not_used_in_context_entry],
    ids=["unknown-string", "unknown-context", "string-not-used-in-context"],
)
def test_each_import_warning_kind_counts_as_ignored(
    admin_client, make_entry, translations, upload
):
    response = upload(
        admin_client, po_upload(translations["de"], extra_entries=[make_entry()])
    )

    assert messages_of(response) == [
        "1 PO file has been imported",
        "1 entry did not match this page's current content and was ignored",
    ]


def test_ignored_entries_are_totalled_across_files(admin_client, translations, upload):
    response = upload(
        admin_client,
        po_upload(
            translations["de"],
            extra_entries=[unknown_string_entry("One"), unknown_string_entry("Two")],
        ),
        po_upload(translations["es"], extra_entries=[unknown_context_entry()]),
    )

    assert messages_of(response) == [
        "2 PO files have been imported",
        "3 entries did not match this page's current content and were ignored",
    ]


def test_file_with_only_ignored_entries_counts_as_imported(
    admin_client, translations, upload
):
    po = header_only_po(translations["de"], unknown_string_entry())

    response = upload(admin_client, as_upload(po, "de.po"))

    assert messages_of(response) == [
        "1 PO file has been imported",
        "1 entry did not match this page's current content and was ignored",
    ]


def test_skipped_filenames_are_escaped_on_the_manage_page(
    admin_client, translations, upload
):
    # No "/" in the name: Django's upload parser drops everything up to the last one.
    response = upload(
        admin_client, raw_upload("<i>x.po", b"not a po file"), follow=True
    )

    content = response.content.decode()
    assert "&lt;i&gt;x.po" in content
    assert "<i>x.po" not in content

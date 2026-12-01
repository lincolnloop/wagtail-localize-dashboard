"""Downloading and uploading a page's translations as PO files."""

import os
import tempfile
import zipfile
from collections import Counter
from io import BytesIO

import polib
from django.contrib import messages
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.utils.text import slugify
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext
from django.views.decorators.cache import never_cache
from django.views.generic import FormView
from wagtail.admin.utils import get_valid_next_url_from_request
from wagtail.admin.views.generic.base import WagtailAdminTemplateMixin
from wagtail.models import Page

from wagtail_localize_dashboard.forms import PoFilesUploadForm

from .management import (
    PageTranslationsAccessMixin,
    PageTranslationsManageView,
    TranslationBulkAction,
    can_edit_translation,
)


class DownloadPoFilesTranslationBulkAction(TranslationBulkAction):
    display_name = gettext_lazy("Download PO files")
    action_type = "download_po_files"
    aria_label = gettext_lazy("Download PO files for selected translations")
    action_priority = 30
    # No confirmation step: the action changes nothing.
    http_method_names = ("get",)

    def get(self, request, *args, **kwargs):
        objects, __ = self.get_actionable_objects()
        # Not syncing: the stored strings may not match the hand-edited page.
        translations = [
            t for t in objects if t.enabled and can_edit_translation(request.user, t)
        ]
        if translations:
            # Only one page's translations, whatever ids were sent.
            key = translations[0].source.object_id
            translations = [t for t in translations if t.source.object_id == key]
        if not translations:
            messages.error(
                request, _("None of the selected translations can be downloaded.")
            )
            return redirect(
                get_valid_next_url_from_request(request)
                or reverse("wagtail_localize_dashboard:dashboard")
            )

        # As wagtail-localize's download_pofile names them.
        names = [
            f"{slugify(t.source.object_repr)}-{t.target_locale.language_code}.po"
            for t in translations
        ]
        counts = Counter(names)
        buffer = BytesIO()
        # shortcut: an in-memory ZIP, fine for a page's handful of locales.
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, translation in zip(names, translations, strict=True):
                if counts[name] > 1:
                    name = (
                        f"{slugify(translation.source.object_repr)}-"
                        f"{translation.source.locale.language_code}-"
                        f"{translation.target_locale.language_code}.po"
                    )
                archive.writestr(name, str(translation.export_po()))

        original = Page.objects.filter(translation_key=key).order_by("pk").first()
        response = HttpResponse(buffer.getvalue(), content_type="application/zip")
        response["Content-Disposition"] = (
            f"attachment; filename={slugify(original.title)}-translations.zip"
        )
        return response


def read_po(uploaded_file):
    """
    Parse an upload with polib, via a file.

    polib.pofile() reads its argument as a path if one exists there, so the
    upload's content is never passed to it directly.
    """
    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "upload.po")
        with open(path, "wb") as f:
            for chunk in uploaded_file.chunks():
                f.write(chunk)
        return polib.pofile(path)


@method_decorator(never_cache, name="dispatch")
class PageTranslationsUploadPoView(
    PageTranslationsAccessMixin, WagtailAdminTemplateMixin, FormView
):
    url_name = "wagtail_localize_dashboard:upload_po_files"
    form_class = PoFilesUploadForm
    template_name = "wagtailadmin/generic/form.html"
    page_title = gettext_lazy("Upload PO files")
    header_icon = "wagtail-localize-language"

    def get_manage_url(self):
        return reverse(
            "wagtail_localize_dashboard:manage_translations", args=(self.object.pk,)
        )

    def get_page_subtitle(self):
        return self.object.get_admin_display_title()

    def get_breadcrumbs_items(self):
        return PageTranslationsManageView.breadcrumbs_items + [
            {"url": self.get_manage_url(), "label": _("Manage Translations")},
            {
                "url": "",
                "label": self.get_page_title(),
                "sublabel": self.get_page_subtitle(),
            },
        ]

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            action_url=self.request.path,
            submit_button_label=_("Upload"),
            submit_button_active_label=_("Uploading…"),
            **kwargs,
        )

    def form_valid(self, form):
        user = self.request.user
        by_uuid = {str(t.uuid): t for t in self.get_translation_queryset()}

        invalid, parsed = [], []
        for uploaded_file in form.cleaned_data["files"]:
            try:
                po = read_po(uploaded_file)
            except (OSError, UnicodeDecodeError):  # polib's parse errors
                invalid.append(uploaded_file.name)
                continue
            translation = by_uuid.get(
                po.metadata.get("X-WagtailLocalize-TranslationID")
            )
            parsed.append((uploaded_file.name, po, translation))

        # Only matched files count, so unmatched takes precedence over duplicate.
        counts = Counter(t.pk for __, __, t in parsed if t is not None)
        unmatched, duplicate, not_syncing, no_permission, to_import = (
            [] for __ in range(5)
        )
        for name, po, translation in parsed:
            if translation is None:
                unmatched.append(name)
            elif counts[translation.pk] > 1:
                duplicate.append(name)
            elif not translation.enabled:
                # Imported strings would go unused, then overwrite manual edits
                # once syncing restarts.
                not_syncing.append(name)
            elif not can_edit_translation(user, translation):
                no_permission.append(name)
            else:
                to_import.append((po, translation))

        ignored = 0
        with transaction.atomic():
            for po, translation in to_import:
                ignored += len(
                    translation.import_po(po, user=user, tool_name="PO File")
                )

        request = self.request
        if to_import:
            messages.success(
                request,
                ngettext(
                    "%(count)d PO file has been imported",
                    "%(count)d PO files have been imported",
                    len(to_import),
                )
                % {"count": len(to_import)},
            )
        else:
            messages.error(request, _("No translations were imported."))
        for names, text in (
            (invalid, _("Skipped files that aren't valid PO files")),
            (unmatched, _("Skipped files that don't match a translation of this page")),
            (duplicate, _("Skipped files with a duplicate translation ID")),
            (not_syncing, _("Skipped files for translations that aren't syncing")),
            (no_permission, _("Skipped files you don't have permission to edit")),
        ):
            if names:
                messages.warning(request, f"{text}: {', '.join(names)}")
        if ignored:
            messages.warning(
                request,
                ngettext(
                    "%(count)d entry did not match this page's current content "
                    "and was ignored",
                    "%(count)d entries did not match this page's current content "
                    "and were ignored",
                    ignored,
                )
                % {"count": ignored},
            )
        return redirect(self.get_manage_url())

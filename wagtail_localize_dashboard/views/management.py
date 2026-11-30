"""Views for managing the translations of a single page."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.shortcuts import redirect
from django.template.loader import render_to_string
from django.urls import reverse, reverse_lazy
from django.utils.decorators import method_decorator
from django.utils.functional import cached_property
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext
from django.views.decorators.cache import never_cache
from django.views.defaults import permission_denied
from wagtail.admin.ui import tables
from wagtail.admin.views.bulk_action import BulkAction
from wagtail.admin.views.generic.base import BaseListingView, BaseObjectMixin
from wagtail.admin.widgets.button import HeaderButton
from wagtail.models import Locale, Page
from wagtail_localize.models import (
    StringSegment,
    StringTranslation,
    Translation,
    TranslationSource,
)

from wagtail_localize_dashboard.utils import count_published

EMPTY_CONTENT = mark_safe("<span>-</span>")


def get_target_page(translation):
    """The translated page, or None if it hasn't been created yet."""
    return Page.objects.filter(
        translation_key=translation.source.object_id,
        locale_id=translation.target_locale_id,
    ).first()


def can_edit_translation(user, translation):
    """Whether the translated page exists and the user can edit it."""
    page = get_target_page(translation)
    return page is not None and page.permissions_for_user(user).can_edit()


def progress_html(done, total):
    percent = int(done / total * 100) if total else 100
    if percent == 100:
        classname = "text-success"
    elif percent >= 80:
        classname = "text-warning"
    else:
        classname = "text-danger"
    return format_html(
        '<span class="{}">{}</span>',
        classname,
        _("%(percent)s%% (%(done)s of %(total)s)")
        % {"percent": percent, "done": done, "total": total},
    )


class TranslationCheckboxColumn(tables.BulkActionsCheckboxColumn):
    """Bulk action checkboxes for Translation rows only."""

    def render_cell_html(self, instance, parent_context):
        if not isinstance(instance, Translation):
            return mark_safe("<td></td>")
        return super().render_cell_html(instance, parent_context)


class PageTranslationsAccessMixin(BaseObjectMixin):
    """A page's translations, for users who can translate and edit the page."""

    model = Page
    url_name = None  # redirect target for translated pages and aliases

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.source = TranslationSource.objects.get_for_instance_or_none(self.object)

    def dispatch(self, request, *args, **kwargs):
        if self.source is None:
            # Translated pages and aliases have no source; the original is the
            # lowest id for the translation key, as on the dashboard.
            original = (
                Page.objects.filter(translation_key=self.object.translation_key)
                .order_by("pk")
                .first()
            )
            if original.pk != self.object.pk:
                return redirect(self.url_name, original.pk)
        user = request.user
        if not (
            user.has_perm("wagtail_localize.submit_translation")
            and self.object.permissions_for_user(user).can_edit()
        ):
            # Not raised: Wagtail's admin would turn it into a redirect home.
            return permission_denied(request, PermissionDenied())
        return super().dispatch(request, *args, **kwargs)

    def get_translation_queryset(self):
        return (
            # Every source for the page, so translations of translations are listed.
            Translation.objects.filter(source__object_id=self.object.translation_key)
            .exclude(target_locale_id=self.object.locale_id)
            .select_related("source", "target_locale")
            .order_by("target_locale__language_code")
        )


@method_decorator(never_cache, name="dispatch")
class PageTranslationsManageView(PageTranslationsAccessMixin, BaseListingView):
    url_name = "wagtail_localize_dashboard:manage_translations"
    paginate_by = None
    template_name = "wagtail_localize_dashboard/manage.html"
    page_title = gettext_lazy("Manage Translations")
    breadcrumbs_items = BaseListingView.breadcrumbs_items + [
        {
            "url": reverse_lazy("wagtail_localize_dashboard:dashboard"),
            "label": gettext_lazy("Translations"),
        }
    ]
    header_icon = "wagtail-localize-language"
    no_results_message = gettext_lazy("This page has no translations yet.")

    def get_page_subtitle(self):
        return self.object.get_admin_display_title()

    @cached_property
    def header_buttons(self):
        page = self.object
        buttons = [
            HeaderButton(
                label=_("Edit original page (%(locale)s)")
                % {"locale": page.locale.get_display_name()},
                url=reverse("wagtailadmin_pages:edit", args=(page.pk,)),
                icon_name="edit",
            )
        ]
        translated_locales = Page.objects.filter(
            translation_key=page.translation_key, alias_of__isnull=True
        ).values("locale_id")
        if Locale.objects.exclude(pk__in=translated_locales).exists():
            buttons.append(
                HeaderButton(
                    label=_("Translate"),
                    url=reverse(
                        "wagtail_localize:submit_page_translation", args=(page.pk,)
                    ),
                    icon_name="wagtail-localize-language",
                )
            )
        # wagtail-localize's own condition for syncing, plus an unsynced change.
        if (
            self.source
            and page.latest_revision_created_at
            and page.latest_revision_created_at > self.source.last_updated_at
            and self.source.translations.filter(enabled=True).exists()
        ):
            buttons.append(
                HeaderButton(
                    label=_("Sync translated pages"),
                    url=reverse(
                        "wagtail_localize:update_translations", args=(self.source.pk,)
                    ),
                    icon_name="resubmit",
                )
            )
        if self.get_translation_queryset().exists():
            buttons.append(
                HeaderButton(
                    label=_("Upload PO files"),
                    url=reverse(
                        "wagtail_localize_dashboard:upload_po_files", args=(page.pk,)
                    ),
                    icon_name="upload",
                )
            )
        return buttons

    def get_untracked_page_queryset(self, translations):
        """Pages in other locales made outside wagtail-localize's workflow."""
        return (
            # Aliases mirror the original, so never fall behind.
            Page.objects.filter(
                translation_key=self.object.translation_key, alias_of__isnull=True
            )
            .exclude(locale_id=self.object.locale_id)
            .exclude(locale_id__in=translations.values("target_locale_id"))
            .select_related("locale")
        )

    def get_queryset(self):
        translations = self.get_translation_queryset()
        pages = list(self.get_untracked_page_queryset(translations))
        for page in pages:
            page.target_locale = page.locale
        return sorted(
            [*translations, *pages], key=lambda row: row.target_locale.language_code
        )

    def get_translated_via(self, translation):
        rows = (
            StringTranslation.objects.filter(
                # Match string and context together, as Translation.get_progress() does.
                Exists(
                    StringSegment.objects.filter(
                        source=translation.source,
                        string_id=OuterRef("translation_of_id"),
                        context_id=OuterRef("context_id"),
                    )
                ),
                locale_id=translation.target_locale_id,
                has_error=False,
            )
            .values("tool_name")
            .annotate(
                count=Count("pk"),
                manual=Count("pk", filter=Q(last_translated_by__isnull=False)),
            )
        )
        counts = {}
        for row in rows:
            if row["tool_name"]:
                counts[row["tool_name"]] = (
                    counts.get(row["tool_name"], 0) + row["count"]
                )
                continue
            for label, count in (
                (_("Manual"), row["manual"]),
                (_("Other tool"), row["count"] - row["manual"]),
            ):
                if count:
                    counts[label] = counts.get(label, 0) + count
        if not counts:
            return _("Not translated yet")
        return format_html(
            "<ul>{}</ul>",
            format_html_join("", "<li>{} ({})</li>", sorted(counts.items())),
        )

    def get_table(self, object_list, **kwargs):
        pages = {
            page.locale_id: page
            for page in Page.objects.filter(translation_key=self.object.translation_key)
        }
        # shortcut: a few queries per row, fine for a page's handful of locales.
        for translation in object_list:
            if not isinstance(translation, Translation):
                # An untracked page: no Translation, so no translation details.
                translation.target_page = translation
                translation.is_alias = False
                translation.translated_html = EMPTY_CONTENT
                translation.published_html = EMPTY_CONTENT
                translation.translated_via = EMPTY_CONTENT
                continue
            page = pages.get(translation.target_locale_id)
            total, translated = translation.get_progress()
            translation.target_page = page
            translation.is_alias = bool(page and page.alias_of_id)
            translation.translated_html = progress_html(translated, total)
            if page is None:
                translation.published_html = EMPTY_CONTENT
            else:
                published = count_published(
                    translation.source, translation.target_locale, page
                )
                translation.published_html = progress_html(
                    min(published, translated), total
                )
            translation.translated_via = self.get_translated_via(translation)
        return super().get_table(object_list, **kwargs)

    @staticmethod
    def get_locale_html(translation):
        name = translation.target_locale.get_display_name()
        if translation.is_alias:
            name = _("%(locale)s (alias)") % {"locale": name}
        page = translation.target_page
        if page is None:
            return format_html(
                '<span id="translation_{}_title">{}</span>', translation.pk, name
            )
        edit_url = reverse("wagtailadmin_pages:edit", args=(page.pk,))
        if not isinstance(translation, Translation):
            # No checkbox to describe, and its pk could clash with a translation's.
            return format_html('<a href="{}">{}</a>', edit_url, name)
        return format_html(
            '<a id="translation_{}_title" href="{}">{}</a>',
            translation.pk,
            edit_url,
            name,
        )

    @staticmethod
    def get_status(translation):
        page = translation.target_page
        if page is None:
            return _("Not created yet")
        return render_to_string(
            "wagtail_localize_dashboard/includes/page_status.html",
            {"page": page, "show_last_published": True},
        )

    @staticmethod
    def get_syncing(row):
        if not isinstance(row, Translation):
            reason = _("Never synced: created outside the translation workflow")
        elif not row.enabled:
            reason = _("Syncing was stopped")
        else:
            reason = None
        return render_to_string(
            "wagtail_localize_dashboard/includes/syncing_status.html",
            {"reason": reason},
        )

    @cached_property
    def columns(self):
        return [
            TranslationCheckboxColumn("bulk_actions", obj_type="translation"),
            tables.Column("locale", label=_("Locale"), accessor=self.get_locale_html),
            tables.Column(
                "translated", label=_("Translated"), accessor="translated_html"
            ),
            tables.Column("published", label=_("Published"), accessor="published_html"),
            tables.Column("status", label=_("Page status"), accessor=self.get_status),
            tables.Column("syncing", label=_("Syncing"), accessor=self.get_syncing),
            tables.Column(
                "translated_via", label=_("Translated via"), accessor="translated_via"
            ),
        ]


class TranslationBulkAction(BulkAction):
    """A bulk action on wagtail-localize Translations, with ineligible items set aside."""

    models = (Translation,)
    template_name = "wagtail_localize_dashboard/confirm_bulk_action.html"

    @classmethod
    def get_queryset(cls, model, object_ids):
        return list(
            model.objects.filter(pk__in=object_ids)
            .select_related("source", "target_locale")
            .order_by("target_locale__language_code")
        )

    def is_eligible(self, translation):
        return True

    def has_perm(self, translation):
        return True

    def check_perm(self, translation):
        # Ineligible items are set aside separately, whatever the permissions.
        return not self.is_eligible(translation) or self.has_perm(translation)

    def get_actionable_objects(self):
        objects, context = super().get_actionable_objects()
        context["items_ineligible"] = [o for o in objects if not self.is_eligible(o)]
        return [o for o in objects if self.is_eligible(o)], context

    def get_confirm_text(self, count):
        return self.confirm_text

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["confirm_text"] = self.get_confirm_text(len(context["items"]))
        return context

    def get_execution_context(self):
        return {"user": self.request.user}

    def get_success_text(self, count):
        raise NotImplementedError

    def get_success_message(self, num_parent_objects, num_child_objects):
        # Django's messages, not Wagtail's, which wrap the text in markup.
        messages.success(self.request, self.get_success_text(num_parent_objects))


class PublishTranslationBulkAction(TranslationBulkAction):
    display_name = gettext_lazy("Publish")
    action_type = "publish"
    aria_label = gettext_lazy("Publish selected translations")
    action_priority = 10
    confirm_text = gettext_lazy("Are you sure you want to publish these translations?")
    action_button_text = gettext_lazy("Yes, publish")
    no_action_button_text = gettext_lazy("No, don't publish")
    no_access_text = gettext_lazy("You don't have permission to publish these:")
    ineligible_text = gettext_lazy("These translations are not syncing:")

    def is_eligible(self, translation):
        return translation.enabled

    def get_actionable_objects(self):
        objects, context = super().get_actionable_objects()
        # wagtail-localize converts an alias target into a regular page on publish
        for translation in objects:
            page = get_target_page(translation)
            translation.converts_alias = bool(page and page.alias_of_id)
        return objects, context

    def has_perm(self, translation):
        user = self.request.user
        page = get_target_page(translation)
        if page is None:
            # Match wagtail-localize's sync and translate views
            return user.has_perm("wagtail_localize.submit_translation")
        return page.permissions_for_user(user).can_publish()

    @classmethod
    def execute_action(cls, objects, user=None, **kwargs):
        published = 0
        for translation in objects:
            try:
                with transaction.atomic():
                    translation.save_target(user=user, publish=True)
            except ValidationError:
                translation.publish_failed = True
            else:
                published += 1
        return published, 0

    def get_success_message(self, num_parent_objects, num_child_objects):
        if num_parent_objects:
            super().get_success_message(num_parent_objects, num_child_objects)
        for translation in self.actionable_objects:
            if getattr(translation, "publish_failed", False):
                messages.error(
                    self.request,
                    _(
                        "'%(object)s' could not be published in %(locale)s "
                        "because of validation errors."
                    )
                    % {
                        "object": translation.source.object_repr,
                        "locale": translation.target_locale.get_display_name(),
                    },
                )

    def get_success_text(self, count):
        return ngettext(
            "%(count)d translation has been published",
            "%(count)d translations have been published",
            count,
        ) % {"count": count}


class UnpublishTranslationBulkAction(TranslationBulkAction):
    display_name = gettext_lazy("Unpublish")
    action_type = "unpublish"
    aria_label = gettext_lazy("Unpublish selected translations")
    action_priority = 20
    confirm_text = gettext_lazy(
        "Are you sure you want to unpublish these translations?"
    )
    action_button_text = gettext_lazy("Yes, unpublish")
    no_action_button_text = gettext_lazy("No, don't unpublish")
    no_access_text = gettext_lazy("You don't have permission to unpublish these:")
    ineligible_text = gettext_lazy("These translations have no live page:")

    def is_eligible(self, translation):
        page = get_target_page(translation)
        return page is not None and page.live

    def has_perm(self, translation):
        page = get_target_page(translation)
        return page.permissions_for_user(self.request.user).can_unpublish()

    @classmethod
    def execute_action(cls, objects, user=None, **kwargs):
        for translation in objects:
            get_target_page(translation).unpublish(user=user)
        return len(objects), 0

    def get_success_text(self, count):
        return ngettext(
            "%(count)d translation has been unpublished",
            "%(count)d translations have been unpublished",
            count,
        ) % {"count": count}


class SyncingTranslationBulkAction(TranslationBulkAction):
    """Sets Translation.enabled, like wagtail-localize's stop and restart views."""

    enable = None

    def is_eligible(self, translation):
        return (
            translation.enabled != self.enable
            and get_target_page(translation) is not None
        )

    def has_perm(self, translation):
        page = get_target_page(translation)
        return page.permissions_for_user(self.request.user).can_edit()

    @classmethod
    def execute_action(cls, objects, user=None, **kwargs):
        for translation in objects:
            translation.enabled = cls.enable
            # save(), not update(), so the progress signal handlers run.
            translation.save(update_fields=["enabled"])
        return len(objects), 0


class StopSyncingTranslationBulkAction(SyncingTranslationBulkAction):
    enable = False
    display_name = gettext_lazy("Stop syncing")
    action_type = "stop_syncing"
    aria_label = gettext_lazy("Stop syncing selected translations")
    action_priority = 40
    action_button_text = gettext_lazy("Yes, stop syncing")
    no_action_button_text = gettext_lazy("No, keep syncing")
    no_access_text = gettext_lazy(
        "You don't have permission to stop syncing for these:"
    )
    ineligible_text = gettext_lazy(
        "These translations are not syncing or have no page:"
    )

    def get_confirm_text(self, count):
        return ngettext(
            "Stop syncing the selected locale? Changes to the source will no longer "
            "be synced to the page.",
            "Stop syncing the selected locales? Changes to the source will no longer "
            "be synced to the pages.",
            count,
        )

    def get_success_text(self, count):
        return ngettext(
            "%(count)d translation has stopped syncing",
            "%(count)d translations have stopped syncing",
            count,
        ) % {"count": count}


class RestartSyncingTranslationBulkAction(SyncingTranslationBulkAction):
    enable = True
    display_name = gettext_lazy("Restart syncing")
    action_type = "restart_syncing"
    aria_label = gettext_lazy("Restart syncing selected translations")
    action_priority = 50
    action_button_text = gettext_lazy("Yes, restart syncing")
    no_action_button_text = gettext_lazy("No, don't restart syncing")
    no_access_text = gettext_lazy(
        "You don't have permission to restart syncing for these:"
    )
    ineligible_text = gettext_lazy(
        "These translations are already syncing or have no page:"
    )

    def get_confirm_text(self, count):
        return ngettext(
            "Restart syncing this locale? It will open in the translation editor "
            "again, and edits made to it while it was not syncing may be replaced "
            "the next time it is published.",
            "Restart syncing these locales? They will open in the translation editor "
            "again, and edits made to them while they were not syncing may be "
            "replaced the next time they are published.",
            count,
        )

    def get_success_text(self, count):
        return ngettext(
            "%(count)d translation has restarted syncing",
            "%(count)d translations have restarted syncing",
            count,
        ) % {"count": count}

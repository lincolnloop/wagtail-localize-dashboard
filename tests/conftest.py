"""
Pytest fixtures for wagtail-localize-dashboard tests.

These fixtures provide reusable test setup for all test files.
"""

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from wagtail.models import Locale, Page
from wagtail_localize.models import Translation, TranslationSource

from tests.helpers import ensure_home_page, ensure_root_page, give_page_permissions
from tests.models import SampleSnippet
from wagtail_localize_dashboard.models import SnippetTranslationProgress

User = get_user_model()


@pytest.fixture
def root_page(db):
    """Create and return the Wagtail root page."""
    return ensure_root_page()


@pytest.fixture
def home_page(db, root_page):
    """Create and return a home page, with the default Site."""
    return ensure_home_page()


@pytest.fixture
def locale_en(db):
    """Create and return English locale."""
    locale, _ = Locale.objects.get_or_create(language_code="en")
    return locale


@pytest.fixture
def locale_de(db):
    """Create and return German locale."""
    locale, _ = Locale.objects.get_or_create(language_code="de")
    return locale


@pytest.fixture
def locale_es(db):
    """Create and return Spanish locale."""
    locale, _ = Locale.objects.get_or_create(language_code="es")
    return locale


@pytest.fixture
def locale_fr(db):
    """Create and return French locale."""
    locale, _ = Locale.objects.get_or_create(language_code="fr")
    return locale


@pytest.fixture
def locale_it(db):
    """Create and return Italian locale."""
    locale, _ = Locale.objects.get_or_create(language_code="it")
    return locale


@pytest.fixture
def test_page(db, home_page, locale_en):
    """Create and return a test page."""
    page = Page(
        title="Test Page",
        slug="test-page",
        locale=locale_en,
        content_type=ContentType.objects.get_for_model(Page),
    )
    home_page.add_child(instance=page)
    return page


@pytest.fixture
def test_page_with_translations(db, test_page, locale_de, locale_es):
    """Create a test page with translations in multiple locales."""
    from wagtail_localize.models import Translation, TranslationSource

    # Create translation source
    translation_source, _ = TranslationSource.get_or_create_from_instance(test_page)

    # Create German translation
    translation_de, _ = Translation.objects.get_or_create(
        source=translation_source,
        target_locale=locale_de,
    )
    translation_de.save_target(publish=True)

    # Create Spanish translation
    translation_es, _ = Translation.objects.get_or_create(
        source=translation_source,
        target_locale=locale_es,
    )
    translation_es.save_target(publish=True)

    return test_page


@pytest.fixture
def admin_user(db):
    """Create and return a superuser."""
    user = User.objects.create_superuser(
        username="admin",
        email="admin@example.com",
        password="password123",
    )
    # Ensure user has is_staff set (should be set by create_superuser, but let's be explicit)
    user.is_staff = True
    user.save()
    return user


@pytest.fixture
def wagtail_user(db):
    """Create and return a user with access to the Wagtail admin (non-superuser)."""
    user = User.objects.create_user(
        username="wagtail",
        email="wagtail@example.com",
        password="password123",
    )
    wagtail_admin_access_perm = Permission.objects.get(
        content_type__app_label="wagtailadmin", codename="access_admin"
    )
    user.user_permissions.add(wagtail_admin_access_perm)
    return user


@pytest.fixture
def regular_user(db):
    """Create and return a regular user (non-staff)."""
    return User.objects.create_user(
        username="user",
        email="user@example.com",
        password="password123",
    )


@pytest.fixture
def admin_client(client, admin_user):
    """Return a client logged in as admin."""
    client.force_login(admin_user)
    return client


@pytest.fixture
def wagtail_client(client, wagtail_user):
    """Return a client logged in as a user with Wagtail admin access."""
    client.force_login(wagtail_user)
    return client


@pytest.fixture
def sample_snippet(locale_en):
    """A single SampleSnippet in the English locale."""
    return SampleSnippet.objects.create(locale=locale_en, heading="Sample Snippet")


@pytest.fixture
def sample_snippet_de(sample_snippet, locale_de):
    """A German translation of sample_snippet."""
    translated = sample_snippet.copy_for_translation(locale_de)
    translated.save()
    return translated


@pytest.fixture
def sample_snippet_de_progress(sample_snippet, sample_snippet_de, locale_de):
    """A SnippetTranslationProgress record (50%) for sample_snippet → German."""
    ct = ContentType.objects.get_for_model(SampleSnippet)
    return SnippetTranslationProgress.objects.create(
        content_type=ct,
        source_object_id=sample_snippet.pk,
        translated_object_id=sample_snippet_de.pk,
        translated_locale=locale_de,
        percent_translated=50,
    )


@pytest.fixture
def translations(test_page_with_translations, locale_de, locale_es, locale_fr):
    """German and Spanish translations with live pages; French with no page."""
    source = TranslationSource.objects.get_for_instance(test_page_with_translations)
    Translation.objects.create(source=source, target_locale=locale_fr)
    # save_target() would defer publishing to on_commit, which the fixture never runs.
    Page.objects.filter(
        translation_key=test_page_with_translations.translation_key,
        locale__in=(locale_de, locale_es),
    ).update(live=True)
    return {
        translation.target_locale.language_code: translation
        for translation in Translation.objects.filter(source=source)
    }


@pytest.fixture
def root_editor(wagtail_user, root_page):
    """A user who can edit every page, but not publish or unpublish any."""
    give_page_permissions(wagtail_user, root_page, "change")
    return wagtail_user

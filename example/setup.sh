#!/bin/bash

# Setup script for wagtail-localize-dashboard example project

set -e

echo "Setting up wagtail-localize-dashboard example..."

# Offer to reset: setup_demo seeds a fresh database and does not clean up
# after a previous run.
if [ -f db.sqlite3 ]; then
    read -r -p "Existing db.sqlite3 found. Delete it and fill with data? [y/N] " reply || reply=""
    case "$reply" in
        y | Y | yes | Yes | YES)
            rm -f db.sqlite3
            echo "Deleted db.sqlite3."
            ;;
        *)
            echo "Left db.sqlite3 untouched. Nothing was changed."
            exit 0
            ;;
    esac
fi

# Run migrations
echo "Running migrations..."
python manage.py migrate

# Set up demo data
echo "Setting up demo data..."
python manage.py setup_demo

# Build translation progress cache
echo "Building translation progress cache..."
python manage.py rebuild_translation_progress

echo ""
echo "Setup complete!"
echo ""
echo "You can now start the development server with:"
echo "  python manage.py runserver"
echo ""
echo "Then visit:"
echo "  Admin: http://localhost:8000/admin/"
echo "  Dashboard: http://localhost:8000/admin/translations/"
echo "  Login: admin / admin"
echo ""

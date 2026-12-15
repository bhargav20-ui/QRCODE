# Instant QR Generator

Generate downloadable QR codes for websites and uploaded files with Django, qrcode, Pillow and SQLite.

## Run locally

Use Python 3.12 in a virtual environment.

```sh
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Open http://127.0.0.1:8000/. Enter website names or URLs separated by spaces or commas, choose files, or combine both. Each batch accepts up to ten items and 10 MB of files. Choose an ink color and preview the first link before saving. The preview sends the first URL to Django and creates no history entry. Files upload only on submission.

Search by domain, file name or link. Download a single PNG or a ZIP of the current results page. Timestamps use Indian Standard Time (Asia/Kolkata, UTC+05:30), including older records.

Run the tests with `python manage.py test`.

## How sharing works

- Website QR codes encode the destination directly. Deleting a record removes it from history. Printed website codes still work.
- File QR codes encode a download link with a random UUID. Anyone with the link can download the file until the owner deletes the record or the database is reset. Use a public HTTPS host to scan from another device.
- Django stores the PNG, target, timestamp and optional file bytes together in SQLite. Browser sessions control history, PNG access and deletion. Clearing the session removes access to management. Older file links rely on the original media directory.

## Render

Connect the main branch to a Python web service. Use `bash build.sh` to install dependencies, collect static files and migrate the default SQLite database. Start with `python manage.py migrate --noinput && gunicorn QRCODE.wsgi:application`. Set a stable, private `SECRET_KEY` in Render. Django uses Render's external hostname for HTTPS links. Add custom domains through the comma-separated `ALLOWED_HOSTS` environment variable.

Default local SQLite storage is temporary on an ephemeral service. For persistent history and downloads, mount a persistent disk and set `SQLITE_PATH` to a database file on it. For that configuration, move migrations entirely to startup because the disk is available at runtime.

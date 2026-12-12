"""Builds tests/fixtures/amplitude_export.zip -- a hand-built stand-in for
an Amplitude Export API response (a zip of gzip-compressed NDJSON files).

Run with: python tests/fixtures/build_amplitude_fixture.py
Re-run and commit the output whenever the fixture's event data needs to change.
"""

import gzip
import io
import json
import os
import zipfile

FIXTURE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "amplitude_export.zip")

# Split across two gz members, as a real export spans one file per processed hour.
FILE_1_LINES = [
    json.dumps(
        {"user_id": "user_1", "device_id": "dev_1", "event_time": "2026-01-01 10:00:00.000", "event_type": "login"}
    ),
    json.dumps(
        {
            "user_id": "user_1",
            "device_id": "dev_1",
            "event_time": "2026-01-02 11:00:00.000",
            "event_type": "workout_logged",
        }
    ),
    "this is not valid json",
]

FILE_2_LINES = [
    json.dumps(
        {"user_id": "user_2", "device_id": "dev_2", "event_time": "2026-01-01 09:00:00.000", "event_type": "login"}
    ),
    json.dumps(
        {
            "user_id": "user_2",
            "device_id": "dev_2",
            "event_time": "2026-01-03 09:00:00.000",
            "event_type": "subscription_canceled",
        }
    ),
    # No user_id -- should fall back to device_id.
    json.dumps({"device_id": "device_abc", "event_time": "2026-01-01 08:00:00.000", "event_type": "content_viewed"}),
    # No user_id and no device_id -- should be skipped entirely.
    json.dumps({"event_time": "2026-01-01 08:00:00.000", "event_type": "check_in"}),
]


def _gzip_lines(lines):
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb") as gz:
        gz.write("\n".join(lines).encode("utf-8"))
    return buf.getvalue()


def main():
    with zipfile.ZipFile(FIXTURE_PATH, "w") as archive:
        archive.writestr("123_1_amplitude_events.json.gz", _gzip_lines(FILE_1_LINES))
        archive.writestr("123_2_amplitude_events.json.gz", _gzip_lines(FILE_2_LINES))
    print(f"Wrote {FIXTURE_PATH}")


if __name__ == "__main__":
    main()

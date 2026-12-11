#!/usr/bin/env python3
"""
Scheduled points grant: adds points to every regular user (role='user').
Administrators are never included.

Production mode: grants once per day at a set Pacific time.
Test mode: set TEST_EVERY_MINUTES to a number above 0 (e.g. 5) to grant
every N minutes instead.

Run this script from cron every minute. The script decides on its own
whether the current period has already been granted, so each period is
granted exactly once. Server time zone, daylight saving time, and missed
runs (e.g. after a reboot) are all handled; a missed grant is made up on
the next run.
When run by cron, it only writes to the log when it actually grants or
hits an error. When run manually in a terminal, it prints full details.

Usage (place in the project root, next to wsgi.py):
    python3 add_points.py --dry-run   # show status and next grant time, no changes
    python3 add_points.py             # grant now if due and not yet granted
"""
import argparse
import logging
import os
import sys
from datetime import datetime, date, time, timedelta
from zoneinfo import ZoneInfo

# ===================== Settings (edit only here) =====================
START_DATE = "2026-12-10"   # First day to grant (Pacific date)
GRANT_TIME = "00:00"        # Daily grant time (Pacific, 24-hour, e.g. "08:30")
POINTS_TO_ADD = 100
POINTS_COLUMN = "points"    # Change to "self_points" to grant that column instead

TEST_EVERY_MINUTES = 120      # Testing: 5 = grant every 5 minutes (GRANT_TIME is ignored)
                            # Must be 0 in production. Number only, no quotes.
# =====================================================================

# Make the project's utils package importable no matter where this runs from
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pymysql
from utils.config import DB_HOST, DB_USER, DB_PASS, DB_NAME

TZ = ZoneInfo("America/Los_Angeles")
LOG_TABLE = "tbl_points_grant_log"
INTERACTIVE = sys.stdout.isatty()   # True when run in a terminal, False under cron

logging.Formatter.converter = lambda *args: datetime.now(TZ).timetuple()
logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                    format="%(asctime)s PT [%(levelname)s] %(message)s")
log = logging.getLogger("add_points")

# Used only to prevent duplicate grants; not a user-facing points history
CREATE_LOG_TABLE = f"""
CREATE TABLE IF NOT EXISTS `{LOG_TABLE}` (
    `batch_key`      VARCHAR(32) NOT NULL,
    `points`         INT NOT NULL,
    `affected_users` INT NOT NULL,
    `created_at`     DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (`batch_key`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""


def note(msg, *args):
    """Skip/status messages: shown only in a terminal, so cron logs stay quiet."""
    if INTERACTIVE:
        log.info(msg, *args)


def fmt(dt):
    return dt.strftime("%Y-%m-%d %H:%M") + " PT"


def batch_info(now):
    """
    Work out which grant period ("batch") the current time belongs to.
    Returns (batch_key, start_reached, first_grant_time, next_grant_time).
    """
    start = date.fromisoformat(START_DATE)

    if TEST_EVERY_MINUTES > 0:
        # Test mode: round down to the N-minute slot, e.g. 10:07 -> 10:05
        n = TEST_EVERY_MINUTES
        slot = now.replace(second=0, microsecond=0)
        slot -= timedelta(minutes=(slot.hour * 60 + slot.minute) % n)
        return (slot.strftime("%Y-%m-%d %H:%M"),
                slot.date() >= start,
                fmt(datetime.combine(start, time(0, 0))),
                fmt(slot + timedelta(minutes=n)))

    # Production mode: with GRANT_TIME=08:00, 12-11 07:59 still belongs to
    # the 12-10 batch; from 12-11 08:00 on it belongs to the 12-11 batch
    h, m = map(int, GRANT_TIME.split(":"))
    d = (now - timedelta(hours=h, minutes=m)).date()
    return (d.isoformat(),
            d >= start,
            fmt(datetime.combine(start, time(h, m))),
            fmt(datetime.combine(d + timedelta(days=1), time(h, m))))


def already_granted(cur, batch_key):
    cur.execute("SHOW TABLES LIKE %s", (LOG_TABLE,))
    if not cur.fetchone():
        return False
    cur.execute(f"SELECT 1 FROM `{LOG_TABLE}` WHERE `batch_key` = %s", (batch_key,))
    return cur.fetchone() is not None


def dry_run(conn, now):
    batch_key, started, first_at, next_at = batch_info(now)
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM `tbl_users` WHERE `role` = 'user'")
        n_users = cur.fetchone()[0]
        done = already_granted(cur, batch_key)

    mode = (f"TEST mode: every {TEST_EVERY_MINUTES} min" if TEST_EVERY_MINUTES > 0
            else f"PRODUCTION mode: daily at {GRANT_TIME} PT")
    log.info("[dry-run] Now: %s; %s, starting %s, +%d each (%s column)",
             fmt(now), mode, START_DATE, POINTS_TO_ADD, POINTS_COLUMN)
    if not started:
        log.info("[dry-run] Start date not reached yet. First grant: %s", first_at)
    elif not done:
        log.info("[dry-run] Batch %s not granted yet. A real run would grant %d regular users now",
                 batch_key, n_users)
    else:
        log.info("[dry-run] Batch %s already granted. Next grant: %s", batch_key, next_at)


def grant(conn, now):
    batch_key, started, first_at, next_at = batch_info(now)
    if not started:
        note("Start date not reached yet (first grant: %s). Skipping", first_at)
        return

    # CREATE TABLE is DDL and commits implicitly, so run it before the grant transaction
    with conn.cursor() as cur:
        cur.execute(CREATE_LOG_TABLE)
    conn.commit()

    with conn.cursor() as cur:
        # Claim this batch first: a primary-key conflict means it was already granted
        try:
            cur.execute(
                f"INSERT INTO `{LOG_TABLE}` (`batch_key`, `points`, `affected_users`) VALUES (%s, %s, 0)",
                (batch_key, POINTS_TO_ADD),
            )
        except pymysql.err.IntegrityError:
            conn.rollback()
            note("Batch %s already granted. Next grant: %s", batch_key, next_at)
            return

        affected = cur.execute(
            f"UPDATE `tbl_users` SET `{POINTS_COLUMN}` = `{POINTS_COLUMN}` + %s WHERE `role` = 'user'",
            (POINTS_TO_ADD,),
        )
        cur.execute(
            f"UPDATE `{LOG_TABLE}` SET `affected_users` = %s WHERE `batch_key` = %s",
            (affected, batch_key),
        )

    # Batch record and points update share one transaction: both succeed or both roll back
    conn.commit()
    log.info("Batch %s granted: +%d to each of %d regular users", batch_key, POINTS_TO_ADD, affected)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="show status only, change nothing")
    args = parser.parse_args()

    now = datetime.now(TZ)

    try:
        conn = pymysql.connect(host=DB_HOST, user=DB_USER, password=DB_PASS, database=DB_NAME,
                               charset="utf8mb4", autocommit=False, connect_timeout=10)
    except Exception:
        log.exception("Failed to connect to the database")
        return 1

    try:
        if args.dry_run:
            dry_run(conn, now)
        else:
            grant(conn, now)
        return 0
    except Exception:
        conn.rollback()
        log.exception("Grant failed, rolled back")
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())

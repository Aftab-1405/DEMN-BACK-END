"""
One-time script to clean up existing stale Celery task metadata keys from Redis.
यह script आपके Redis में stored सभी old Celery task metadata keys को clean करेगा।

Usage:
    python cleanup_stale_celery_keys.py
"""

import json
import os
import sys

import redis


def cleanup_stale_celery_keys(dry_run=False, min_age_hours=1):
    """
    Clean up stale Celery task metadata keys from Redis DB 0.

    Args:
        dry_run (bool): If True, only show what would be deleted without actually deleting
        min_age_hours (int): Minimum age in hours for keys to be considered stale
    """

    print("=" * 80)
    print("🧹 CELERY TASK KEYS CLEANUP SCRIPT")
    print("=" * 80)
    print()

    if dry_run:
        print(
            "⚠️  DRY RUN MODE - No keys will be deleted, only showing what would be deleted"
        )
        print()

    # Get Celery Redis URL (DB 0)
    celery_redis_url = os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/0")

    print(f"Connecting to Redis: {celery_redis_url}")

    try:
        # Connect to Redis DB 0 (Celery database)
        redis_client = redis.from_url(celery_redis_url, decode_responses=True)
        redis_client.ping()
        print("✅ Connected to Redis successfully!")
    except Exception as e:
        print(f"❌ Failed to connect to Redis: {e}")
        print("\nMake sure Redis is running on localhost:6379")
        return

    print()
    print(
        f"Scanning for celery-task-meta-* keys (minimum age: {min_age_hours} hours)..."
    )
    print("-" * 80)

    # Collect all Celery task meta keys
    celery_keys = []
    keys_scanned = 0

    try:
        for key in redis_client.scan_iter(match="celery-task-meta-*", count=100):
            keys_scanned += 1
            celery_keys.append(key)

            if keys_scanned % 50 == 0:
                print(f"  Scanned {keys_scanned} keys...")
    except Exception as e:
        print(f"❌ Error scanning keys: {e}")
        return

    print(f"✅ Found {len(celery_keys)} Celery task metadata keys")
    print()

    if not celery_keys:
        print("✅ No Celery task metadata keys found to clean up!")
        return

    # Analyze keys
    print("Analyzing keys...")
    print("-" * 80)

    keys_to_delete = []
    keys_with_expiration = []
    keys_without_expiration = []
    expired_keys = []
    task_counter = {}

    min_age_seconds = min_age_hours * 3600

    for key in celery_keys:
        try:
            # Get TTL
            ttl = redis_client.ttl(key)

            # Get key data to check task name and status
            task_name = "UNKNOWN"
            try:
                key_data = redis_client.get(key)
                if key_data:
                    task_meta = json.loads(key_data)
                    task_name = task_meta.get("task_name", "UNKNOWN")
            except Exception as parse_error:
                print(f"⚠️  Failed to parse key {key}: {parse_error}")

            # Count tasks by name
            task_counter[task_name] = task_counter.get(task_name, 0) + 1

            # Categorize keys
            if ttl == -2:
                # Key already expired or doesn't exist
                expired_keys.append(key)
                keys_to_delete.append((key, "expired", task_name))
            elif ttl == -1:
                # No expiration set - definitely delete
                keys_without_expiration.append(key)
                keys_to_delete.append((key, "no_expiration", task_name))
            elif ttl > min_age_seconds:
                # Very long TTL - likely stale old key
                keys_to_delete.append((key, "stale_long_ttl", task_name))
            else:
                # Has expiration and reasonable TTL - keep it
                keys_with_expiration.append(key)

        except Exception as e:
            print(f"⚠️  Error analyzing key {key}: {e}")

    # Print analysis
    print(f"Total keys found: {len(celery_keys)}")
    print(f"  - Keys with expiration: {len(keys_with_expiration)}")
    print(f"  - Keys without expiration: {len(keys_without_expiration)}")
    print(f"  - Expired keys: {len(expired_keys)}")
    print(f"  - Keys to delete: {len(keys_to_delete)}")
    print()

    # Show task distribution
    if task_counter:
        print("Task distribution:")
        print("-" * 80)
        for task_name, count in sorted(
            task_counter.items(), key=lambda x: x[1], reverse=True
        ):
            percentage = (count / len(celery_keys)) * 100
            print(f"  {task_name}: {count} keys ({percentage:.1f}%)")
        print()

    if not keys_to_delete:
        print("✅ No stale keys found to clean up!")
        print("All keys have proper expiration set.")
        return

    # Delete keys
    print("=" * 80)
    if dry_run:
        print(f"🔍 DRY RUN: Would delete {len(keys_to_delete)} keys")
    else:
        print(f"🗑️  Deleting {len(keys_to_delete)} stale keys...")
    print("=" * 80)
    print()

    deleted_count = 0
    errors = []

    # Group deletions by reason
    deletions_by_reason = {}

    for key, reason, _task_name in keys_to_delete:
        if reason not in deletions_by_reason:
            deletions_by_reason[reason] = []
        deletions_by_reason[reason].append(key)

    # Delete keys
    for reason, keys in deletions_by_reason.items():
        print(f"Deleting {len(keys)} keys ({reason})...")

        for key in keys:
            try:
                if not dry_run:
                    redis_client.delete(key)
                deleted_count += 1

                if deleted_count % 50 == 0:
                    print(f"  Deleted {deleted_count}/{len(keys_to_delete)} keys...")

            except Exception as e:
                error_msg = f"Failed to delete {key}: {e}"
                errors.append(error_msg)
                print(f"  ⚠️  {error_msg}")

    print()
    print("=" * 80)
    if dry_run:
        print("✅ DRY RUN COMPLETE")
        print(f"   Would delete: {deleted_count} keys")
    else:
        print("✅ CLEANUP COMPLETE")
        print(f"   Keys deleted: {deleted_count}")

    if errors:
        print(f"   Errors: {len(errors)}")

    print("=" * 80)

    # Summary by reason
    if deletions_by_reason:
        print()
        print("Summary by deletion reason:")
        print("-" * 80)
        for reason, keys in deletions_by_reason.items():
            print(f"  {reason}: {len(keys)} keys")

    print()

    if not dry_run:
        # Verify cleanup
        remaining_keys = []
        try:
            for key in redis_client.scan_iter(match="celery-task-meta-*", count=100):
                remaining_keys.append(key)
        except Exception as scan_error:
            print(f"⚠️  Failed to verify remaining keys: {scan_error}")

        if remaining_keys:
            print(
                f"ℹ️  {len(remaining_keys)} Celery keys still remain (these have proper expiration)"
            )
        else:
            print("✅ All Celery task metadata keys cleaned up!")

        print()
        print("💡 Note: New task results will automatically expire after 1 hour")
        print("   (configured via CELERY_RESULT_EXPIRES setting)")


def main():
    """Main function with command-line argument parsing"""
    import argparse

    parser = argparse.ArgumentParser(
        description="Clean up stale Celery task metadata keys from Redis",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Dry run (see what would be deleted without actually deleting)
  python cleanup_stale_celery_keys.py --dry-run
  
  # Clean up keys older than 1 hour (default)
  python cleanup_stale_celery_keys.py
  
  # Clean up keys older than 24 hours
  python cleanup_stale_celery_keys.py --min-age 24
        """,
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Only show what would be deleted without actually deleting",
    )

    parser.add_argument(
        "--min-age",
        type=int,
        default=1,
        help="Minimum age in hours for keys to be considered stale (default: 1)",
    )

    args = parser.parse_args()

    try:
        cleanup_stale_celery_keys(dry_run=args.dry_run, min_age_hours=args.min_age)
    except KeyboardInterrupt:
        print("\n\n⚠️  Cleanup interrupted by user")
        sys.exit(1)
    except Exception as e:
        print(f"\n\n❌ Unexpected error: {e}")
        import traceback

        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()

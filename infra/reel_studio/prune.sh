#!/usr/bin/env bash
# Retention helper for the reel studio state directory.
#
#   bash infra/reel_studio/prune.sh <data-dir> <days> [apply]
#
# Dry-run unless the third argument is exactly "apply". Deletes capture sessions and rendered
# reels older than <days>. Rendered reels own their MP4, so pruning sessions never breaks a
# finished reel; it only prevents re-rendering from the original take.
set -euo pipefail

DATA_DIR="${1:?usage: prune.sh <data-dir> <days> [apply]}"
DAYS="${2:?usage: prune.sh <data-dir> <days> [apply]}"
MODE="${3:-dry-run}"

if [[ ! -d "$DATA_DIR" ]]; then
	echo "prune: $DATA_DIR is not a directory" >&2
	exit 2
fi
if ! [[ "$DAYS" =~ ^[0-9]+$ ]]; then
	echo "prune: <days> must be a non-negative integer" >&2
	exit 2
fi

for kind in sessions reels; do
	target="$DATA_DIR/$kind"
	[[ -d "$target" ]] || continue
	mapfile -t old < <(find "$target" -mindepth 1 -maxdepth 1 -type d -mtime "+$DAYS" -print | sort)
	printf '%s: %d %s older than %s days\n' "$kind" "${#old[@]}" "$target" "$DAYS"
	for path in "${old[@]:-}"; do
		[[ -n "$path" ]] || continue
		size=$(du -sh "$path" 2>/dev/null | cut -f1)
		if [[ "$MODE" == "apply" ]]; then
			rm -rf -- "$path"
			printf '  deleted %s (%s)\n' "$path" "$size"
		else
			printf '  would delete %s (%s)\n' "$path" "$size"
		fi
	done
done

if [[ "$MODE" != "apply" ]]; then
	echo "prune: dry-run only — re-run with 'apply' to delete"
fi

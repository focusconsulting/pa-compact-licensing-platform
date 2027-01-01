#!/usr/bin/env bash
# Record that /csg-review has read an area, or check that it has. deliver.sh runs the check,
# so that a delivery is not built from files nobody has reviewed.
#
#   reviewed.sh record <source-repo> <commit> <list>...
#   reviewed.sh check  <source-repo> <commit> <list>
#
# A record is of an area's files as they are at a commit. It holds at any other commit where
# every one of those files is the same, and stops holding as soon as one changes. Records are
# lines in csg-reviews.log beside the path lists, which are kept outside this repo, so a
# record is never delivered and lasts from one session to the next.
set -euo pipefail

action=$1 src=$2 commit=$(git -C "$2" rev-parse --verify "$3^{commit}")
shift 3
list() { grep -hvE '^\s*(#|$)' "$@"; }

# One ID for an area's files at the commit. It changes when a listed path is added, removed,
# or has different content.
id_of_listed_files() { # <list>
    while read -r p; do
        echo "$p $(git -C "$src" rev-parse -q --verify "$commit:$p" 2>/dev/null || echo absent)"
    done < <(list "$1") | git hash-object --stdin
}

for path_list in "$@"; do
    area=$(basename "$path_list" .txt)
    records=$(cd "$(dirname "$path_list")" && pwd)/csg-reviews.log
    files_id=$(id_of_listed_files "$path_list")
    case $action in
        record)
            echo "$files_id $area $commit $(date -u +%F)" >> "$records"
            echo "recorded: /csg-review of $area as it is at $commit"
            ;;
        check)
            grep -qs "^$files_id $area " "$records"
            ;;
        *)
            echo "usage: reviewed.sh record|check <source-repo> <commit> <list>..." >&2
            exit 2
            ;;
    esac
done

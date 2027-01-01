#!/usr/bin/env bash
# Build one delivery branch for the client repo: the paths a list names, as they are at
# a commit of this repo, in a single commit on top of a base. The base is the client's
# main, the branch below it in a stack, or the branch itself to add a commit to a branch
# that exists. Stops before touching the clone if a path matches focus-specific.txt,
# unless unchecked.txt names the file. Stops, too, unless /csg-review has been recorded for
# the area's files as they are at the commit (see reviewed.sh). Pushes nothing.
#
#   deliver.sh [--without-review] <source-repo> <commit> <delivery-clone> <base> <branch> <title> <list>
#
# <delivery-clone> is a clone of the client repo. <list> is a file of paths, one a line;
# its name without .txt is the area's name, recorded in the commit. --without-review builds
# without a recorded review, and says so in the output.
set -euo pipefail

without_review=
if [ "${1:-}" = --without-review ]; then without_review=1; shift; fi
src=$1 commit=$(git -C "$1" rev-parse --verify "$2^{commit}") dst=$3 base=$4 branch=$5 title=$6 lists=$(cd "$(dirname "$7")" && pwd) area=$(basename "$7" .txt)
here=$(cd "$(dirname "$0")" && pwd)
list() { grep -hvE '^\s*(#|$)' "$@"; }

if [ -n "$without_review" ]; then
    echo "WITHOUT REVIEW: building $branch with no check that /csg-review has read $area at $commit" >&2
elif ! "$here/reviewed.sh" check "$src" "$commit" "$lists/$area.txt"; then
    echo "not reviewed: no /csg-review is recorded for $area as it is at $commit." >&2
    echo "Run /csg-review on the area, then: scripts/deliver/reviewed.sh record $src $commit $lists/$area.txt" >&2
    exit 1
fi

# Export an area's paths at a commit, minus the excluded ones, into a new directory.
export_tree() { # <commit> <area> ; prints the directory
    local out paths=()
    out=$(mktemp -d)
    while read -r p; do
        if git -C "$src" cat-file -e "$1:$p" 2>/dev/null; then paths+=("$p"); fi
    done < <(list "$lists/$2.txt")
    git -C "$src" archive "$1" -- "${paths[@]}" | tar -x -C "$out"
    while read -r p; do
        case $p in
            */*) rm -rf "${out:?}/$p" ;;
            *) find "$out" -name "$p" -prune -exec rm -rf {} + ;;
        esac
    done < <(list "$here/exclude.txt")
    echo "$out"
}

new=$(export_tree "$commit" "$area")
if (cd "$new" && grep -rnIE -f <(list "$here/focus-specific.txt") . | grep -vFf <(list "$here/unchecked.txt" | sed 's|^|./|; s|$|:|')) >&2; then
    echo "focus-specific: the lines above match scripts/deliver/focus-specific.txt; fix them in $src and redeliver" >&2
    exit 1
fi

git -C "$dst" checkout -q -B "$branch" "$base"

# Drift: the client's copy of each delivered path must still be what a delivery put there.
# A fix made in the client repo would otherwise be lost. An area is checked when its list
# sits beside <list>, against its latest delivery on the base.
deliveries=$(mktemp)
seen=" "
while IFS='|' read -r from delivered; do
    [ -n "$from" ] || continue
    case $seen in *" $delivered "*) continue ;; esac
    seen="$seen$delivered "
    [ -f "$lists/$delivered.txt" ] || { echo "not checked for drift: no list for $delivered" >&2; continue; }
    echo "$delivered|$from|$(export_tree "$from" "$delivered")" >> "$deliveries"
done < <(git -C "$dst" log "$base" --format='%(trailers:key=Source-Commit,valueonly,separator=)|%(trailers:key=Delivered-Area,valueonly,separator=)')

# Whether a path is the same in a delivery's files and in the client's copy, or absent from both.
same_as_delivered() { # <delivery's directory> <path>
    if [ ! -e "$1/$2" ] && [ ! -e "$dst/$2" ]; then return 0; fi
    diff -rq "$1/$2" "$dst/$2" >/dev/null 2>&1
}
# Whether an area's list names a path, or a directory the path is in.
list_covers() { # <area> <path>
    list "$lists/$1.txt" | awk -v p="$2" '$0 == p || index(p, $0 "/") == 1 { found = 1 } END { exit !found }'
}

# Two areas can cover the same path, as when one area is everything delivered so far. Such a
# path may match the latest delivery of any area that covers it.
while IFS='|' read -r delivered from expected; do
    while read -r p; do
        same_as_delivered "$expected" "$p" && continue
        matched=
        while IFS='|' read -r other _ other_expected; do
            [ "$other" != "$delivered" ] || continue
            if list_covers "$other" "$p" && same_as_delivered "$other_expected" "$p"; then matched=1; break; fi
        done < "$deliveries"
        [ -n "$matched" ] || { echo "drift: $p differs from delivery $from" >&2; exit 1; }
    done < <(list "$lists/$delivered.txt")
done < "$deliveries"
while IFS='|' read -r _ _ expected; do rm -rf "$expected"; done < "$deliveries"
rm -f "$deliveries"

# Replace the area's paths, and only those, with the commit's.
while read -r p; do git -C "$dst" rm -rq --ignore-unmatch -- "$p"; rm -rf "${dst:?}/$p"; done < <(list "$lists/$area.txt")
cp -a "$new/." "$dst/"
rm -rf "$new"
# Forced, since this repo tracks files its own .gitignore names, such as .env.example.
while read -r p; do
    if [ -e "$dst/$p" ]; then git -C "$dst" add -f -- "$p"; fi
done < <(list "$lists/$area.txt")

if git -C "$dst" diff --cached --quiet; then
    echo "nothing to deliver: $branch already holds $area as it is at $commit"
    exit 0
fi
git -C "$dst" commit -q -m "$title" -m "Source-Commit: $commit
Delivered-Area: $area"
git -C "$dst" show --stat --format='%h %s' HEAD | tail -1

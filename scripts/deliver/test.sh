#!/usr/bin/env bash
# Tests that deliver.sh builds a delivery only when /csg-review is recorded for the area's
# files (reviewed.sh). Each case runs against a source repository and a client repository
# made in a temporary directory, which is removed at the end. Prints each failed case and
# exits 1 if any failed.
#
#   scripts/deliver/test.sh
set -u

here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"

git_as_test_user() { git -c user.name=test -c user.email=test@example.com -c commit.gpgsign=false "$@"; }

failures=0
# Compare what a case produced with what it should have, and count a failure when they differ.
expect() { # <case> <expected> <actual>
    if [ "$2" = "$3" ]; then
        echo "ok: $1"
    else
        echo "FAILED: $1: expected '$2', got '$3'"
        failures=$((failures + 1))
    fi
}
deliver() { "$here/deliver.sh" "$@" >/dev/null 2>"$work/stderr"; echo $?; }
commits_on_delivery_branch() { git -C client rev-list --count delivery/01 2>/dev/null || echo 0; }

# A source with one delivered folder (docs) and one that is not delivered (other), a client
# repository with one commit, and the list for an area that delivers docs.
mkdir src client lists
echo docs > lists/01-area.txt
(
    cd src && git_as_test_user init -q -b main && mkdir docs other
    echo one > docs/a.md && echo x > other/b
    git_as_test_user add . && git_as_test_user commit -qm one
)
(
    cd client && git_as_test_user init -q -b main
    git config user.name test && git config user.email test@example.com && git config commit.gpgsign false
    git_as_test_user commit -q --allow-empty -m base
)
first_commit=$(git -C src rev-parse HEAD)

expect "a delivery with no recorded review exits 1" 1 "$(deliver src HEAD client main delivery/01 first lists/01-area.txt)"
expect "a refused delivery creates no branch in the client repository" 0 "$(commits_on_delivery_branch)"

"$here/reviewed.sh" record src HEAD lists/01-area.txt >/dev/null
expect "a delivery after its review is recorded exits 0" 0 "$(deliver src HEAD client main delivery/01 first lists/01-area.txt)"
expect "that delivery adds one commit on top of the client's base" 2 "$(commits_on_delivery_branch)"

(cd src && echo y > other/b && git_as_test_user commit -qam two)
"$here/reviewed.sh" check src HEAD lists/01-area.txt
expect "a record still holds after a change outside the area" 0 $?

(cd src && echo two > docs/a.md && git_as_test_user commit -qam three)
expect "a delivery after a change inside the area exits 1" 1 "$(deliver src HEAD client delivery/01 delivery/01 second lists/01-area.txt)"

expect "a delivery with --without-review exits 0" 0 "$(deliver --without-review src HEAD client delivery/01 delivery/01 second lists/01-area.txt)"
expect "a delivery with --without-review says so" 1 "$(grep -c '^WITHOUT REVIEW: ' "$work/stderr")"

cp lists/01-area.txt lists/02-same.txt
"$here/reviewed.sh" check src "$first_commit" lists/02-same.txt
expect "one area's record does not count for another area with the same paths" 1 $?

"$here/reviewed.sh" unknown-action src HEAD lists/01-area.txt 2>/dev/null
expect "an unknown action exits 2" 2 $?

[ "$failures" -eq 0 ] || exit 1

#!/usr/bin/env bash
# Bisection script to find which test creates unwanted files/state
# Usage, from the project root:
#   bash <skill-dir>/references/find-polluter.sh <file_or_dir_to_check> <test_pattern> [test_command]
# test_command runs one test file, which is appended to it (default: npm test).
# Examples: bash <skill-dir>/references/find-polluter.sh 'tmp/leftover.db' 'src/**/*.test.ts'
#           bash <skill-dir>/references/find-polluter.sh 'out.log' 'tests/test_*.py' 'python -m pytest -q'
# Exit: 0 no polluter, 1 polluter found, 2 nothing was checked (bad arguments or setup)

set -e

if [ $# -lt 2 ] || [ $# -gt 3 ]; then
  echo "Usage: $0 <file_to_check> <test_pattern> [test_command, default: npm test]"
  echo "Example: $0 'tmp/leftover.db' 'src/**/*.test.ts'"
  exit 2
fi

POLLUTION_CHECK="$1"
TEST_PATTERN="$2"
read -r -a TEST_CMD <<< "${3:-npm test}"

echo "🔍 Searching for test that creates: $POLLUTION_CHECK"
echo "Test pattern: $TEST_PATTERN"
echo ""

# Get list of test files (find . emits ./-prefixed paths, so accept the
# pattern written with or without a leading ./)
TEST_PATTERN="${TEST_PATTERN#./}"
# find -path can't match '**/' against zero directory levels, so a pattern
# like src/**/*.test.ts would skip src/top.test.ts; also try the pattern
# with '**/' collapsed to cover files directly under the base directory.
TEST_FILES=$(find . \( -path "./$TEST_PATTERN" -o -path "./${TEST_PATTERN//\*\*\//}" \) | sort -u)
if [ -z "$TEST_FILES" ]; then
  TOTAL=0
else
  TOTAL=$(printf '%s\n' "$TEST_FILES" | wc -l | tr -d ' ')
fi

echo "Found $TOTAL test files"
echo ""

# Checking nothing must not look like "clean".
if [ "$TOTAL" -eq 0 ]; then
  echo "❌ No test files match '$TEST_PATTERN' under $(pwd). Run from the project root."
  exit 2
fi
if [ -e "$POLLUTION_CHECK" ]; then
  echo "❌ '$POLLUTION_CHECK' already exists. Remove it first, then re-run."
  exit 2
fi

COUNT=0
while IFS= read -r TEST_FILE; do  # one path per line: names with spaces stay whole
  COUNT=$((COUNT + 1))
  echo "[$COUNT/$TOTAL] Testing: $TEST_FILE"

  # Run the test
  "${TEST_CMD[@]}" "$TEST_FILE" < /dev/null > /dev/null 2>&1 || true  # stdin: keep the file list

  # Check if pollution appeared
  if [ -e "$POLLUTION_CHECK" ]; then
    echo ""
    echo "🎯 FOUND POLLUTER!"
    echo "   Test: $TEST_FILE"
    echo "   Created: $POLLUTION_CHECK"
    echo ""
    echo "Pollution details:"
    ls -la "$POLLUTION_CHECK"
    echo ""
    echo "To investigate:"
    echo "  ${TEST_CMD[*]} '$TEST_FILE'    # Run just this test"
    echo "  cat '$TEST_FILE'    # Review test code"
    exit 1
  fi
done <<< "$TEST_FILES"

echo ""
echo "✅ No polluter found - all tests clean!"
exit 0

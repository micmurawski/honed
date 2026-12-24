# What learn.sh and test.sh need, sourced by both: sets HERE, the example's folder, exports the image and the
# credentials file to use, and stops with a list of everything that is missing. Works with bash 3.2.

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
export HONED_BENCHMARK_IMAGE="${HONED_BENCHMARK_IMAGE:-honed-legal}"
export HONED_BENCHMARK_ENV="${HONED_BENCHMARK_ENV:-$HOME/.config/honed/claude.env}"

missing=""
need() { missing="$missing  - $1
"; }

if ! command -v docker >/dev/null; then
  need "Docker: the docker command is not on the PATH"
elif ! docker image inspect "$HONED_BENCHMARK_IMAGE" >/dev/null 2>&1; then
  need "the image $HONED_BENCHMARK_IMAGE (with Docker running): docker build -t $HONED_BENCHMARK_IMAGE $HERE"
fi
[ -f "$HONED_BENCHMARK_ENV" ] ||
  need "the credentials file $HONED_BENCHMARK_ENV: a line CLAUDE_CODE_OAUTH_TOKEN=... from \`claude setup-token\`"
python3 -c 'import honed.experiment.__main__' >/dev/null 2>&1 ||
  need "Python 3.11 or later with honed, as python3: python3 -m pip install -e $REPO"

if [ -n "$missing" ]; then
  printf 'Missing:\n%s' "$missing" >&2
  exit 1
fi

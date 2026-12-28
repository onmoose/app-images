#!/bin/bash
# The `omp` command of this image. It starts oh-my-pi, and when moose gives an
# OpenAI-compatible provider (OMP_CUSTOM_BASE_URL and OMP_CUSTOM_MODEL) it adds
# the extension that registers it (openai-provider.js). It is first on PATH, so a
# new session, a resumed one and an `omp` typed in a plain shell all get it.
#
# start.d/provider.sh makes the file below when that extension works.
#
# With no provider set, oh-my-pi gets exactly what it was given. The words below
# are the ones it only knows as the first argument: help, version, a built-in
# shell, a hidden worker, and words it answers with a hint. Any other command
# still works behind `-e`, because oh-my-pi moves it to the front itself.
if [ -e /tmp/moose-terminal/openai-provider ]; then
  case "${1:-}" in
    -h | --help | -v | --version | help | --license | --smoke-test) ;;
    bash | sh | zsh | __omp_*) ;;
    extensions | list | remove | uninstall | marketplace | discover | upgrade | enable | disable) ;;
    *) set -- -e /opt/moose-terminal/openai-provider.js "$@" ;;
  esac
fi
exec /opt/omp/bin/omp "$@"

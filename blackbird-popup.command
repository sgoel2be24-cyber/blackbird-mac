#!/bin/zsh
# Opened by the talk key's helper (blackbird-keys --agent) when blackbird is not running.
printf '\e[8;22;110t'   # a smaller window
exec ~/.local/bin/blackbird --voice --always-listen --popup

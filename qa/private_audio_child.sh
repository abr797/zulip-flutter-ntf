# Shared check for this Bash's own running/stopped children. Do not pipe
# the jobs builtin from a subshell: that can lose the parent job table.
audio_child_active() {
  local active
  active="$({ jobs -pr; jobs -ps; })"
  grep -Fxq "$1" <<< "$active"
}

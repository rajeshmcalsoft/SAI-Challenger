#!/usr/bin/env bash
# usage: logrotate_images.sh [status|build|build-test|rollback] [image ...]
#   status      per image: does the tag have the log rotation layer, and does its running container (default)
#   build       keep the current image once as <image>-orig, then build <image> = <image>-orig + log rotation
#   build-test  build <image>-lrtest from the same base and leave <image> alone
#   rollback    point <image> back at <image>-orig
# Images default to the three PoC targets. Only image tags change: running containers keep their image until
# they are recreated (tests/poc/RUNBOOK.md, section 4a). The layer comes from scripts/poc/logrotate/.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
CMD=${1:-status}; [ $# -gt 0 ] && shift
IMAGES=("$@")
[ ${#IMAGES[@]} -gt 0 ] || IMAGES=(sc-trident2-saivs:trixie sc-vpp-saivpp:trixie sc-thrift-trident2-saivs:trixie)
LABEL=sai-poc.logrotate
fail=0

id_of() { docker image inspect -f '{{.Id}}' "$1" 2>/dev/null | cut -c8-19; }
layered() { [ "$(docker image inspect -f "{{index .Config.Labels \"$LABEL\"}}" "$1" 2>/dev/null)" = 1 ]; }
yn() { "$@" && echo yes || echo no; }

status() {  # status <image>
  local img=$1 c=${1%:*}-run cid
  [ -n "$(id_of "$img")" ] || { echo "$img: no such image"; fail=1; return; }
  echo "$img: id $(id_of "$img"), log rotation $(yn layered "$img"), $img-orig: $(id_of "$img-orig" | grep . || echo none)"
  cid=$(docker inspect -f '{{.Image}}' "$c" 2>/dev/null | cut -c8-19)
  if [ -z "$cid" ]; then echo "  container $c: not found"; return; fi
  echo "  container $c: $(docker inspect -f '{{.State.Status}}' "$c"), image $cid," \
       "log rotation $(yn layered "$cid")$([ "$cid" != "$(id_of "$img")" ] && echo ", recreate it to use $img")"
}

build() {  # build <image> <out tag> <keep orig: yes|no>
  local img=$1 out=$2 keep=$3 orig=$1-orig base
  [ -n "$(id_of "$img")" ] || { echo "$img: no such image"; fail=1; return; }
  if [ -n "$(id_of "$orig")" ]; then
    if ! layered "$img" && [ "$(id_of "$img")" != "$(id_of "$orig")" ]; then
      echo "$img: changed since $orig was kept (rebuilt or pulled?) and has no log rotation layer. Not building."
      echo "  To make the new image the base: docker tag $img $orig, then run build again."
      fail=1; return
    fi
    base=$orig
  elif layered "$img"; then
    echo "$img: already has the log rotation layer but $orig is missing. Not building."; fail=1; return
  elif [ "$keep" = yes ]; then
    docker tag "$img" "$orig" && echo "$img: kept the current image as $orig" || { fail=1; return; }
    base=$orig
  else
    base=$img
  fi
  echo "$out: building from $base"
  if docker build -q --build-arg BASE_IMAGE="$base" -t "$out" "$CTX" > /dev/null && layered "$out"; then
    echo "$out: built, id $(id_of "$out")"
  else
    echo "$out: build failed"; fail=1
  fi
}

stage() {  # build context with fixed modes (COPY keeps the mode; the checkout may be group-writable)
  CTX=$(mktemp -d); trap 'rm -rf "$CTX"' EXIT
  install -m 0644 "$HERE"/logrotate/{Dockerfile,logrotate.conf,supervisord.conf} "$CTX"/ &&
  install -m 0755 "$HERE"/logrotate/sai-poc-logrotate-loop.sh "$CTX"/ || exit 1
}

case $CMD in
  status)     for i in "${IMAGES[@]}"; do status "$i"; done ;;
  build)      stage; for i in "${IMAGES[@]}"; do build "$i" "$i" yes; done ;;
  build-test) stage; for i in "${IMAGES[@]}"; do build "$i" "$i-lrtest" no; done
              echo "remove the test images with: docker rmi ${IMAGES[*]/%/-lrtest}" ;;
  rollback)   for i in "${IMAGES[@]}"; do
                if [ -n "$(id_of "$i-orig")" ]; then docker tag "$i-orig" "$i" && echo "$i: now $i-orig again"
                else echo "$i: no $i-orig, nothing to roll back"; fi
              done ;;
  *)          sed -n '2,8p' "$0"; exit 1 ;;
esac
case $CMD in build|rollback) echo "Running containers still use their old image; recreate them (RUNBOOK section 4a).";; esac
exit $fail

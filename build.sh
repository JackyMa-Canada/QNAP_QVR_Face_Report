#!/usr/bin/env bash
# Build the image for the NAS and save it as a .tar you can import in Container Station.
#   ./build.sh            -> builds amd64 (Intel/AMD NAS) and arm64 (ARM NAS) tar files
#   ./build.sh amd64      -> only one architecture
# Optional: ./build.sh push yourname/qvr-face-report   -> multi-arch image to Docker Hub
set -euo pipefail
cd "$(dirname "$0")"
VERSION=1.6
NAME=qvr-face-report

if [[ "${1:-}" == "push" ]]; then
  REPO="${2:?usage: ./build.sh push <dockerhub-user>/qvr-face-report}"
  docker buildx build --platform linux/amd64,linux/arm64 -t "$REPO:$VERSION" -t "$REPO:latest" --push .
  exit 0
fi

mkdir -p dist
ARCHES=("${@:-amd64 arm64}")
for arch in ${ARCHES[@]}; do
  echo ">> building linux/$arch"
  docker buildx build --platform "linux/$arch" -t "$NAME:$VERSION" --load .
  docker save "$NAME:$VERSION" -o "dist/$NAME-$VERSION-$arch.tar"
  echo ">> saved dist/$NAME-$VERSION-$arch.tar"
done

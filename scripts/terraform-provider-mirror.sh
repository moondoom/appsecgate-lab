#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MIRROR_DIR="${TF_PROVIDER_MIRROR:-${ROOT_DIR}/.terraform/providers}"

case "$(uname -m)" in
  x86_64) arch=amd64 ;;
  aarch64) arch=arm64 ;;
  *) echo "Unsupported architecture: $(uname -m)" >&2; exit 1 ;;
esac

platform="linux_${arch}"
work_dir="$(mktemp -d)"
trap 'rm -rf "${work_dir}"' EXIT

download_provider() {
  local repository="$1"
  local namespace="$2"
  local name="$3"
  local version="$4"
  local destination="${MIRROR_DIR}/registry.terraform.io/${namespace}/${name}/${version}/${platform}"
  local binary="terraform-provider-${name}_v${version}"

  if [[ -x "${destination}/${binary}" ]]; then
    echo "Provider ${namespace}/${name} ${version} is already mirrored"
    return
  fi

  local archive="${work_dir}/${name}.zip"
  curl -fLsS --retry 3 \
    "https://github.com/${repository}/releases/download/v${version}/terraform-provider-${name}_${version}_${platform}.zip" \
    -o "${archive}"
  mkdir -p "${destination}"
  python3 -c 'import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])' \
    "${archive}" "${destination}"
  chmod 0755 "${destination}/${binary}"
  echo "Mirrored ${namespace}/${name} ${version} (${platform})"
}

download_provider "bpg/terraform-provider-proxmox" "bpg" "proxmox" "0.125.0"
download_provider "yandex-cloud/terraform-provider-yandex" "yandex-cloud" "yandex" "0.257.0"

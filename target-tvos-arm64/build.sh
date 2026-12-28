#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 The TotalDrop Contributors
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Apple tvOS 4K device (aarch64-apple-tvos) and Apple Silicon tvOS Simulator
# (aarch64-apple-tvos-sim) build unit.
#
# Note: Apple tvOS targets are Tier 3 in upstream rustc, so `rust-src` +
# `-Z build-std=std,panic_abort` is used when prebuilt std components are absent.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

export TVOS_DEPLOYMENT_TARGET="18.0"

build_tvos_slice() {
  local target="$1"
  echo "==> [tvos] Building Rust static library (${target})"
  if RUSTUP_TOOLCHAIN="${RUSTUP_TOOLCHAIN:-stable}" rustup target add "${target}" 2>/dev/null; then
    RUSTUP_TOOLCHAIN="${RUSTUP_TOOLCHAIN:-stable}" cargo build \
      --manifest-path "${ROOT_DIR}/Cargo.toml" \
      --package totaldrop-apple-mobile-bridge \
      --target "${target}" \
      --release \
      --locked
  else
    # Tier-3 fallback using rust-src for stdlib synthesis on tvOS.
    RUSTUP_TOOLCHAIN="${TVOS_BUILD_STD_TOOLCHAIN:-nightly}" cargo build \
      -Z build-std=std,panic_abort \
      --manifest-path "${ROOT_DIR}/Cargo.toml" \
      --package totaldrop-apple-mobile-bridge \
      --target "${target}" \
      --release \
      --locked
  fi
}

build_tvos_slice "aarch64-apple-tvos"
build_tvos_slice "aarch64-apple-tvos-sim"

TV_SDK_PATH="$(xcrun --sdk appletvos --show-sdk-path)"
TV_SIM_SDK_PATH="$(xcrun --sdk appletvsimulator --show-sdk-path)"

echo "==> [tvos] Compiling Swift 6 TotalDropTV for appletvos and appletvsimulator"
swift build \
  --package-path "${ROOT_DIR}/ui-swiftui-tvos" \
  --sdk "${TV_SDK_PATH}" \
  --triple "arm64-apple-tvos18.0" \
  --configuration release

swift build \
  --package-path "${ROOT_DIR}/ui-swiftui-tvos" \
  --sdk "${TV_SIM_SDK_PATH}" \
  --triple "arm64-apple-tvos18.0-simulator" \
  --configuration release

PRIVACY_MANIFEST="${SCRIPT_DIR}/PrivacyInfo.xcprivacy"
OUT_DIR="${OUT_DIR:-${ROOT_DIR}/dist/tvos-arm64}"
echo "==> [tvos] Validating and staging PrivacyInfo.xcprivacy"
python3 - "${PRIVACY_MANIFEST}" <<'PY'
import plistlib
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

path = Path(sys.argv[1])
if not path.is_file() or path.stat().st_size == 0:
    raise SystemExit(f"error: missing or empty privacy manifest: {path}")
ET.parse(path)
data = plistlib.loads(path.read_bytes())
if not isinstance(data, dict):
    raise SystemExit(f"error: privacy manifest root must be dict: {path}")
if data.get("NSPrivacyTracking") is not False:
    raise SystemExit("error: NSPrivacyTracking must be false")
if data.get("NSPrivacyTrackingDomains") != []:
    raise SystemExit("error: NSPrivacyTrackingDomains must be empty")
if data.get("NSPrivacyCollectedDataTypes") != []:
    raise SystemExit("error: NSPrivacyCollectedDataTypes must be empty")
apis = data.get("NSPrivacyAccessedAPITypes")
if not isinstance(apis, list):
    raise SystemExit("error: NSPrivacyAccessedAPITypes must be a list")
by_type = {
    entry.get("NSPrivacyAccessedAPIType"): set(entry.get("NSPrivacyAccessedAPITypeReasons", []))
    for entry in apis
    if isinstance(entry, dict)
}
expected = {
    "NSPrivacyAccessedAPICategoryFileTimestamp": {"C617.1", "0A2A.1"},
    "NSPrivacyAccessedAPICategorySystemBootTime": {"35F9.1"},
}
for api_type, reasons in expected.items():
    missing = sorted(reasons - by_type.get(api_type, set()))
    if missing:
        raise SystemExit(f"error: PrivacyInfo.xcprivacy missing {api_type} reason(s): {', '.join(missing)}")
PY
mkdir -p "${OUT_DIR}"
cp "${PRIVACY_MANIFEST}" "${OUT_DIR}/PrivacyInfo.xcprivacy"
if [[ -n "${TOTALDROP_APP_BUNDLE:-}" ]]; then
  if [[ ! -d "${TOTALDROP_APP_BUNDLE}" ]]; then
    echo "error: TOTALDROP_APP_BUNDLE is not a directory: ${TOTALDROP_APP_BUNDLE}" >&2
    exit 1
  fi
  cp "${PRIVACY_MANIFEST}" "${TOTALDROP_APP_BUNDLE}/PrivacyInfo.xcprivacy"
  if [[ ! -s "${TOTALDROP_APP_BUNDLE}/PrivacyInfo.xcprivacy" ]]; then
    echo "error: failed to copy PrivacyInfo.xcprivacy into ${TOTALDROP_APP_BUNDLE}" >&2
    exit 1
  fi
fi

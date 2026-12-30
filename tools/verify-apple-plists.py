#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 The TotalDrop Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Validate tvOS PrivacyInfo.xcprivacy, Info.plist, and entitlements.plist."""

from __future__ import annotations

import argparse
import os
import plistlib
import stat
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXPECTED_REASONS: dict[str, frozenset[str]] = {
    "NSPrivacyAccessedAPICategoryFileTimestamp": frozenset({"C617.1"}),
    "NSPrivacyAccessedAPICategorySystemBootTime": frozenset({"35F9.1"}),
}


def _read_regular_bytes(path: Path, label: str) -> bytes:
    if path.is_symlink():
        raise ValueError(f"{label} must not be a symlink: {path}")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise ValueError(f"missing or unreadable {label}: {path} ({exc})") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size == 0:
            raise ValueError(f"missing, non-regular, or empty {label}: {path}")
        with os.fdopen(fd, "rb") as fh:
            fd = -1
            raw = fh.read()
    finally:
        if fd >= 0:
            os.close(fd)
    if not raw:
        raise ValueError(f"empty {label}: {path}")
    return raw


def _load_plist(path: Path, label: str) -> dict:
    raw = _read_regular_bytes(path, label)
    try:
        ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError(f"invalid XML in {label}: {path} ({exc})") from exc
    try:
        data = plistlib.loads(raw)
    except (plistlib.InvalidFileException, ET.ParseError, ValueError) as exc:
        raise ValueError(f"invalid plist in {label}: {path} ({exc})") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{label} root must be dict: {path}")
    return data


def validate_privacy_manifest(path: Path) -> None:
    data = _load_plist(path, "privacy manifest")
    tracking = data.get("NSPrivacyTracking")
    if not isinstance(tracking, bool) or tracking is not False:
        raise ValueError("NSPrivacyTracking must be boolean false")
    domains = data.get("NSPrivacyTrackingDomains")
    if not isinstance(domains, list) or domains != []:
        raise ValueError("NSPrivacyTrackingDomains must be an empty list")
    collected = data.get("NSPrivacyCollectedDataTypes")
    if not isinstance(collected, list) or collected != []:
        raise ValueError("NSPrivacyCollectedDataTypes must be an empty list")
    apis = data.get("NSPrivacyAccessedAPITypes")
    if not isinstance(apis, list):
        raise ValueError("NSPrivacyAccessedAPITypes must be a list")

    by_type: dict[str, set[str]] = {}
    for idx, entry in enumerate(apis):
        if not isinstance(entry, dict):
            raise ValueError(f"NSPrivacyAccessedAPITypes[{idx}] must be a dict")
        api_type = entry.get("NSPrivacyAccessedAPIType")
        if not isinstance(api_type, str) or not api_type:
            raise ValueError(
                f"NSPrivacyAccessedAPITypes[{idx}].NSPrivacyAccessedAPIType must be a non-empty string"
            )
        if api_type in by_type:
            raise ValueError(f"duplicate NSPrivacyAccessedAPIType entry: {api_type}")
        reasons = entry.get("NSPrivacyAccessedAPITypeReasons")
        if not isinstance(reasons, list):
            raise ValueError(f"NSPrivacyAccessedAPITypeReasons for {api_type} must be a list of strings")
        if not all(isinstance(reason, str) and reason for reason in reasons):
            raise ValueError(
                f"NSPrivacyAccessedAPITypeReasons for {api_type} must contain only non-empty strings"
            )
        if len(reasons) != len(set(reasons)):
            raise ValueError(f"duplicate NSPrivacyAccessedAPITypeReasons entry for {api_type}")
        by_type[api_type] = set(reasons)

    unexpected_types = sorted(set(by_type) - set(EXPECTED_REASONS))
    if unexpected_types:
        raise ValueError(f"PrivacyInfo.xcprivacy contains unexpected API type(s): {', '.join(unexpected_types)}")
    missing_types = sorted(set(EXPECTED_REASONS) - set(by_type))
    if missing_types:
        raise ValueError(f"PrivacyInfo.xcprivacy missing API type(s): {', '.join(missing_types)}")
    for api_type, expected_reasons in EXPECTED_REASONS.items():
        actual_reasons = by_type[api_type]
        if actual_reasons != expected_reasons:
            missing = sorted(expected_reasons - actual_reasons)
            extra = sorted(actual_reasons - expected_reasons)
            parts = []
            if missing:
                parts.append(f"missing {', '.join(missing)}")
            if extra:
                parts.append(f"unexpected {', '.join(extra)}")
            raise ValueError(f"PrivacyInfo.xcprivacy {api_type} reason mismatch ({'; '.join(parts)})")


def validate_info_plist(path: Path) -> None:
    data = _load_plist(path, "Info.plist")
    if data.get("CFBundleIdentifier") != "app.totaldrop.tvos":
        raise ValueError("CFBundleIdentifier must be app.totaldrop.tvos")
    if data.get("ITSAppUsesNonExemptEncryption") is not True:
        raise ValueError("ITSAppUsesNonExemptEncryption must be boolean true")
    if not str(data.get("CFBundleVersion", "")).isdigit():
        raise ValueError("CFBundleVersion must be strictly numeric")
    for obsolete in ("NSLocalNetworkUsageDescription", "CFBundleIconName", "CFBundleURLTypes"):
        if obsolete in data:
            raise ValueError(f"tvOS Info.plist should omit unused key {obsolete}")


def validate_entitlements(path: Path) -> None:
    _load_plist(path, "entitlements.plist")


def validate_all(target_dir: Path) -> None:
    validate_privacy_manifest(target_dir / "PrivacyInfo.xcprivacy")
    validate_info_plist(target_dir / "Info.plist")
    validate_entitlements(target_dir / "entitlements.plist")


def _expect_fail(fn, label: str) -> None:
    try:
        fn()
    except ValueError:
        return
    raise AssertionError(f"expected ValueError for {label}")


def run_self_test(target_dir: Path) -> None:
    validate_all(target_dir)
    with tempfile.TemporaryDirectory() as tmp:
        td = Path(tmp)
        valid_manifest = (target_dir / "PrivacyInfo.xcprivacy").read_bytes()

        bad_sdk = td / "bad-sdk.xcprivacy"
        bad_sdk.write_bytes(valid_manifest.replace(b"C617.1", b"0A2A.1"))
        _expect_fail(lambda: validate_privacy_manifest(bad_sdk), "SDK-only 0A2A.1 reason")

        bad_link = td / "link.xcprivacy"
        os.symlink(target_dir / "PrivacyInfo.xcprivacy", bad_link)
        _expect_fail(lambda: validate_privacy_manifest(bad_link), "symlink manifest")

        bad_info = td / "Info.plist"
        info_data = _load_plist(target_dir / "Info.plist", "Info.plist")
        info_data["NSLocalNetworkUsageDescription"] = "unused"
        bad_info.write_bytes(plistlib.dumps(info_data))
        _expect_fail(lambda: validate_info_plist(bad_info), "unused NSLocalNetworkUsageDescription")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target-dir", type=Path, default=ROOT / "target-tvos-arm64")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        run_self_test(args.target_dir)
        print("tvOS Apple plist audit & self-test OK (C617.1, 35F9.1, clean Info.plist & entitlements).")
        return 0
    validate_all(args.target_dir)
    print("tvOS Apple plist audit OK (C617.1, 35F9.1, clean Info.plist & entitlements).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

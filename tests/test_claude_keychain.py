"""macOS Keychain fallback for claudeAccounts (SYNTHETIC tokens only).

`subprocess.run` is mocked: no real Keychain is touched and no test reads a
real credential. Linux behaviour must stay unchanged.
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from quota_providers import builtin  # noqa: E402

DARWIN = types.SimpleNamespace(platform="darwin")
LINUX = types.SimpleNamespace(platform="linux")


def oauth(token, expires_in_s=None, plan=None):
    o = {"accessToken": token}
    if expires_in_s is not None:
        o["expiresAt"] = int((time.time() + expires_in_s) * 1000)
    if plan:
        o["subscriptionType"] = plan
    return {"claudeAiOauth": o}


def write_file(directory, data):
    (Path(directory) / ".credentials.json").write_text(json.dumps(data), encoding="utf-8")


def keychain(items, calls=None, hexed=False):
    """Fake `security find-generic-password -w -s <service>`."""
    def run(argv, **kwargs):
        if calls is not None:
            calls.append(argv)
        service = argv[argv.index("-s") + 1]
        if service in items:
            out = json.dumps(items[service]).encode()
            if hexed:
                out = out.hex().encode()
            return subprocess.CompletedProcess(argv, 0, out + b"\n", b"")
        return subprocess.CompletedProcess(argv, 44, b"", b"not found")
    return run


def service_for(directory):
    absolute = os.path.normpath(os.path.abspath(os.path.expanduser(directory)))
    return "Claude Code-credentials-" + hashlib.sha256(absolute.encode()).hexdigest()[:8]


class KeychainServiceNameTests(unittest.TestCase):
    def test_custom_dir_uses_hashed_name(self):
        self.assertEqual(builtin._keychain_services("/tmp/x"),
                         ["Claude Code-credentials-" + hashlib.sha256(b"/tmp/x").hexdigest()[:8]])

    def test_trailing_slash_and_tilde_normalise(self):
        home = os.path.expanduser("~")
        self.assertEqual(builtin._keychain_services("~/a/"), builtin._keychain_services(home + "/a"))

    def test_default_dir_also_tries_unsuffixed_item(self):
        names = builtin._keychain_services("~/.claude")
        self.assertEqual(names[-1], "Claude Code-credentials")
        self.assertEqual(len(names), 2)


class KeychainFallbackTests(unittest.TestCase):
    def test_keychain_used_when_no_file(self):
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(builtin, "sys", DARWIN), \
             mock.patch.object(builtin.subprocess, "run",
                               keychain({service_for(tmp): oauth("SYNTH-KC", 3600)})):
            self.assertEqual(builtin._read_claude_account_token(tmp), ("SYNTH-KC", None))

    def test_fresh_keychain_beats_expired_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_file(tmp, oauth("SYNTH-OLD", -3600))
            with mock.patch.object(builtin, "sys", DARWIN), \
                 mock.patch.object(builtin.subprocess, "run",
                                   keychain({service_for(tmp): oauth("SYNTH-NEW", 3600)})):
                self.assertEqual(builtin._read_claude_account_token(tmp), ("SYNTH-NEW", None))

    def test_fresher_file_beats_older_keychain(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_file(tmp, oauth("SYNTH-FILE", 7200))
            with mock.patch.object(builtin, "sys", DARWIN), \
                 mock.patch.object(builtin.subprocess, "run",
                                   keychain({service_for(tmp): oauth("SYNTH-KC", 600)})):
                self.assertEqual(builtin._read_claude_account_token(tmp), ("SYNTH-FILE", None))

    def test_file_keeps_priority_without_expiry(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_file(tmp, oauth("SYNTH-FILE"))
            with mock.patch.object(builtin, "sys", DARWIN), \
                 mock.patch.object(builtin.subprocess, "run",
                                   keychain({service_for(tmp): oauth("SYNTH-KC")})):
                self.assertEqual(builtin._read_claude_account_token(tmp), ("SYNTH-FILE", None))

    def test_hex_output_is_decoded(self):
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(builtin, "sys", DARWIN), \
             mock.patch.object(builtin.subprocess, "run",
                               keychain({service_for(tmp): oauth("SYNTH-HEX", 3600)}, hexed=True)):
            self.assertEqual(builtin._read_claude_account_token(tmp), ("SYNTH-HEX", None))

    def test_nothing_anywhere_is_still_unsupported_platform(self):
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(builtin, "sys", DARWIN), \
             mock.patch.object(builtin.subprocess, "run", keychain({})):
            self.assertEqual(builtin._read_claude_account_token(tmp), (None, "unsupported-platform"))

    def test_security_failures_fall_back_quietly(self):
        def boom(argv, **kwargs):
            raise subprocess.TimeoutExpired(argv, 5)
        with tempfile.TemporaryDirectory() as tmp:
            write_file(tmp, oauth("SYNTH-FILE", -60))
            with mock.patch.object(builtin, "sys", DARWIN), \
                 mock.patch.object(builtin.subprocess, "run", boom):
                # Expired file is still returned (the API decides), never a crash.
                self.assertEqual(builtin._read_claude_account_token(tmp), ("SYNTH-FILE", None))

    def test_read_only_invocation(self):
        calls = []
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(builtin, "sys", DARWIN), \
             mock.patch.object(builtin.subprocess, "run", keychain({}, calls)):
            builtin._read_claude_account_token(tmp)
        self.assertTrue(calls)
        for argv in calls:
            self.assertEqual(argv[:3], ["/usr/bin/security", "find-generic-password", "-w"])

    def test_linux_never_calls_security(self):
        calls = []
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(builtin, "sys", LINUX), \
             mock.patch.object(builtin.subprocess, "run", keychain({}, calls)):
            self.assertEqual(builtin._read_claude_account_token(tmp), (None, "no-credentials"))
        self.assertEqual(calls, [])

    def test_plan_from_keychain_when_no_file(self):
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(builtin, "sys", DARWIN), \
             mock.patch.object(builtin.subprocess, "run",
                               keychain({service_for(tmp): oauth("SYNTH", 3600, plan="max")})):
            self.assertEqual(builtin._claude_subscription_type(tmp), "Max")


if __name__ == "__main__":
    unittest.main()

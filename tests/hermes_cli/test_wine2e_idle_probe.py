"""wine2e-only probe for #156339 (never merged): realpath calls and CPU of an idle change-watcher pass with
root + 12 profile homes, plus one credential/profile lookup round, on a real Windows runner."""
import os
import sys
import time
from pathlib import Path


def test_idle_watcher_pass_cost(tmp_path, monkeypatch):
    root = tmp_path / "hh"
    homes = [root] + [root / "profiles" / f"p{i:02d}" for i in range(12)]
    for h in homes:
        (h / "skills" / "demo" / "s1").mkdir(parents=True, exist_ok=True)
        (h / "skills" / "demo" / "s1" / "SKILL.md").write_text("---\nname: s1\ndescription: d\n---\nx\n")
        (h / "config.yaml").write_text("model:\n  default: x\n")
        (h / ".env").write_text("")
    monkeypatch.setenv("HERMES_HOME", str(root))
    from persistence_assembly import open_persistence, profile_scope
    for h in homes:
        with open_persistence(profile_scope(home=h)):
            pass
    import tui_gateway.server as srv
    from tui_gateway import change_watcher as cw
    srv._served_profile_homes.update(homes[1:])

    def one_pass():
        for spec in cw._CHANGE_WATCHES.values():
            fn = spec[1]
            try:
                getattr(srv, getattr(fn, "__name__", ""), fn)()
            except Exception:
                pass

    one_pass()
    calls, real = [0], os.path.realpath

    def counting(path, *a, **k):
        if not sys._getframe(1).f_code.co_filename.endswith("home_io_guard.py"):
            calls[0] += 1
        return real(path, *a, **k)

    monkeypatch.setattr(os.path, "realpath", counting)
    n = 50
    t0 = time.process_time()
    for _ in range(n):
        one_pass()
    cpu_ms = (time.process_time() - t0) / n * 1000
    per_pass = calls[0] / n
    calls[0] = 0
    import hermes_cli.auth as auth
    from hermes_constants import profile_name_for_home, reset_hermes_home_override, set_hermes_home_override
    t1 = time.perf_counter()
    for h in homes:
        token = set_hermes_home_override(str(h))
        try:
            profile_name_for_home(h), profile_scope(home=h), auth._global_auth_file_path()
        finally:
            reset_hermes_home_override(token)
    lookup_ms = (time.perf_counter() - t1) * 1000
    line = (f"{sys.platform} watcher pass (13 homes): realpath={per_pass:.0f} cpu={cpu_ms:.1f}ms | "
            f"lookups x13: realpath={calls[0]} wall={lookup_ms:.1f}ms")
    print(line)
    out = Path(__file__).resolve().parents[2] / "wine2e_probe_156339.txt"
    out.write_text(line + "\n", encoding="utf-8")

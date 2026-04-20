import os
import sys
import subprocess
import shutil
import threading
from pathlib import Path

try:
    from textual.app import App, ComposeResult
    from textual.widgets import Button, Header, Footer, Static, ListView, ListItem, Input, TextLog
    from textual.containers import Grid, Container, Horizontal
    from textual.reactive import reactive
    from textual import events
except ImportError:
    print("Please install the 'textual' library: pip install textual")
    sys.exit(1)

REQUIRED_PACKAGES = {
    'bash': '3.2',
    'binutils': '2.13.1',
    'bison': '2.7',
    'coreutils': '6.9',
    'diffutils': '2.8.1',
    'findutils': '4.2.31',
    'gawk': '4.0.1',
    'gcc': '4.7',
    'glibc': '2.11',
    'grep': '2.5.1a',
    'gzip': '1.3.12',
    'm4': '1.4.10',
    'make': '4.0',
    'patch': '2.5.4',
    'perl': '5.8.8',
    'python3': '3.4',
    'tar': '1.22',
    'texinfo': '4.7',
    'xz': '5.0.0'
}
LFS_STATE_LOG = Path.home() / ".lfs_tui_state.json"

class DependencyChecker:
    @staticmethod
    def check_dependencies():
        result = []
        for pkg, min_version in REQUIRED_PACKAGES.items():
            status, actual = DependencyChecker._check_version(pkg)
            result.append({
                "package": pkg,
                "min_version": min_version,
                "installed_version": actual,
                "status": status,
            })
        return result

    @staticmethod
    def _check_version(pkg):
        try:
            if pkg == "python3":
                out = subprocess.check_output(["python3", "--version"], stderr=subprocess.STDOUT).decode().strip()
            else:
                out = subprocess.check_output([pkg, "--version"], stderr=subprocess.STDOUT).decode().strip()
        except Exception:
            return "missing", None
        parts = [s for s in out.split() if any(c.isdigit() for c in s)]
        version = parts[0] if parts else None
        if version and pkg in REQUIRED_PACKAGES:
            # version string normalization (major.minor.patch)
            def parse_version(s): return [int(x) for x in s.strip().split('.') if x.isdigit()]
            if parse_version(version) >= parse_version(REQUIRED_PACKAGES[pkg]):
                return "ok", version
            else:
                return "too old", version
        return "unknown", version

class PartitionManager:
    """Simple mount manager for $LFS partition"""
    @staticmethod
    def get_block_devices():
        # crude listdevices implementation
        devs = []
        by_id_path = "/dev/disk/by-id"
        if not os.path.exists(by_id_path):
            return []
        for entry in os.listdir(by_id_path):
            full = os.path.join(by_id_path, entry)
            if os.path.islink(full):
                devs.append((entry, os.path.realpath(full)))
        return devs

    @staticmethod
    def mount_partition(device, mountpoint):
        os.makedirs(mountpoint, exist_ok=True)
        return subprocess.call(["mount", device, mountpoint]) == 0

    @staticmethod
    def is_mounted(mountpoint):
        with open("/proc/mounts") as f:
            return any(mountpoint in line for line in f)

class SnapshotManager:
    """Patent-level: Snapshots using rsync --link-dest (lightweight hardlinked backup)"""
    @staticmethod
    def create_snapshot(lfs_root, snap_root, name):
        snap_path = os.path.join(snap_root, name)
        last = SnapshotManager.get_latest_snapshot(snap_root)
        link_dest = [f"--link-dest={os.path.join(snap_root, last)}"] if last else []
        cmd = ["rsync", "-aAXH", "--delete"] + link_dest + [lfs_root + "/", snap_path + "/"]
        subprocess.run(cmd, check=True)

    @staticmethod
    def restore_snapshot(snap_root, name, lfs_root):
        snap_path = os.path.join(snap_root, name)
        cmd = ["rsync", "-aAXH", "--delete", snap_path + "/", lfs_root + "/"]
        subprocess.run(cmd, check=True)

    @staticmethod
    def get_latest_snapshot(snap_root):
        if not os.path.isdir(snap_root):
            return None
        snaps = sorted(os.listdir(snap_root))
        return snaps[-1] if snaps else None

class ResourceOptimizer:
    @staticmethod
    def recommended_make_jobs():
        try:
            nproc = os.cpu_count()
            mem = os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') // (1024 ** 2)  # MB
            # If < 2GB RAM, limit jobs
            if mem < 2000:
                return max(1, nproc // 2)
            return nproc
        except Exception:
            return 2
class Notification(Static):
    pass

class LfsTuiApp(App):
    CSS_PATH = None  # Add custom stylesheet optionally
    BINDINGS = [("q", "quit", "Quit")]

    lfs_mount_point = reactive("/mnt/lfs")
    lfs_device = reactive("")
    build_paused = reactive(False)
    build_progress = reactive("")
    log_lines = reactive([])
    snap_root = reactive("/mnt/lfs-snapshots")
    show_log = reactive(False)
    deps_checked = reactive(False)
    deps_status = reactive([])

    def compose(self) -> ComposeResult:
        yield Header()
        yield Container(
            Grid(
                Static(" LFS TUI Automation (v0.1)", id="title"),
                Button("1. Check Dependencies", id="deps-btn"),
                Button("2. Select LFS Partition", id="part-btn"),
                Button("3. Mount & Continue", id="mount-btn"),
                Button("4. Start Toolchain Build", id="build-btn"),
                Button("Pause/Resume Build", id="pause-btn"),
                Button("Snapshot/Rollback", id="snap-btn"),
                Button("Enter Chroot", id="chroot-btn"),
                Button("Show Log", id="log-btn"),
                id="menu-grid"
            ),
            id="main-container"
        )
        yield Notification("", id="notif-bar")
        yield Footer()
        yield TextLog(highlight=True, markup=True, id="log-box", classes="hidden")

    async def on_mount(self) -> None:
        self.query_one("#log-box").display = False

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        btn = event.button
        if btn.id == "deps-btn":
            self.check_dependencies()
        elif btn.id == "part-btn":
            self.select_partition()
        elif btn.id == "mount-btn":
            self.mount_selected_partition()
        elif btn.id == "build-btn":
            self.start_build()
        elif btn.id == "pause-btn":
            self.toggle_build_pause()
        elif btn.id == "snap-btn":
            self.snapshot_or_rollback()
        elif btn.id == "chroot-btn":
            self.enter_chroot()
        elif btn.id == "log-btn":
            self.toggle_log()

    def toggle_log(self):
        box = self.query_one("#log-box")
        self.show_log = not self.show_log
        box.display = self.show_log
        if box.display and self.log_lines:
            box.clear()
            for line in self.log_lines:
                box.write(line)

    def notify(self, msg, error=False):
        bar = self.query_one("#notif-bar")
        bar.update(("! " if error else "i ") + msg)

    def check_dependencies(self):
        self.deps_status = DependencyChecker.check_dependencies()
        errs = [p for p in self.deps_status if p['status'] != "ok"]
        if not errs:
            self.notify("All dependencies are OK ")
            self.deps_checked = True
        else:
            msg = "Deps missing/too old: " + ", ".join(f"{d['package']}({d['status']})" for d in errs)
            self.notify(msg, error=True)

    def select_partition(self):
        # For demo: Pick first device
        devs = PartitionManager.get_block_devices()
        if not devs:
            self.notify("No block devices found. Plug your LFS disk.", error=True)
            return
        dev, path = devs[0]
        self.lfs_device = path
        self.notify(f"Selected: {dev} ({path})")
        # For full implementation: open a dialog to pick

    def mount_selected_partition(self):
        if not self.lfs_device:
            self.notify("No device selected.", error=True)
            return
        ok = PartitionManager.mount_partition(self.lfs_device, self.lfs_mount_point)
        if ok and PartitionManager.is_mounted(self.lfs_mount_point):
            self.notify(f"Mounted {self.lfs_device} on {self.lfs_mount_point}")
        else:
            self.notify("Mount failed.", error=True)

    def start_build(self):
        if not PartitionManager.is_mounted(self.lfs_mount_point):
            self.notify("Mount LFS first!", error=True)
            return
        jobs = ResourceOptimizer.recommended_make_jobs()
        self.notify(f"Starting build (make -j{jobs})...")
        t = threading.Thread(target=self._build_toolchain, args=(jobs,))
        t.daemon = True
        t.start()

    def _build_toolchain(self, jobs):
        # Pseudo-build function that would actually parse Chapter 5/6 scripts and build one at a time
        self.log_lines.append("=== Build Started ===")
        important_packages = ["binutils", "gcc", "glibc"]
        for pkg in important_packages:
            if self.build_paused:
                self.notify("Build paused.")
                break
            snap_name = f"{pkg}-pre"
            self.log_lines.append(f"Snapshot before {pkg}...")
            # snapshot
            try:
                SnapshotManager.create_snapshot(self.lfs_mount_point, self.snap_root, snap_name)
                self.log_lines.append(f"Snapshot {snap_name} done.")
            except Exception as e:
                self.notify(f"Snapshot failed: {e}", error=True)
            self.log_lines.append(f"Building {pkg} (simulated)...")
            # Simulate build
            for i in range(5):
                if self.build_paused: break
                self.log_lines.append(f" {pkg}: step {i+1}")
                self.query_one("#log-box").write(f"[b]{pkg}[/b]: step {i+1}")
                import time; time.sleep(0.8)
            if self.build_paused:
                self.notify("Build interrupted during build step.")
                return
            self.log_lines.append(f"{pkg} built successfully!")
            self.notify(f"{pkg} built and snapshot saved.")
        self.notify("Build Finished Successfully!")

    def toggle_build_pause(self):
        self.build_paused = not self.build_paused
        self.notify("Paused." if self.build_paused else "Resumed.")
        # In a real builder: save state to LFS_STATE_LOG

    def snapshot_or_rollback(self):
        latest = SnapshotManager.get_latest_snapshot(self.snap_root)
        if not latest:
            self.notify("No snapshots to rollback.", error=True)
            return
        # For demo just rollback to latest
        self.notify(f"Rolling back to {latest}...")
        try:
            SnapshotManager.restore_snapshot(self.snap_root, latest, self.lfs_mount_point)
            self.notify(f"Restored {latest}.")
            self.log_lines.append(f"Rolled back to snapshot {latest}.")
        except Exception as e:
            self.notify(f"Rollback failed: {e}", error=True)

    def enter_chroot(self):
        if not PartitionManager.is_mounted(self.lfs_mount_point):
            self.notify("Mount LFS first!", error=True)
            return
        dev, proc, sys = (os.path.join(self.lfs_mount_point, d) for d in ("dev", "proc", "sys"))
        for d, src in [(dev, "/dev"), (proc, "/proc"), (sys, "/sys")]:
            if not os.path.ismount(d):
                subprocess.call(["mount", "--bind", src, d])
        chroot_cmd = f"sudo chroot {self.lfs_mount_point} /usr/bin/env -i HOME=/root TERM=$TERM PS1='(lfs chroot) \\u:\\w\\$ ' PATH=/bin:/usr/bin:/sbin:/usr/sbin /bin/bash --login"
        self.notify("Entering chroot. (Press Ctrl+D to exit)")
        # Actually open a real chroot shell
        subprocess.call(chroot_cmd, shell=True)

if __name__ == "__main__":
    app = LfsTuiApp()
    app.run()

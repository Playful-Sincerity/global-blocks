# Native platform validation

**2026-12-08, macOS host.** Core checkout at `b10c0b4` during the editor checks. Codex session `01a25982-66a0-7d31-b9de-666759e90e08`, platform lane, registered `pd/spike/gb-portable-core` worktree.

## macOS working-copy saves

The host was Apple Silicon (`arm64`), macOS 26.6.2 build 25G83, with Python 3.14.7, system Vim 9.1 patches 1–1752 at `/usr/bin/vim`, and `/bin/ed`. Both trials used fresh temporary SQLite stores and ordinary temporary files on the host.

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m portable.editor_trial
```

Exited 0. The real Vim save published “Friday” to the canonical block. The independently edited `ed` copy still contained “Monday” after its publish conflicted, and its base still contained “Thursday.” Repeating the successful Vim publish returned the original receipt.

A second run checked a replacement-file save. It created two documents sharing the block “Thursday — π,” checked out `notes.md` with `python3 -m portable.copy checkout`, and ran Vim on its ordinary `document.md` file.

```sh
/usr/bin/vim -Nu NONE -i NONE -n -es "$working/document.md" \
  -c 'set backup backupdir=. backupcopy=no' \
  -c '%s/Thursday/Friday/' -c wq
```

The working file inode changed. The engine still returned version 1 and “Thursday — π” after Vim exited. After `python3 -m portable.copy publish` on that working directory, the engine returned version 2 and “Friday — π,” and reopening `brief.md` produced the exact UTF-8 bytes of `# brief.md\nFriday — π\n`. The observed inode change establishes file replacement by this Vim configuration. The publish step is the canonical transaction boundary.

## Native mount readiness

- `sw_vers` and `uname -m` reported macOS 26.6.2 build 25G83 and `arm64`. `/System/Library/Frameworks/FSKit.framework` exists. The active developer directory is `/Applications/Xcode.app/Contents/Developer`. An earlier check on this same host reported Xcode 27.2 (27B52) and the MacOSX27.2 SDK.
- `mount` listed the built-in volumes and no Global Blocks mount. `/Library/Filesystems` contained only `NetFSPlugins`. The standard macFUSE and OSXFUSE paths and `/dev/fuse` and `/dev/macfuse0` were absent.
- `pluginkit -m -A -D -vv -p com.apple.fskit.fsmodule` exited 1 with `match: Connection invalid`. The harness could not determine whether another FSKit extension was already registered or enabled.
- Apple’s documented passthrough sample requires first building and running its entitled app extension and enabling the extension under System Settings → General → Login Items & Extensions → File System Extensions. The temporary directory named in its `mount -t passthrough` command is only the mount target. No already-enabled sample was verified, and this run made no extension, signing, or system settings changes. A native managed mount remains unverified. [Apple FSKit passthrough sample](https://developer.apple.com/documentation/FSKit/building-a-passthrough-file-system)

The native macOS result covers a real editor save, replacement of a working-copy inode, and explicit publish into the shared engine. The Linux Docker read smoke test exercises a managed mount inside the Linux guest. A macOS FSKit adapter still needs an enabled extension and independent receipts for mounted reads, held descriptors, close and reopen, and the chosen safe-save sequence.

## Windows

The executable inventory tested `wine`, `wine64`, `qemu-system-aarch64`, `qemu-system-x86_64`, `prlctl`, and `VBoxManage`. It found none on the task PATH. Standard locations checked for Parallels, UTM, Fusion, VirtualBox, and CrossOver yielded no matching app. No Windows runtime was identified in these checks, and this lane performed no Windows execution. WinFsp is a documented candidate for a later native filesystem adapter and ships via a signed-driver MSI. [WinFsp downloads](https://winfsp.dev/rel/)

# Winux Pro

Winux Pro is a Linux desktop app for running Windows software in Wine bottles. Its **Workspace** uses the [Bottles Next](https://github.com/bottlesdevs/bottles-next) CLI and WineBridge. Its **Library** carries forward the GTK bottle tools from [Winux](https://nuttyinc.github.io/winux/).

## Install

Download the **Winux Pro Linux x86_64** bundle from [GitHub Releases](https://github.com/nuttyinc/winux-PRO/releases). Extract it, open a terminal in the extracted directory, and run `bash install.sh` as your regular user. Start Winux Pro from the applications menu or run `~/.local/bin/winux-pro`.

| Distribution | Desktop and Wine dependencies |
| --- | --- |
| Debian / Ubuntu | `sudo apt install python3-gi gir1.2-gtk-4.0 python3-yaml curl wine` |
| Fedora | `sudo dnf install python3-gobject gtk4 python3-pyyaml curl wine` |
| Arch Linux | `sudo pacman -S python-gobject gtk4 python-yaml curl wine` |

Use Python 3.11 or newer, GTK 4.6 or newer, and host Wine libraries for the Windows applications you run. The engine bundle targets glibc 2.36 or newer. Some programs need 32-bit graphics and Wine libraries. The [source installer](https://raw.githubusercontent.com/nuttyinc/winux-PRO/main/install.sh) installs the GTK app and classic library. To add the Next workspace from source, build the engine before running the installer.

## Use Winux Pro

- **Workspace.** Create a Bottles Next prefix, search bottles, run EXE or MSI files, view processes and DLL overrides, edit environment variables, and toggle the MangoHud and Gamescope wrappers. Creating the first bottle downloads Nutty Redux Pro 1.0.
- **Library.** Create a classic Wine bottle or copy a prefix containing `system.reg` and `drive_c`. Save shortcuts, view launch logs, use Winetricks, and create snapshots that restore as new bottles. Close running Windows programs before importing a prefix or taking a snapshot.
- **Runners.** Install Nutty Redux Pro 1.0, download stable Soda, use System Wine, or import an unpacked Wine build. Nutty Redux Pro 1.0 verifies the published SHA-256 and size of the x86_64 [Soda 11.0-5](https://github.com/bottlesdevs/wine/releases/tag/soda-11.0-5) binary. Winux Pro can reuse a matching download from the Bottles cache. Allow about 1 GiB of free space per runner during setup.
- **Optimize and Recharge.** Apply the classic Performance profile, use GameMode when available, and check the upstream Soda catalog on demand or with the opt-in systemd user timer.

Bottles keep Windows files and configuration separate per prefix. Wine runs with your Linux user’s permissions. Winux Pro uses its own data directory and can coexist with original Winux and Bottles.

## Build and verify

Run `python3 -m winux_pro` from the repository. Build the Bottles Next engine with `bash scripts/build-next.sh` using Rust, Protocol Buffers, the x86_64 MinGW compiler, and Rust’s `x86_64-pc-windows-gnu` target. The build pins the upstream workspace and its submodules. For the exact source and build command, see [build-next.sh](scripts/build-next.sh).

Run `python3 -m unittest discover -s tests -v`. On an active display, run `python3 -m winux_pro --check-ui`. The Linux workflow tests installing the app, creates a Wine prefix, builds and packages the upstream engine, and runs a separate Bottles Next lifecycle check.

The [Winux Pro site](https://nuttyinc.github.io/winux-PRO/) uses the root `index.html` and assets in `site/`. The Pages workflow packages the site with a revision-pinned installer. The root of `main` also supports branch publishing in [Pages settings](https://github.com/nuttyinc/winux-PRO/settings/pages). The release workflow publishes the first verified Linux bundle as `v1.0.0` and builds later version tags. Signed-in users can also download build artifacts from [Actions](https://github.com/nuttyinc/winux-PRO/actions/workflows/linux.yml).

Winux Pro is licensed under [GPL-3.0](LICENSE). Bottles Next and Soda retain their upstream licenses and attribution.
